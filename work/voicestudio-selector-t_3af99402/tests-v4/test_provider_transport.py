"""VoiceStudio transport isolation against real loopback HTTP servers."""
import importlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import CANDIDATE


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.syspath_prepend(str(CANDIDATE / "api"))  # v3 layout
    monkeypatch.syspath_prepend(str(CANDIDATE / "bin"))
    sys.modules.pop("biggy_smedley_tts_provider", None)
    module = importlib.import_module("biggy_smedley_tts_provider")
    yield module
    sys.modules.pop("biggy_smedley_tts_provider", None)


def _serve(handler_body):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
            # Closing with an unread request body sends RST, which the client
            # can see as a connection reset before it reads the reply.
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            handler_body(self)

        def do_GET(self):
            hits.append(self.path)
            handler_body(self)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, hits


def test_redirect_is_not_followed(provider):
    target, target_hits = _serve(lambda h: (h.send_response(200), h.end_headers()))
    port = target.server_address[1]

    def redirect(h):
        h.send_response(302)
        h.send_header("Location", f"http://127.0.0.1:{port}/elsewhere")
        h.end_headers()

    origin, origin_hits = _serve(redirect)
    try:
        with pytest.raises(provider.SpeechProviderError) as err:
            provider.synthesize_wav(
                "hi", voice="expr-voice-2-m", model="kittentts",
                base_url=f"http://127.0.0.1:{origin.server_address[1]}",
            )
        assert err.value.code == "VOICESTUDIO_ENDPOINT_REJECTED"
        assert origin_hits == ["/v1/audio/speech"] and target_hits == []
    finally:
        origin.shutdown(); target.shutdown()


def test_environment_proxy_is_never_used(provider, monkeypatch):
    proxy, proxy_hits = _serve(lambda h: (h.send_response(502), h.end_headers()))
    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 28

    def ok(h):
        h.send_response(200)
        h.send_header("Content-Type", "audio/wav")
        h.end_headers()
        h.wfile.write(wav)

    origin, origin_hits = _serve(ok)
    proxy_url = f"http://127.0.0.1:{proxy.server_address[1]}"
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, proxy_url)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    try:
        audio = provider.synthesize_wav(
            "hi", voice="expr-voice-2-m", model="kittentts",
            base_url=f"http://127.0.0.1:{origin.server_address[1]}",
        )
        assert audio == wav and origin_hits == ["/v1/audio/speech"] and proxy_hits == []
    finally:
        origin.shutdown(); proxy.shutdown()


@pytest.mark.parametrize("url", [
    "http://192.168.0.15:3900", "http://127.0.0.1:3901", "https://127.0.0.1:3900",
    "http://user@127.0.0.1:3900", "http://127.0.0.1:3900/v1",
])
def test_only_loopback_3900_is_accepted(provider, url):
    with pytest.raises(provider.SpeechProviderError) as err:
        provider.voicestudio_base_url({"VOICESTUDIO_BASE_URL": url})
    assert err.value.code == "VOICESTUDIO_ENDPOINT_REJECTED"


def test_first_chunk_bounded_and_text_preserved(provider):
    text = " ".join(f"Sentence {n} of a long answer for chunk checks." for n in range(200))
    chunks = provider.chunk_speech_text(text)
    assert "".join(chunks) == text
    assert 200 <= len(chunks[0]) <= 500
    assert all(len(c) <= provider.VOICESTUDIO_INPUT_MAX for c in chunks)
