"""rag-api /speak lifecycle through the real handler, real Popen and real child.

Each request spawns the real candidate speak_on_smedley.py (via the shim that
swaps only the speaker sink and network transport) with real process groups.
"""
import subprocess
import threading
import time

from conftest import ALISTAR, AUSTIN, pid_alive, wait_for

VS = {"tts_provider": "voicestudio", "voicestudio_voice": "expr-voice-3-f"}


def _speak(text, **extra):
    return {"text": text, "wait": True, **extra}


# --- Codex blocker 1: a fresh request after one Stop must still play -------

def test_new_elevenlabs_request_after_stop_plays(rag):
    assert rag.post("/speak/stop")[0] == 200
    status, body = rag.post("/speak", _speak("Hello after stop."))
    assert (status, body["status"]) == (200, "completed"), body
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]
    assert len(rag.events("play_start")) == 1


def test_new_voicestudio_request_after_stop_plays(rag):
    assert rag.post("/speak/stop")[0] == 200
    status, body = rag.post("/speak", _speak("Local hello after stop.", **VS))
    assert (status, body["status"], body.get("tts_provider")) == (200, "completed", "voicestudio"), body
    synth = rag.events("synth")
    assert [(e["provider"], e["voice"]) for e in synth] == [("voicestudio", "expr-voice-3-f")]
    assert len(rag.events("play_start")) == 1


# --- Codex blocker 2: legacy in-process callers after a Stop ---------------

def test_legacy_speak_and_wait_after_stop_plays_elevenlabs(rag):
    rag.post("/speak/stop")
    result = rag.mod.speak_and_wait("Legacy caller text.")
    assert result["status"] == "completed", result
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]
    assert rag.events("start")[0]["provider_env"] in (None, "elevenlabs")


def test_legacy_speak_async_after_stop_plays(rag):
    rag.post("/speak/stop")
    rag.mod.speak_async("Legacy async text.")
    assert wait_for(lambda: rag.events("exit")), rag.events()
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]


def test_legacy_speak_async_queued_before_stop_is_cancelled(rag, monkeypatch):
    gate = threading.Event()
    entered = threading.Event()

    def held_mute_check():
        entered.set()
        gate.wait(5)
        return False

    rag.mod.get_output_muted = held_mute_check
    rag.mod.speak_async("Queued legacy text.")
    assert entered.wait(5)
    rag.post("/speak/stop")
    gate.set()
    time.sleep(0.5)
    assert rag.events("start") == []


# --- Codex blocker 3/4: queued Stop, launch race, cancel tickets -----------

def test_stop_while_request_waits_before_launch_prevents_spawn(rag):
    gate = threading.Event()
    entered = threading.Event()

    def held_mute_check():
        entered.set()
        gate.wait(5)
        return False

    rag.mod.get_output_muted = held_mute_check
    pending = rag.post_async("/speak", _speak("Queued words.", **VS))
    assert entered.wait(5)
    assert rag.post("/speak/stop")[0] == 200
    gate.set()
    status, body = pending()
    assert body["status"] == "cancelled", body
    assert body.get("fallback_used") is False
    assert rag.events("start") == []


def test_stop_racing_popen_kills_the_published_child(rag, monkeypatch):
    real_popen = subprocess.Popen
    in_popen = threading.Event()
    stop_sent = threading.Event()

    def racing_popen(*args, **kwargs):
        in_popen.set()
        stop_sent.wait(5)
        time.sleep(0.3)  # Stop is now contending for the launch lock.
        return real_popen(*args, **kwargs)

    monkeypatch.setenv("TEST_PLAY_SECONDS", "8")
    monkeypatch.setattr(subprocess, "Popen", racing_popen)
    started = time.time()
    pending = rag.post_async("/speak", _speak("Race words.", **VS))
    assert in_popen.wait(5)
    stopper = rag.post_async("/speak/stop")
    stop_sent.set()
    assert stopper()[0] == 200
    status, body = pending(15)
    assert body["status"] == "cancelled", body
    assert time.time() - started < 6
    assert rag.events("play_end") == []
    for event in rag.events("start"):
        assert wait_for(lambda: not pid_alive(event["pid"]), 3)


