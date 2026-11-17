"""Active+queued speak admission vs v2 post-lock generation capture."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "candidate" / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from biggy_smedley_speak_queue import (  # noqa: E402
    SpeakLaunchGate,
    bump_cancel_generation,
    cancel_generation,
    capture_admission_generation,
    generation_stale,
    run_serialized_speak,
    speak_serial_lock,
)


def test_queued_request_rejected_after_stop_while_waiting_on_serial_lock():
    admission = capture_admission_generation()
    gate = SpeakLaunchGate(admission, incoming_jarvis=False)
    lock = speak_serial_lock()
    holder = threading.Event()

    def holder_thread():
        with lock:
            holder.set()
            bump_cancel_generation()

    t = threading.Thread(target=holder_thread)
    t.start()
    holder.wait(timeout=2)
    t.join(timeout=2)
    assert generation_stale(admission)
    result = run_serialized_speak(False, gate, lambda: {"status": "completed"})
    assert result["error"] == "VOICESTUDIO_CANCELLED"


def test_launch_runner_rejected_if_stop_after_admission_before_popen():
    admission = capture_admission_generation()
    gate = SpeakLaunchGate(admission, incoming_jarvis=False)
    bump_cancel_generation()
    launched = {"value": False}

    def runner():
        launched["value"] = True
        return {"status": "completed"}

    result = run_serialized_speak(False, gate, runner)
    assert result["error"] == "VOICESTUDIO_CANCELLED"
    assert launched["value"] is False


def test_v2_style_post_lock_generation_would_not_match_http_admission():
    """v2 captured generation inside the serial lock after stop — fresh and 'valid'."""
    http_admission = capture_admission_generation()
    lock = speak_serial_lock()
    with lock:
        bump_cancel_generation()
        v2_start_gen = cancel_generation()
    assert not generation_stale(v2_start_gen)
    assert generation_stale(http_admission)
