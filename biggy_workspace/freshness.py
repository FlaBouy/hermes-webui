"""Integration freshness classification — no invented success timestamps."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


FRESHNESS_STATES = frozenset({"fresh", "stale", "unknown", "unconfigured"})


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def classify_freshness(
    *,
    configured: bool,
    last_verified_at: str | None,
    now: datetime,
    stale_after_seconds: int,
) -> dict[str, Any]:
    """Return structured freshness without inventing success times.

    - unconfigured: adapter not wired; last_verified_at must be None
    - unknown: configured but never successfully observed; last_verified_at None
    - fresh / stale: require a real last_verified_at observation
    """
    if not configured:
        return {"state": "unconfigured", "last_verified_at": None}
    if last_verified_at is None:
        return {"state": "unknown", "last_verified_at": None}
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    observed = _parse_utc(last_verified_at)
    age = (now - observed).total_seconds()
    state = "fresh" if age <= stale_after_seconds else "stale"
    return {"state": state, "last_verified_at": last_verified_at}