def test_stop_while_playing_kills_process_group(rag, monkeypatch):
    monkeypatch.setenv("TEST_PLAY_SECONDS", "8")
    pending = rag.post_async("/speak", _speak("Long words.", **VS))
    assert wait_for(lambda: rag.events("play_start"), 10)
    pid = rag.events("start")[0]["pid"]
    assert rag.post("/speak/stop")[0] == 200
    status, body = pending(10)
    assert (status, body["status"], body.get("error")) == (503, "cancelled", "SPEECH_STOPPED"), body
    assert rag.events("play_end") == []
    assert wait_for(lambda: not pid_alive(pid), 3)


def test_request_sent_before_stop_but_arriving_after_is_rejected(rag):
    ticket = "pagetest01-7"
    assert rag.post("/speak/stop", {"cancel_tickets": [ticket]})[0] == 200
    status, body = rag.post("/speak", _speak("Late arrival.", speech_ticket=ticket, **VS))
    assert body["status"] == "cancelled", body
    assert rag.events("start") == []
    status, body = rag.post("/speak", _speak("Fresh words.", speech_ticket="pagetest01-8", **VS))
    assert body["status"] == "completed", body


def test_stale_request_does_not_barge_in_on_current_speech(rag, monkeypatch):
    ticket = "pagetest02-1"
    rag.post("/speak/stop", {"cancel_tickets": [ticket]})
    monkeypatch.setenv("TEST_PLAY_SECONDS", "1.5")
    current = rag.post_async("/speak", _speak("Current speech."))
    assert wait_for(lambda: rag.events("play_start"), 10)
    status, body = rag.post("/speak", _speak("Stale.", speech_ticket=ticket))
    assert body["status"] == "cancelled", body
    assert current(10)[1]["status"] == "completed"


# --- Jarvis / Alistar ownership --------------------------------------------

def _jarvis(text):
    return _speak(text, voice_id=ALISTAR, assistant_identity="jarvis")


def test_biggy_voicestudio_skips_while_alistar_speaks(rag, monkeypatch):
    monkeypatch.setenv("TEST_PLAY_SECONDS", "1.5")
    jarvis = rag.post_async("/speak", _jarvis("Alistar speaking."))
    assert wait_for(lambda: rag.events("play_start"), 10)
    status, body = rag.post("/speak", _speak("Biggy words.", **VS))
    assert body["status"] == "skipped_jarvis_inflight", body
    assert jarvis(10)[1]["status"] == "completed"
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]


def test_jarvis_ownership_rechecked_at_launch(rag, monkeypatch):
    real_clear = rag.mod.clear_argus_speech_meter
    biggy_paused = threading.Event()
    release = threading.Event()

    def pausing_clear():
        if threading.current_thread().name == "biggy-request" and not biggy_paused.is_set():
            biggy_paused.set()
            release.wait(10)
        return real_clear()

    rag.mod.clear_argus_speech_meter = pausing_clear
    monkeypatch.setenv("TEST_PLAY_SECONDS", "1.5")
    box = {}
    biggy = threading.Thread(
        target=lambda: box.setdefault("r", rag.mod.speak_and_wait(
            "Biggy words.", tts_provider="voicestudio", voicestudio_voice="expr-voice-2-m"
        )),
        name="biggy-request",
    )
    biggy.start()
    assert biggy_paused.wait(5)
    jarvis = rag.post_async("/speak", _jarvis("Alistar now."))
    assert wait_for(lambda: rag.events("play_start"), 10)
    release.set()
    biggy.join(10)
    assert box["r"]["status"] == "skipped_jarvis_inflight", box
    assert jarvis(10)[1]["status"] == "completed"
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]


