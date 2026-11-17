"""Candidate tests — VoiceStudio selector (no synthesis/audio)."""
from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "candidate" / "api"


def _load(name: str):
    if str(API_DIR) not in sys.path:
        sys.path.insert(0, str(API_DIR))
    import importlib

    return importlib.import_module(name)


@pytest.fixture()
def provider():
    return _load("biggy_smedley_tts_provider")


@pytest.fixture()
def queue():
    return _load("biggy_smedley_speak_queue")


def test_default_provider_and_voice(provider):
    assert provider.DEFAULT_PROVIDER == "elevenlabs"
    assert provider.DEFAULT_VOICESTUDIO_VOICE == "expr-voice-2-m"
    assert provider.DEFAULT_VOICESTUDIO_MODEL == "kittentts"


def test_persist_selection(provider, tmp_path):
    path = tmp_path / "state.json"
    provider.save_persisted_state(
        provider.PersistedState(
            tts_provider=provider.PROVIDER_VOICESTUDIO,
            voicestudio_voice="expr-voice-3-f",
            voicestudio_model="kittentts",
        ),
        path,
    )
    loaded = provider.load_persisted_state(path)
    assert loaded.tts_provider == provider.PROVIDER_VOICESTUDIO
    assert loaded.voicestudio_voice == "expr-voice-3-f"
    assert loaded.voicestudio_model == "kittentts"


def test_chunk_reconstruction_over_4096(provider):
    text = ("Sentence one. " * 300) + "Unicode — café résumé naïve. " + ("End bit. " * 50)
    assert len(text) > 4096
    chunks = provider.chunk_text_for_voicestudio(text)
    assert "".join(chunks) == text
    assert all(len(c) <= provider.VOICESTUDIO_CHUNK_TARGET for c in chunks)
    assert all(len(c) <= provider.VOICESTUDIO_API_INPUT_MAX for c in chunks)


def test_chunk_refuses_oversized_token(provider):
    token = "x" * 5000
    with pytest.raises(provider.VoiceStudioError) as exc:
        provider.chunk_text_for_voicestudio(token)
    assert exc.value.code == "VOICESTUDIO_CHUNK_REFUSED"


def test_loopback_url_rejects_external(provider):
    with pytest.raises(provider.VoiceStudioError) as exc:
        provider.resolve_voicestudio_base_url("http://192.168.1.50:3900")
    assert exc.value.code == "VOICESTUDIO_ENDPOINT_REJECTED"


def test_loopback_url_normalizes_local(provider):
    url = provider.resolve_voicestudio_base_url("http://127.0.0.1:3900")
    assert url == "http://127.0.0.1:3900"


def test_jarvis_forces_elevenlabs(provider):
    plan = provider.plan_utterance(
        {"tts_provider": "voicestudio"},
        persisted=provider.PersistedState(tts_provider=provider.PROVIDER_VOICESTUDIO),
        require_jarvis=True,
    )
    assert plan.tts_provider == provider.PROVIDER_ELEVENLABS


def test_elevenlabs_plan_skips_voicestudio_url_resolution(provider, monkeypatch):
    def boom():
        raise AssertionError("resolve should not run for elevenlabs")

    monkeypatch.setattr(provider, "resolve_voicestudio_base_url", boom)
    plan = provider.plan_utterance(
        {"tts_provider": "elevenlabs"},
        persisted=provider.default_state(),
        require_jarvis=False,
    )
    assert plan.voicestudio_base_url is None


def test_invalid_preset_rejected(provider):
    with pytest.raises(provider.VoiceStudioError):
        provider.validate_voicestudio_voice("Jasper")


def test_utterance_snapshot_uses_body_provider(provider):
    plan = provider.plan_utterance(
        {"tts_provider": "voicestudio", "voicestudio_voice": "expr-voice-2-m"},
        persisted=provider.PersistedState(tts_provider=provider.PROVIDER_ELEVENLABS),
        require_jarvis=False,
    )
    assert plan.tts_provider == provider.PROVIDER_VOICESTUDIO
    assert plan.voicestudio_voice == "expr-voice-2-m"


def test_voicestudio_unavailable_no_fallback(provider):
    def opener(_req, timeout=0):
        raise urllib.error.URLError("refused")

    with pytest.raises(provider.VoiceStudioError) as exc:
        provider.synthesize_voicestudio_wav_chunk(
            "hello",
            voice="expr-voice-2-m",
            model="tts-1",
            base_url="http://127.0.0.1:3900",
            opener=opener,
        )
    assert exc.value.code == "VOICESTUDIO_UNAVAILABLE"


def test_http_failure_parser(provider):
    body = json.dumps({"error": "VOICESTUDIO_BUSY", "fallback_used": False})
    assert provider.parse_speak_http_failure(503, body) == "VOICESTUDIO_BUSY"
    msg = provider.format_smedley_room_tts_user_message("VOICESTUDIO_BUSY")
    assert "ElevenLabs was not used" in msg


def test_cancel_generation_bumps(queue):
    gen0 = queue.cancel_generation()
    gen1 = queue.bump_cancel_generation()
    assert gen1 == gen0 + 1
    assert queue.generation_stale(gen0)


def test_provider_module_dir_default(provider):
    path = provider.default_provider_module_dir()
    assert "jarvis-pedal" in path
    assert path.endswith("biggy_tts")
