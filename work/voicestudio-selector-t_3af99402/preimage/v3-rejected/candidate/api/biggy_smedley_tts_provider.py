"""Biggy Smedley room TTS provider selection (candidate v3)."""
from __future__ import annotations

import json
import os
import re
import uuid
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, MutableMapping

PROVIDER_ELEVENLABS = "elevenlabs"
PROVIDER_VOICESTUDIO = "voicestudio"
ALLOWED_PROVIDERS = frozenset({PROVIDER_ELEVENLABS, PROVIDER_VOICESTUDIO})
DEFAULT_PROVIDER = PROVIDER_ELEVENLABS

ALISTAR_VOICE_ID = "rvugSNzdY0NcpG2PKe4B"

VOICESTUDIO_DEFAULT_HOST = "127.0.0.1"
VOICESTUDIO_DEFAULT_PORT = 3900
VOICESTUDIO_DEFAULT_BASE = f"http://{VOICESTUDIO_DEFAULT_HOST}:{VOICESTUDIO_DEFAULT_PORT}"

DEFAULT_VOICESTUDIO_MODEL = "kittentts"
ALLOWED_VOICESTUDIO_MODELS = frozenset({"kittentts", "tts-1", "tts-1-hd", "gpt-4o-mini-tts"})
DEFAULT_VOICESTUDIO_VOICE = "expr-voice-2-m"
KNOWN_VOICESTUDIO_PRESETS = frozenset(
    f"expr-voice-{n}-{gender}" for n in range(2, 6) for gender in ("m", "f")
)

VOICESTUDIO_API_INPUT_MAX = 4096
VOICESTUDIO_CHUNK_TARGET = 4080

_STATE_VERSION = 3
_STATE_FILE = Path(
    os.environ.get(
        "BIGGY_SMEDLEY_TTS_PROVIDER_FILE",
        os.path.expanduser("~/.jarvis-ptt/biggy-smedley-tts-provider.json"),
    )
)

_ELEVEN_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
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
    voicestudio_base_url: str | None
    elevenlabs_locked: bool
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
    return value if value in ALLOWED_PROVIDERS else None


def is_elevenlabs_locked_route(body: Mapping[str, Any], *, require_jarvis: bool) -> bool:
    if require_jarvis or bool(body.get("require_jarvis_voice")):
        return True
    personality = str(body.get("personality") or body.get("assistant_personality") or "").strip().lower()
    if personality in {"argus", "jarvis", "smedley"}:
        return True
    voice_id = str(body.get("voice_id") or "").strip()
    if voice_id == ALISTAR_VOICE_ID:
        return True
    identity = str(body.get("assistant_identity") or "").strip().lower()
    if identity in {"jarvis", "argus"}:
        return True
    return False


def validate_voicestudio_voice(raw: object) -> str:
    value = str(raw or "").strip()
    if value in KNOWN_VOICESTUDIO_PRESETS:
        return value
    raise VoiceStudioError(
        "VOICESTUDIO_VOICE_INVALID",
        "VoiceStudio preset is not in the advertised KittenTTS preset list",
    )


def normalize_voicestudio_model(raw: object) -> str:
    value = str(raw or "").strip().lower()
    if value in ALLOWED_VOICESTUDIO_MODELS:
        return value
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
    voice = str(raw.get("voicestudio_voice") or DEFAULT_VOICESTUDIO_VOICE).strip()
    if voice not in KNOWN_VOICESTUDIO_PRESETS:
        voice = DEFAULT_VOICESTUDIO_VOICE
    return PersistedState(
        tts_provider=provider,
        voicestudio_voice=voice,
        voicestudio_model=normalize_voicestudio_model(raw.get("voicestudio_model")),
    )


def save_persisted_state(state: PersistedState, path: Path | None = None) -> None:
    target = path or _STATE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    payload = json.dumps(state.to_json(), indent=2, sort_keys=True) + "\n"
    temp.write_text(payload, encoding="utf-8")
    os.replace(temp, target)


