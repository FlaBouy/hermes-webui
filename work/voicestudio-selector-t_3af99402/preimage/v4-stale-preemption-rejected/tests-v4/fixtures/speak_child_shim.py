"""Spawned by the real rag-api Popen in place of speak_on_smedley.py.

Loads the real candidate speak_on_smedley.py, replaces only the final speaker
sink and the network transport, then runs its real ``speak()``.  Every
synthesis request, playback and blocked network attempt is appended to
TEST_SPEAK_LOG as JSON lines.
"""
import email.message
import importlib.util
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import urllib.response
import wave

LOG = os.environ["TEST_SPEAK_LOG"]
CHILD = os.environ["TEST_CHILD_SCRIPT"]


def log(**event):
    event.setdefault("pid", os.getpid())
    event.setdefault("t", time.time())
    with open(LOG, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(event) + "\n")


def _Response(data, content_type="audio/wav"):
    headers = email.message.Message()
    headers["Content-Type"] = content_type
    headers["Content-Length"] = str(len(data))
    return urllib.response.addinfourl(io.BytesIO(data), headers, "http://test.invalid/", 200)


def _silent_wav(seconds=0.05, rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(b"\0\0" * int(seconds * rate))
    return buffer.getvalue()


WAV = _silent_wav()


def _transport(request, *_args, **_kwargs):
    url = getattr(request, "full_url", None) or str(request)
    body = getattr(request, "data", None)
    if url.startswith("https://api.elevenlabs.io/"):
        log(event="synth", provider="elevenlabs", url=url, text=json.loads(body)["text"])
        return _Response(b"ID3-test-not-audio", "audio/mpeg")
    if url == "http://127.0.0.1:3900/v1/audio/speech":
        payload = json.loads(body)
        log(
            event="synth",
            provider="voicestudio",
            url=url,
            voice=payload.get("voice"),
            model=payload.get("model"),
            response_format=payload.get("response_format"),
            text=payload.get("input"),
        )
        time.sleep(float(os.environ.get("TEST_SYNTH_SECONDS") or 0))
        mode = os.environ.get("TEST_VS_MODE") or "ok"
        if mode == "503":
            raise urllib.error.HTTPError(url, 503, "starting", {}, None)
        if mode == "refused":
            raise urllib.error.URLError(ConnectionRefusedError(61, "refused"))
        if mode == "not_wav":
            return _Response(b"<html>not audio</html>", "text/html")
        return _Response(WAV)
    log(event="blocked_network", url=url)
    raise urllib.error.URLError("network blocked in test")


urllib.request.urlopen = _transport
urllib.request.OpenerDirector.open = lambda self, request, *a, **k: _transport(request)

sys.path.insert(0, os.path.dirname(CHILD))
log(
    event="start",
    provider_env=os.environ.get("SPEAK_TTS_PROVIDER"),
    voicestudio_voice_env=os.environ.get("VOICESTUDIO_VOICE"),
    voice_id_env=os.environ.get("SPEAK_VOICE_ID"),
    text=sys.argv[1],
)
spec = importlib.util.spec_from_file_location("speak_on_smedley", CHILD)
child = importlib.util.module_from_spec(spec)
spec.loader.exec_module(child)


def _sink(path, volume, *, jarvis, sd_module=None):
    with open(path, "rb") as stream:
        data = stream.read()
    log(
        event="play_start",
        head=data[:4].decode("latin-1"),
        size=len(data),
        jarvis=bool(jarvis),
        path=path,
    )
    time.sleep(float(os.environ.get("TEST_PLAY_SECONDS") or 0))
    log(event="play_end")


child.play_routed_maybe_jarvis = _sink
try:
    child.speak(sys.argv[1])
except Exception as exc:  # the real __main__ lets this propagate (rc 1)
    log(event="child_error", error=type(exc).__name__, detail=str(exc)[:200])
    sys.exit(1)
log(event="exit")
