"""Cancel generation must invalidate admissions captured before stop."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "candidate" / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from biggy_smedley_speak_queue import (  # noqa: E402
    SpeakLaunchGate,
    bump_cancel_generation,
    capture_admission_generation,
    generation_stale,
)


def test_stop_invalidates_prior_admission():
    admission = capture_admission_generation()
    assert not generation_stale(admission)
    bump_cancel_generation()
    assert generation_stale(admission)


def test_gate_rejects_stale_admission():
    admission = capture_admission_generation()
    bump_cancel_generation()
    gate = SpeakLaunchGate(admission, incoming_jarvis=False)
    rejected = gate.reject_if_stale()
    assert rejected and rejected["error"] == "VOICESTUDIO_CANCELLED"
