"""Same-origin authenticated Biggy Workspace embed proxy.

Open Workspace loads /biggy-workspace/ inside the Hermes GUI iframe. Hermes
requires the existing GUI session (check_auth), mints a short-lived Workspace
owner session via server-to-server hermes-bridge, and injects that cookie on
upstream requests. Browser never sees owner passwords or bridge secrets in URLs.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

logger = logging.getLogger(__name__)

EMBED_PREFIX = "/biggy-workspace"
_SESSION_COOKIE = "biggy_owner_session"
_PLACEHOLDERS = frozenset(
    {"replace-with-a-long-random-secret", "changeme", "secret", "password"}
)
_REFRESH_SKEW_SECONDS = 60
_MINT_TIMEOUT_SECONDS = 10
_PROXY_TIMEOUT_SECONDS = 30
# Owner ai_assist can legitimately take Workspace adapter wall-clock (45s) plus
# a bounded inventory probe (~3s). Extend only that command path.
_PROXY_AI_ASSIST_TIMEOUT_SECONDS = 60
# Library search is fulfilled on Smedley against localhost:5004 — same budgets as
# Workspace rag_retrieve (nonblocking concurrency=1 + connect/read wall).
_PROXY_RAG_SEARCH_TIMEOUT_SECONDS = 25
_RAG_SIDECAR_RETRIEVE = "http://127.0.0.1:5004/rag/retrieve"
_RAG_QUERY_MAX_CHARS = 1000
_RAG_RESPONSE_MAX_BYTES = 512_000
_RAG_CONNECT_TIMEOUT_SEC = 2.0
_RAG_READ_TIMEOUT_SEC = 18.0
_RAG_READ_CHUNK_BYTES = 8192
_RAG_MAX_CONCURRENT = 1
_RAG_INDEX_STALE_AFTER_SEC = 300
# Vision analyze fulfilled on Smedley LM Studio — PLATO container loopback is not LM Studio.
_VISION_LMSTUDIO_BASE = "http://127.0.0.1:1234"
_VISION_LMSTUDIO_MODEL = "qwen/qwen3.5-35b-a3b"
_MAX_BODY_BYTES = 8 * 1024 * 1024

_lock = threading.RLock()
_mint_cv = threading.Condition(_lock)
_cached_token: str | None = None
_cached_expires_at: float = 0.0
_mint_in_flight = False
_mint_generation = 0
_last_mint_error: EmbedConfigError | None = None
_retrieve_semaphore = threading.Semaphore(_RAG_MAX_CONCURRENT)


class EmbedConfigError(RuntimeError):
    pass


class _RefuseRedirectHandler(HTTPRedirectHandler):
    """Never auto-follow redirects — prevents Cookie/Bearer leaking off upstream."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _upstream_opener():
    # Default opener follows redirects and can re-send Authorization. Refuse all
    # redirects so session Cookie and bridge Bearer never leave the configured
    # upstream origin via Location.
    return build_opener(_RefuseRedirectHandler)


