"""Retrieval-only RAG API contract shared by HTTP handlers and tests.

This module deliberately knows nothing about synthesis, ingestion, projects, or
service startup. Callers inject the existing embedding and Qdrant functions.
"""

from __future__ import annotations

import os
import re
import json
import sys
import urllib.parse
from typing import Any, Callable


DEFAULT_TOPK = 5
DEFAULT_SNIPPET_CHARS = 220
MAX_TOPK = 20
MAX_SNIPPET_CHARS = 2000
CORPUS_BASE_URL = os.environ.get("CORPUS_URL", "http://192.168.0.15:8789").rstrip("/")
WEBUI_CORPUS_SIDECAR = "/api/biggy/rag"
PLATO_UNC_ROOT = os.environ.get(
    "PLATO_UNC_ROOT",
    r"\\192.168.0.25\RAG_Pool\Library",
).rstrip("\\")
# Honeywell publication prefixes occur in both printed codes (SW70-500) and filenames (sw70500.pdf).
_DOCNUM_RE = re.compile(r"\b(?:[A-Za-z]{2})?(\d{2})-?(\d{3})\b")
_PUBLICATION_ALIASES_FILE = os.path.expanduser(
    "~/.jarvis_rag_status/publication_aliases.json"
)


class RequestValidationError(ValueError):
    """The retrieval request violates the public HTTP contract."""


def plato_unc_for_source(source: str) -> str:
    """Windows Explorer path on Plato (authoritative corpus host)."""
    rel = str(source or "").replace("/", "\\").lstrip("\\")
    if not rel or rel == "?":
        return ""
    return PLATO_UNC_ROOT + "\\" + rel


def corpus_webui_path(source: str) -> str:
    """Same-origin Hermes WebUI sidecar path (works through Tailscale Serve)."""
    rel = str(source or "").replace("\\", "/").lstrip("/")
    if not rel or rel == "?":
        return ""
    ext = os.path.splitext(rel)[1].lower()
    route = "doc" if ext == ".pdf" else "preview"
    return f"{WEBUI_CORPUS_SIDECAR}/{route}/{urllib.parse.quote(rel)}"


def corpus_url_for_source(source: str) -> str:
    """Prefer WebUI sidecar path so chat links open in-browser."""
    return corpus_webui_path(source)


def markdown_link_for_source(source: str) -> str:
    rel = str(source or "").strip()
    url = corpus_webui_path(rel)
    if not url:
        return rel or "?"
    fname = rel.rsplit("/", 1)[-1] or rel
    return f"📄 [{fname}]({url})"


