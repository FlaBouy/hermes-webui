"""Utterance provider binding via candidate speak_queue module."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "candidate" / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from biggy_smedley_speak_queue import (  # noqa: E402
    bind_utterance_provider,
    bump_cancel_generation,
    release_utterance_provider,
)


def test_utterance_provider_mismatch():
    assert bind_utterance_provider("u1", "voicestudio") is None
    assert bind_utterance_provider("u1", "voicestudio") is None
    assert bind_utterance_provider("u1", "elevenlabs") == "VOICESTUDIO_UTTERANCE_PROVIDER_MISMATCH"


def test_stop_clears_utterance_binding():
    bind_utterance_provider("u2", "voicestudio")
    bump_cancel_generation()
    assert bind_utterance_provider("u2", "elevenlabs") is None
    release_utterance_provider("u2")