def test_alistar_preempts_biggy_voicestudio(rag, monkeypatch):
    monkeypatch.setenv("TEST_PLAY_SECONDS", "6")
    biggy = rag.post_async("/speak", _speak("Biggy long words.", **VS))
    assert wait_for(lambda: rag.events("play_start"), 10)
    monkeypatch.setenv("TEST_PLAY_SECONDS", "0")
    status, body = rag.post("/speak", _jarvis("Alistar interrupts."))
    assert body["status"] == "completed", body
    status, body = biggy(10)
    assert body["status"] == "cancelled" and body.get("error") == "SPEECH_INTERRUPTED", body


# --- Route locks: VoiceStudio only for Biggy's own Austin speech -----------

def test_voicestudio_refused_for_alistar_voice(rag):
    status, body = rag.post("/speak", _speak("x", voice_id=ALISTAR, **VS))
    assert (status, body["error"]) == (409, "VOICESTUDIO_ROUTE_CONFLICT"), body
    assert rag.events() == []


def test_voicestudio_refused_for_smedley_identity(rag):
    status, body = rag.post(
        "/speak", _speak("x", voice_id=AUSTIN, assistant_identity="smedley", **VS)
    )
    assert (status, body["error"]) == (409, "VOICESTUDIO_ROUTE_CONFLICT"), body
    assert rag.events() == []


def test_voicestudio_allowed_for_explicit_austin(rag):
    status, body = rag.post("/speak", _speak("Austin slot.", voice_id=AUSTIN, **VS))
    assert body["status"] == "completed", body
    assert [e["provider"] for e in rag.events("synth")] == ["voicestudio"]


def test_unknown_voicestudio_voice_rejected_without_launch(rag):
    status, body = rag.post(
        "/speak", _speak("x", tts_provider="voicestudio", voicestudio_voice="austin-clone")
    )
    assert (status, body["error"]) == (400, "VOICESTUDIO_VOICE_INVALID"), body
    assert rag.events() == []


# --- Helper missing: fail visibly, never ElevenLabs ------------------------

def test_missing_helper_keeps_elevenlabs_and_refuses_voicestudio(rag_factory):
    rag = rag_factory(with_helper=False)
    status, body = rag.post("/speak", _speak("Default speech."))
    assert body["status"] == "completed", body
    status, body = rag.post("/speak", _speak("Local speech.", **VS))
    assert (status, body["error"], body["fallback_used"]) == (
        503, "VOICESTUDIO_HELPER_UNAVAILABLE", False
    ), body
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]
    assert len(rag.events("start")) == 1


# --- No fallback, typed errors ---------------------------------------------

def test_voicestudio_unavailable_is_typed_and_never_falls_back(rag, monkeypatch):
    monkeypatch.setenv("TEST_VS_MODE", "refused")
    status, body = rag.post("/speak", _speak("Local words.", **VS))
    assert (status, body["status"], body["error"], body["fallback_used"]) == (
        503, "error", "VOICESTUDIO_UNAVAILABLE", False
    ), body
    assert [e["provider"] for e in rag.events("synth")] == ["voicestudio"]
    assert len(rag.events("start")) == 1
    assert rag.events("blocked_network") == []


def test_voicestudio_starting_and_non_wav_are_typed(rag, monkeypatch):
    monkeypatch.setenv("TEST_VS_MODE", "503")
    assert rag.post("/speak", _speak("a", **VS))[1]["error"] == "VOICESTUDIO_STARTING"
    monkeypatch.setenv("TEST_VS_MODE", "not_wav")
    assert rag.post("/speak", _speak("b", **VS))[1]["error"] == "VOICESTUDIO_SYNTHESIS_FAILED"
    assert {e["provider"] for e in rag.events("synth")} == {"voicestudio"}


# --- Default provider and per-request isolation ----------------------------

