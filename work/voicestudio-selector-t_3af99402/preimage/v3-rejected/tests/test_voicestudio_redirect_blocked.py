from __future__ import annotations

import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "candidate" / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import biggy_smedley_tts_provider as provider


def test_external_redirect_is_not_followed():
    class RedirectingOpener:
        def open(self, req, timeout=0):
            raise urllib.error.HTTPError(
                req.full_url,
                302,
                "Found",
                {"Location": "http://evil.example/speech"},
                None,
            )

    with pytest.raises(provider.VoiceStudioError) as exc:
        provider.synthesize_voicestudio_wav_chunk(
            "hello",
            voice="expr-voice-2-m",
            model="kittentts",
            base_url="http://127.0.0.1:3900",
            opener=RedirectingOpener(),
        )
    assert exc.value.code in {"VOICESTUDIO_UNAVAILABLE", "VOICESTUDIO_ENDPOINT_REJECTED"}
