"""Smedley room speech provider routing and VoiceStudio local synthesis.

Shared by smedley-rag-api.py (request routing) and speak_on_smedley.py
(synthesis/playback child).  ElevenLabs stays the default for every caller
that does not explicitly request VoiceStudio; nothing here falls back to it.
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Iterator, Mapping, Sequence

PROVIDER_ELEVENLABS = "elevenlabs"
PROVIDER_VOICESTUDIO = "voicestudio"

AUSTIN_VOICE_ID = "Bj9UqZbhQsanLzgalpEG"
ALISTAR_VOICE_ID = "rvugSNzdY0NcpG2PKe4B"
_ELEVENLABS_LOCKED_IDENTITIES = frozenset({"jarvis", "argus", "smedley"})

VOICESTUDIO_URL = "http://127.0.0.1:3900"
_VOICESTUDIO_PORT = 3900
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
VOICESTUDIO_DEFAULT_MODEL = "kittentts"
VOICESTUDIO_DEFAULT_VOICE = "expr-voice-2-m"
VOICESTUDIO_PRESETS = tuple(
    f"expr-voice-{number}-{gender}" for number in range(2, 6) for gender in ("m", "f")
)
_MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

VOICESTUDIO_INPUT_MAX = 4096
FIRST_CHUNK_MAX = 400
NEXT_CHUNK_MAX = 1200
_MAX_WAV_BYTES = 64 * 1024 * 1024

_SENTENCE_END = re.compile(r"[.!?][\"')\]]*\s+")
_CLAUSE_END = re.compile(r"[;:,]\s+")
_WHITESPACE = re.compile(r"\s+")


class SpeechProviderError(RuntimeError):
    def __init__(self, code: str, http_status: int = 503) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class SpeakRoute:
    provider: str
    voicestudio_voice: str | None = None


def validate_voicestudio_voice(raw: object) -> str:
    # VoiceStudio silently substitutes a default for unknown names, so only
    # the presets advertised by the installed KittenTTS engine are accepted.
    value = str(raw or "").strip()
    if value not in VOICESTUDIO_PRESETS:
        raise SpeechProviderError("VOICESTUDIO_VOICE_INVALID", 400)
    return value


def resolve_speak_route(
    body: Mapping[str, object],
    *,
    voice_id: str | None,
    identity: str,
    require_jarvis: bool,
) -> SpeakRoute:
    requested = str(body.get("tts_provider") or "").strip().lower()
    if requested in ("", PROVIDER_ELEVENLABS):
        return SpeakRoute(PROVIDER_ELEVENLABS)
    if requested != PROVIDER_VOICESTUDIO:
        raise SpeechProviderError("TTS_PROVIDER_INVALID", 400)
    if (
        require_jarvis
        or identity in _ELEVENLABS_LOCKED_IDENTITIES
        or (voice_id and voice_id != AUSTIN_VOICE_ID)
    ):
        raise SpeechProviderError("VOICESTUDIO_ROUTE_CONFLICT", 409)
    voice = validate_voicestudio_voice(
        body.get("voicestudio_voice") or VOICESTUDIO_DEFAULT_VOICE
    )
    return SpeakRoute(PROVIDER_VOICESTUDIO, voice)


def voicestudio_model(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    value = str(env.get("VOICESTUDIO_TTS_MODEL") or VOICESTUDIO_DEFAULT_MODEL).strip().lower()
    if not _MODEL_RE.fullmatch(value):
        raise SpeechProviderError("VOICESTUDIO_MODEL_INVALID")
    return value


def voicestudio_base_url(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    raw = str(env.get("VOICESTUDIO_BASE_URL") or VOICESTUDIO_URL).strip()
    try:
        parsed = urllib.parse.urlsplit(raw)
        port = parsed.port or 80
    except ValueError:
        raise SpeechProviderError("VOICESTUDIO_ENDPOINT_REJECTED") from None
    if (
        parsed.scheme != "http"
        or (parsed.hostname or "").lower() not in _LOOPBACK_HOSTS
        or port != _VOICESTUDIO_PORT
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise SpeechProviderError("VOICESTUDIO_ENDPOINT_REJECTED")
    return VOICESTUDIO_URL


class _RejectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        raise SpeechProviderError("VOICESTUDIO_ENDPOINT_REJECTED")


def local_http_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _RejectRedirect())


def _split_point(text: str, start: int, end: int) -> int:
    window = text[start:end]
    floor = int(len(window) * 0.4)
    for pattern in (_SENTENCE_END, _CLAUSE_END, _WHITESPACE):
        cut = 0
        for match in pattern.finditer(window):
            if match.end() > floor:
                cut = match.end()
        if cut:
            return start + cut
    return end


def chunk_speech_text(
    text: str,
    *,
    first_max: int = FIRST_CHUNK_MAX,
    next_max: int = NEXT_CHUNK_MAX,
) -> list[str]:
    """Split into ordered chunks whose concatenation is exactly ``text``.

    The first chunk is kept short so playback can begin while the rest is
    still being synthesized.
    """
    text = str(text or "")
    if not text.strip():
        return []
    if not (0 < first_max <= VOICESTUDIO_INPUT_MAX and 0 < next_max <= VOICESTUDIO_INPUT_MAX):
        raise SpeechProviderError("VOICESTUDIO_CHUNK_REFUSED")
    chunks: list[str] = []
    start = 0
    while start < len(text):
        limit = first_max if not chunks else next_max
        if len(text) - start <= limit:
            chunks.append(text[start:])
            break
        cut = _split_point(text, start, start + limit)
        chunks.append(text[start:cut])
        start = cut
    if "".join(chunks) != text:
        raise SpeechProviderError("VOICESTUDIO_CHUNK_REFUSED")
    return chunks


def _http_error_code(status: int) -> str:
    if status == 503:
        return "VOICESTUDIO_STARTING"
    if status == 429:
        return "VOICESTUDIO_BUSY"
    if status in (400, 404, 422):
        return "VOICESTUDIO_REQUEST_REJECTED"
    return "VOICESTUDIO_UNAVAILABLE"


def synthesize_wav(
    text: str,
    *,
    voice: str,
    model: str,
    base_url: str,
    opener: urllib.request.OpenerDirector | None = None,
    timeout: float = 120,
) -> bytes:
    if len(text) > VOICESTUDIO_INPUT_MAX:
        raise SpeechProviderError("VOICESTUDIO_CHUNK_REFUSED")
    payload = json.dumps(
        {"model": model, "input": text, "voice": voice, "response_format": "wav"}
    ).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/audio/speech",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "audio/wav"},
        method="POST",
    )
    try:
        with (opener or local_http_opener()).open(request, timeout=timeout) as response:
            audio = response.read(_MAX_WAV_BYTES + 1)
    except SpeechProviderError:
        raise
    except urllib.error.HTTPError as exc:
        raise SpeechProviderError(_http_error_code(exc.code)) from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise SpeechProviderError("VOICESTUDIO_TIMEOUT") from None
        raise SpeechProviderError("VOICESTUDIO_UNAVAILABLE") from None
    except TimeoutError:
        raise SpeechProviderError("VOICESTUDIO_TIMEOUT") from None
    except OSError:
        raise SpeechProviderError("VOICESTUDIO_UNAVAILABLE") from None
    if len(audio) > _MAX_WAV_BYTES or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise SpeechProviderError("VOICESTUDIO_SYNTHESIS_FAILED")
    return audio


_DONE = object()


def iter_synthesized_chunks(
    chunks: Sequence[str],
    synthesize: Callable[[str], bytes],
) -> Iterator[tuple[int, bytes]]:
    """Yield ``(index, audio)`` in order, synthesizing ahead of playback.

    Each chunk is a complete buffered WAV; it is not audio streaming. While one
    chunk plays, one finished WAV may wait in the handoff queue and the worker
    may be synthesizing another, so up to two chunks run ahead of playback.
    """
    handoff: queue.Queue = queue.Queue(maxsize=1)
    abandoned = threading.Event()

    def deliver(item) -> bool:
        while not abandoned.is_set():
            try:
                handoff.put(item, timeout=0.2)
                return True
            except queue.Full:
                continue
        return False

    def produce() -> None:
        try:
            for index, piece in enumerate(chunks):
                if abandoned.is_set():
                    return
                if not piece.strip():
                    continue
                if not deliver((index, synthesize(piece))):
                    return
        except BaseException as exc:  # re-raised by the consumer, in order
            deliver(exc)
            return
        deliver(_DONE)

    worker = threading.Thread(target=produce, name="voicestudio-synth", daemon=True)
    worker.start()
    try:
        while True:
            item = handoff.get()
            if item is _DONE:
                return
            if isinstance(item, BaseException):
                raise item
            yield item
    finally:
        abandoned.set()
