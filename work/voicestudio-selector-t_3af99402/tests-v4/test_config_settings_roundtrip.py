"""Real save_settings/load_settings of the candidate config.py in isolated state."""
import json
import os
import subprocess
import sys

from conftest import CANDIDATE, REPO

_DRIVER = r"""
import importlib.util, json, sys
sys.path.insert(0, sys.argv[1])
import api
spec = importlib.util.spec_from_file_location("api.config", sys.argv[2])
config = importlib.util.module_from_spec(spec)
sys.modules["api.config"] = config
spec.loader.exec_module(config)
out = {}
for step in json.loads(sys.argv[3]):
    if step["op"] == "save":
        saved = config.save_settings(step["body"])
        out.setdefault("saved", []).append({k: saved.get(k) for k in step["keys"]})
    else:
        loaded = config.load_settings()
        out.setdefault("loaded", []).append({k: loaded.get(k) for k in step["keys"]})
        out["persisted"] = sorted(config.persisted_speech_settings_keys())
print("RESULT " + json.dumps(out))
"""

KEYS = ["biggy_smedley_tts_provider", "biggy_voicestudio_voice", "tts_engine"]


def _run(tmp_path, steps):
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("HERMES_", "VOICESTUDIO_"))
    }
    env.update({
        "HOME": str(tmp_path / "home"),
        "HERMES_HOME": str(tmp_path / "hermes-home"),
        "HERMES_WEBUI_STATE_DIR": str(tmp_path / "webui-state"),
        "TMPDIR": str(tmp_path),
    })
    (tmp_path / "home").mkdir(exist_ok=True)
    proc = subprocess.run(
        [sys.executable, "-c", _DRIVER, str(REPO), str(CANDIDATE / "api" / "config.py"), json.dumps(steps)],
        capture_output=True, text=True, timeout=120, env=env, cwd=str(tmp_path),
    )
    line = [l for l in proc.stdout.splitlines() if l.startswith("RESULT ")]
    assert line, proc.stderr[-2000:]
    return json.loads(line[-1][7:])


def test_default_is_elevenlabs_and_not_persisted(tmp_path):
    out = _run(tmp_path, [{"op": "load", "keys": KEYS}])
    assert out["loaded"][0]["biggy_smedley_tts_provider"] == "elevenlabs"
    assert out["loaded"][0]["biggy_voicestudio_voice"] == "expr-voice-2-m"
    assert "biggy_smedley_tts_provider" not in out["persisted"]


def test_selection_persists_across_processes_and_partial_saves(tmp_path):
    out = _run(tmp_path, [
        {"op": "save", "keys": KEYS, "body": {"biggy_smedley_tts_provider": "voicestudio"}},
        {"op": "save", "keys": KEYS, "body": {"biggy_voicestudio_voice": "expr-voice-4-f"}},
        {"op": "save", "keys": KEYS, "body": {"tts_engine": "browser"}},
        {"op": "load", "keys": KEYS},
    ])
    assert out["saved"][0]["biggy_smedley_tts_provider"] == "voicestudio"
    assert out["loaded"][0] == {
        "biggy_smedley_tts_provider": "voicestudio",
        "biggy_voicestudio_voice": "expr-voice-4-f",
        "tts_engine": "browser",
    }
    reload = _run(tmp_path, [{"op": "load", "keys": KEYS}])
    assert reload["loaded"][0]["biggy_smedley_tts_provider"] == "voicestudio"
    assert reload["loaded"][0]["biggy_voicestudio_voice"] == "expr-voice-4-f"
    assert {"biggy_smedley_tts_provider", "biggy_voicestudio_voice"} <= set(reload["persisted"])


def test_invalid_values_are_rejected_and_previous_kept(tmp_path):
    out = _run(tmp_path, [
        {"op": "save", "keys": KEYS, "body": {"biggy_smedley_tts_provider": "voicestudio"}},
        {"op": "save", "keys": KEYS, "body": {
            "biggy_smedley_tts_provider": "cloud-tts",
            "biggy_voicestudio_voice": "austin-clone",
        }},
        {"op": "load", "keys": KEYS},
    ])
    assert out["saved"][1]["biggy_smedley_tts_provider"] == "voicestudio"
    assert out["loaded"][0]["biggy_smedley_tts_provider"] == "voicestudio"
    assert out["loaded"][0]["biggy_voicestudio_voice"] == "expr-voice-2-m"


def test_switching_back_to_elevenlabs_persists(tmp_path):
    _run(tmp_path, [{"op": "save", "keys": KEYS, "body": {"biggy_smedley_tts_provider": "voicestudio"}}])
    _run(tmp_path, [{"op": "save", "keys": KEYS, "body": {"biggy_smedley_tts_provider": "elevenlabs"}}])
    out = _run(tmp_path, [{"op": "load", "keys": KEYS}])
    assert out["loaded"][0]["biggy_smedley_tts_provider"] == "elevenlabs"
