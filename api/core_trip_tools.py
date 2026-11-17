"""Bounded read-only calendar evidence shared by Core's travel tools."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)


def conflict_calendar_spoken(busy_count: int) -> str:
    if busy_count:
        return (
            f"I found {busy_count} busy calendar event{'s' if busy_count != 1 else ''} "
            "in that date window."
        )
    return "Your enabled calendars are clear in that date window."


def _event_start_dt(event: dict[str, Any]) -> datetime | None:
    raw = event.get("start")
    if isinstance(raw, dict):
        if raw.get("date"):
            try:
                return datetime.fromisoformat(str(raw["date"]))
            except ValueError:
                return None
        raw = raw.get("dateTime") or raw.get("date_time")
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _event_end_dt(event: dict[str, Any]) -> datetime | None:
    raw = event.get("end")
    if isinstance(raw, dict):
        if raw.get("date"):
            try:
                return datetime.fromisoformat(str(raw["date"]))
            except ValueError:
                return None
        raw = raw.get("dateTime") or raw.get("date_time")
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _format_in_tz(dt: datetime, tz: ZoneInfo, *, all_day: bool) -> str:
    local = dt.astimezone(tz)
    if all_day:
        return local.strftime("%b %d").replace(" 0", " ")
    return local.strftime("%I:%M %p").lstrip("0")


def format_calendar_agenda_spoken(
    events: list[dict[str, Any]],
    *,
    timezone_name: str,
    expression: str = "",
    coverage_complete: bool,
) -> str:
    if not coverage_complete:
        return (
            "I could not verify full calendar coverage for that window, "
            "so I am not claiming your schedule is clear."
        )
    tz = ZoneInfo(str(timezone_name or "UTC"))
    label = str(expression or "").strip()
    active = [
        ev
        for ev in events
        if isinstance(ev, dict) and str(ev.get("status") or "").lower() != "cancelled"
    ]
    if not active:
        if label:
            return f"Nothing scheduled on your calendar for {label}."
        return "Nothing scheduled on your calendar for that window."
    lines: list[str] = []
    for event in sorted(active, key=lambda row: (_event_start_dt(row) or datetime.min.replace(tzinfo=tz))):
        start = _event_start_dt(event)
        end = _event_end_dt(event)
        title = str(event.get("summary") or event.get("title") or "Untitled event").strip()
        all_day = isinstance(event.get("start"), dict) and bool((event.get("start") or {}).get("date"))
        if start and end and not all_day:
            when = f"{_format_in_tz(start, tz, all_day=False)} – {_format_in_tz(end, tz, all_day=False)}"
        elif start:
            when = _format_in_tz(start, tz, all_day=all_day)
            if all_day:
                when = f"All day {when}"
        else:
            when = "Time unavailable"
        lines.append(f"{when}: {title}")
    header = f"Calendar for {label}:" if label else "Calendar agenda:"
    return header + "\n" + "\n".join(lines)


def mail_evidence(query: str, max_results: int = 5) -> dict:
    """Bounded Gmail metadata using Biggy's existing Google connection only."""
    from api import biggy_pa_sources as source
    from datetime import datetime, timezone
    if (source._hermes_home().name != 'biggy' or not isinstance(query,str)
            or not 1 <= len(query.strip()) <= 200 or any(ord(c)<32 for c in query)
            or type(max_results) is not int or not 1 <= max_results <= 10):
        raise ValueError('Invalid bounded mail read.')
    try:
        source._require_scope(source.GMAIL_READ_SCOPE)
        service=source._google_service('gmail','v1')
        account=service.users().getProfile(userId='me').execute(num_retries=0)
        if account.get('emailAddress') != 'flabouy@gmail.com':
            raise ValueError('Mail account identity mismatch.')
        listing=service.users().messages().list(userId='me',q=query.strip(),maxResults=max_results).execute(num_retries=0)
        rows=[]
        for item in listing.get('messages',[])[:max_results]:
            ident=source._safe_id(item.get('id'),'message id')
            value=service.users().messages().get(userId='me',id=ident,format='metadata',metadataHeaders=['From','Subject','Date']).execute(num_retries=0)
            if value.get('id') != ident:raise ValueError('Mail message identity mismatch.')
            headers=value.get('payload',{}).get('headers',[])
            def header(name):
                return ' '.join(str(next((h.get('value','') for h in headers if h.get('name','').lower()==name.lower()),'')).split())[:240]
            rows.append({'from':header('From'),'subject':header('Subject'),'date':header('Date'),
                         'snippet':' '.join(str(value.get('snippet','')).split())[:240]})
        return {'schema':'jarvis.gmail_readonly_briefing.v1','outcome':'ok' if rows else 'empty',
                'side_effect':'none','durable_memory_write':False,'messages':rows,
                'observed_at':datetime.now(timezone.utc).isoformat(),
                'bounds':{'max_items':max_results,'more_matches':bool(listing.get('nextPageToken')),
                          'full_bodies':False,'attachments':False,'mutation':'forbidden'}}
    except Exception:
        return {'schema':'jarvis.gmail_readonly_briefing.v1','outcome':'unavailable',
                'side_effect':'none','messages':[],'error':'Existing Biggy Gmail read failed.'}


def calendar_evidence(
    start: str,
    end: str,
    *,
    calendar_window: dict[str, Any] | None = None,
    native_agenda: bool = False,
) -> dict:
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
        coverage = snapshot.get("coverage") or {}
        ok = bool(
            connected
            and not error
            and not snapshot.get("overlay_error")
            and snapshot.get("overlays_ready") is not False
            and coverage.get("complete") is True
        )
        busy = [
            event
            for event in events
            if event.get("status") != "cancelled" and event.get("transparency") != "transparent"
        ]
        outcome = "conflicts" if ok and busy else ("clear" if ok else "unavailable")
        conflict_spoken = conflict_calendar_spoken(len(busy) if ok else 0)
        if not ok and native_agenda:
            spoken = format_calendar_agenda_spoken(events, timezone_name=(calendar_window or {}).get("timezone", "UTC"), expression=str((calendar_window or {}).get("expression") or ""), coverage_complete=False)
        elif native_agenda:
            spoken = format_calendar_agenda_spoken(
                events,
                timezone_name=str((calendar_window or {}).get("timezone") or "UTC"),
                expression=str((calendar_window or {}).get("expression") or ""),
                coverage_complete=ok,
            )
        elif outcome == "conflicts":
            spoken = conflict_spoken
        elif outcome == "clear":
            spoken = conflict_spoken
        else:
            spoken = "I could not verify your calendars for that window, so I left the trip results intact."
        agenda_text = spoken if native_agenda else None
        window_meta = dict(snapshot.get("range") or {})
        if isinstance(calendar_window, dict):
            window_meta = {**window_meta, **{k: calendar_window[k] for k in ("time_min", "time_max", "timezone", "expression") if k in calendar_window}}
        return {
            "ok": ok,
            "schema": "argus.pa.calendar_evidence.v1",
            "outcome": outcome,
            "window": window_meta,
            "timings": {"calendar_ms": calendar_ms},
            "event_count": len(events),
            "busy_event_count": len(busy),
            "coverage": coverage,
            "events": events[:250],
            "spoken": spoken,
            "agenda_text": agenda_text,
            "conflict_spoken": conflict_spoken,
            "calendar_sources": snapshot.get("calendar_sources") or sources,
            "selected_calendar_ids": selected_ids,
            "error": error or snapshot.get("overlay_error") or (None if ok else "Calendar coverage is incomplete"),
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
