"""Biggy Smedley room TTS provider selection (candidate — not deployed)."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, MutableMapping, Sequence

PROVIDER_ELEVENLABS = "elevenlabs"
PROVIDER_VOICESTUDIO = "voicestudio"
ALLOWED_PROVIDERS = frozenset({PROVIDER_ELEVENLABS, PROVIDER_VOICESTUDIO})
DEFAULT_PROVIDER = PROVIDER_ELEVENLABS

VOICESTUDIO_DEFAULT_HOST = "127.0.0.1"
VOICESTUDIO_DEFAULT_PORT = 3900
VOICESTUDIO_DEFAULT_BASE = f"http://{VOICESTUDIO_DEFAULT_HOST}:{VOICESTUDIO_DEFAULT_PORT}"

# Active engine on owner runtime: kittentts; use OpenAI-style alias or explicit engine id.
DEFAULT_VOICESTUDIO_MODEL = "tts-1"
ALLOWED_VOICESTUDIO_MODELS = frozenset(
    {"tts-1", "tts-1-hd", "kittentts", "gpt-4o-mini-tts"}
)
DEFAULT_VOICESTUDIO_VOICE = "expr-voice-2-m"

# VoiceStudio POST /v1/audio/speech input limit (bytes/characters); chunk below this.
VOICESTUDIO_API_INPUT_MAX = 4096
VOICESTUDIO_CHUNK_TARGET = 4080

_STATE_VERSION = 2
_STATE_FILE = Path(
    os.environ.get(
        "BIGGY_SMEDLEY_TTS_PROVIDER_FILE",
        os.path.expanduser("~/.jarvis-ptt/biggy-smedley-tts-provider.json"),
    )
)

_ELEVEN_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_VOICESTUDIO_VOICE_RE = re.compile(
    r"^(?:expr-voice-\d+-[mf]|[a-z][a-z0-9_-]{1,63})$",
    re.IGNORECASE,
)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class VoiceStudioError(RuntimeError):
    def __init__(self, code: str, message: str, *, http_status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class PersistedState:
    tts_provider: str = DEFAULT_PROVIDER
    voicestudio_voice: str = DEFAULT_VOICESTUDIO_VOICE
    voicestudio_model: str = DEFAULT_VOICESTUDIO_MODEL

    def to_json(self) -> dict[str, Any]:
        return {
            "version": _STATE_VERSION,
            "tts_provider": self.tts_provider,
            "voicestudio_voice": self.voicestudio_voice,
            "voicestudio_model": self.voicestudio_model,
        }


@dataclass(frozen=True)
class UtterancePlan:
    tts_provider: str
    elevenlabs_voice_id: str | None
    voicestudio_voice: str
    voicestudio_model: str
    voicestudio_base_url: str
    jarvis_locked: bool
    persist_state: PersistedState | None
    utterance_id: str | None


def default_provider_module_dir() -> str:
    return os.environ.get(
        "BIGGY_SMEDLEY_TTS_PROVIDER_DIR",
        os.path.join(
            os.environ.get("JARVIS_VOICE_RUNTIME_DIR", "/Users/rick/jarvis-pedal"),
            "biggy_tts",
        ),
    )


def normalize_provider(raw: object) -> str | None:
    value = str(raw or "").strip().lower()
    if value in ALLOWED_PROVIDERS:
        return value
    return None


def normalize_voicestudio_voice(raw: object) -> str:
    value = str(raw or "").strip()
    if value and _VOICESTUDIO_VOICE_RE.fullmatch(value):
        return value
    return DEFAULT_VOICESTUDIO_VOICE


def normalize_voicestudio_model(raw: object) -> str:
    value = str(raw or "").strip().lower()
    if value in ALLOWED_VOICESTUDIO_MODELS:
        return value
    env = str(os.environ.get("VOICESTUDIO_TTS_MODEL") or "").strip().lower()
    if env in ALLOWED_VOICESTUDIO_MODELS:
        return env
    return DEFAULT_VOICESTUDIO_MODEL


def default_state() -> PersistedState:
    return PersistedState()


def load_persisted_state(path: Path | None = None) -> PersistedState:
    target = path or _STATE_FILE
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_state()
    if not isinstance(raw, dict):
        return default_state()
    provider = normalize_provider(raw.get("tts_provider")) or DEFAULT_PROVIDER
    return PersistedState(
        tts_provider=provider,
        voicestudio_voice=normalize_voicestudio_voice(raw.get("voicestudio_voice")),
        voicestudio_model=normalize_voicestudio_model(raw.get("voicestudio_model")),
    )


def save_persisted_state(state: PersistedState, path: Path | None = None) -> None:
    target = path or _STATE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(f".{os.getpid()}.tmp")
    payload = json.dumps(state.to_json(), indent=2, sort_keys=True) + "\n"
    temp.write_text(payload, encoding="utf-8")
    os.replace(temp, target)


def resolve_voicestudio_base_url(raw: str | None = None) -> str:
    candidate = str(
        raw or os.environ.get("VOICESTUDIO_BASE_URL") or VOICESTUDIO_DEFAULT_BASE
    ).strip()
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http",):
        raise VoiceStudioError(
            "VOICESTUDIO_ENDPOINT_REJECTED",
            "VoiceStudio base URL must be http loopback only",
        )
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        raise VoiceStudioError(
            "VOICESTUDIO_ENDPOINT_REJECTED",
            "VoiceStudio base URL must be loopback (127.0.0.1 / localhost / ::1)",
        )
    port = parsed.port or 80
    if port != VOICESTUDIO_DEFAULT_PORT:
        raise VoiceStudioError(
            "VOICESTUDIO_ENDPOINT_REJECTED",
            f"VoiceStudio base URL must use port {VOICESTUDIO_DEFAULT_PORT}",
        )
    return f"http://{VOICESTUDIO_DEFAULT_HOST}:{VOICESTUDIO_DEFAULT_PORT}"


def local_http_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def plan_utterance(
    body: Mapping[str, Any],
    *,
    persisted: PersistedState,
    require_jarvis: bool,
) -> UtterancePlan:
    jarvis_locked = bool(require_jarvis)
    provider = normalize_provider(body.get("tts_provider"))
    persist: PersistedState | None = None

    if jarvis_locked:
        provider = PROVIDER_ELEVENLABS
    elif provider is None:
        provider = persisted.tts_provider
    elif bool(body.get("persist_tts_provider")):
        vs_voice = normalize_voicestudio_voice(
            body.get("voicestudio_voice") or persisted.voicestudio_voice
        )
        vs_model = normalize_voicestudio_model(
            body.get("voicestudio_model") or persisted.voicestudio_model
        )
        persist = PersistedState(
            tts_provider=provider,
            voicestudio_voice=vs_voice,
            voicestudio_model=vs_model,
        )

    voice_id = str(body.get("voice_id") or "").strip() or None
    if voice_id and not _ELEVEN_VOICE_ID_RE.fullmatch(voice_id):
        voice_id = None

    vs_voice = normalize_voicestudio_voice(
        body.get("voicestudio_voice") or persisted.voicestudio_voice
    )
    vs_model = normalize_voicestudio_model(
        body.get("voicestudio_model") or persisted.voicestudio_model
    )
    utterance_id = str(body.get("utterance_id") or "").strip() or None

    return UtterancePlan(
        tts_provider=provider,
        elevenlabs_voice_id=voice_id,
        voicestudio_voice=vs_voice,
        voicestudio_model=vs_model,
        voicestudio_base_url=resolve_voicestudio_base_url(),
        jarvis_locked=jarvis_locked,
        persist_state=persist,
        utterance_id=utterance_id,
    )


def chunk_text_for_voicestudio(
    text: str,
    *,
    max_chars: int = VOICESTUDIO_CHUNK_TARGET,
) -> list[str]:
    """Split text into ordered chunks with no omission or duplication."""
    clean = str(text or "")
    if not clean.strip():
        return []
    if max_chars <= 0 or max_chars > VOICESTUDIO_API_INPUT_MAX:
        raise VoiceStudioError("VOICESTUDIO_CHUNK_CONFIG", "invalid chunk size")
    if len(clean) <= max_chars:
        return [clean]

    chunks: list[str] = []
    remaining = clean
    while remaining:
        if len(remaining) <= max_chars:
            chunks.append(remaining)
            break
        window = remaining[: max_chars + 1]
        split_at = -1
        for sep in ("\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " "):
            idx = window.rfind(sep, 0, max_chars + 1)
            if idx > int(max_chars * 0.45):
                split_at = idx + len(sep)
                break
        if split_at <= 0:
            if len(remaining) > max_chars:
                raise VoiceStudioError(
                    "VOICESTUDIO_CHUNK_REFUSED",
                    "single token exceeds VoiceStudio input limit; cannot chunk safely",
                )
            split_at = len(remaining)
        piece = remaining[:split_at]
        if not piece:
            raise VoiceStudioError("VOICESTUDIO_CHUNK_REFUSED", "chunking stalled")
        chunks.append(piece)
        remaining = remaining[split_at:]

    reconstructed = "".join(chunks)
    if reconstructed != clean:
        raise VoiceStudioError("VOICESTUDIO_CHUNK_REFUSED", "chunk reconstruction mismatch")
    for piece in chunks:
        if len(piece) > VOICESTUDIO_API_INPUT_MAX:
            raise VoiceStudioError("VOICESTUDIO_CHUNK_REFUSED", "chunk exceeds API max")
    return chunks


def synthesize_voicestudio_wav_chunk(
    text: str,
    *,
    voice: str,
    model: str,
    base_url: str,
    opener: Callable | None = None,
) -> bytes:
    voice_norm = normalize_voicestudio_voice(voice)
    model_norm = normalize_voicestudio_model(model)
    clean = str(text or "")
    if not clean.strip():
        raise VoiceStudioError("VOICESTUDIO_EMPTY_TEXT", "text required")
    if len(clean) > VOICESTUDIO_API_INPUT_MAX:
        raise VoiceStudioError(
            "VOICESTUDIO_CHUNK_REFUSED",
            "text exceeds per-request API max; use chunk_text_for_voicestudio",
        )

    payload = json.dumps(
        {
            "model": model_norm,
            "input": clean,
            "voice": voice_norm,
            "response_format": "wav",
        }
    ).encode("utf-8")
    url = base_url.rstrip("/") + "/v1/audio/speech"
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _open_http(req, timeout=120, opener=opener) as resp:
            content_type = str(resp.headers.get("Content-Type") or "")
            body = resp.read()
    except urllib.error.HTTPError as exc:
        code = _map_voicestudio_http_error(exc)
        raise VoiceStudioError(code, code, http_status=exc.code) from exc
    except urllib.error.URLError as exc:
        raise VoiceStudioError(
            "VOICESTUDIO_UNAVAILABLE",
            "VoiceStudio local endpoint is not reachable",
        ) from exc

    if not body or len(body) < 200 or not content_type.lower().startswith("audio"):
        raise VoiceStudioError("VOICESTUDIO_SYNTHESIS_FAILED", "VoiceStudio synthesis failed")
    return body


def synthesize_voicestudio_wav_sequence(
    text: str,
    *,
    voice: str,
    model: str,
    base_url: str,
    opener: Callable | None = None,
    on_chunk: Callable[[int, int], None] | None = None,
) -> list[bytes]:
    chunks = chunk_text_for_voicestudio(text)
    out: list[bytes] = []
    total = len(chunks)
    for index, piece in enumerate(chunks):
        if on_chunk:
            on_chunk(index, total)
        out.append(
            synthesize_voicestudio_wav_chunk(
                piece,
                voice=voice,
                model=model,
                base_url=base_url,
                opener=opener,
            )
        )
    return out


def _open_http(req: urllib.request.Request, *, timeout: float, opener: Callable | None):
    if opener is None:
        return local_http_opener().open(req, timeout=timeout)
    if hasattr(opener, "open"):
        return opener.open(req, timeout=timeout)
    return opener(req, timeout=timeout)


def probe_voicestudio(base_url: str, *, opener: Callable | None = None) -> tuple[bool, str]:
    for path in ("/health", "/v1/models"):
        try:
            req = urllib.request.Request(base_url.rstrip("/") + path, method="GET")
            with _open_http(req, timeout=2.0, opener=opener) as resp:
                status = int(getattr(resp, "status", 200) or 200)
                if status == 503:
                    return False, "VOICESTUDIO_STARTING"
                if 200 <= status < 300:
                    return True, ""
        except urllib.error.HTTPError as exc:
            if exc.code == 503:
                return False, "VOICESTUDIO_STARTING"
        except Exception:
            continue
    return False, "VOICESTUDIO_UNAVAILABLE"


def _map_voicestudio_http_error(exc: urllib.error.HTTPError) -> str:
    if exc.code == 503:
        return "VOICESTUDIO_STARTING"
    if exc.code == 429:
        return "VOICESTUDIO_BUSY"
    if exc.code == 404:
        return "VOICESTUDIO_VOICE_NOT_FOUND"
    body = exc.read() if hasattr(exc, "read") else b""
    parsed = _safe_json(body)
    if isinstance(parsed, dict):
        err = parsed.get("error") or parsed.get("detail")
        if isinstance(err, dict):
            code = str(err.get("code") or "")
            if code == "model_not_available":
                return "VOICESTUDIO_MODEL_NOT_AVAILABLE"
            if code == "model_not_found":
                return "VOICESTUDIO_MODEL_NOT_FOUND"
    return "VOICESTUDIO_UNAVAILABLE"


def parse_speak_http_failure(status_code: int, body_text: str) -> str:
    """Extract typed /speak failure code from JSON or HTTP status."""
    try:
        payload = json.loads(body_text or "{}")
    except json.JSONDecodeError:
        payload = {}
    if isinstance(payload, dict):
        for key in ("error", "terminal_status"):
            code = str(payload.get(key) or "").strip()
            if code:
                return code
    if status_code == 503:
        return "VOICESTUDIO_UNAVAILABLE"
    return f"HTTP_{status_code}"


def format_smedley_room_tts_user_message(code: str) -> str:
    code = str(code or "SPEAK_FAILED").strip()
    if code.startswith("VOICESTUDIO_"):
        return (
            f"Smedley room TTS failed ({code}). VoiceStudio local provider only — "
            "ElevenLabs was not used."
        )
    return f"Smedley room TTS failed ({code})."


def typed_speak_error_from_stderr(stderr_text: str) -> str | None:
    for token in (
        "VOICESTUDIO_ENDPOINT_REJECTED",
        "VOICESTUDIO_UNAVAILABLE",
        "VOICESTUDIO_VOICE_NOT_FOUND",
        "VOICESTUDIO_MODEL_NOT_AVAILABLE",
        "VOICESTUDIO_MODEL_NOT_FOUND",
        "VOICESTUDIO_BUSY",
        "VOICESTUDIO_STARTING",
        "VOICESTUDIO_SYNTHESIS_FAILED",
        "VOICESTUDIO_CHUNK_REFUSED",
        "VOICESTUDIO_CANCELLED",
    ):
        if token in (stderr_text or ""):
            return token
    return None


def _safe_json(raw: bytes) -> MutableMapping[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeError):
        return {}
    return data if isinstance(data, dict) else {}