def _truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def load_upstream_origin(environ: dict[str, str] | None = None) -> str | None:
    env = environ if environ is not None else os.environ
    raw = str(env.get("HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM", "")).strip().rstrip("/")
    if not raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path not in {"", "/"}:
        raise EmbedConfigError(
            "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM must be an http(s) origin "
            "(scheme://host[:port], no path/query/fragment)"
        )
    if parsed.username is not None or parsed.password is not None:
        raise EmbedConfigError(
            "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM must not include userinfo"
        )
    if parsed.query or parsed.fragment:
        raise EmbedConfigError(
            "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM must not include query or fragment"
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def load_bridge_secret(environ: dict[str, str] | None = None) -> str | None:
    env = environ if environ is not None else os.environ
    file_path = str(env.get("HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE", "")).strip()
    if file_path:
        try:
            value = Path(file_path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise EmbedConfigError(
                "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE could not be read"
            ) from exc
    else:
        value = str(env.get("HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET", "")).strip()
        if not value:
            return None
    if value in _PLACEHOLDERS:
        raise EmbedConfigError(
            "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET must not use a placeholder"
        )
    if len(value) < 16:
        raise EmbedConfigError(
            "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET must be at least 16 characters"
        )
    return value


def embed_configured(environ: dict[str, str] | None = None) -> bool:
    try:
        return bool(load_upstream_origin(environ) and load_bridge_secret(environ))
    except EmbedConfigError:
        return False


def is_embed_path(path: str) -> bool:
    return path == EMBED_PREFIX or path.startswith(EMBED_PREFIX + "/")


def _map_upstream_path(path: str) -> str | None:
    if not is_embed_path(path):
        return None
    rest = path[len(EMBED_PREFIX) :]
    if rest in {"", "/"}:
        return "/"
    if ".." in rest.split("/"):
        return None
    if not rest.startswith("/"):
        return None
    return rest


def _read_body(handler, *, max_bytes: int = _MAX_BODY_BYTES) -> bytes:
    length_raw = handler.headers.get("Content-Length") if handler.headers else None
    if not length_raw:
        return b""
    try:
        length = int(length_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid Content-Length") from exc
    if length < 0 or length > max_bytes:
        raise ValueError("Request body too large")
    return handler.rfile.read(length) if length else b""


def _clear_cached_session() -> None:
    global _cached_token, _cached_expires_at
    with _lock:
        _cached_token = None
        _cached_expires_at = 0.0


def _mint_request(upstream: str, bridge_secret: str) -> Request:
    """Build hermes-bridge mint Request.

    Must not attach a JSON body. Production Workspace ``_session_hermes_bridge``
    never reads the POST body; an unread ``{}`` on an HTTP/1.1 keepalive (or
    upstream connection pool) contaminates the next request as ``{}GET`` → 501.
    """
    url = f"{upstream.rstrip('/')}/api/v1/session/hermes-bridge"
    return Request(
        url,
        data=None,
        headers={
            "Authorization": f"Bearer {bridge_secret}",
            "Accept": "application/json",
            "X-Biggy-Client": "api",
            # Discourage pooling a mint socket that older clients dirtied with a body.
            "Connection": "close",
        },
        method="POST",
    )


def _proxy_upstream_request(
    url: str,
    *,
    method: str,
    headers: dict[str, str],
    body: bytes,
) -> Request:
    """Build upstream proxy Request; GET/HEAD never carry a body."""
    method_u = str(method or "GET").upper()
    if method_u in {"GET", "HEAD"}:
        return Request(url, data=None, headers=headers, method=method_u)
    return Request(
        url,
        data=body if body else None,
        headers=headers,
        method=method_u,
    )


def _is_ai_assist_commands_request(upstream_path: str, method: str, body: bytes) -> bool:
    """True only for POST /api/v1/commands with command=ai_assist."""
    return _commands_request_command(upstream_path, method, body) == "ai_assist"


def _is_rag_search_commands_request(upstream_path: str, method: str, body: bytes) -> bool:
    """True only for POST /api/v1/commands with command=rag_search."""
    return _commands_request_command(upstream_path, method, body) == "rag_search"


def _commands_request_command(upstream_path: str, method: str, body: bytes) -> str | None:
    if str(method or "").upper() != "POST":
        return None
    path = str(upstream_path or "").rstrip("/") or "/"
    if path != "/api/v1/commands":
        return None
    if not body:
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    command = payload.get("command")
    return command if isinstance(command, str) else None


def _proxy_timeout_seconds(upstream_path: str, method: str, body: bytes) -> float:
    """Default 30s; ai_assist and rag_search use extended budgets."""
    command = _commands_request_command(upstream_path, method, body)
    if command == "ai_assist":
        return float(_PROXY_AI_ASSIST_TIMEOUT_SECONDS)
    if command == "rag_search":
        return float(_PROXY_RAG_SEARCH_TIMEOUT_SECONDS)
    return float(_PROXY_TIMEOUT_SECONDS)


def _now_z() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _set_response_socket_timeout(resp: Any, seconds: float) -> None:
    try:
        sock = resp.fp.raw._sock  # type: ignore[attr-defined]
        sock.settimeout(max(0.05, seconds))
    except Exception:
        return


def _read_bounded(resp: Any, limit: int, *, deadline: float) -> bytes:
    """Read at most limit+1 bytes under an honest wall-clock deadline."""
    buf = bytearray()
    while len(buf) <= limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("wall-clock deadline exceeded")
        _set_response_socket_timeout(resp, remaining)
        chunk = resp.read(min(_RAG_READ_CHUNK_BYTES, limit + 1 - len(buf)))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def _safe_corpus_open_url(url: Any, *, page: Any = None) -> str | None:
    """Allow only same-origin Hermes corpus doc/preview paths (no arbitrary URLs)."""
    if not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw or "://" in raw or raw.startswith("//") or "\\" in raw or "\x00" in raw:
        return None
    if not raw.startswith("/"):
        return None
    # The live sidecar also emits historical URLs; normalize only this exact
    # legacy prefix before applying the current route allowlist below.
    legacy = "/api/extensions/smedley-engineering/sidecar/"
    if raw.startswith(legacy):
        raw = "/api/biggy/rag/" + raw[len(legacy):]
    path = raw.split("?", 1)[0].split("#", 1)[0]
    if any(part == ".." for part in path.split("/")):
        return None
    prefixes = (
        "/api/biggy/rag/doc/",
        "/api/biggy/rag/preview/",
    )
    if not any(path.startswith(p) for p in prefixes):
        return None
    rest = ""
    for prefix in prefixes:
        if path.startswith(prefix):
            rest = path[len(prefix) :]
            break
    if not rest or rest.startswith("/") or ".." in rest:
        return None
    out = path
    if type(page) in (int, float) and not isinstance(page, bool):
        n = int(page)
        if n >= 1:
            out = f"{path}#page={n}"
    return out


def _normalize_library_citations(matches: Any) -> list[dict[str, Any]]:
    """Normalize sidecar ``matches`` from api.smedley_rag_retrieval only."""
    out: list[dict[str, Any]] = []
    if not isinstance(matches, list):
        return out
    for raw in matches[:16]:
        if not isinstance(raw, dict):
            continue
        source = str(raw.get("source") or "").strip()
        snippet = str(raw.get("snippet") or "").strip()
        if not source or not snippet:
            continue
        page = raw.get("pdf_page")
        if page is not None and type(page) not in (int, float):
            page = None
        else:
            page = int(page) if page is not None else None
        score = raw.get("score")
        if score is not None and type(score) not in (int, float):
            score = None
        open_url = _safe_corpus_open_url(raw.get("url"), page=page)
        out.append(
            {
                "source": source[:500],
                "snippet": snippet[:4000],
                "score": float(score) if score is not None else None,
                "page": page,
                "source_hash": str(raw.get("source_hash") or "")[:128] or None,
                "generation": str(raw.get("generation") or "")[:128] or None,
                "chunk_id": str(raw.get("chunk_id") or "")[:128] or None,
                # As stored — never upgraded to verified by the embed layer.
                "quality_state": (
                    str(raw.get("quality_state")).strip()[:64]
                    if raw.get("quality_state") is not None
                    and str(raw.get("quality_state")).strip()
                    else None
                ),
                "url": open_url,
            }
        )
    return out


def _index_freshness(result: dict[str, Any]) -> dict[str, Any]:
    """Source/index freshness ≠ retrieval clock. Citations alone never imply fresh."""
    indexed_at = result.get("indexed_at")
    if not isinstance(indexed_at, str) or not indexed_at.strip():
        return {
            "state": "unknown",
            "observed_at": None,
            "detail": "Index freshness not reported by retrieve response.",
        }
    stamp = indexed_at.strip()
    try:
        # Accept RFC3339 Z or offset; fall back to unknown on parse failure.
        normalized = stamp.replace("Z", "+00:00")
        from datetime import datetime, timezone

        observed = datetime.fromisoformat(normalized)
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds()
        state = "fresh" if age <= _RAG_INDEX_STALE_AFTER_SEC else "stale"
    except (TypeError, ValueError, OverflowError):
        return {
            "state": "unknown",
            "observed_at": None,
            "detail": "Index freshness timestamp unparseable.",
        }
    return {
        "state": state,
        "observed_at": stamp,
        "detail": None,
    }


def _plain_owner_coverage(coverage: str) -> str:
    text = str(coverage or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if any(
        tok in lowered
        for tok in (
            "quality_state",
            "registry",
            "is_empty",
            "library_semantic",
            "project review readiness",
            "not upgraded to verified",
        )
    ):
        return (
            "Excerpts come from the engineering library. "
            "Each citation shows how confident the stored extraction is."
        )
    if "synthetic" in lowered or "fixture" in lowered:
        return ""
    return text[:500]


def _answer_from_citations(citations: list[dict[str, Any]], *, coverage: str) -> str:
    if not citations:
        return "No matching library excerpts were found."
    lines = [
        f"Found {len(citations)} matching library source(s). "
        "Open a citation below to view the original."
    ]
    plain = _plain_owner_coverage(coverage)
    if plain:
        lines.append(plain)
    # Do not duplicate full citation snippets here — the citation list owns that.
    return "\n".join(lines)[:2_000]


def _rag_command_payload(
    *,
    available: bool,
    state: str,
    message: str,
    query: str = "",
    result: dict[str, Any] | None = None,
) -> tuple[int, bytes, str]:
    shaped: dict[str, Any] = {
        "command": "rag_search",
        "available": available,
        "state": state,
        "message": message,
    }
    if result is not None:
        shaped["result"] = result
    elif query:
        shaped["query"] = query
    return 200, json.dumps(shaped).encode("utf-8"), "application/json"


def _fulfill_vision_capability_on_smedley() -> tuple[int, bytes, str]:
    """Report unavailable analysis until an image read is admitted through Core."""
    capability = {
        "image_support": "unavailable",
        "verified": False,
        "detail": "Image analysis is unavailable. You can still intake, view, or save a frame.",
        "owner_summary": "Image analysis is unavailable. You can still intake, view, or save a frame.",
        "original_max_bytes": 1_500_000,
        "inference_max_bytes": 400_000,
    }
    return 200, json.dumps({"capability": capability}).encode("utf-8"), "application/json"


def _fulfill_vision_analyze_on_smedley(body: bytes) -> tuple[int, bytes, str]:
    """Validate existing intake bounds; no model fallback without Core image admission."""
    import base64

    try:
        data = json.loads(body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return 400, json.dumps({"error": "invalid_json"}).encode("utf-8"), "application/json"
    if not isinstance(data, dict):
        return 400, json.dumps({"error": "JSON body must be an object"}).encode("utf-8"), "application/json"
    content_type = data.get("content_type", "")
    image_b64 = data.get("image_base64", "")
    prompt = data.get("prompt", "Describe this frame briefly for the planner.")
    if not isinstance(content_type, str) or not isinstance(image_b64, str):
        return (
            400,
            json.dumps({"error": "content_type and image_base64 are required"}).encode("utf-8"),
            "application/json",
        )
    allowed = {"image/png", "image/jpeg", "image/webp"}
    if content_type not in allowed:
        return 400, json.dumps({"error": "Unsupported image type"}).encode("utf-8"), "application/json"
    try:
        image_bytes = base64.b64decode(image_b64, validate=True)
    except Exception:
        return 400, json.dumps({"error": "Invalid image_base64"}).encode("utf-8"), "application/json"
    infer_type = content_type
    infer_bytes = image_bytes
    if isinstance(data.get("inference_image_base64"), str) and data.get("inference_image_base64"):
        try:
            infer_bytes = base64.b64decode(data["inference_image_base64"], validate=True)
        except Exception:
            return (
                400,
                json.dumps({"error": "Invalid inference_image_base64"}).encode("utf-8"),
                "application/json",
            )
        if isinstance(data.get("inference_content_type"), str) and data["inference_content_type"]:
            infer_type = data["inference_content_type"]
            if infer_type not in allowed:
                return (
                    400,
                    json.dumps({"error": "Unsupported inference image type"}).encode("utf-8"),
                    "application/json",
                )
    if len(image_bytes) > 1_500_000:
        return 400, json.dumps({"error": "Original image exceeds intake limit"}).encode("utf-8"), "application/json"
    if len(infer_bytes) > 400_000:
        return (
            400,
            json.dumps({"error": "Inference image exceeds 400000 bytes"}).encode("utf-8"),
            "application/json",
        )
    if not isinstance(prompt, str) or not prompt.strip():
        return 400, json.dumps({"error": "prompt must be a non-empty string"}).encode("utf-8"), "application/json"
    # No qualified Core image-source contract exists on this local route.
    # Configuration or client-supplied scope/receipt fields cannot grant one.
    _, capability_body, _ = _fulfill_vision_capability_on_smedley()
    result = {
        "available": False,
        "state": "unavailable",
        "message": "Image analysis is unavailable. Your frame is retained for viewing or saving.",
        "text": None,
        "provenance": None,
        "capability": json.loads(capability_body)["capability"],
    }
    return 200, json.dumps(result).encode("utf-8"), "application/json"


def _fulfill_rag_search_on_smedley(body: bytes) -> tuple[int, bytes, str]:
    """Run library retrieve on localhost:5004 — never forward to PLATO.

    Schema SoT: ``/Users/rick/bin/rag_retrieval.py`` shim →
    ``api.smedley_rag_retrieval.build_retrieve_response`` (matches/collection;
    optional filter.project_folder). Library owner path sends library_only only
    (no project_folder). No auth header (current local caller). Retrieval-only.
    """
    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return 400, json.dumps({"error": "invalid command body"}).encode("utf-8"), "application/json"
    if not isinstance(payload, dict):
        return 400, json.dumps({"error": "invalid command body"}).encode("utf-8"), "application/json"
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    query = params.get("query", "")
    if not isinstance(query, str):
        query = ""
    q = query.strip()
    if not q or len(q) > _RAG_QUERY_MAX_CHARS:
        return (
            400,
            json.dumps(
                {"error": f"Ask a library question of 1–{_RAG_QUERY_MAX_CHARS} characters"}
            ).encode("utf-8"),
            "application/json",
        )
    if not _retrieve_semaphore.acquire(blocking=False):
        stamp = _now_z()
        return _rag_command_payload(
            available=True,
            state="busy",
            message="Library search is busy. Try again in a moment.",
            result={
                "state": "busy",
                "answer": "",
                "citations": [],
                "message": "Library search is busy. Try again in a moment.",
                "query": q,
                "retrieved_at": stamp,
                "endpoint_kind": "hermes_localhost_retrieve",
                "freshness": {
                    "state": "unavailable",
                    "observed_at": None,
                    "detail": "busy",
                },
                "coverage": "",
                "collection": None,
            },
        )
    try:
        # library_only only — omit project_folder (library-wide scope).
        req_body = json.dumps(
            {"query": q, "topk": 5, "filter": {"library_only": True}}
        ).encode("utf-8")
        request = Request(
            _RAG_SIDECAR_RETRIEVE,
            data=req_body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        opener = _upstream_opener()
        deadline = time.monotonic() + _RAG_READ_TIMEOUT_SEC
        try:
            with opener.open(request, timeout=_RAG_CONNECT_TIMEOUT_SEC) as response:
                raw = _read_bounded(response, _RAG_RESPONSE_MAX_BYTES, deadline=deadline)
                if len(raw) > _RAG_RESPONSE_MAX_BYTES:
                    return (
                        502,
                        json.dumps({"error": "library search response too large"}).encode(
                            "utf-8"
                        ),
                        "application/json",
                    )
        except HTTPError as exc:
            if 300 <= int(exc.code) < 400:
                return (
                    502,
                    json.dumps({"error": "library search redirect refused"}).encode("utf-8"),
                    "application/json",
                )
            return _rag_command_payload(
                available=False,
                state="unavailable",
                message="Library search could not complete.",
            )
        except (TimeoutError, URLError, OSError):
            return _rag_command_payload(
                available=False,
                state="unavailable",
                message="Library search timed out or could not be reached.",
            )
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return _rag_command_payload(
                available=False,
                state="unavailable",
                message="Library search returned an unexpected response.",
            )
        if not isinstance(result, dict):
            return _rag_command_payload(
                available=False,
                state="unavailable",
                message="Library search returned an unexpected response.",
            )
        citations = _normalize_library_citations(result.get("matches"))
        coverage = str(result.get("coverage") or "")[:1000]
        stamp = _now_z()
        freshness = _index_freshness(result)
        if coverage and not freshness.get("detail"):
            freshness["detail"] = coverage[:300]
        result_state = "empty" if not citations else (
            "stale" if freshness.get("state") == "stale" else "ok"
        )
        return _rag_command_payload(
            available=True,
            state=result_state,
            message="Library search completed." if citations else "No matching excerpts.",
            result={
                "state": result_state,
                "answer": _answer_from_citations(citations, coverage=coverage),
                "citations": citations,
                "message": "Library search completed." if citations else "No matching excerpts.",
                "query": q,
                "retrieved_at": stamp,
                "endpoint_kind": "hermes_localhost_retrieve",
                "freshness": freshness,
                "coverage": coverage,
                "collection": result.get("collection"),
            },
        )
    finally:
        _retrieve_semaphore.release()


def _reset_retrieve_semaphore_for_tests() -> None:
    """Test helper — drain then restore a free permit."""
    while _retrieve_semaphore.acquire(blocking=False):
        pass
    _retrieve_semaphore.release()


def _mint_session(upstream: str, bridge_secret: str) -> tuple[str, int]:
    request = _mint_request(upstream, bridge_secret)
    if request.data is not None:
        raise EmbedConfigError("bridge_mint_invalid_request")
    opener = _upstream_opener()
    try:
        with opener.open(request, timeout=_MINT_TIMEOUT_SECONDS) as response:
            body = response.read()
            status = getattr(response, "status", 200)
    except HTTPError as exc:
        if 300 <= int(exc.code) < 400:
            raise EmbedConfigError("bridge_redirect_refused") from exc
        detail = "bridge_mint_failed"
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
            if isinstance(payload, dict) and payload.get("error"):
                detail = str(payload["error"])
        except Exception:
            pass
        raise EmbedConfigError(detail) from exc
    except (TimeoutError, URLError, OSError) as exc:
        raise EmbedConfigError("bridge_upstream_unreachable") from exc
    if status != 200:
        raise EmbedConfigError("bridge_mint_failed")
    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except json.JSONDecodeError as exc:
        raise EmbedConfigError("bridge_mint_invalid") from exc
    token = str(payload.get("session_token") or "").strip()
    ttl = int(payload.get("ttl_seconds") or 0)
    if not token or ttl < 1:
        raise EmbedConfigError("bridge_mint_invalid")
    return token, ttl


def _owner_session_token() -> str:
    """Return a cached Workspace owner session, minting under single-flight.

    Concurrent embed requests share one in-flight mint. Waiters use a bounded
    wait; after a failed mint they share that failure instead of reminting in
    stampede. No automatic retry — bridge_mint_failed also covers auth-shaped
    rejects. Does not weaken Bearer/secret checks on hermes-bridge.
    """
    global _cached_token, _cached_expires_at, _mint_in_flight
    global _mint_generation, _last_mint_error
    upstream = load_upstream_origin()
    secret = load_bridge_secret()
    if not upstream or not secret:
        raise EmbedConfigError("bridge_not_configured")

    with _mint_cv:
        while True:
            now = time.time()
            if _cached_token and now < (_cached_expires_at - _REFRESH_SKEW_SECONDS):
                return _cached_token
            if _mint_in_flight:
                gen = _mint_generation
                _mint_cv.wait(timeout=_MINT_TIMEOUT_SECONDS + 1.0)
                now = time.time()
                if _cached_token and now < (_cached_expires_at - _REFRESH_SKEW_SECONDS):
                    return _cached_token
                if _mint_generation != gen and _last_mint_error is not None:
                    raise EmbedConfigError(str(_last_mint_error))
                if _mint_in_flight:
                    # Still in flight after bounded wait — fail closed, no stampede.
                    raise EmbedConfigError("bridge_mint_failed")
                continue
            _mint_in_flight = True
            _last_mint_error = None
            break

    mint_error: EmbedConfigError | None = None
    token: str | None = None
    ttl = 0
    try:
        token, ttl = _mint_session(upstream, secret)
    except EmbedConfigError as exc:
        mint_error = exc
    except Exception:
        with _mint_cv:
            _last_mint_error = EmbedConfigError("bridge_mint_failed")
            _mint_generation += 1
            _mint_in_flight = False
            _mint_cv.notify_all()
        raise

    with _mint_cv:
        if mint_error is None and token and ttl >= 1:
            _cached_token = token
            _cached_expires_at = time.time() + float(ttl)
            _last_mint_error = None
            result = token
        else:
            if mint_error is None:
                mint_error = EmbedConfigError("bridge_mint_invalid")
            _last_mint_error = mint_error
            result = None
        _mint_generation += 1
        _mint_in_flight = False
        _mint_cv.notify_all()

    if result is None:
        raise mint_error
    return result


def _proxy_request_headers(handler, *, session_token: str) -> dict[str, str]:
    headers: dict[str, str] = {
        "Cookie": f"{_SESSION_COOKIE}={session_token}",
        "Accept": handler.headers.get("Accept") or "*/*",
    }
    raw = getattr(handler, "headers", None)
    if raw and hasattr(raw, "items"):
        for name, value in raw.items():
            lower = str(name).lower()
            if lower in {
                "host",
                "content-length",
                "connection",
                "transfer-encoding",
                "authorization",
                "cookie",
                "x-hermes-csrf-token",
            } or lower.startswith("x-hermes-"):
                continue
            if lower in {"origin", "referer", "content-type", "accept", "accept-language"}:
                headers[str(name)] = str(value)
    return headers


def _embed_security_headers(handler) -> None:
    """Security headers for /biggy-workspace/* only — same-origin framing allowed.

    Shared ``api.helpers._security_headers`` sets X-Frame-Options: DENY and
    frame-ancestors 'none', which blocks the authenticated GUI iframe. Mirror
    the scoped V6 world policy in routes._handle_biggy_v6_world_asset: keep the
    rest of the enforced CSP / nosniff / referrer / permissions policy, but
    permit framing by 'self' only. Do not weaken the global app policy.
    """
    from api.helpers import (
        _build_csp_enforced_policy,
        _csp_extra_connect_src,
        _csp_extra_frame_src,
    )

    extra_connect_src = _csp_extra_connect_src()
    extra_frame_src = _csp_extra_frame_src()
    handler._csp_extra_connect_src = extra_connect_src
    handler._csp_extra_frame_src = extra_frame_src
    csp = _build_csp_enforced_policy(extra_connect_src, extra_frame_src)
    if "frame-ancestors 'none'" not in csp:
        raise RuntimeError("expected shared CSP frame-ancestors 'none' to rewrite")
    csp = csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'", 1)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "SAMEORIGIN")
    handler.send_header("Referrer-Policy", "strict-origin")
    handler.send_header("Content-Security-Policy", csp)
    handler.send_header(
        "Permissions-Policy",
        "camera=(), microphone=(self), display-capture=(self), "
        "geolocation=(), clipboard-write=(self)",
    )
    # Global report-only still advertises frame-ancestors 'none'; skip it once
    # so it does not contradict this scoped enforced policy (same as V6 world).
    handler._skip_default_csp_report_only_once = True


_BRIEFING_SHELL_SCRIPT = b'<script type="module" src="/static/biggy-planner-briefing.js?v=planner-goal-usability-v3&gate=public-search-1"></script>'
def _briefing_shell_script() -> bytes:
    # Versioned static assets are immutable for one year. Derive this URL from
    # the served renderer bytes on each shell request, including static-only fixes.
    from hashlib import sha256
    asset = Path(__file__).resolve().parent.parent / "static" / "biggy-planner-briefing.js"
    version = sha256(asset.read_bytes()).hexdigest()[:20].encode("ascii")
    return b'<script type="module" src="/static/biggy-planner-briefing.js?v=' + version + b'&gate=public-search-1"></script>'


_NOTES_SHELL_SCRIPT = b'<script type="module" src="/static/biggy-workspace-notes.js?v=notes-content-load-v2"></script>'


class _NotesShellAnchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.comms_ids = 0
        self.comms_groups = 0
        self.comms_triggers = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id") == "tb-comms":
            self.comms_ids += 1
            if tag == "div" and attrs.get("role") == "group":
                self.comms_groups += 1
        if tag == "button" and attrs.get("aria-controls") == "tb-comms":
            self.comms_triggers += 1


def _extend_notes_shell(handler, status: int, body: bytes, content_type: str) -> bytes:
    """Extend only the authenticated proxied Workspace shell; no upstream edits."""
    path = urlsplit(str(getattr(handler, "path", "") or "")).path
    if (str(getattr(handler, "command", "")).upper() != "GET" or status != 200
            or content_type.split(";", 1)[0].strip().lower() != "text/html"
            or path not in {EMBED_PREFIX, EMBED_PREFIX + "/", EMBED_PREFIX + "/index.html"}):
        return body
    briefing_script = _briefing_shell_script()
    if _NOTES_SHELL_SCRIPT in body and briefing_script in body:
        return body
    anchors = _NotesShellAnchors()
    try:
        anchors.feed(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        logger.warning("Workspace Notes extension skipped: unsupported shell encoding")
        return body
    if (anchors.comms_ids, anchors.comms_groups, anchors.comms_triggers) != (1, 1, 1) or body.count(b"</body>") != 1:
        logger.warning("Workspace Notes extension skipped: expected unique shell Comms anchors/body")
        return body
    colors_anchor=b'<script src="static/calendar_overlay.js"></script>'
    colors_script=b'<script src="/static/biggy-workspace-calendar-colors.js?v=workspace-calendar-color-fill-v3"></script>'
    if body.count(colors_anchor)!=1:return body
    if colors_script not in body:body=body.replace(colors_anchor,colors_script+colors_anchor,1)
    if body.count(_BRIEFING_SHELL_SCRIPT) == 1:
        body = body.replace(_BRIEFING_SHELL_SCRIPT, briefing_script, 1)
    scripts = (b'' if _NOTES_SHELL_SCRIPT in body else _NOTES_SHELL_SCRIPT) + (b'' if briefing_script in body else briefing_script)
    return body.replace(b"</body>", scripts + b"</body>", 1)


def _extend_workspace_cold_ask(handler, status: int, body: bytes, content_type: str) -> bytes:
    """Apply the reviewed caller correction only to its exact retained upstream preimage."""
    from hashlib import sha256
    if (getattr(handler, 'command', None) != 'GET' or status != 200
            or urlsplit(getattr(handler, 'path', '')).path != '/biggy-workspace/static/app.js'
            or content_type.split(';', 1)[0].lower() not in ('text/javascript', 'application/javascript')
            or sha256(body).hexdigest() != 'b527816c3d665598196b116be8365e869425bfef2355e6dcc1d6d3109ae88256'):
        return body
    text = body.decode('utf-8')
    anchor = '  async function runTopChiefAsk(prompt, options = {}) {'
    wrapper = r'''  function showWorkspaceAskError(message) {
    showError(message);
    let inline = document.getElementById('workspace-ask-error');
    if (!inline) {
      inline = document.createElement('div');
      inline.id = 'workspace-ask-error';
      inline.setAttribute('role', 'alert');
      inline.style.cssText = 'color:#f87171;padding:6px 0;white-space:pre-wrap';
      document.getElementById('command-form')?.after(inline);
    }
    inline.hidden = !message;
    inline.textContent = message || '';
  }

  let workspaceAskPreparing = false;
  async function runTopChiefAsk(prompt, options = {}) {
    if (workspaceAskPreparing || ideaUi.topChiefBusy || ideaUi.outboxBusy) return;
    const question = String(prompt || '').trim();
    const input = document.getElementById(options.followup ? 'chief-top-followup' : 'command-input');
    const draft = input?.value;
    const epoch = Number(ideaUi.uiGeneration) || 0;
    const scope = workspaceDiscussionScopeKey();
    let sourceFingerprint;
    try { sourceFingerprint = JSON.stringify(captureTaskSourcesContext()); }
    catch (err) { showWorkspaceAskError(err?.message || String(err)); return; }
    if (!question || question.length > (options.followup ? 2000 : 400)) {
      showWorkspaceAskError('Enter a question within the input limit.'); return;
    }
    workspaceAskPreparing = true;
    const button = document.getElementById('ai-command-btn');
    if (button) button.disabled = true;
    showWorkspaceAskError('');
    try {
      if (!parentBiggyConversationSessionId()) {
        if (!EMBED_ROOT || typeof window.parent.biggyPrepareWorkspaceParent !== 'function')
          throw new Error('Biggy conversation preparation is unavailable. Your draft is retained.');
        await window.parent.biggyPrepareWorkspaceParent();
      }
      if (!window.frameElement?.isConnected || !window.frameElement.getBoundingClientRect().width || epoch !== (Number(ideaUi.uiGeneration) || 0)
          || scope !== workspaceDiscussionScopeKey() || input?.value !== draft
          || sourceFingerprint !== JSON.stringify(captureTaskSourcesContext()))
        throw new Error('Workspace or your draft changed while preparing. Review your question and Ask again. Nothing was sent.');
      return await runPreparedTopChiefAsk(question, options);
    } catch (err) {
      showWorkspaceAskError(err?.message || String(err));
    } finally {
      workspaceAskPreparing = false;
      if (button) button.disabled = !!(ideaUi.topChiefBusy || ideaUi.outboxBusy);
    }
  }

  async function runPreparedTopChiefAsk(prompt, options = {}) {'''
    text = text.replace(anchor, wrapper, 1)
    start = text.index('  async function runPreparedTopChiefAsk(')
    end = text.index('  async function refreshBiggyDiscussion()', start)
    text = text[:start] + text[start:end].replace('showError(', 'showWorkspaceAskError(') + text[end:]
    updated = text.encode('utf-8')
    # Exact approved result; unknown source or unexpected transform is unchanged.
    if sha256(updated).hexdigest() != '544fea059da092243728bbc39b287347666fdfeab68acde758bd901228f27e3a':
        return body
    return updated


def _extend_calendar_read_refresh(handler, status: int, body: bytes, content_type: str) -> bytes:
    """Expose only native Google-calendar read refresh on the exact qualified script."""
    from hashlib import sha256
    if getattr(handler,"command",None)!="GET" or status!=200 or urlsplit(getattr(handler,"path","")).path!="/biggy-workspace/static/app.js" or content_type.split(";",1)[0].lower() not in {"text/javascript","application/javascript"}:
        return body
    color_pairs=[
        (b'    const body = first.body || {};',b'    const body = first.body || {};\n    calendarState.visualContext = body.visual_context;\n    void window.BiggyCalendarColors?.load().catch(() => {});'),
        (b'&calendar_id=${encodeURIComponent(id)}`;',b'&calendar_id=${encodeURIComponent(id)}&visual_context=1`;'),
        (b'      swatch.style.setProperty("--swatch", source.background_color || "#34d399");',b'      swatch.style.setProperty("--swatch", source.background_color || "#34d399");\n      window.BiggyCalendarColors?.decorateSwatch(swatch, source, calendarState.visualContext);'),
        (b'      li.append(box, swatch, label);',b'      li.append(box, swatch, label);\n      const visualControls = window.BiggyCalendarColors?.controls(source, calendarState.visualContext);\n      if (visualControls) li.appendChild(visualControls);'),
        (b'    el.style.setProperty("--cal-color", ev.color);',b'    el.style.setProperty("--cal-color", ev.color);\n    if (!ev.layerGame) window.BiggyCalendarColors?.decorate(el, ev);')]
    anchor=b"  function openHalGlass() {"
    lane_anchor=b"  function drawCalendarLayer() {"
    items_anchor=b"      if (!items.length) continue;\n      col.classList.add(\"has-cal\");"
    geometry=b"        const width = 50 / item.lanes;\n        el.style.left = `calc(${50 + width * item.lane}% + 1px)`;"
    # Qualify every original anchor before applying refresh and lane transforms together.
    if (sha256(body).hexdigest() not in {"e00857df6ae6ab431164d0f63255202c3ccd81ff1665376fcad5633983e327a9", "b527816c3d665598196b116be8365e869425bfef2355e6dcc1d6d3109ae88256", "544fea059da092243728bbc39b287347666fdfeab68acde758bd901228f27e3a"}
            or any(body.count(value)!=1 for value in (anchor,lane_anchor,items_anchor,geometry))
            or any(body.count(old)!=1 for old,_ in color_pairs)
            or b"BiggyWorkspaceCalendarRefresh" in body or b"calendarLaneBands" in body):return body
    for old,new in color_pairs:body=body.replace(old,new,1)
    lane_helper=b'  function calendarLaneBands(items, col, hourHeight) {\n    const bands = new Map(items.map((item) => [item, 50]));\n    const tasks = Array.from(col.querySelectorAll(":scope > .block")).map((block) => {\n      const px = (value) => typeof value === "string" && /^-?\\d+(?:\\.\\d+)?px$/.test(value) ? Number(value.slice(0, -2)) : NaN;\n      const top = px(block.style.top), height = px(block.style.height);\n      return { top, end: top + height, height };\n    });\n    if (tasks.some((task) => !Number.isFinite(task.top) || !Number.isFinite(task.end) || task.height <= 0)) return bands;\n    tasks.sort((a, b) => a.top - b.top);\n    const placed = items.map((item) => {\n      const top = (item.startMin / 60) * hourHeight;\n      const height = Math.max(item.event.layerGame ? 44 : 18, ((item.endMin - item.startMin) / 60) * hourHeight);\n      return { item, top, end: top + height };\n    });\n    if (placed.some((entry) => !Number.isFinite(entry.top) || !Number.isFinite(entry.end))) return bands;\n    placed.sort((a, b) => a.top - b.top);\n    let taskIndex = 0, index = 0;\n    while (index < placed.length) {\n      const group = [placed[index++]], top = group[0].top;\n      let end = group[0].end;\n      while (index < placed.length && placed[index].top < end) {\n        const entry = placed[index++]; group.push(entry); end = Math.max(end, entry.end);\n      }\n      while (taskIndex < tasks.length && tasks[taskIndex].end <= top) taskIndex += 1;\n      const collides = taskIndex < tasks.length && tasks[taskIndex].top < end;\n      for (const entry of group) bands.set(entry.item, collides ? 50 : 100);\n    }\n    return bands;\n  }\n\n'
    body=body.replace(lane_anchor,lane_helper+lane_anchor,1)
    body=body.replace(items_anchor,b"      if (!items.length) continue;\n      const bands = calendarLaneBands(items, col, HOUR_H);\n      col.classList.add(\"has-cal\");",1)
    body=body.replace(geometry,b"        const band = bands.get(item);\n        const width = band / item.lanes;\n        el.style.left = `calc(${100 - band + width * item.lane}% + 1px)`;",1)
    return body.replace(anchor,b"  window.BiggyWorkspaceCalendarRefresh=Object.freeze({refresh:async()=>{const range=CalendarOverlay?.rangeForDays(visibleDays());if(!EMBED_ROOT||!range)throw Error('Calendar range unavailable');const revision=calendarState.revision+1;await refreshCalendars();if(calendarState.revision!==revision||calendarState.loading||calendarState.rangeKey!==`${range.start}|${range.end}`||calendarState.connection?.state!=='ready'||calendarState.selected.some(id=>calendarState.perSource[id]?.state!=='ready'))throw Error('Calendar display refresh incomplete');return {ready:true};}});\n"+anchor,1)



def _extend_calendar_visual_overlay(handler,status,body,content_type):
    from hashlib import sha256
    if (getattr(handler,'command',None)!='GET' or status!=200 or urlsplit(getattr(handler,'path','')).path!='/biggy-workspace/static/calendar_overlay.js'
            or content_type.split(';',1)[0].lower() not in {'text/javascript','application/javascript'}):return body
    anchor=b'      eventId,\n      calendarSummary:'
    if sha256(body).hexdigest()!='ec056270d44778628b838c9a478f062862ac8aac245b470929d38d54fc8f2b25' or body.count(anchor)!=1:return body
    return body.replace(anchor,b'      eventId,\n      recurringEventId: typeof raw.recurringEventId === "string" ? raw.recurringEventId : "",\n      originalStartTime: raw.originalStartTime || null,\n      visual_context: raw.visual_context || null,\n      calendarSummary:',1)

def _send_bytes(handler, status: int, body: bytes, *, content_type: str) -> bool:
    body = _extend_calendar_visual_overlay(handler,status,body,content_type)
    body = _extend_workspace_cold_ask(handler, status, body, content_type)
    body = _extend_calendar_read_refresh(handler, status, body, content_type)
    from .workspace_open_performance import extend_workspace_open
    body = extend_workspace_open(handler, status, body, content_type)
    body = _extend_notes_shell(handler, status, body, content_type)
    if content_type.lower().startswith("text/html") and b"</body>" in body:
        script = b'<script src="/static/biggy-document-viewer.js?v=20260912"></script>'
        body = body.replace(b"</body>", script + b"</body>", 1)
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    try:
        _embed_security_headers(handler)
    except Exception:
        # Fail closed on framing: if scoped headers cannot be applied, do not
        # fall back to global DENY silently for HTML embeds — still try nosniff.
        try:
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("X-Frame-Options", "SAMEORIGIN")
            handler.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'self'; base-uri 'self'",
            )
            handler._skip_default_csp_report_only_once = True
        except Exception:
            pass
    try:
        from api.helpers import flush_pending_auth_cookies

        flush_pending_auth_cookies(handler)
    except Exception:
        pass
    handler.end_headers()
    handler.wfile.write(body)
    return True


def _unavailable(handler, parsed, message: str) -> bool:
    wants_json = "/api/" in str(getattr(parsed, "path", "") or "")
    if wants_json or "application/json" in str(handler.headers.get("Accept") or ""):
        body = json.dumps({"error": message}).encode("utf-8")
        return _send_bytes(handler, 503, body, content_type="application/json")
    html = (
        "<!doctype html><meta charset=utf-8><title>Workspace unavailable</title>"
        "<body style='font:14px system-ui;padding:2rem'>"
        "<h1>Biggy Workspace embed unavailable</h1>"
        f"<p>{message.replace('<', '')}</p>"
        "<p>Atlas deploy handoff: configure upstream + shared bridge secret. "
        "No owner password is required in the GUI iframe when bridge is live.</p>"
        "</body>"
    ).encode("utf-8")
    return _send_bytes(handler, 503, html, content_type="text/html; charset=utf-8")


def handle_biggy_workspace_embed(handler, parsed, method: str) -> bool | None:
    """Proxy /biggy-workspace/* when path matches; False if not this route.

    Returns True when handled. Caller must already have passed Hermes check_auth.

    Vision capability/analyze are fulfilled on Smedley after Hermes GUI auth and
    do not mint a Workspace owner session (they never talk to PLATO). Library
    search and all other proxy routes keep prior mint-before-fulfill semantics.
    Auth is not weakened.
    """
    path = str(getattr(parsed, "path", "") or "")
    upstream_path = _map_upstream_path(path)
    if upstream_path is None:
        if is_embed_path(path):
            return _unavailable(handler, parsed, "invalid_embed_path")
        return False

    method_u = method.upper()
    try:
        body = _read_body(handler) if method_u in {"POST", "PUT", "PATCH", "DELETE"} else b""
    except ValueError as exc:
        status = 413 if "too large" in str(exc).lower() else 400
        return _send_bytes(
            handler,
            status,
            json.dumps({"error": str(exc)}).encode("utf-8"),
            content_type="application/json",
        )

    # Vision analyze/capability: fulfill on Smedley LM Studio so PLATO loopback
    # is never mistaken for the local multimodal route — and so a mint outage
    # cannot block tablet image intake → local analyze.
    if method_u == "GET" and upstream_path == "/api/v1/vision/capability":
        status, resp_body, content_type = _fulfill_vision_capability_on_smedley()
        return _send_bytes(handler, status, resp_body, content_type=content_type)
    if method_u == "POST" and upstream_path == "/api/v1/vision/analyze":
        status, resp_body, content_type = _fulfill_vision_analyze_on_smedley(body)
        return _send_bytes(handler, status, resp_body, content_type=content_type)

    try:
        upstream = load_upstream_origin()
        secret = load_bridge_secret()
    except EmbedConfigError as exc:
        logger.warning("Biggy Workspace embed config error: %s", exc)
        return _unavailable(handler, parsed, "bridge_not_configured")
    if not upstream or not secret:
        return _unavailable(handler, parsed, "bridge_not_configured")

    try:
        session_token = _owner_session_token()
    except EmbedConfigError as exc:
        logger.warning("Biggy Workspace embed mint failed: %s", exc)
        _clear_cached_session()
        return _unavailable(handler, parsed, str(exc) or "bridge_mint_failed")

    query = str(getattr(parsed, "query", "") or "")
    target = urlunsplit(("", "", upstream_path, query, ""))
    url = upstream + target

    headers = _proxy_request_headers(handler, session_token=session_token)
    # Obsolete Library reader commands fail explicitly after the existing mint gate.
    # The owner GUI now uses the common native GPT/Core chat admission instead.
    if _is_rag_search_commands_request(upstream_path, method_u, body):
        # Owner queries must enter native GPT/Core through the existing chat bridge.
        # Do not forward an obsolete direct-reader command to PLATO as a fallback.
        return _send_bytes(handler, 409, json.dumps({
            "error": "Library questions require the current Biggy conversation.",
            "status": "core_admission_required",
            "available": False,
            "retrieval_executed": False,
        }).encode("utf-8"), content_type="application/json")

    request = _proxy_upstream_request(
        url, method=method, headers=headers, body=body
    )
    opener = _upstream_opener()
    proxy_timeout = _proxy_timeout_seconds(upstream_path, method, body)
    try:
        with opener.open(request, timeout=proxy_timeout) as response:
            resp_body = response.read()
            status = int(getattr(response, "status", 200))
            content_type = response.headers.get("Content-Type") or "application/octet-stream"
            return _send_bytes(handler, status, resp_body, content_type=content_type)
    except HTTPError as exc:
        if 300 <= int(exc.code) < 400:
            # Do not forward Location or follow with Cookie/Bearer.
            return _unavailable(handler, parsed, "bridge_redirect_refused")
        try:
            resp_body = exc.read() or b""
        except Exception:
            resp_body = b""
        content_type = exc.headers.get("Content-Type") if exc.headers else None
        if exc.code in {401, 403}:
            _clear_cached_session()
        return _send_bytes(
            handler,
            int(exc.code),
            resp_body,
            content_type=content_type or "application/json",
        )
    except (TimeoutError, URLError, OSError):
        logger.warning(
            "Biggy Workspace embed proxy failed for %s %s",
            method,
            path,
            exc_info=True,
        )
        return _unavailable(handler, parsed, "bridge_upstream_unreachable")


# Test helpers
def _reset_session_cache_for_tests() -> None:
    global _mint_in_flight, _mint_generation, _last_mint_error
    _clear_cached_session()
    with _mint_cv:
        _mint_in_flight = False
        _mint_generation = 0
        _last_mint_error = None
        _mint_cv.notify_all()


