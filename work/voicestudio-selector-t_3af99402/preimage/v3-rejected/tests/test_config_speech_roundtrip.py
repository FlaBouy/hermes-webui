"""Settings speech keys persist through candidate config validation."""
from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "candidate" / "api" / "config.py"


def _load_config():
    spec = importlib.util.spec_from_file_location("candidate_config", CONFIG_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_biggy_speech_keys_in_schema():
    cfg = _load_config()
    assert "biggy_smedley_tts_provider" in cfg._SETTINGS_SPEECH_KEYS
    assert "biggy_voicestudio_voice" in cfg._SETTINGS_SPEECH_KEYS
    assert cfg._SETTINGS_DEFAULTS["biggy_smedley_tts_provider"] == "elevenlabs"


def test_invalid_voicestudio_voice_rejected_in_settings_merge():
    cfg = _load_config()
    current = dict(cfg._SETTINGS_DEFAULTS)
    persisted = set(cfg._SETTINGS_SPEECH_KEYS)
    incoming = {
        "biggy_smedley_tts_provider": "voicestudio",
        "biggy_voicestudio_voice": "Jasper",
    }
    for k, v in incoming.items():
        if k not in cfg._SETTINGS_SPEECH_KEYS:
            continue
        # mirror validation branch
        if k == "biggy_smedley_tts_provider":
            v = str(v).strip().lower()
            if v not in cfg._BIGGY_SMEDLEY_TTS_PROVIDER_VALUES:
                continue
        if k == "biggy_voicestudio_voice":
            v = str(v).strip()
            if not cfg._BIGGY_VOICESTUDIO_VOICE_RE.match(v):
                continue
        current[k] = v
    assert current["biggy_smedley_tts_provider"] == "voicestudio"
    assert current["biggy_voicestudio_voice"] == "expr-voice-2-m"
