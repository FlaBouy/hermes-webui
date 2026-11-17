"""Browser speech path through real index/workspace/ui/boot/brand code (Node vm)."""
import json
import re
import shutil
import subprocess

import pytest

from conftest import ALISTAR, AUSTIN, CANDIDATE, FIXTURES, REPO
from test_config_settings_roundtrip import KEYS, _run as run_config

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node unavailable")
SPEAK = "/api/extensions/biggy-brand/sidecar/speak"
VS_STORAGE = {
    "hermes-biggy-smedley-tts-provider": "voicestudio",
    "hermes-biggy-voicestudio-voice": "expr-voice-3-f",
}


def vm(scenario, **payload):
    proc = subprocess.run(
        [NODE, str(FIXTURES / "run_brand_speech_vm.mjs"), scenario, str(CANDIDATE), str(REPO), json.dumps(payload)],
        capture_output=True, text=True, timeout=60,
    )
    line = [l for l in proc.stdout.splitlines() if l.startswith("RESULT ")]
    assert line, proc.stderr[-2000:]
    out = json.loads(line[-1][7:])
    assert "fixture_error" not in out, out["fixture_error"]
    return out


def _transport_ok(req):
    assert req["path"] == SPEAK and req["method"] == "POST"
    assert req["headers"]["x-hermes-csrf-token"] == "tok-test"
    assert req["headers"]["content-type"] == "application/json"
    assert req["credentials"] == "include"


def test_default_request_is_production_elevenlabs_shape():
    out = vm("default_body")
    [req] = out["speak"]
    _transport_ok(req)
    body = dict(req["body"])
    assert re.fullmatch(r"[A-Za-z0-9_-]{8,64}", body.pop("speech_ticket"))
    assert body == {"text": "Hello Rick.", "wait": True}
    assert 190000 in out["longTimers"]
    assert out["toasts"] == []


def test_voicestudio_selection_changes_only_provider_fields():
    out = vm("voicestudio_body", localStorage=VS_STORAGE)
    [req] = out["speak"]
    _transport_ok(req)
    body = req["body"]
    assert (body["tts_provider"], body["voicestudio_voice"]) == ("voicestudio", "expr-voice-3-f")
    assert "voice_id" not in body


def test_argus_and_alistar_stay_on_elevenlabs_when_voicestudio_selected():
    out = vm("identity_locks", localStorage=VS_STORAGE)
    argus, alistar, austin = [r["body"] for r in out["speak"]]
    assert "tts_provider" not in argus
    assert "tts_provider" not in alistar and alistar["voice_id"] == ALISTAR
    assert austin["tts_provider"] == "voicestudio" and "voice_id" not in austin


@pytest.mark.parametrize("code", ["VOICESTUDIO_HELPER_UNAVAILABLE", "VOICESTUDIO_UNAVAILABLE"])
def test_voicestudio_error_is_visible_and_stops_without_fallback(code):
    out = vm("error_then_no_more_chunks", localStorage=VS_STORAGE, code=code)
    assert out["result"] is False
    assert len(out["speak"]) == 1, "no further chunks and no ElevenLabs retry"
    assert out["speak"][0]["body"]["tts_provider"] == "voicestudio"
    [toast] = out["toasts"]
    assert code in toast["message"] and "ElevenLabs was not used" in toast["message"]
    assert toast["level"] == "error"


def test_network_loss_is_visible_and_not_retried():
    out = vm("network_error", localStorage=VS_STORAGE)
    assert len(out["speak"]) == 1
    [toast] = out["toasts"]
    assert "VoiceStudio" in toast["message"]


def test_cancelled_by_stop_is_silent():
    assert vm("cancelled_is_silent", localStorage=VS_STORAGE)["toasts"] == []


def test_elevenlabs_failures_keep_production_silence():
    out = vm("elevenlabs_error_stays_silent")
    assert len(out["speak"]) == 1 and out["toasts"] == []


def test_old_server_without_provider_confirmation_is_refused():
    out = vm("unconfirmed_provider", localStorage=VS_STORAGE)
    assert len(out["speak"]) == 1
    assert "SPEECH_PROVIDER_UNCONFIRMED" in out["toasts"][0]["message"]


@pytest.mark.parametrize("vs", [False, True])
def test_long_text_is_complete_ordered_and_one_request_at_a_time(vs):
    out = vm("ordered_chunks", localStorage=VS_STORAGE if vs else {}, vs=vs)
    texts = [r["body"]["text"] for r in out["speak"]]
    assert len(texts) >= 3
    assert " ".join(texts) == out["text"]
    assert set(out["inFlightCounts"]) == {1}
    assert out["toasts"] == []


@pytest.mark.parametrize("via", ["stopTTS", "stopResponse"])
def test_stop_controls_cancel_inflight_and_queue_new_speech_after_stop(via):
    out = vm("stop", localStorage=VS_STORAGE, via=via)
    first, nxt = out["speak"]
    [stop] = out["stop"]
    assert stop["body"] == {"cancel_tickets": [first["body"]["speech_ticket"]]}
    assert stop["headers"]["x-hermes-csrf-token"] == "tok-test"
    assert nxt["body"]["text"] == "Next answer."
    assert out["speakBeforeStopReply"] == 1, "new speech must wait for the Stop reply"
    order = out["events"]
    assert order.index(f"response:{SPEAK}/stop") < order.index(f"fetch:{SPEAK}", 1)
    assert out["toasts"] == []


