"""Smedley /speak admission, cancel generations, and serialization (candidate)."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

_SPEAK_SERIAL = threading.Lock()
_CANCEL_GENERATION = 0
_CANCEL_LOCK = threading.Lock()
_PENDING_ADMISSIONS: list[int] = []
_PENDING_LOCK = threading.Lock()
_UTTERANCE_LOCK = threading.Lock()
_ACTIVE_UTTERANCE: dict[str, str] = {}


def bind_utterance_provider(utterance_id: str | None, provider: str) -> str | None:
    if not utterance_id:
        return None
    with _UTTERANCE_LOCK:
        prior = _ACTIVE_UTTERANCE.get(utterance_id)
        if prior and prior != provider:
            return "VOICESTUDIO_UTTERANCE_PROVIDER_MISMATCH"
        _ACTIVE_UTTERANCE[utterance_id] = provider
    return None


def release_utterance_provider(utterance_id: str | None) -> None:
    if not utterance_id:
        return
    with _UTTERANCE_LOCK:
        _ACTIVE_UTTERANCE.pop(str(utterance_id), None)


def clear_utterance_bindings() -> None:
    with _UTTERANCE_LOCK:
        _ACTIVE_UTTERANCE.clear()


def speak_serial_lock():
    return _SPEAK_SERIAL


def capture_admission_generation() -> int:
    """Snapshot cancel generation at HTTP admission time (before queue/lock)."""
    with _CANCEL_LOCK:
        return _CANCEL_GENERATION


def bump_cancel_generation() -> int:
    global _CANCEL_GENERATION
    with _CANCEL_LOCK:
        _CANCEL_GENERATION += 1
        gen = _CANCEL_GENERATION
    with _PENDING_LOCK:
        _PENDING_ADMISSIONS.clear()
    clear_utterance_bindings()
    return gen


def cancel_generation() -> int:
    with _CANCEL_LOCK:
        return _CANCEL_GENERATION


def generation_stale(snapshotted: int) -> bool:
    return snapshotted != cancel_generation()


def register_pending_admission(admission_generation: int) -> None:
    with _PENDING_LOCK:
        _PENDING_ADMISSIONS.append(int(admission_generation))


def clear_pending_admissions() -> None:
    with _PENDING_LOCK:
        _PENDING_ADMISSIONS.clear()


def pending_admissions() -> tuple[int, ...]:
    with _PENDING_LOCK:
        return tuple(_PENDING_ADMISSIONS)


def admission_valid(admission_generation: int) -> bool:
    return not generation_stale(admission_generation)


@dataclass(frozen=True)
class SpeakLaunchGate:
    admission_generation: int
    incoming_jarvis: bool

    def still_valid(self) -> bool:
        return admission_valid(self.admission_generation)

    def reject_if_stale(self) -> dict | None:
        if not self.still_valid():
            return {
                "status": "cancelled",
                "error": "VOICESTUDIO_CANCELLED",
                "waited": False,
                "fallback_used": False,
            }
        return None


def run_serialized_speak(
    incoming_jarvis: bool,
    gate: SpeakLaunchGate,
    runner: Callable[[], dict],
) -> dict:
    """Jarvis/Alistar may preempt without waiting behind Biggy room speech."""
    if incoming_jarvis:
        rejected = gate.reject_if_stale()
        if rejected:
            return rejected
        return runner()
    with speak_serial_lock():
        rejected = gate.reject_if_stale()
        if rejected:
            return rejected
        return runner()