def test_absent_provider_is_elevenlabs_and_ignores_parent_env(rag, monkeypatch):
    monkeypatch.setenv("VOICESTUDIO_VOICE", "expr-voice-5-f")
    monkeypatch.setenv("SPEAK_TTS_PROVIDER", "voicestudio")
    status, body = rag.post("/speak", _speak("Default words."))
    assert (body["status"], body.get("tts_provider"), body.get("fallback_used")) == (
        "completed", "elevenlabs", False
    ), body
    start = rag.events("start")[0]
    assert start["provider_env"] == "elevenlabs"
    assert start["voicestudio_voice_env"] is None
    assert [e["provider"] for e in rag.events("synth")] == ["elevenlabs"]


def test_voicestudio_selection_does_not_leak_to_later_legacy_calls(rag):
    assert rag.post("/speak", _speak("Local first.", **VS))[1]["status"] == "completed"
    assert rag.mod.speak_and_wait("Legacy after.")["status"] == "completed"
    assert [e["provider"] for e in rag.events("synth")] == ["voicestudio", "elevenlabs"]


# --- Codex v4 early review: no local WAV left behind -----------------------

def test_stop_mid_playback_leaves_no_local_wav(rag, monkeypatch):
    monkeypatch.setenv("TEST_PLAY_SECONDS", "8")
    pending = rag.post_async("/speak", _speak("Stop me mid sentence.", **VS))
    assert wait_for(lambda: rag.events("play_start"), 10)
    wav_path = rag.events("play_start")[0]["path"]
    assert wav_path.endswith(".wav")
    assert rag.leftovers(), "WAV must exist while playing"
    assert rag.post("/speak/stop")[0] == 200
    assert pending(10)[1]["status"] == "cancelled"
    assert rag.leftovers() == []


def test_completed_and_failed_voicestudio_leave_no_local_files(rag, monkeypatch):
    assert rag.post("/speak", _speak("Done cleanly.", **VS))[1]["status"] == "completed"
    assert rag.leftovers() == []
    monkeypatch.setenv("TEST_VS_MODE", "refused")
    assert rag.post("/speak", _speak("Fails cleanly.", **VS))[1]["status"] == "error"
    assert rag.leftovers() == []


def test_alistar_preemption_leaves_no_biggy_wav(rag, monkeypatch):
    monkeypatch.setenv("TEST_PLAY_SECONDS", "6")
    biggy = rag.post_async("/speak", _speak("Biggy long words.", **VS))
    assert wait_for(lambda: rag.events("play_start"), 10)
    monkeypatch.setenv("TEST_PLAY_SECONDS", "0")
    assert rag.post("/speak", _jarvis("Alistar interrupts."))[1]["status"] == "completed"
    assert biggy(10)[1]["status"] == "cancelled"
    assert rag.leftovers() == []


# --- Long speech: complete, ordered, first chunk plays early ---------------

def test_long_voicestudio_speech_is_complete_ordered_and_starts_early(rag, monkeypatch):
    sentence = "Sentence {n} carries part of a long Biggy answer for ordering checks. "
    text = "".join(sentence.format(n=n) for n in range(40)).strip()
    monkeypatch.setenv("TEST_SYNTH_SECONDS", "0.25")
    monkeypatch.setenv("TEST_PLAY_SECONDS", "0.05")
    status, body = rag.post("/speak", _speak(text, **VS), timeout=60)
    assert body["status"] == "completed", body
    synth = rag.events("synth")
    assert len(synth) >= 3
    assert "".join(e["text"] for e in synth) == text
    assert 200 <= len(synth[0]["text"]) <= 500
    first_play = rag.events("play_start")[0]["t"]
    assert first_play < synth[-1]["t"]
    assert len(rag.events("play_start")) == len(synth)


# --- Codex v4 stale-preemption review --------------------------------------

def _hold_first_mute_check(rag):
    """Pause only the first request at its mute check; later requests pass."""
    entered, release = threading.Event(), threading.Event()
    calls = []

    def mute_check():
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            release.wait(10)
        return False

    rag.mod.get_output_muted = mute_check
    return entered, release


