"""Serializes Smedley /speak playback and cancel generations (candidate)."""
from __future__ import annotations

import threading

_SPEAK_SERIAL = threading.Lock()
_CANCEL_GENERATION = 0
_CANCEL_LOCK = threading.Lock()


def speak_serial_lock():
    return _SPEAK_SERIAL


def bump_cancel_generation() -> int:
    global _CANCEL_GENERATION
    with _CANCEL_LOCK:
        _CANCEL_GENERATION += 1
        return _CANCEL_GENERATION


def cancel_generation() -> int:
    with _CANCEL_LOCK:
        return _CANCEL_GENERATION


def generation_stale(snapshotted: int) -> bool:
    return snapshotted != cancel_generation()
