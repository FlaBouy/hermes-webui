"""Pure supplied calendar/Auburn evidence projection. No client, read, or write.

Root owns source acquisition and runtime wiring. Role IDs and fetch clocks are
explicit pins; titles never establish milestone/holiday identity by themselves.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class CalendarBinding:
    calendar_id: str
    account: str
    role: str  # appointments, holidays, milestones
    summary: str
    access_role: str


ROLES = ("appointments", "holidays", "milestones")


def _clock(raw):
    if not isinstance(raw, str):
        raise ValueError("missing aware source clock")
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("source clock lacks offset")
    return value.astimezone(timezone.utc).isoformat()


def _revision(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _base(category):
    return {"category": category, "state": "unavailable", "collection_success": False,
            "complete": False, "provider_complete": False, "rows": [], "query": None,
            "fetched_at": None, "provider_issued_at": None, "provider_updated_at": None,
            "source_observed_at": None, "observation_kind": "source",
            "restricted_presence": None, "restricted_count": None,
            "gaps": [], "fallback_plans": [], "revision": None}


def _date(raw):
    value = date.fromisoformat(raw)
    if value.isoformat() != raw:
        raise ValueError("noncanonical date")
    return value


def _times(event, local_zone):
    start, end = event.get("start"), event.get("end")
    if isinstance(start, str):
        start = {"date": start} if len(start) == 10 else {"dateTime": start}
    if isinstance(end, str):
        end = {"date": end} if len(end) == 10 else {"dateTime": end}
    if not isinstance(start, dict) or not isinstance(end, dict):
        raise ValueError("missing event dates")
    if "date" in start and "date" in end and "dateTime" not in start and "dateTime" not in end:
        if not _date(start["date"]) < _date(end["date"]):
            raise ValueError("invalid exclusive end")
        return {"kind": "all_day", "start_date": start["date"], "end_date_exclusive": end["date"]}
    if "dateTime" not in start or "dateTime" not in end or "date" in start or "date" in end:
        raise ValueError("mixed date/time pair")
    a, b = _clock(start["dateTime"]), _clock(end["dateTime"])
    if datetime.fromisoformat(a) >= datetime.fromisoformat(b):
        raise ValueError("invalid timed range")
    zone = ZoneInfo(local_zone)
    return {"kind": "timed", "start_utc": a, "end_utc": b,
            "start_local": datetime.fromisoformat(a).astimezone(zone).isoformat(),
            "end_local": datetime.fromisoformat(b).astimezone(zone).isoformat(),
            "timezone": local_zone}


def project_calendar(binding: CalendarBinding, packet: dict, *, timezone_name="America/Chicago") -> dict:
    """Packet is supplied complete raw or normalized existing-read evidence.

    Required: exact identity/account/name/access, exact covered_calendar_ids,
    query start/end, fetched_at, query_kind=full_events|search, events, complete.
    Empty search never proves empty calendar. Details are not fetched here.
    """
    result = _base(binding.role)
    try:
        if (binding.role not in ROLES or not binding.calendar_id or binding.calendar_id == "primary"
                or not binding.account or not binding.summary or binding.access_role not in ("owner", "writer", "reader")):
            raise ValueError("role or stable identity missing")
        for field, expected in (("calendar_id", binding.calendar_id), ("account", binding.account),
                                ("summary", binding.summary), ("access_role", binding.access_role)):
            if packet.get(field) != expected:
                raise ValueError("packet identity differs from binding")
        if packet.get("covered_calendar_ids") != [binding.calendar_id]:
            raise ValueError("explicit calendar query scope missing")
        start, end = _clock(packet["query_start"]), _clock(packet["query_end"])
        if datetime.fromisoformat(start) >= datetime.fromisoformat(end):
            raise ValueError("invalid query interval")
        fetched = _clock(packet["fetched_at"])
        ZoneInfo(timezone_name)
        events = packet["events"]
        if not isinstance(events, list) or len(events) > 200:
            raise ValueError("event bound exceeded")
        query_kind = packet.get("query_kind")
        if query_kind not in ("full_events", "search"):
            raise ValueError("read kind unknown")
        result.update(collection_success=True, fetched_at=fetched,
                      query={"calendar_ids": [binding.calendar_id], "start": start, "end": end,
                             "timezone": timezone_name, "kind": query_kind},
                      provider_complete=packet.get("complete") is True)
        if not result["provider_complete"]:
            result["gaps"].append("partial_provider_query")
        # Fetch clock is read observation only, never event issuance/update.
        result["source_observed_at"] = fetched
        result["observation_scope"] = "existing_provider_read_not_event_change"
        for field in ("provider_issued_at", "provider_updated_at"):
            if packet.get(field):
                result[field] = _clock(packet[field])
        restricted_count = packet.get("restricted_count")
        if restricted_count is not None and (type(restricted_count) is not int or restricted_count < 0):
            raise ValueError("invalid restricted count")
        result["restricted_presence"] = packet.get("restricted_presence") is True or bool(restricted_count)
        result["restricted_count"] = restricted_count
        if result["restricted_presence"]:
            result["gaps"].append("restricted_details_omitted")
        if query_kind == "search" and not events:
            result["gaps"].append("empty_search_requires_full_event_fallback")
            result["fallback_plans"].append({"action": "read_existing_full_calendar_events",
                "calendar_id": binding.calendar_id, "start": start, "end": end, "search_query": None})
        details = packet.get("full_event_records", {})
        seen = {}
        for supplied in events:
            if not isinstance(supplied, dict) or not isinstance(supplied.get("id"), str) or not supplied["id"]:
                result["gaps"].append("event_identity_missing")
                continue
            ident = supplied["id"]
            if supplied.get("calendar_id", binding.calendar_id) != binding.calendar_id:
                result["gaps"].append("event_calendar_identity_mismatch")
                continue
            # Never inspect or copy a private title/description/date into output.
            if supplied.get("restricted") is True or supplied.get("visibility") == "private":
                result["restricted_presence"] = True
                result["gaps"].append("restricted_details_omitted")
                continue
            event = supplied
            if not event.get("start") or not event.get("end"):
                full = details.get(ident) if isinstance(details, dict) else None
                if (isinstance(full, dict) and full.get("id") == ident
                        and full.get("calendar_id") == binding.calendar_id):
                    event = full
                else:
                    result["gaps"].append("search_dates_missing_requires_full_event")
                    result["fallback_plans"].append({"action": "read_existing_full_event",
                                                  "calendar_id": binding.calendar_id, "event_id": ident})
                    continue
            if event.get("restricted") is True or event.get("visibility") == "private":
                result["restricted_presence"] = True
                result["gaps"].append("restricted_details_omitted")
                continue
            if event.get("status") == "cancelled":
                continue
            title = event.get("summary")
            if not isinstance(title, str) or not title.strip() or len(title) > 240 or any(ord(c) < 32 for c in title):
                result["gaps"].append("invalid_public_title")
                continue
            # Milestone classification requires a bound milestone calendar,
            # not a phrase like birthday in an appointment title.
            try:
                timing = _times(event, timezone_name)
                if timing["kind"] == "all_day":
                    zone = ZoneInfo(timezone_name)
                    event_start = datetime.combine(_date(timing["start_date"]), time.min, zone)
                    event_end = datetime.combine(_date(timing["end_date_exclusive"]), time.min, zone)
                else:
                    event_start = datetime.fromisoformat(timing["start_utc"])
                    event_end = datetime.fromisoformat(timing["end_utc"])
                if event_start >= datetime.fromisoformat(end) or event_end <= datetime.fromisoformat(start):
                    result["gaps"].append("event_outside_declared_query")
                    continue
                row = {"kind": "fact", "source_id": f"calendar:{binding.calendar_id}:{ident}",
                       "calendar_id": binding.calendar_id, "event_id": ident, "category": binding.role,
                       "title": title, "timing": timing, "transparency": event.get("transparency", "unknown"),
                       "busy_status_inferred": False,
                       "accepted_commitment": event.get("accepted_commitment") is True if binding.role == "appointments" else False,
                       "issued_at": _clock(event["created"]) if event.get("created") else None,
                       "updated_at": _clock(event["updated"]) if event.get("updated") else None}
            except (ValueError, TypeError, KeyError):
                result["gaps"].append("unqualified_event_time_or_clock")
                continue
            row["text"] = f'{binding.role}: {title}; {json.dumps(timing, sort_keys=True)}; transparency={row["transparency"]}.'
            if ident in seen:
                if seen[ident] != row:
                    result["gaps"].append("conflicting_event_duplicate")
                continue
            seen[ident] = row
            result["rows"].append(row)
        result["gaps"] = sorted(set(result["gaps"]))
        result["rows"].sort(key=lambda row: row["source_id"])
        result["complete"] = result["provider_complete"] and not result["gaps"]
        result["state"] = "restricted" if result["restricted_presence"] else "verified" if result["complete"] else "partial"
        result["revision"] = _revision({"binding": binding.__dict__, "query": result["query"],
                                        "rows": result["rows"], "restricted_presence": result["restricted_presence"],
                                        "restricted_count": result["restricted_count"], "gaps": result["gaps"]})
        result["empty_scope"] = "queried_calendar_and_interval_only" if result["complete"] and not result["rows"] else None
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        failed = _base(binding.role)
        failed["reported_restricted_presence"] = packet.get("restricted_presence") is True if isinstance(packet, dict) else False
        failed["gaps"] = ["identity_scope_or_fetch_clock_unqualified"]
        return failed


def project_categories(bindings: list[CalendarBinding], packets: dict) -> dict:
    """Per-role coverage. Absent binding/source is a gap, not empty upcoming."""
    result = {}
    for role in ROLES:
        selected = [binding for binding in bindings if binding.role == role]
        if not selected:
            result[role] = {**_base(role), "gaps": ["role_binding_unqualified"]}
            continue
        if any(len({other.role for other in bindings if other.calendar_id == binding.calendar_id}) > 1
               for binding in selected):
            result[role] = {**_base(role), "gaps": ["ambiguous_calendar_role_binding"]}
            continue
        parts = [project_calendar(binding, packets.get(binding.calendar_id, {})) for binding in selected]
        result[role] = {"category": role, "parts": parts, "rows": [row for part in parts for row in part["rows"]],
                        "complete": all(part["complete"] for part in parts),
                        "collection_success": all(part["collection_success"] for part in parts),
                        "restricted_presence": any(part["restricted_presence"] for part in parts),
                        "gaps": sorted({gap for part in parts for gap in part["gaps"]})}
    return result


def project_auburn(feed: dict, *, fetched_at: str, account_scope: str, query_start: str, query_end: str) -> dict:
    result = _base("auburn")
    try:
        if not account_scope or feed.get("schema") != "biggy.pa.football.v1" or feed.get("state") != "ready" or feed.get("team") != "Auburn":
            raise ValueError("unqualified existing feed")
        a, b = _date(query_start), _date(query_end)
        if a >= b:
            raise ValueError("invalid game date interval")
        result.update(collection_success=True, fetched_at=_clock(fetched_at),
                      query={"source": "hal_football_status", "start_date": query_start, "end_date_exclusive": query_end},
                      collector_built_at=_clock(feed["updated"]) if feed.get("updated") else None,
                      provider_complete=False)
        result["gaps"].append("underlying_schedule_observation_clock_unqualified")
        if feed.get("schedule_provided") is not True:
            result["gaps"].append("schedule_coverage_unqualified")
        games = feed.get("games")
        if not isinstance(games, list) or len(games) > 100:
            raise ValueError("game bound invalid")
        seen = {}
        for game in games:
            if not isinstance(game, dict) or not isinstance(game.get("id"), str) or not game["id"]:
                result["gaps"].append("stable_game_identity_missing")
                continue
            try:
                day = _date(game["date"])
                if not a <= day < b:
                    continue
                kickoff = _clock(game["time"]) if game.get("time_valid") is True else None
            except (ValueError, TypeError, KeyError):
                result["gaps"].append("game_date_or_kickoff_unqualified")
                continue
            opponent = game.get("opp")
            if not isinstance(opponent, str) or not opponent or len(opponent) > 120:
                result["gaps"].append("opponent_unqualified")
                continue
            row = {"kind": "fact", "source_id": f'auburn:{account_scope}:{game["id"]}', "game_id": game["id"],
                   "category": "auburn", "opponent": opponent, "game_date": day.isoformat(),
                   "kickoff_utc": kickoff, "kickoff_status": "scheduled" if kickoff else "TBD",
                   "text": f'Auburn vs {opponent}: {day.isoformat()}, kickoff {kickoff or "TBD"}.'}
            if game["id"] in seen:
                if seen[game["id"]] != row:
                    result["gaps"].append("conflicting_game_duplicate")
                continue
            seen[game["id"]] = row
            result["rows"].append(row)
        result["gaps"] = sorted(set(result["gaps"]))
        result["rows"].sort(key=lambda row: row["source_id"])
        result["state"] = "partial"
        result["revision"] = _revision({"query": result["query"], "rows": result["rows"], "gaps": result["gaps"]})
        # Collector clock deliberately never assigned to source_observed_at.
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        result = _base("auburn")
        result["gaps"] = ["auburn_identity_or_query_unqualified"]
        return result