def _bounded_int(value: Any, name: str, default: int, maximum: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise RequestValidationError(f"{name} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise RequestValidationError(f"{name} must be an integer") from exc
    if parsed < 1 or parsed > maximum:
        raise RequestValidationError(f"{name} must be between 1 and {maximum}")
    return parsed


def _library_only(body: dict[str, Any]) -> bool:
    filter_spec = body.get("filter") or {}
    if not isinstance(filter_spec, dict):
        raise RequestValidationError("filter must be an object")
    value = filter_spec.get("library_only", True)
    if value is not True:
        raise RequestValidationError("only library_only retrieval is supported")
    return True


# Failed / quarantined library chunks are excluded. Other quality_state values
# (verified, needs_review, missing) are returned as stored — never upgraded.
_LIBRARY_EXCLUDED_QUALITY = frozenset({"failed", "quarantined", "quarantine"})

_LIBRARY_COVERAGE = (
    "Library excerpts from non-project indexed chunks. "
    "quality_state is as stored (not upgraded to verified). "
    "Failed/quarantined chunks excluded. "
    "Project Review readiness registry is not applied to general library search."
)


def _normalize_source_path(source: object) -> str:
    raw = str(source or "").strip().replace("\\", "/")
    while "//" in raw:
        raw = raw.replace("//", "/")
    return raw.lstrip("/")


def _normalize_quality_token(value: object) -> str:
    """Lowercase alnum-only token for failed/quarantine variant matching."""
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _quality_excluded(value: object) -> bool:
    token = _normalize_quality_token(value)
    if not token:
        return False
    if token in {_normalize_quality_token(v) for v in _LIBRARY_EXCLUDED_QUALITY}:
        return True
    if token.startswith("quarantine") or token.endswith("quarantine"):
        return True
    if token == "failed" or token.startswith("failed") or token.endswith("failed"):
        return True
    return False


def _excluded_quality_match_values() -> list[str]:
    """Values for Qdrant keyword must_not (case variants of excluded states)."""
    out: set[str] = set()
    for v in _LIBRARY_EXCLUDED_QUALITY:
        out.add(v)
        out.add(v.lower())
        out.add(v.upper())
        out.add(v.capitalize())
    return sorted(out)


def _project_metadata_nonempty(payload: dict[str, Any]) -> bool:
    """True when payload carries a nonempty project field (any type)."""
    if "project" not in payload:
        return False
    proj = payload.get("project")
    if proj is None:
        return False
    if isinstance(proj, bool):
        return True
    if isinstance(proj, (int, float)) and not isinstance(proj, bool):
        return True
    if isinstance(proj, str):
        return bool(proj.strip())
    if isinstance(proj, (list, tuple, set, dict)):
        return len(proj) > 0
    return bool(proj)


def library_qdrant_filter() -> dict[str, Any]:
    """Operational general-library Qdrant filter (not Project Review readiness).

    Pre-readiness contract and August 2026 retrieve backups: library_only means
    ``is_empty(project)`` only. Project Review ``active_filter`` / READY
    generations must not gate the whole vendor library.
    """
    return {
        "must": [{"is_empty": {"key": "project"}}],
        "must_not": [
            {
                "key": "quality_state",
                "match": {"any": _excluded_quality_match_values()},
            }
        ],
    }


def library_hit_allowed(payload: dict[str, Any]) -> bool:
    """Post-filter for library hits — exclude failed and any project-scoped chunk."""
    if not isinstance(payload, dict):
        return False
    if _quality_excluded(payload.get("quality_state")):
        return False
    if _project_metadata_nonempty(payload):
        return False
    source = _normalize_source_path(payload.get("source"))
    if not source or source == "?":
        return False
    if source.lower().startswith("projects/"):
        return False
    return bool(str(payload.get("text") or "").strip())


def library_hit_identity(hit: dict[str, Any]) -> str:
    """Stable dedupe key: point id, else chunk_id, else source+page+text.

    Legacy library points often lack ``chunk_id``; using only that field collapses
    distinct hits under ``None``.
    """
    if not isinstance(hit, dict):
        return "invalid:"
    point_id = hit.get("id")
    if point_id is not None and str(point_id).strip() != "":
        return f"id:{point_id}"
    payload = hit.get("payload") if isinstance(hit.get("payload"), dict) else {}
    chunk_id = payload.get("chunk_id")
    if chunk_id is not None and str(chunk_id).strip() != "":
        return f"chunk:{chunk_id}"
    source = _normalize_source_path(payload.get("source"))
    page = payload.get("pdf_page")
    if isinstance(page, bool) or not isinstance(page, (int, float)):
        page_s = ""
    else:
        page_s = str(int(page))
    text = re.sub(r"\s+", " ", str(payload.get("text") or "")).strip()[:500]
    return f"fb:{source}|{page_s}|{text}"


def _spec_tokens(query: str) -> set[str]:
    tokens: set[str] = set()
    for match in _DOCNUM_RE.finditer(query or ""):
        a, b = match.group(1), match.group(2)
        tokens.add(f"{a}{b}")
        tokens.add(f"{a}-{b}")
        tokens.add(match.group(0))
        if match.group(0)[:2].isalpha():
            tokens.add(match.group(0).replace("-", "").lower())
    return tokens


def _expand_query(query: str) -> str:
    """Ensure hyphenated/compact spec numbers both appear in the embed query."""
    extras: list[str] = []
    for match in _DOCNUM_RE.finditer(query or ""):
        compact = f"{match.group(1)}{match.group(2)}"
        hyphen = f"{match.group(1)}-{match.group(2)}"
        if compact not in query:
            extras.append(compact)
        if hyphen not in query:
            extras.append(hyphen)
    if not extras:
        return query
    return (query + " " + " ".join(dict.fromkeys(extras))).strip()


def _source_bonus(source: str, tokens: set[str]) -> float:
    if not tokens:
        return 0.0
    hay = source.replace("\\", "/").lower()
    for tok in tokens:
        if tok.lower() in hay:
            return 0.12
    return 0.0



def _source_identifier_sources(query, reviewed, tokens):
    """Resolve bounded current publications from an explicit filename/code.

    This is string matching against existing READY metadata, never filesystem
    traversal, source alias creation or a whole-library readiness restriction.
    """
    direct = []
    for source in reviewed:
        name = source.rsplit("/", 1)[-1]
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", query, re.I):
            direct.append(source)
    if direct:
        return direct if len(direct) <= 8 else []
    prefixed = {t.lower() for t in tokens if re.fullmatch(r"[A-Za-z]{2}\d{5}", t)}
    numeric = {t for t in tokens if re.fullmatch(r"\d{5}", t)}
    candidates = []
    for source in reviewed:
        name = source.rsplit("/", 1)[-1].lower()
        if prefixed:
            matched = any(re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?!\d)", name) for t in prefixed)
        else:
            matched = any(re.search(r"(?<!\d)" + re.escape(t) + r"(?!\d)", name) for t in numeric)
        if matched:
            candidates.append(source)
    return candidates if len(candidates) <= 8 else []


def _named_source_content_terms(query, sources):
    """Separate an exact document name from the content requested within it.

    This only ranks already scored, current-generation evidence from explicitly
    named sources. It neither generates content nor changes vector scores.
    """
    content = query
    for source in sources:
        name = source.rsplit("/", 1)[-1]
        content = re.sub(re.escape(name), " ", content, flags=re.I)
        for token in sorted(_spec_tokens(name), key=len, reverse=True):
            content = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])", " ", content, flags=re.I)
    stop = {"a", "an", "the", "and", "or", "of", "to", "for", "from", "in", "on", "with", "is", "are", "what", "which", "how", "do", "does", "show", "list", "please", "describe"}
    return {t for t in re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", content.lower()) if t not in stop}


def _technical_file_identifiers(query):
    # Publication PDFs are not technical identifiers. Matching a precise .sys,
    # .dll or source-code filename must not degrade into a substring guess.
    return list(dict.fromkeys(re.findall(
        r"\b[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}\.(?:sys|dll|exe|cpp|hpp|def|xla|hlp|cnt)\b",
        query, re.I)))[:3]


def _contains_identifier(text, identifier):
    return bool(re.search(r"(?<![A-Za-z0-9_.-])" + re.escape(identifier) +
                          r"(?![A-Za-z0-9_.-])", text, re.I))

def _is_wiring_query(query: str) -> bool:
    q = (query or "").lower()
    return any(w in q for w in ("wiring", "schematic", "connection", "pinout", "fta", "fta connection"))


def _is_planning_manual_fallback(match: dict[str, Any]) -> bool:
    hay = f"{match.get('source') or ''} {match.get('document_identity') or ''}".lower()
    return "hp02500" in hay or "hp02-500" in hay or ("planning" in hay and "installation" not in hay)


def _pm_io_installation_matches(query: str, part: str, topk: int) -> list[dict[str, Any]]:
    """Hard-bind Process Manager I/O Installation (pm20520.pdf) for MU/MC parts."""
    try:
        hw = "/Users/rick/hermes-webui"
        if hw not in sys.path:
            sys.path.insert(0, hw)
        from api.smedley_document_route import retrieve_pm_io_installation_payload  # noqa: WPS433
    except Exception:
        return []
    payload = retrieve_pm_io_installation_payload(part, query=query, public_origin="")
    matches = [
        m
        for m in (payload.get("matches") or [])
        if isinstance(m, dict) and not _is_planning_manual_fallback(m)
    ]
    return matches[: max(1, min(int(topk), 20))]


def _enrich_wiring_figure_packets(query: str, ranked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """For wiring asks, attach verified FTA figure packets or fail closed.

    Planning manuals (HP02-500 / hp02500.pdf) are never returned as a wiring hit.
    """
    if not _is_wiring_query(query):
        return ranked
    try:
        hw = "/Users/rick/hermes-webui"
        if hw not in sys.path:
            sys.path.insert(0, hw)
        from api.smedley_document_route import (  # noqa: WPS433
            collect_fta_connection_diagrams_from_source,
            extract_query_part_numbers,
            _is_installation_manual,
            _is_planning_manual,
        )
    except Exception:
        return [m for m in ranked if not _is_planning_manual_fallback(m)]
    parts = extract_query_part_numbers(query)
    if not parts:
        return []
    packets: list[dict[str, Any]] = []
    for match in ranked:
        source = str(match.get("source") or "")
        title = ""
        ident = match.get("document_identity")
        if isinstance(ident, dict):
            title = str(ident.get("title") or "")
        if _is_planning_manual(source, title):
            continue
        if not _is_installation_manual(source, title):
            continue
        found, _ftas, counterpart_ok = collect_fta_connection_diagrams_from_source(source, parts[0])
        if not found:
            continue
        packet = dict(match)
        packet["score"] = max(float(match.get("score") or 0.0), 0.99)
        packet["figures"] = found
        packet["counterpart_verified"] = counterpart_ok
        packet["pdf_page"] = found[0].get("pdf_page")
        packet["figure"] = found[0].get("figure")
        packet["printed_page"] = found[0].get("printed_page")
        lines = []
        for fig in found:
            target = str(fig.get("matched_model") or parts[0])
            if str(parts[0]).upper() in target.upper().replace(" ", ""):
                lines.append(
                    f"{parts[0]} FTA field-wiring/connection diagram. Source "
                    f"{os.path.basename(source)}, Figure {fig.get('figure')}, "
                    f"PDF page {fig.get('pdf_page')}, printed page {fig.get('printed_page')}. "
                    f"{str(fig.get('excerpt') or '')[:220]}"
                )
            else:
                lines.append(
                    f"{parts[0]} field wiring is on the compatible FTA "
                    f"{fig.get('matched_model')}, not the IOP card. Source "
                    f"{os.path.basename(source)}, Figure {fig.get('figure')}, "
                    f"PDF page {fig.get('pdf_page')}, printed page {fig.get('printed_page')}. "
                    f"{str(fig.get('excerpt') or '')[:220]}"
                )
        packet["snippet"] = " | ".join(lines)[:1800]
        packets.append(packet)
    return packets


def _normalized_publication(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _exact_publication_matches(query: str, topk: int) -> list[dict[str, Any]] | None:
    """Resolve a named 1756 publication before semantic ranking.

    ``None`` means either the question did not name a publication, or it named
    one whose alias is absent/not-indexed/not-resolvable -- in both cases the
    caller must fall through to real semantic retrieval rather than refuse.
    A non-empty list means a present+indexed+resolvable exact alias was found:
    that hard-binds and semantic nearest-neighbour substitution is forbidden
    for this request, exactly as before.
    """
    query_key = _normalized_publication(query)
    # A shorter UM/TD/IN alias must not override an explicitly named different
    # publication family (for example 1794-UM009 versus 1756-UM009).
    explicit_families = re.findall(r"(?<![A-Za-z0-9])(\d{4})[\s_-]*(?:TD|UM|IN)[\s_-]*0*\d{1,4}(?!\d)", query, re.I)
    if any(family != "1756" for family in explicit_families):
        return None
    if not re.search(r"(?:1756)?(?:td|um|in)0*\d{1,4}", query_key, re.I):
        return None
    try:
        with open(_PUBLICATION_ALIASES_FILE, encoding="utf-8") as handle:
            records = json.load(handle).get("publications", [])
    except Exception:
        return None
    matches: list[dict[str, Any]] = []
    for entry in records if isinstance(records, list) else []:
        if not isinstance(entry, dict):
            continue
        aliases = [entry.get("doc_no"), entry.get("canonical_filename")]
        aliases.extend(entry.get("aliases_exact") or [])
        aliases.extend(entry.get("aliases_normalized") or [])
        alias_keys = [_normalized_publication(alias) for alias in aliases]
        if not any(key and re.search(r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]*".join(map(re.escape, key)) + r"(?![A-Za-z0-9])", query, re.I) for key in alias_keys):
            continue
        # An alias that matched by name but is not actually present/indexed/
        # resolvable is not a hard bind -- it must not silently swallow the
        # request into an empty, retrieval-forbidding result. Skip it here so
        # the caller falls through to real semantic retrieval instead.
        if not (entry.get("present") and entry.get("indexed") and entry.get("resolvable")):
            continue
        source = str(entry.get("source") or "")
        if not source:
            continue
        identity = str(entry.get("doc_no") or entry.get("publication_identifier") or source)
        matches.append({
            "source": source,
            "snippet": str(entry.get("title") or identity),
            "url": corpus_webui_path(source),
            "markdown": markdown_link_for_source(source),
            "plato_unc": plato_unc_for_source(source),
            "lan_url": f"{CORPUS_BASE_URL}/{urllib.parse.quote(source.lstrip('/'), safe='/')}",
            "score": 1.0,
            "document_identity": identity,
            "publication_identifier": entry.get("publication_identifier"),
            "retrieval": "exact_publication_alias",
        })
    if not matches:
        # Named a publication-shaped token, but no entry both matched and was
        # present+indexed+resolvable -- do not forbid semantic retrieval for a
        # document that genuinely cannot be hard-bound; let real retrieval try.
        return None
    return matches[:topk]


def _library_ready_generations(collection: str) -> dict[str, dict[str, Any]]:
    """Suppress superseded chunks only for individually reviewed Library sources."""
    import sqlite3
    from pathlib import Path
    root = Path(os.environ.get("ARGUS_REVIEW_STATE_DIR") or Path.home()/".jarvis_rag_status/project-review/registry")
    path = root/"generations.sqlite3"
    if not path.is_file():
        return {}
    try:
        with sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True) as db:
            rows = db.execute("SELECT key,active,json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.chunks'),json_extract(record,'$.manifest.machine_verification.targeted_visual_pages') FROM documents WHERE active IS NOT NULL AND json_extract(record,'$.state')='READY' AND json_extract(record,'$.active_generation')=active AND json_extract(record,'$.canary.passed')=1").fetchall()
        result = {}
        for key, generation, source_hash, chunks, visual_pages in rows:
            coll, source = json.loads(key)
            if coll == collection and not source.lower().startswith("projects/") and source_hash:
                result[source] = {"generation": generation, "source_hash": source_hash}
                if isinstance(chunks, int) and not isinstance(chunks, bool) and 0 < chunks <= 1024:
                    result[source]["chunks"] = chunks
                try:
                    pages = json.loads(visual_pages) if isinstance(visual_pages,str) else visual_pages
                except ValueError:
                    pages = None
                if isinstance(pages,list) and pages and all(isinstance(p,int) and not isinstance(p,bool) and p>0 for p in pages):
                    result[source]["reviewed_visual_pages"] = pages
        return result
    except (OSError, ValueError, sqlite3.Error):
        return {}


def _asset_reviewed_named_sources(collection, sources, reviewed):
    """Read only exact named current records; asset review never implies relevance."""
    import sqlite3
    from pathlib import Path
    if not sources or len(sources) > 8:
        return set()
    root = Path(os.environ.get("ARGUS_REVIEW_STATE_DIR") or Path.home()/".jarvis_rag_status/project-review/registry")
    found = set()
    try:
        with sqlite3.connect((root/"generations.sqlite3").absolute().as_uri()+"?mode=ro", uri=True) as db:
            for source in sources:
                expected = reviewed.get(source) or {}
                row = db.execute("SELECT active,json_extract(record,'$.state'),json_extract(record,'$.active_generation'),json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.canary.passed'),json_extract(record,'$.manifest.quality_state'),(EXISTS(SELECT 1 FROM json_each(json_extract(record,'$.manifest.pages')) p WHERE json_extract(p.value,'$.visual_review.kind')='codex_visual_source_asset_review') OR (json_extract(record,'$.manifest.schema')='argus.docx.blocks.v1' AND json_extract(record,'$.manifest.source_format')='docx' AND json_extract(record,'$.manifest.native_evidence.text_conservation')=1 AND json_extract(record,'$.manifest.native_evidence.reviewed_drawings')>0 AND json_extract(record,'$.manifest.unit_count')>0)) FROM documents WHERE key=?", (json.dumps([collection,source],separators=(',',':')),)).fetchone()
                if row and row[0] and row[0] == row[2] == expected.get('generation') and row[1] == 'READY' and row[3] == expected.get('source_hash') and row[4] == 1 and row[5] == 'verified' and row[6] == 1:
                    found.add(source)
    except (OSError, ValueError, sqlite3.Error):
        return set()
    return found


def _bounded_publication_payloads(qd_fn, collection, sources, reviewed, max_points=512):
    """Read a bounded exact current generation, never scan library payloads.

    The existing qualified writer uses UUIDv5(source+generation+chunk ordinal).
    Missing, oversized, inconsistent or older metadata retains the verified
    filtered-search fallback. All point identities/payloads are checked before
    the optimization is trusted; a partial read is never treated as absence.
    """
    import uuid
    expected = {}
    for source in sources:
        bound = reviewed[source]
        count = bound.get("chunks")
        if not isinstance(count, int) or isinstance(count, bool) or not 0 < count <= max_points:
            return None
        for ordinal in range(count):
            point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, source + bound["generation"] + str(ordinal)))
            expected[point_id] = (source, bound)
        if len(expected) > max_points:
            return None
    found = {}
    try:
        ids = list(expected)
        for offset in range(0, len(ids), 128):
            response = qd_fn(f"/collections/{collection}/points", {
                "ids": ids[offset:offset + 128], "with_vector": False,
                "with_payload": ["source", "source_hash", "generation", "quality_state", "project", "text", "chunk_id", "pdf_page", "source_format", "source_locator"]})
            points = response.get("result") if isinstance(response, dict) else None
            if not isinstance(points, list):
                return None
            for point in points:
                point_id = str(point.get("id")) if isinstance(point, dict) else ""
                if point_id not in expected or point_id in found:
                    return None
                source, bound = expected[point_id]
                payload = point.get("payload") or {}
                if (not library_hit_allowed(payload) or payload.get("source") != source or
                        payload.get("source_hash") != bound["source_hash"] or
                        payload.get("generation") != bound["generation"] or
                        payload.get("quality_state") != "verified" or payload.get("chunk_id") != point_id):
                    return None
                found[point_id] = payload
    except Exception:
        return None
    if set(found) != set(expected):
        return None
    return found


def _bounded_identifier_point_ids(qd_fn, collection, sources, reviewed, identifiers):
    found = _bounded_publication_payloads(qd_fn, collection, sources, reviewed)
    if found is None:
        return None
    return [point_id for point_id, payload in found.items()
            if not identifiers or any(_contains_identifier(str(payload.get("text") or ""), term) for term in identifiers)]


def _named_content_anchor_ids(payloads, content_terms):
    """Supplement vector recall for technical values inside an exact publication.

    Only fully validated current payloads qualify. A numeric value or mixed
    letter/digit identifier must be requested, together with another content
    term. An unknown or absent anchor never triggers a broad text search.
    """
    anchors = {term for term in content_terms if len(term) >= 4 and
               any(c.isdigit() for c in term)}
    if not anchors:
        return []
    selected = []
    for point_id, payload in payloads.items():
        text = str(payload.get("text") or "")
        words = set(re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", text.lower()))
        if len(words & content_terms) >= 2 and any(_contains_identifier(text, term) for term in anchors):
            selected.append(point_id)
    return selected


def _bare_publication_covered(hits, token, reviewed, required):
    """Avoid repeating a broad source search only when its quota is covered.

    These are existing vector-scored semantic candidates, never a lexical scan,
    a new publication alias or a synthetic score. Keep all legacy sources and
    the existing broad fallback when current valid unique coverage is sparse.
    """
    import math
    if not re.fullmatch(r"[0-9]{5}", str(token)) or required < 1:
        return False
    seen = set()
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        payload = hit.get("payload")
        score = hit.get("score")
        if (not library_hit_allowed(payload) or not isinstance(score, (int, float)) or
                isinstance(score, bool) or not math.isfinite(score) or not -1 <= score <= 1):
            continue
        source = _normalize_source_path(payload.get("source"))
        if token not in source:
            continue
        bound = reviewed.get(source)
        if bound and (payload.get("generation") != bound["generation"] or
                      payload.get("source_hash") != bound["source_hash"] or
                      payload.get("quality_state") != "verified"):
            continue
        seen.add(library_hit_identity(hit))
        if len(seen) >= required:
            return True
    return False


def _publication_alias_content_terms(query, aliases):
    """Distinguish document lookup from questions within its exact publication."""
    content = query
    keys = set()
    for alias in aliases:
        for value in (alias.get("document_identity"), alias.get("publication_identifier"),
                      str(alias.get("source") or "").rsplit("/", 1)[-1]):
            key = _normalized_publication(value)
            if key:
                keys.add(key)
                if key.startswith("1756"):
                    keys.add(key[4:])
    for key in sorted(keys, key=len, reverse=True):
        pattern = r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]*".join(map(re.escape, key)) + r"(?![A-Za-z0-9])"
        content = re.sub(pattern, " ", content, flags=re.I)
    stop = {"a", "an", "the", "and", "or", "of", "to", "for", "from", "in", "on", "with", "is", "are", "what", "which", "how", "do", "does", "show", "list", "please", "describe", "open", "find", "download", "get", "give", "me", "document", "manual", "publication", "file", "pdf", "link", "where", "can", "you", "read"}
    return {t for t in re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", content.lower()) if t not in stop}


def _named_content_words(text, query):
    """Preserve literal identifiers and recognize source-spelled query compounds."""
    words = set(re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", text.lower()))
    # Diagram operator lists are not file-path aliases: retain whole tokens as
    # well as their independently printed word components.
    words.update(re.findall(r"[a-z0-9]+", text.lower()))
    for compound in re.findall(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*\b", query):
        parts = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", compound).split()
        if len(parts) >= 2 and re.search(r"(?<![A-Za-z0-9])" + r"\s+".join(map(re.escape,parts)) + r"(?![A-Za-z0-9])", text, re.I):
            words.add(compound.lower())
    return words


def _named_manifest_page_words(collection, sources, reviewed, query, point_pages=None):
    """Exact-key current manifests supply bounded page anchors, never results.

    Returned results still require their own Qdrant score, exact generation,
    source/hash/quality and point identity validation. No library-wide scan.
    """
    import sqlite3
    from pathlib import Path
    if not sources or len(sources)>4:
        return {}
    root=Path(os.environ.get("ARGUS_REVIEW_STATE_DIR") or Path.home()/".jarvis_rag_status/project-review/registry")
    result={}
    try:
        with sqlite3.connect((root/"generations.sqlite3").absolute().as_uri()+"?mode=ro",uri=True) as db:
            for source in sources:
                row=db.execute("SELECT active,json_extract(record,'$.state'),json_extract(record,'$.active_generation'),json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.canary.passed'),json_extract(record,'$.manifest.quality_state'),json_extract(record,'$.manifest.pages'),json_extract(record,'$.chunks') FROM documents WHERE key=?",(json.dumps([collection,source],separators=(',',':')),)).fetchone()
                bound=reviewed.get(source)or{}
                if not row or not row[0] or row[0]!=row[2] or row[0]!=bound.get('generation') or row[1]!='READY' or row[3]!=bound.get('source_hash') or row[4]!=1 or row[5]!='verified' or not isinstance(row[6],str) or len(row[6])>32000000:
                    return {}
                pages=json.loads(row[6])
                if not isinstance(pages,list) or len(pages)>3000:return {}
                if point_pages is not None:
                    # Reuse the existing installed pure writer chunker. A full
                    # count match is required before predicting UUID identities.
                    from review_readiness import page_chunks
                    import uuid
                    predicted=list(page_chunks({'pages':pages}))
                    if type(row[7]) is int and 0<row[7]<=20000 and len(predicted)==row[7]:
                        for ordinal,chunk in enumerate(predicted):
                            page_number=chunk.get('pdf_page')
                            if type(page_number)is int and page_number>0:
                                point_pages[str(uuid.uuid5(uuid.NAMESPACE_URL,source+row[0]+str(ordinal)))]=(source,page_number)
                for page in pages:
                    n=page.get('pdf_page')
                    if type(n)is int and n>0 and isinstance(page.get('text'),str):
                        result[(source,n)]=_named_content_words(page['text'],query)
    except (OSError,ValueError,TypeError,ImportError,sqlite3.Error):
        return {}
    return result


def _exact_alias_content_response(query, aliases, topk, snippet_chars, embed_fn, qd_fn, collection, reviewed=None):
    terms = _publication_alias_content_terms(query, aliases)
    if not terms:
        return None
    reviewed = _library_ready_generations(collection) if reviewed is None else reviewed
    sources = list(dict.fromkeys(a["source"] for a in aliases))
    # Preserve established alias-only discovery for unqualified legacy sources.
    # A partial identity binding must never substitute another publication.
    if not terms or not sources or any(source not in reviewed for source in sources):
        return None
    payloads = _bounded_publication_payloads(qd_fn, collection, sources, reviewed, max_points=1024)
    manifest_point_pages = {}
    page_words = _named_manifest_page_words(collection, sources, reviewed, query, manifest_point_pages if payloads is None else None)
    if payloads:
        for payload in payloads.values():
            page = payload.get("pdf_page")
            if isinstance(page, int) and not isinstance(page, bool) and page > 0:
                key = (payload["source"], page)
                page_words.setdefault(key, set()).update(_named_content_words(str(payload.get("text") or ""), query))
    vector = embed_fn([_expand_query(query)])
    if not vector:
        raise RuntimeError("embedding service returned no vector")
    base = library_qdrant_filter()
    identity = [{"key": "source", "match": {"any": sources}},
                {"key": "source_hash", "match": {"any": [reviewed[x]["source_hash"] for x in sources]}},
                {"key": "generation", "match": {"any": [reviewed[x]["generation"] for x in sources]}},
                {"key": "quality_state", "match": {"value": "verified"}}]
    condition = [{"has_id": list(payloads)}] if payloads else identity
    requests = [condition]
    anchors = _named_content_anchor_ids(payloads, terms) if payloads else []
    # A literal cell selector is not encoded in every cell's value embedding.
    # Supplement only IDs from the complete exact current publication read.
    anchors += [point_id for point_id, payload in (payloads or {}).items()
                if payload.get("source_format") == "xlsx" and isinstance(payload.get("source_locator"), str)
                and re.search(r"(?<![A-Za-z0-9_])" + re.escape(payload["source_locator"]) + r"(?![A-Za-z0-9_])", query, re.I)]
    # Vector recall can select the table heading but omit its continuation.
    # Supplement only exact current pages whose combined source text satisfies
    # the question; every returned point still receives its real vector score.
    page_ids = [point_id for point_id, payload in (payloads or {}).items()
                if isinstance(payload.get("pdf_page"), int) and not isinstance(payload.get("pdf_page"), bool)
                and len(page_words.get((payload["source"], payload["pdf_page"]), set()) & terms) >= min(2, len(terms))]
    anchors = list(dict.fromkeys([*anchors, *page_ids]))
    if anchors and set(anchors) != set(payloads):
        requests.append([{"has_id": anchors}])
    # Exact reviewed C300 cover: its publication identifier is printed only on
    # page1 while February2014 footers can swamp ordinary vector/anchor recall.
    # Pin this exception to the original source bytes and literal printed code;
    # other documents, revisions and technical questions keep existing recall.
    cover_source = "Vendor Data/Honeywell/Honeywell C300/C300_Controller_Users_Guide_EXDOC-XX11-en-110.pdf"
    cover_hash = "8f41508919f70d035e715be085011c3ddc40becc1f8dbf0a0ca99c370ac5b28a"
    if (payloads and sources == [cover_source] and
            reviewed[cover_source].get("source_hash") == cover_hash and
            "exdoc-xx11-en-110a" in terms and
            len(page_words.get((cover_source, 1), set()) & terms) >= min(2, len(terms))):
        cover_ids = [point_id for point_id, payload in payloads.items()
                     if payload.get("source") == cover_source and payload.get("pdf_page") == 1]
        if (1 <= len(cover_ids) <= 12 and set(cover_ids) != set(payloads) and
                not any(len(scope) == 1 and set(scope[0].get("has_id", [])) == set(cover_ids) for scope in requests)):
            requests.append([{"has_id": cover_ids}])
    # A complete exact current manifest makes the existing lexical page gate
    # knowable without searching every vector in a large named document.
    # One source, at most three best qualifying pages, one filtered request.
    if payloads is None and page_words and len(sources)==1:
        qualifying = sorted(((len(words & terms), page) for (source,page),words in page_words.items() if len(words & terms)>=min(2,len(terms))), reverse=True)[:3]
        pages=[page for _,page in qualifying]
        selected_ids=[point_id for point_id,(source,page) in manifest_point_pages.items() if source==sources[0]and page in pages]
        point_filter=[{"has_id":selected_ids}] if 1<=len(selected_ids)<=256 else []
        requests = [[*identity, *point_filter, {"key":"pdf_page","match":{"any":pages}}]] if qualifying else []
    found = {}
    page_completion_requested = False
    for scope in requests:
        response = qd_fn(f"/collections/{collection}/points/search", {
            "vector": vector[0], "with_payload": True, "limit": topk if payloads is None and page_words and len(sources)==1 else max(topk * 3, topk),
            "filter": {"must": [*base["must"], *scope], "must_not": list(base.get("must_not") or [])}})
        for hit in response.get("result", []) if isinstance(response, dict) else []:
            if not isinstance(hit, dict):
                continue
            p = hit.get("payload") or {};source = _normalize_source_path(p.get("source"));bound = reviewed.get(source);score = hit.get("score")
            if (source not in sources or not bound or not library_hit_allowed(p) or
                    p.get("source_hash") != bound["source_hash"] or p.get("generation") != bound["generation"] or
                    p.get("quality_state") != "verified" or p.get("chunk_id") != str(hit.get("id")) or
                    (payloads is not None and str(hit.get("id")) not in payloads) or
                    not isinstance(score, (int, float)) or isinstance(score, bool)):
                continue
            import math
            if not math.isfinite(score):
                continue
            text = str(p.get("text") or "")
            # A cell's stored sheet/coordinate is faithful provenance context;
            # the source filename never supplies requested content evidence.
            evidence = text + " " + str(p.get("source_locator") or "") if source.lower().endswith(".xlsx") and p.get("source_format") == "xlsx" else text
            words = set(re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", evidence.lower()));coverage = len(words & terms)
            page = p.get("pdf_page")
            page_coverage = len(page_words.get((source, page), words) & terms) if isinstance(page, int) and not isinstance(page, bool) else coverage
            if page_coverage < min(2, len(terms)):
                continue
            match = {"source": source, "snippet": re.sub(r"\s+", " ", text).strip()[:snippet_chars],
                     "support_text": text, "url": corpus_webui_path(source), "markdown": markdown_link_for_source(source),
                     "plato_unc": plato_unc_for_source(source), "lan_url": f"{CORPUS_BASE_URL}/{urllib.parse.quote(source.lstrip('/'), safe='/')}",
                     "score": float(score), "retrieval": "exact_publication_content"}
            for key in ("source_hash", "source_version", "generation", "pdf_page", "printed_page", "chunk_id", "quality_state", "extraction_method", "items", "source_format", "source_block", "source_locator"):
                match[key] = p.get(key)
            for key in ("item_refs", "chunk_provenance"):
                if key in p:
                    match[key] = p[key]
            found[library_hit_identity(hit)] = (page_coverage, coverage, match)
        # Recall a missing caption/continuation from at most three best actual
        # current page hits, only after the existing anchor request completed.
        # Every extra point receives its own real vector score and identity gate.
        if not page_completion_requested and scope is requests[-1] and payloads and found:
            page_completion_requested = True
            ordered = sorted(found.values(), key=lambda item: (item[0], item[1], item[2]["score"]), reverse=True)
            seen_pages = set()
            already_found = {x[2].get("chunk_id") for x in found.values()}
            for _, _, match in ordered:
                page_key = (match["source"], match.get("pdf_page"))
                if page_key in seen_pages or not isinstance(page_key[1], int) or isinstance(page_key[1], bool):
                    continue
                seen_pages.add(page_key)
                ids = [point_id for point_id, payload in payloads.items()
                       if (payload["source"], payload.get("pdf_page")) == page_key]
                if 1 <= len(ids) <= 12 and not set(ids) <= already_found:
                    requests.append([{"has_id": ids}])
                if len(seen_pages) >= 3:
                    break
    ranked = sorted(found.values(), key=lambda item: (item[0], item[1], item[2]["score"]), reverse=True)
    return {"matches": [match for _, _, match in ranked[:topk]], "collection": collection,
            "retrieval": "exact_publication_content", "coverage": _LIBRARY_COVERAGE}


def build_retrieve_response(
    body: dict[str, Any],
    *,
    embed_fn: Callable[[list[str]], list[list[float]]],
    qd_fn: Callable[[str, dict[str, Any]], dict[str, Any]],
    collection: str,
) -> dict[str, Any]:
    """Validate a request and return compact library matches only."""
    if not isinstance(body, dict):
        raise RequestValidationError("request body must be an object")

    query = body.get("query")
    if not isinstance(query, str) or not query.strip():
        raise RequestValidationError("query required")
    query = query.strip()
    tokens = _spec_tokens(query)
    expanded = _expand_query(query)

    topk = _bounded_int(body.get("topk"), "topk", DEFAULT_TOPK, MAX_TOPK)
    snippet_chars = _bounded_int(
        body.get("snippet_chars"),
        "snippet_chars",
        DEFAULT_SNIPPET_CHARS,
        MAX_SNIPPET_CHARS,
    )
    _library_only(body)

    if isinstance(body.get("filter"), dict) and "project_folder" in body["filter"]:
        from api.pa_project_retrieval import project_matches
        return project_matches(query, body["filter"]["project_folder"], embed_fn=embed_fn,
                               qd_fn=qd_fn, collection=collection)

    exact_publications = _exact_publication_matches(query, topk)
    if exact_publications is not None:
        content_response = _exact_alias_content_response(query, exact_publications, topk, snippet_chars, embed_fn, qd_fn, collection)
        if content_response is not None:
            return content_response
        return {
            "matches": exact_publications,
            "collection": collection,
            "retrieval": "exact_publication_alias",
        }

    # A model mentioned inside an explicitly named current document must not
    # redirect that content question to the PM20-520 installation index.
    # Reuse the existing exact-publication evidence/relevance gate; bare part
    # questions, unknown filenames and PM20-520 itself keep their authority.
    if re.search(r"\.(?:pdf|docx|xlsx)(?![A-Za-z0-9_])", query, re.I):
        explicit_reviewed = _library_ready_generations(collection)
        explicit_sources = _source_identifier_sources(query, explicit_reviewed, set())
        # All entries here already satisfy the individually READY, source-hash,
        # active-generation and canary gates. Image-only review does not set
        # targeted_visual_pages; it still requires exact named-content relevance.
        asset_reviewed = _asset_reviewed_named_sources(collection, explicit_sources, explicit_reviewed)
        scoped_review = bool(explicit_sources) and all(source.lower().endswith(".xlsx") or explicit_reviewed[source].get("reviewed_visual_pages") or source in asset_reviewed for source in explicit_sources)
        part_question = re.search(r"(?<![A-Za-z0-9])(?:MU|MC)-[A-Za-z0-9]+", query, re.I)
        if explicit_sources and (scoped_review or part_question) and all(
            re.sub(r"[^a-z0-9]", "", source.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()) != "pm20520"
            for source in explicit_sources
        ):
            content_response = _exact_alias_content_response(
                query, [{"source": source} for source in explicit_sources],
                topk, snippet_chars, embed_fn, qd_fn, collection, reviewed=explicit_reviewed)
            if content_response is not None:
                return content_response

    # Deterministic PM20-520 schematic resolver. Wiring / FTA-connection /
    # connection-diagram intents never fall through to vector ranking.
    try:
        hw = "/Users/rick/hermes-webui"
        if hw not in sys.path:
            sys.path.insert(0, hw)
        from api.tdc3000_pm20520_resolver import retrieve_response_for_query
    except Exception:
        retrieve_response_for_query = None  # type: ignore[assignment]
    if retrieve_response_for_query is not None:
        bound = retrieve_response_for_query(query, collection=collection)
        if bound is not None:
            return bound

    # Honeywell MU/MC Process Manager I/O and FTA: PM20-520 first, never
    # semantic RAG or HP02-500 planning ranking.
    try:
        from tdc3000_index_lookup import extract_part_numbers as _hw_parts
        hw_parts = _hw_parts(query)
    except Exception:
        hw_parts = []
    if hw_parts:
        ranked = _pm_io_installation_matches(query, hw_parts[0], topk)
        ranked = _enrich_wiring_figure_packets(query, ranked)
        return {
            "matches": ranked[:topk],
            "collection": collection,
            "retrieval": "pm20520_io_installation",
        }

    # Honeywell TDC3000 custom indexes (csv/json/xlsx/html) are first-class for
    # MU/MC part-number requests. Open URLs come only from those live index links.
    tdc_matches: list[dict[str, Any]] = []
    try:
        from tdc3000_index_lookup import lookup_part_numbers, should_prefer_tdc_index

        if should_prefer_tdc_index(query):
            tdc_matches = lookup_part_numbers(query, topk=topk)
    except Exception:
        tdc_matches = []

    if tdc_matches:
        # Exact index hits win; keep semantic only as filler when under topk.
        ranked = list(tdc_matches)
        if len(ranked) >= topk:
            ranked = _enrich_wiring_figure_packets(query, ranked)
            return {
                "matches": ranked[:topk],
                "collection": collection,
                "retrieval": "tdc3000_custom_index",
            }
        seen_sources = {str(m.get("source") or "") for m in ranked}
    else:
        ranked = []
        seen_sources = set()

    # General library semantic path — do NOT apply Project Review readiness
    # (active_filter / READY generation). That registry gates project grounding
    # only (see project_folder → project_matches). Historical library retrieve
    # used is_empty(project) alone; readiness bolt-on emptied whole-library
    # discovery while 241k+ non-project vectors remained indexed.
    reviewed = _library_ready_generations(collection)
    direct_sources = _source_identifier_sources(query, reviewed, set())
    named_sources = (direct_sources or _source_identifier_sources(query, reviewed, tokens)
                     if direct_sources or any(re.fullmatch(r"[A-Za-z]{2}\d{5}", t) for t in tokens) else [])
    content_terms = _named_source_content_terms(query, named_sources) if named_sources else set()
    vectors = embed_fn([expanded])
    if not vectors:
        raise RuntimeError("embedding service returned no vector")

    lib_filter = library_qdrant_filter()
    if reviewed:
        # Keep ordinary legacy Library discovery; hide only superseded points
        # of exact sources that now have validated independent generations.
        lib_filter.setdefault("must_not", []).append({
            "must": [{"key": "source", "match": {"any": list(reviewed)}}],
            "must_not": [{"key": "generation", "match": {"any": [r["generation"] for r in reviewed.values()]}}],
        })
    # Bounded overfetch for bare numeric publications can cover the same
    # source-search quota in the normal semantic result set. Ordinary queries
    # and explicit current filenames/prefixed codes keep their existing path.
    bare_numeric_publication = (not direct_sources and
        any(re.fullmatch(r"[0-9]{5}", token) for token in tokens) and
        not any(re.fullmatch(r"[A-Za-z]{2}[0-9]{5}", token) for token in tokens))
    search_body = {
        "vector": vectors[0],
        "limit": max(topk * (5 if bare_numeric_publication else 3), topk),
        "with_payload": True,
        "filter": lib_filter,
    }
    result = qd_fn(f"/collections/{collection}/points/search", search_body)
    hits = result.get("result", []) if isinstance(result, dict) else []
    semantic_hits = tuple(hits) if isinstance(hits, list) else ()

    # Rare technical filenames are weak semantic features. Only an explicitly
    # requested, current qualified publication may supply a literal candidate.
    # One bounded search reuses the same query vector; no synthetic score or
    # whole-library lexical scan is introduced.
    literal_hit_identities = set()
    identifiers = _technical_file_identifiers(query)
    literal_sources = _source_identifier_sources(query, reviewed, tokens) if identifiers else []
    if literal_sources:
        bounded_ids = _bounded_identifier_point_ids(qd_fn, collection, literal_sources, reviewed, identifiers)
        identifier_conditions = [{"key": "text", "match": {"text": term}} for term in identifiers]
        identifier_filter = ({"has_id": bounded_ids} if bounded_ids is not None else
                             identifier_conditions[0] if len(identifier_conditions) == 1 else {"should": identifier_conditions})
        try:
            literal_response = {} if bounded_ids == [] else qd_fn(f"/collections/{collection}/points/search", {
                "vector": vectors[0], "limit": max(topk, 8), "with_payload": True,
                "filter": {
                    "must": [*lib_filter["must"],
                             {"key": "source", "match": {"any": literal_sources}},
                             {"key": "source_hash", "match": {"any": [reviewed[src]["source_hash"] for src in literal_sources]}},
                             {"key": "generation", "match": {"any": [reviewed[src]["generation"] for src in literal_sources]}},
                             {"key": "quality_state", "match": {"value": "verified"}},
                             identifier_filter],
                    "must_not": list(lib_filter.get("must_not") or [])}})
        except Exception:
            literal_response = {}
        literal_points = literal_response.get("result", []) if isinstance(literal_response, dict) else []
        if isinstance(literal_points, list):
            for point in literal_points:
                payload = point.get("payload", {}) if isinstance(point, dict) else {}
                source = _normalize_source_path(payload.get("source"))
                bound = reviewed.get(source)
                if (source not in literal_sources or not bound or not library_hit_allowed(payload) or
                    payload.get("quality_state") != "verified" or
                    payload.get("generation") != bound["generation"] or
                    payload.get("source_hash") != bound["source_hash"] or
                    not any(_contains_identifier(str(payload.get("text") or ""), term) for term in identifiers)):
                    continue
                literal_hit_identities.add(library_hit_identity(point))
                hits.append(point)

    # Publication lookup supplements semantic discovery with a source-scoped
    # vector search. Scrolled pages have no relevance score and must not be
    # promoted above the requested excerpt merely because their filename matches.
    prefixed_tokens = sorted({t.lower() for t in tokens if re.fullmatch(r"[A-Za-z]{2}\d{5}", t)})
    # With an explicit filename, unformatted five-digit content values are
    # not additional publications. An explicitly written 70-500 code remains
    # a publication request; ordinary bare-code discovery is unchanged.
    written_codes = {m.group(1) + m.group(2) for m in re.finditer(r"(?<![A-Za-z0-9])([0-9]{2})-([0-9]{3})(?![A-Za-z0-9])", query)}
    compact_tokens = prefixed_tokens or sorted(written_codes if direct_sources else {t for t in tokens if re.fullmatch(r"\d{5}", t)})
    publication_requests = [(tok, _source_identifier_sources(tok, reviewed, {tok}) if re.fullmatch(r"[a-z]{2}\d{5}", tok) else []) for tok in compact_tokens[:3]]
    if direct_sources and not any(set(direct_sources) == set(sources) for _, sources in publication_requests):
        publication_requests.insert(0, (None, direct_sources))
    for tok, known_sources in ([] if literal_hit_identities else publication_requests[:3]):
        if (not known_sources and
                _bare_publication_covered(semantic_hits, tok, reviewed, max(topk, 8))):
            continue
        # A complete bounded READY publication can be searched by canonical IDs
        # instead of a source-text filter. Bare codes and unknown/incomplete
        # metadata keep the original broad publication fallback unchanged.
        publication_payloads = _bounded_publication_payloads(qd_fn, collection, known_sources, reviewed, max_points=1024) if known_sources else None
        publication_ids = list(publication_payloads) if publication_payloads is not None else None
        if publication_ids:
            publication_conditions = [{"has_id": publication_ids}]
        elif known_sources:
            # Oversized or incomplete ID metadata cannot make a known exact
            # publication fuzzy. Reuse its current READY identity without
            # fetching every point or narrowing ordinary/bare-code discovery.
            publication_conditions = [
                {"key": "source", "match": {"any": known_sources}},
                {"key": "source_hash", "match": {"any": [reviewed[src]["source_hash"] for src in known_sources]}},
                {"key": "generation", "match": {"any": [reviewed[src]["generation"] for src in known_sources]}},
                {"key": "quality_state", "match": {"value": "verified"}},
            ]
        else:
            publication_conditions = [{"key": "source", "match": {"text": tok}}]
        try:
            scoped = qd_fn(
                f"/collections/{collection}/points/search",
                {
                    "vector": vectors[0],
                    "filter": {
                        "must": [
                            *lib_filter["must"],
                            *publication_conditions,
                        ],
                        "must_not": list(lib_filter.get("must_not") or []),
                    },
                    "limit": max(topk * 3, topk) if known_sources else max(topk, 8),
                    "with_payload": True,
                },
            )
        except Exception:
            continue
        points = scoped.get("result") if isinstance(scoped, dict) else None
        if not isinstance(points, list):
            continue
        # Preserve actual vector scores and point identities. The same quality,
        # project isolation and exact READY-generation checks below still apply.
        hits.extend(points)
        anchor_ids = _named_content_anchor_ids(publication_payloads, content_terms) if publication_payloads else []
        if anchor_ids and set(anchor_ids) != set(publication_ids):
            try:
                anchored = qd_fn(f"/collections/{collection}/points/search", {
                    "vector": vectors[0], "limit": max(topk * 3, topk), "with_payload": True,
                    "filter": {"must": [*lib_filter["must"], {"has_id": anchor_ids}],
                               "must_not": list(lib_filter.get("must_not") or [])}})
                anchor_points = anchored.get("result") if isinstance(anchored, dict) else None
                if isinstance(anchor_points, list):
                    hits.extend(anchor_points)
            except Exception:
                pass  # Keep verified semantic results; never widen an uncertain anchor.

    seen_chunks: set[str] = set()
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        payload = hit.get("payload") or {}
        if not library_hit_allowed(payload):
            continue
        bound = reviewed.get(_normalize_source_path(payload.get("source")))
        if bound and (payload.get("generation") != bound["generation"] or
                      payload.get("source_hash") != bound["source_hash"] or
                      payload.get("quality_state") != "verified"):
            continue
        identity = library_hit_identity(hit)
        if identity in seen_chunks:
            continue
        seen_chunks.add(identity)
        source = _normalize_source_path(payload.get("source")) or "?"
        # When TDC index already answered a part-number query, do not let
        # semantic near-family / wrong-product PDFs outrank or dilute it.
        if tdc_matches:
            continue
        seen_sources.add(source)
        snippet = re.sub(r"\s+", " ", str(payload.get("text") or "")).strip()
        url = corpus_webui_path(source)
        score = hit.get("score")
        base = float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) else 0.0
        match: dict[str, Any] = {
            "source": source,
            "snippet": snippet[:snippet_chars],
            "url": url,
            "markdown": markdown_link_for_source(source),
            "plato_unc": plato_unc_for_source(source),
            # Legacy Smedley corpus-serve URL — not for citations.
            "lan_url": f"{CORPUS_BASE_URL}/{urllib.parse.quote(source.lstrip('/'), safe='/')}",
            "score": round(base + _source_bonus(source, tokens), 6),
        }
        for key in (
            "source_hash",
            "source_version",
            "generation",
            "pdf_page",
            "printed_page",
            "chunk_id",
            "quality_state",
            "extraction_method",
            "items",
            "source_format",
            "source_block",
            "source_locator",
        ):
            match[key] = payload.get(key)
        for key in ("item_refs", "chunk_provenance"):
            if key in payload:
                match[key] = payload[key]
        match["support_text"] = str(payload.get("text") or "")
        if identity in literal_hit_identities:
            match["match_kind"] = "source_identifier"
        ranked.append(match)

    def rank_key(match):
        named = match.get("source") in named_sources
        words = set(re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", match.get("support_text", "").lower())) if named and len(content_terms) >= 2 else set()
        coverage = len(words & content_terms) / len(content_terms) if words else 0.0
        return (named, match.get("match_kind") == "source_identifier", coverage, match.get("score", 0.0))
    ranked.sort(key=rank_key, reverse=True)
    ranked = _enrich_wiring_figure_packets(query, ranked)
    out: dict[str, Any] = {
        "matches": ranked[:topk],
        "collection": collection,
        "coverage": _LIBRARY_COVERAGE,
        "retrieval": "library_semantic",
    }
    if tdc_matches:
        out["retrieval"] = "tdc3000_custom_index"
    # ARGUS RAG 2 (2026-11-26): Library files the old ingest could not read (drawing sets, big scans) are read
    # by RAG 2. When one of them covers the question, add up to two of its passages after the normal matches.
    # Any fault, or ~/.argus_rag2/bridge.off, leaves the answer exactly as it was.
    try:
        import sys
        if "/Users/rick/Projects/argus-rag2" not in sys.path:
            sys.path.insert(0, "/Users/rick/Projects/argus-rag2")
        from argus_rag2.bridge import library_supplement as _rag2_library, library_lead as _rag2_lead
        # Once the whole Library is in RAG 2 (~/.argus_rag2/library.lead exists), general Library questions are
        # answered from RAG 2 first; the old store's matches follow for anything RAG 2 did not return.
        # The Honeywell/TDC3000 and exact-publication look-ups above are not affected.
        # (original: .deployment-backups/rag2-20261126/smedley_rag_retrieval.py.before-rag2-lead)
        lead = [] if tdc_matches else _rag2_lead(query, limit=topk)
        old_matches = out["matches"]
        if lead:
            out["matches"] = []
            out["retrieval"] = "argus_rag2_library"
            out["engine"] = "argus_rag2"
        have = {m.get("source") for m in out["matches"]}
        added = 0
        for extra in (lead or _rag2_library(query, limit=2)):
            source = _normalize_source_path(extra["source"]) or extra["source"]
            if source in have and not lead:
                continue
            text = re.sub(r"\s+", " ", extra["text"]).strip()
            out["matches"].append({
                "source": source,
                "snippet": ("[%s | %s] " % (extra["locator"], extra["grade"]) + text)[:max(snippet_chars, 400)],
                "url": corpus_webui_path(source),
                "markdown": markdown_link_for_source(source),
                "plato_unc": plato_unc_for_source(source),
                "lan_url": f"{CORPUS_BASE_URL}/{urllib.parse.quote(source.lstrip('/'), safe='/')}",
                "score": 0.0, "source_hash": extra["source_hash"], "pdf_page": extra["pdf_page"], "chunk_id": extra["chunk_id"],
                "quality_state": extra["grade"], "extraction_method": "argus_rag2", "source_locator": extra["locator"],
                "support_text": extra["text"], "match_kind": "rag2_library_recovery"})
            added += 1
        if lead:
            # alternate the two stores, RAG 2 first, so a short answer list still carries the best of each
            new_matches, merged, seen_keys = out["matches"], [], set()
            for i in range(max(len(new_matches), len(old_matches))):
                for m in (new_matches[i:i + 1] + old_matches[i:i + 1]):
                    key = (m.get("source"), m.get("pdf_page"))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        merged.append(m)
            out["matches"] = merged[:topk]
        if added:
            out["rag2_added"] = added
        # ARGUS in chat and voice searches here with no project picked. When a project file RAG 2 holds clearly
        # covers the question (every identifier asked for is in it), put it first so ARGUS can answer from it.
        if not tdc_matches:
            from argus_rag2.bridge import argus_project_matches as _rag2_projects
            first, later = [], []
            for extra in _rag2_projects(query, limit=4):
                source = extra["source"]
                # named by drawing, tag, file or part number: first. Plain words only: after the Library's best three.
                (first if extra.get("strong") else later).append({
                    "source": source,
                    "snippet": re.sub(r"\s+", " ", extra["text"]).strip()[:max(snippet_chars, 700)],
                    "url": corpus_webui_path(source),
                    "markdown": markdown_link_for_source(source),
                    "plato_unc": plato_unc_for_source(source),
                    "lan_url": f"{CORPUS_BASE_URL}/{urllib.parse.quote(source.lstrip('/'), safe='/')}",
                    "score": 1.0, "source_hash": extra["source_hash"], "pdf_page": extra["pdf_page"], "chunk_id": extra["chunk_id"],
                    "quality_state": extra["grade"], "extraction_method": "argus_rag2", "source_locator": extra["locator"],
                    "support_text": extra["text"], "match_kind": "rag2_project"})
            if first or later:
                out["matches"] = first + out["matches"][:3] + later[:2] + out["matches"][3:]
                out["rag2_projects"] = len(first) + len(later[:2])
    except Exception:
        # never lose the old store's answer to a fault here
        if "old_matches" in locals() and len(out.get("matches") or []) < len(old_matches):
            out["matches"] = old_matches
            out["retrieval"] = "library_semantic"
            out.pop("engine", None)
    return out