def resolve_voicestudio_base_url(raw: str | None = None) -> str:
    candidate = str(
        raw or os.environ.get("VOICESTUDIO_BASE_URL") or VOICESTUDIO_DEFAULT_BASE
    ).strip()
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme != "http":
        raise VoiceStudioError(
            "VOICESTUDIO_ENDPOINT_REJECTED",
            "VoiceStudio base URL must be http loopback only",
        )
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        raise VoiceStudioError(
            "VOICESTUDIO_ENDPOINT_REJECTED",
            "VoiceStudio base URL must be loopback",
        )
    port = parsed.port or 80
    if port != VOICESTUDIO_DEFAULT_PORT:
        raise VoiceStudioError(
            "VOICESTUDIO_ENDPOINT_REJECTED",
            f"VoiceStudio base URL must use port {VOICESTUDIO_DEFAULT_PORT}",
        )
    return f"http://{VOICESTUDIO_DEFAULT_HOST}:{VOICESTUDIO_DEFAULT_PORT}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        raise VoiceStudioError("VOICESTUDIO_ENDPOINT_REJECTED", "redirect blocked for local TTS")


def local_http_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirect(),
    )


def validate_utterance_indices(
    utterance_index: object,
    utterance_total: object,
) -> tuple[int, int] | None:
    if utterance_index is None and utterance_total is None:
        return None
    try:
        index = int(utterance_index)
        total = int(utterance_total)
    except (TypeError, ValueError):
        raise VoiceStudioError("VOICESTUDIO_UTTERANCE_INVALID", "utterance indices invalid")
    if total <= 0 or index < 0 or index >= total:
        raise VoiceStudioError("VOICESTUDIO_UTTERANCE_INVALID", "utterance indices out of range")
    return index, total


def plan_utterance(
    body: Mapping[str, Any],
    *,
    persisted: PersistedState,
    require_jarvis: bool,
) -> UtterancePlan:
    elevenlabs_locked = is_elevenlabs_locked_route(body, require_jarvis=require_jarvis)
    provider = normalize_provider(body.get("tts_provider"))
    persist: PersistedState | None = None

    if elevenlabs_locked:
        provider = PROVIDER_ELEVENLABS
    elif provider is None:
        provider = persisted.tts_provider
    elif bool(body.get("persist_tts_provider")):
        vs_voice = validate_voicestudio_voice(
            body.get("voicestudio_voice") or persisted.voicestudio_voice
        )
        persist = PersistedState(
            tts_provider=provider,
            voicestudio_voice=vs_voice,
            voicestudio_model=normalize_voicestudio_model(
                body.get("voicestudio_model") or persisted.voicestudio_model
            ),
        )

    voice_id = str(body.get("voice_id") or "").strip() or None
    if voice_id and not _ELEVEN_VOICE_ID_RE.fullmatch(voice_id):
        voice_id = None

    vs_voice = DEFAULT_VOICESTUDIO_VOICE
    vs_model = DEFAULT_VOICESTUDIO_MODEL
    vs_base: str | None = None
    if provider == PROVIDER_VOICESTUDIO:
        vs_voice = validate_voicestudio_voice(
            body.get("voicestudio_voice") or persisted.voicestudio_voice
        )
        vs_model = normalize_voicestudio_model(
            body.get("voicestudio_model") or persisted.voicestudio_model
        )
        vs_base = resolve_voicestudio_base_url()

    utterance_id = str(body.get("utterance_id") or "").strip() or None
    return UtterancePlan(
        tts_provider=provider,
        elevenlabs_voice_id=voice_id,
        voicestudio_voice=vs_voice,
        voicestudio_model=vs_model,
        voicestudio_base_url=vs_base,
        elevenlabs_locked=elevenlabs_locked,
        persist_state=persist,
        utterance_id=utterance_id,
    )


def chunk_text_for_voicestudio(
    text: str,
    *,
    max_chars: int = VOICESTUDIO_CHUNK_TARGET,
) -> list[str]:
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
                    "single token exceeds VoiceStudio input limit",
                )
            split_at = len(remaining)
        piece = remaining[:split_at]
        if not piece:
            raise VoiceStudioError("VOICESTUDIO_CHUNK_REFUSED", "chunking stalled")
        chunks.append(piece)
        remaining = remaining[split_at:]

    if "".join(chunks) != clean:
        raise VoiceStudioError("VOICESTUDIO_CHUNK_REFUSED", "chunk reconstruction mismatch")
    return chunks


