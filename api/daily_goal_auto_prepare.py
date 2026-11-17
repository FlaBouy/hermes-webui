"""Unattended, screen-free GoalStore contribution for the Chicago day.

The fixed source collector supplies provenance and gaps. This routine neither
opens a browser nor interprets a task as owner authorization to execute it.
"""
from __future__ import annotations

import uuid
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from api.daily_goal import Conflict, GoalStore
from api.daily_goal_http import collect_sources
from api.pa_brief_auto_prepare import collect_window_open

ZONE = ZoneInfo("America/Chicago")
LEAD = time(2, 30)


def _suggestion(snapshot: dict) -> str:
    tasks = [row for row in snapshot["tasks"] if row.get("synthetic") is False
             and row.get("status") not in {"done", "archived", "cancelled"}]
    # A source title is context for review, never an instruction to resume work.
    selected = sorted(tasks, key=lambda row: (
        not bool(row.get("needs_review")), not bool(row.get("held")),
        str(row.get("title") or "").casefold()))[:5]
    lines = ["Priorities:"]
    if selected:
        lines.extend("• Review " + str(row.get("title") or "untitled task")[:180]
                     for row in selected)
    else:
        lines.append("• Review today's sources before choosing a goal; no open work was confirmed.")
    gaps = snapshot["coverage"].get("gaps") or []
    if gaps:
        lines += ["Blockers:", "• Source coverage is incomplete: " + ", ".join(gaps[:12])]
    lines += ["Unfinished:", "• Review source records before resuming any held work."]
    return "\n".join(lines)[:8000]


def run_goal_tick(home, *, now: datetime | None = None, store=None, collector=collect_sources):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Goal tick requires a timezone-aware clock")
    local = now.astimezone(ZONE)
    day = local.date().isoformat()
    outcome = {"schema": "biggy.daily.goal.auto_tick.v1", "date": day,
               "action": "skipped", "reason": None}
    if not collect_window_open(now, lead_at=LEAD, ready_at=time(3, 0)):
        outcome["reason"] = "before_lead_window"
        return outcome
    store = store or GoalStore(home)
    current = store.read(day)
    if current.get("generated") is not None:
        outcome["reason"] = "already_ready"
        return outcome
    snapshot = collector(store.home, now)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("coverage"), dict):
        outcome.update(action="error", reason="source_snapshot_unqualified")
        return outcome
    request = {"operation_id": str(uuid.uuid4()), "binding_id": current["binding_id"],
               "store_identity": current["store_identity"], "date": day,
               "revision": current["revision"], "owner_revision": current["owner_revision"],
               "action": "contribute", "text": _suggestion(snapshot)}
    try:
        receipt = store.write(request, generated=snapshot)
    except Conflict:
        # Another writer won. Only a saved contribution constitutes readiness.
        latest = store.read(day)
        if latest.get("generated") is not None:
            outcome["reason"] = "already_ready"
            return outcome
        outcome.update(action="error", reason="concurrent_goal_change")
        return outcome
    if receipt.get("state") != "saved" or receipt.get("record", {}).get("date") != day:
        outcome.update(action="error", reason="goal_receipt_unqualified")
        return outcome
    outcome.update(action="contribute", reason="saved",
                   coverage_complete=snapshot["coverage"].get("complete") is True,
                   owner_edit_preserved=receipt.get("owner_conflict") is True)
    return outcome
