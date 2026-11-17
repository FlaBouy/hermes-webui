"""Prove v2 allowed VoiceStudio on Argus personality; v3 locks ElevenLabs."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V2_PATH = ROOT / "preimage" / "v2-rejected" / "api" / "biggy_smedley_tts_provider.py"
V3_DIR = ROOT / "candidate" / "api"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_v2_fixture_would_route_argus_to_voicestudio_when_selected():
    v2 = _load(V2_PATH, "v2_provider")
    plan = v2.plan_utterance(
        {"tts_provider": "voicestudio", "personality": "argus"},
        persisted=v2.default_state(),
        require_jarvis=False,
    )
    assert plan.tts_provider == v2.PROVIDER_VOICESTUDIO


def test_v3_candidate_locks_argus_to_elevenlabs():
    if str(V3_DIR) not in sys.path:
        sys.path.insert(0, str(V3_DIR))
    import biggy_smedley_tts_provider as v3

    plan = v3.plan_utterance(
        {"tts_provider": "voicestudio", "personality": "argus"},
        persisted=v3.PersistedState(tts_provider=v3.PROVIDER_VOICESTUDIO),
        require_jarvis=False,
    )
    assert plan.tts_provider == v3.PROVIDER_ELEVENLABS
    assert plan.elevenlabs_locked is True