def _open_http(req: urllib.request.Request, *, timeout: float, opener: Callable | None):
    if opener is None:
        return local_http_opener().open(req, timeout=timeout)
    if hasattr(opener, "open"):
        return opener.open(req, timeout=timeout)
    return opener(req, timeout=timeout)


def synthesize_voicestudio_wav_chunk(
    text: str,
    *,
    voice: str,
    model: str,
    base_url: str,
    opener: Callable | None = None,
) -> bytes:
    voice_norm = validate_voicestudio_voice(voice)
    model_norm = normalize_voicestudio_model(model)
    clean = str(text or "")
    if not clean.strip():
        raise VoiceStudioError("VOICESTUDIO_EMPTY_TEXT", "text required")
    if len(clean) > VOICESTUDIO_API_INPUT_MAX:
        raise VoiceStudioError("VOICESTUDIO_CHUNK_REFUSED", "per-request text too large")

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
    except VoiceStudioError:
        raise
    except urllib.error.HTTPError as exc:
        raise VoiceStudioError(_map_voicestudio_http_error(exc), _map_voicestudio_http_error(exc)) from exc
    except urllib.error.URLError as exc:
        raise VoiceStudioError("VOICESTUDIO_UNAVAILABLE", "local endpoint unreachable") from exc

    if not body or len(body) < 200 or not content_type.lower().startswith("audio"):
        raise VoiceStudioError("VOICESTUDIO_SYNTHESIS_FAILED", "synthesis failed")
    return body


def iter_voicestudio_synth_play_chunks(
    text: str,
    *,
    voice: str,
    model: str,
    base_url: str,
    should_cancel: Callable[[], bool],
    opener: Callable | None = None,
) -> Iterator[tuple[int, int, bytes]]:
    """Yield (index, total, wav) — synthesize one bounded chunk before returning it."""
    pieces = chunk_text_for_voicestudio(text)
    total = len(pieces)
    for index, piece in enumerate(pieces):
        if should_cancel():
            raise VoiceStudioError("VOICESTUDIO_CANCELLED", "cancelled")
        wav = synthesize_voicestudio_wav_chunk(
            piece,
            voice=voice,
            model=model,
            base_url=base_url,
            opener=opener,
        )
        yield index, total, wav


def parse_speak_http_failure(status_code: int, body_text: str) -> str:
    try:
        payload = json.loads(body_text or "{}")
    except json.JSONDecodeError:
        payload = {}
    if isinstance(payload, dict):
        for key in ("error", "terminal_status"):
            code = str(payload.get(key) or "").strip()
            if code:
                return code
    return f"HTTP_{status_code}"


def format_smedley_room_tts_user_message(code: str) -> str:
    code = str(code or "SPEAK_FAILED").strip()
    if code.startswith("VOICESTUDIO_"):
        return (
            f"Smedley room TTS failed ({code}). VoiceStudio local only — "
            "ElevenLabs was not used."
        )
    return f"Smedley room TTS failed ({code})."


def typed_speak_error_from_stderr(stderr_text: str) -> str | None:
    for token in (
        "VOICESTUDIO_ENDPOINT_REJECTED",
        "VOICESTUDIO_UNAVAILABLE",
        "VOICESTUDIO_CANCELLED",
        "VOICESTUDIO_VOICE_INVALID",
        "VOICESTUDIO_UTTERANCE_INVALID",
        "VOICESTUDIO_UTTERANCE_PROVIDER_MISMATCH",
        "VOICESTUDIO_BUSY",
        "VOICESTUDIO_SYNTHESIS_FAILED",
        "VOICESTUDIO_CHUNK_REFUSED",
    ):
        if token in (stderr_text or ""):
            return token
    return None


def _map_voicestudio_http_error(exc: urllib.error.HTTPError) -> str:
    if exc.code == 503:
        return "VOICESTUDIO_STARTING"
    if exc.code == 429:
        return "VOICESTUDIO_BUSY"
    if exc.code == 404:
        return "VOICESTUDIO_VOICE_NOT_FOUND"
    return "VOICESTUDIO_UNAVAILABLE"