def _fresh_b_survives_stale_a(rag, monkeypatch, launch_stale_a):
    monkeypatch.setenv("TEST_PLAY_SECONDS", "1.5")
    entered, release = _hold_first_mute_check(rag)
    stale_a = launch_stale_a()
    assert entered.wait(5)
    assert rag.post("/speak/stop")[0] == 200
    fresh_b = rag.post_async("/speak", _speak("Fresh B.", **VS))
    assert wait_for(lambda: rag.events("play_start"), 10)
    release.set()
    status, body = fresh_b(15)
    assert (status, body["status"]) == (200, "completed"), body
    assert [e["text"] for e in rag.events("start")] == ["Fresh B."]
    assert len(rag.events("play_end")) == 1
    return stale_a


def test_stale_paused_request_cannot_preempt_fresh_speech_after_stop(rag, monkeypatch):
    stale_a = _fresh_b_survives_stale_a(
        rag, monkeypatch, lambda: rag.post_async("/speak", _speak("Stale A.", **VS)))
    status, body = stale_a(10)
    assert (body["status"], body.get("error"), body.get("fallback_used")) == (
        "cancelled", "SPEECH_STOPPED", False), body


def test_stale_legacy_async_cannot_preempt_fresh_speech_after_stop(rag, monkeypatch):
    _fresh_b_survives_stale_a(rag, monkeypatch, lambda: rag.mod.speak_async("Stale A."))


def test_ticketed_stale_request_cannot_preempt_fresh_speech(rag, monkeypatch):
    ticket = "pagetest03-1"
    monkeypatch.setenv("TEST_PLAY_SECONDS", "1.5")
    entered, release = _hold_first_mute_check(rag)
    stale_a = rag.post_async("/speak", _speak("Stale A.", speech_ticket=ticket, **VS))
    assert entered.wait(5)
    # The ticket path alone: Stop names A's ticket.
    assert rag.post("/speak/stop", {"cancel_tickets": [ticket]})[0] == 200
    fresh_b = rag.post_async("/speak", _speak("Fresh B.", speech_ticket="pagetest03-2", **VS))
    assert wait_for(lambda: rag.events("play_start"), 10)
    release.set()
    assert fresh_b(15)[1]["status"] == "completed"
    assert stale_a(10)[1]["error"] == "SPEECH_STOPPED"
    assert [e["text"] for e in rag.events("start")] == ["Fresh B."]


class _Clock:
    """Module-local clock: shifts monotonic() for the rag-api module only."""

    def __init__(self, real):
        self._real, self.offset = real, 0.0

    def monotonic(self):
        return self._real.monotonic() + self.offset

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_cancel_ticket_outlives_request_budget_then_expires(rag, monkeypatch):
    clock = _Clock(rag.mod.time)
    monkeypatch.setattr(rag.mod, "time", clock)
    ticket = "pagetest04-1"
    assert rag.post("/speak/stop", {"cancel_tickets": [ticket]})[0] == 200
    clock.offset = 200.0  # past the 190 s client chunk budget and 180 s proxy timeout
    status, body = rag.post("/speak", _speak("Delayed in transit.", speech_ticket=ticket))
    assert body["status"] == "cancelled", body
    assert rag.events("start") == []
    clock.offset = 241.0  # outside the bounded window
    status, body = rag.post("/speak", _speak("Ticket reused much later.", speech_ticket=ticket))
    assert body["status"] == "completed", body
    assert ticket not in rag.mod._SPEAK_CANCELLED_TICKETS


def test_cancel_ticket_state_is_bounded(rag):
    for batch in range(12):
        tickets = [f"bound{batch:03d}-{i:03d}" for i in range(40)]
        assert rag.post("/speak/stop", {"cancel_tickets": tickets})[0] == 200
    assert len(rag.mod._SPEAK_CANCELLED_TICKETS) <= 256
    assert "bound011-031" in rag.mod._SPEAK_CANCELLED_TICKETS
    assert "bound011-032" not in rag.mod._SPEAK_CANCELLED_TICKETS
