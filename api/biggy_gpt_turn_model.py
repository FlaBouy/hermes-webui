"""Model and reasoning effort for one native GPT turn.

The app-server keeps a turn/start model or effort override for later turns on
the same thread. So every turn states its own values: the Voice setting for a
turn that began at the pedal, and the thread's own typed values otherwise. The
typed values are read from the app-server's thread response and are only
refreshed while the thread's last submitted turn was not a Voice turn.
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar

DEFAULT_VOICE_MODEL = "gpt-6.1-terra"
DEFAULT_VOICE_EFFORT = "low"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_VOICE_ORIGIN = ContextVar("biggy_gpt_voice_origin", default=False)


def _ok(value) -> bool:
    return isinstance(value, str) and bool(_NAME.fullmatch(value))


@contextmanager
def voice_origin_scope():
    """Mark the native turn run inside this scope as begun at the pedal."""
    token = _VOICE_ORIGIN.set(True)
    try:
        yield
    finally:
        _VOICE_ORIGIN.reset(token)


def voice_origin() -> bool:
    return bool(_VOICE_ORIGIN.get())


def voice_settings():
    """(model, effort) for pedal turns, or None when the setting is off or invalid."""
    model = os.environ.get("BIGGY_GPT_VOICE_MODEL", DEFAULT_VOICE_MODEL).strip()
    effort = os.environ.get("BIGGY_GPT_VOICE_EFFORT", DEFAULT_VOICE_EFFORT).strip()
    if model.lower() in {"", "off", "none"}:
        return None
    return (model, effort) if _ok(model) and _ok(effort) else None


def observe(binding: dict, response) -> None:
    """Record the thread's typed model and effort from a start/resume/fork response."""
    if not isinstance(binding, dict) or not isinstance(response, dict):
        return
    if binding.get("last_turn_lane") == "voice":
        return  # The response may reflect the Voice override; keep the stored typed values.
    model, effort = response.get("model"), response.get("reasoningEffort")
    if _ok(model) and _ok(effort):
        binding["typed_model"], binding["typed_effort"] = model, effort


def carry(prior: dict) -> dict:
    """Fields a forked binding keeps from its parent."""
    return {k: prior[k] for k in ("typed_model", "typed_effort", "last_turn_lane")
            if isinstance(prior, dict) and _ok(prior.get(k))}


def choose(binding: dict) -> dict:
    """{'model','effort','lane'} for this turn, or {} when the typed values are unknown.

    Without known typed values no override is sent at all, so a Voice turn can
    never leave a thread on settings that typed turns could not be returned from.
    """
    if not isinstance(binding, dict):
        return {}
    model, effort = binding.get("typed_model"), binding.get("typed_effort")
    if not (_ok(model) and _ok(effort)):
        return {}
    if voice_origin():
        voice = voice_settings()
        if voice:
            return {"model": voice[0], "effort": voice[1], "lane": "voice"}
    return {"model": model, "effort": effort, "lane": "typed"}