def test_speech_synthesis_cancel_is_not_a_stop():
    out = vm("stop", localStorage=VS_STORAGE, via="cancel")
    assert out["stop"] == []
    sink = vm("browser_sink_cancel_is_not_stop", localStorage=VS_STORAGE)
    assert sink["stop"] == [] and len(sink["speak"]) == 1
    assert {"kind": "browser_cancel"} in sink["browser"]


def test_saved_selection_survives_reload_end_to_end(tmp_path):
    run_config(tmp_path, [
        {"op": "save", "keys": KEYS, "body": {"biggy_smedley_tts_provider": "voicestudio"}},
        {"op": "save", "keys": KEYS, "body": {"biggy_voicestudio_voice": "expr-voice-5-m"}},
    ])
    loaded = run_config(tmp_path, [{"op": "load", "keys": KEYS}])
    settings = dict(loaded["loaded"][0], persisted_speech_keys=loaded["persisted"])
    out = vm("mirror_then_speak", settings=settings)
    body = out["speak"][0]["body"]
    assert (body["tts_provider"], body["voicestudio_voice"]) == ("voicestudio", "expr-voice-5-m")


def test_session_control_saves_through_settings_api_then_speaks_locally():
    out = vm("session_control")
    initial = out["initial"]
    assert initial["provider"] == "elevenlabs" and initial["label"] == "Biggy speech provider"
    assert initial["voiceHidden"] and initial["voiceDisplay"] == "none"
    assert initial["options"] == ["Speech: ElevenLabs (default)", "Speech: VoiceStudio local"]
    assert len(initial["voices"]) == 8 and initial["voices"][0] == "expr-voice-2-m"
    first, second = out["settingsPosts"]
    assert first["body"] == {"biggy_smedley_tts_provider": "voicestudio"}
    assert second["body"] == {"biggy_voicestudio_voice": "expr-voice-5-f"}
    assert first["headers"]["x-hermes-csrf-token"] == "tok-test" and first["credentials"] == "include"
    assert out["after"] == {"provider": "voicestudio", "voice": "expr-voice-5-f", "voiceHidden": False, "voiceDisplay": ""}
    body = out["speak"][0]["body"]
    assert (body["tts_provider"], body["voicestudio_voice"]) == ("voicestudio", "expr-voice-5-f")


@pytest.mark.parametrize("failure", ["http", "unconfirmed"])
def test_session_control_save_failure_keeps_elevenlabs(failure):
    out = vm("session_control", saveFails=failure)
    assert out["after"]["provider"] == "elevenlabs"
    assert "hermes-biggy-smedley-tts-provider" not in out["storage"]
    assert out["status"].startswith("Not saved")
    assert "tts_provider" not in out["speak"][0]["body"]


# --- Codex v4 hydration review: visible provider must equal dispatch --------

def _provider(body):
    return (body or {}).get("tts_provider", "elevenlabs")


def test_root_hydration_reproduction_visible_matches_dispatch():
    out = vm("hydration_review", localStorage={"hermes-biggy-smedley-tts-provider": "voicestudio"})
    assert out["before"] == "voicestudio"
    assert out["mirror"] == "elevenlabs"
    assert out["visibleProvider"] == _provider(out["speak"][0]["body"]) == "elevenlabs"


def test_late_server_hydration_updates_open_control_both_directions():
    out = vm("hydration_both_ways")
    assert out["initial"] == "elevenlabs"
    assert out["toLocal"]["visible"] == _provider(out["toLocal"]["body"]) == "voicestudio"
    assert out["toLocal"]["voice"] == out["toLocal"]["body"]["voicestudio_voice"] == "expr-voice-4-m"
    assert out["toCloud"]["visible"] == _provider(out["toCloud"]["body"]) == "elevenlabs"
    assert out["toasts"] == []


def test_other_tab_change_updates_open_control_and_dispatch():
    out = vm("cross_tab")
    assert out["toLocal"]["visible"] == _provider(out["toLocal"]["body"]) == "voicestudio"
    assert out["toLocal"]["voice"] == out["toLocal"]["body"]["voicestudio_voice"] == "expr-voice-5-f"
    assert out["toCloud"]["visible"] == _provider(out["toCloud"]["body"]) == "elevenlabs"


def test_failed_boot_mirror_write_pauses_biggy_speech_visibly():
    out = vm("mirror_write_fails", failWrites=["hermes-biggy-smedley-tts-provider"])
    assert out["result"] is False
    assert [r["body"]["text"] for r in out["speak"]] == ["Argus is unaffected."]
    assert "not confirmed" in out["status"]
    assert "Nothing was sent" in out["toasts"][0]["message"]


def test_failed_mirror_write_after_server_save_is_not_reported_as_saved():
    out = vm("save_mirror_write_fails", failWrites=["hermes-biggy-smedley-tts-provider"])
    assert out["speak"] == [] and out["result"] is False
    assert "not confirmed" in out["status"]
    assert out["toasts"] and "Nothing was sent" in out["toasts"][0]["message"]


def test_visible_value_matches_dispatch_while_save_in_flight():
    out = vm("visible_while_saving")
    assert out["during"]["visible"] == _provider(out["during"]["body"]) == "elevenlabs"
    assert out["during"]["status"].startswith("Saving")
    assert out["after"]["visible"] == _provider(out["after"]["body"]) == "voicestudio"


def test_queued_utterance_keeps_enqueue_provider_next_uses_new():
    out = vm("queued_capture", localStorage={"hermes-biggy-smedley-tts-provider": "voicestudio"})
    *first, last = out["speak"]
    assert len(first) >= 2 and {c["provider"] for c in first} == {"voicestudio"}
    assert last == {"text": "Next utterance after switching.", "provider": "elevenlabs"}
    assert out["visible"] == "elevenlabs" and out["toasts"] == []
