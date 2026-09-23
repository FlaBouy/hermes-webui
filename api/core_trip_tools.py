"""Bounded read-only calendar evidence shared by Core's travel tools."""
import logging
import time
logger = logging.getLogger(__name__)


def calendar_evidence(start: str, end: str) -> dict:
    try:
        from api.biggy_pa_sources import calendar_snapshot

        tool_started = time.monotonic()
        snapshot = calendar_snapshot(start, end, selected_only=True)
        calendar_ms = round((time.monotonic() - tool_started) * 1000)
        sources = snapshot.get("calendar_sources") or []
        selected_ids = snapshot.get("selected_calendar_ids") or ["primary"]
        events = snapshot.get("events") if isinstance(snapshot.get("events"), list) else []
        connected = bool(snapshot.get("connected"))
        error = str(snapshot.get("error") or snapshot.get("connection_error") or "").strip()
        ok = connected and not error
        outcome = "conflicts" if ok and events else ("clear" if ok else "unavailable")
        if outcome == "conflicts":
            spoken = f"I found {len(events)} calendar event{'s' if len(events) != 1 else ''} in that date window."
        elif outcome == "clear":
            spoken = "Your enabled calendars are clear in that date window."
        else:
            spoken = "I could not verify your calendars for that window, so I left the trip results intact."
        return {
            "ok": ok,
            "schema": "argus.pa.calendar_evidence.v1",
            "outcome": outcome,
            "window": snapshot.get("range"),
            "timings": {"calendar_ms": calendar_ms},
            "event_count": len(events),
            "events": events[:250],
            "spoken": spoken,
            "calendar_sources": snapshot.get("calendar_sources") or sources,
            "selected_calendar_ids": selected_ids,
            "error": error or None,
        }
    except Exception as exc:
        logger.exception("Jarvis II PA calendar adapter failed")
        return {
            "ok": False,
            "schema": "argus.pa.calendar_evidence.v1",
            "outcome": "unavailable",
            "window": {"start": start, "end": end},
            "event_count": 0,
            "events": [],
            "spoken": "I could not verify your calendars for that window, so I left the trip results intact.",
            "calendar_sources": [],
            "selected_calendar_ids": [],
            "error": type(exc).__name__,
        }
