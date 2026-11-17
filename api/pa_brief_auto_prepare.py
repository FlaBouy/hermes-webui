"""Daily Brief morning auto-prepare — cron/tick only; no UI auto-POST."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from api.pa_brief_http import no_symlinks
from api.pa_daily_brief import Clock, ZONE

ENROLLMENT_NAME = "auto-prepare-enrollment.json"
STATE_NAME = "auto-prepare-state.json"
SCHEDULE_NAME = "auto-prepare-schedule.json"
PREPARE_ROUTINE = "daily-brief-auto-prepare:v1"
DEFAULT_LEAD_TIME = time(2, 30)
DEFAULT_READY_BY = time(3, 0)
MAX_RETAINED_DAYS = 14
CRON_JOB_ID = "daily-brief-auto-prepare"

# Ordinary cron skips: no stdout (avoids per-minute Hermes cron completion toasts).
SILENT_TICK_REASONS = frozenset(
    {
        "already_ready",
        "before_lead_window",
        "in_flight",
        "not_enrolled",
        "collection_uncertain_no_auto_replay",
        "blocked_no_replay",
        "terminal_or_refused",
    }
)


def tick_stdout_suppressed(outcome: dict[str, Any]) -> bool:
    if outcome.get("action") != "skipped":
        return False
    return outcome.get("reason") in SILENT_TICK_REASONS


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class PrepareEnrollment:
    profile: str
    enabled: bool
    routine_session_id: str
    lead_local_time: time
    ready_by_local_time: time
    timezone: str

    @classmethod
    def from_dict(cls, raw: dict) -> "PrepareEnrollment":
        if (
            not isinstance(raw, dict)
            or raw.get("schema") != 1
            or raw.get("profile") != "biggy"
            or raw.get("routine_id") != PREPARE_ROUTINE
            or type(raw.get("enabled")) is not bool
            or not isinstance(raw.get("routine_session_id"), str)
            or not raw["routine_session_id"]
            or len(raw["routine_session_id"]) > 128
            or raw.get("timezone") != "America/Chicago"
        ):
            raise ValueError("brief_auto_prepare_enrollment_invalid")
        lead = _parse_hhmm(raw.get("lead_local_time", "02:30"))
        ready = _parse_hhmm(raw.get("ready_by_local_time", "03:00"))
        if ready <= lead:
            raise ValueError("brief_auto_prepare_window_invalid")
        return cls(
            profile="biggy",
            enabled=raw["enabled"],
            routine_session_id=raw["routine_session_id"],
            lead_local_time=lead,
            ready_by_local_time=ready,
            timezone="America/Chicago",
        )


def _parse_hhmm(value: str) -> time:
    parts = str(value).split(":")
    if len(parts) != 2:
        raise ValueError("brief_auto_prepare_time_invalid")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("brief_auto_prepare_time_invalid")
    return time(hour, minute)


def enrollment_path(config) -> Path:
    config.validate()
    path = config.directory / ENROLLMENT_NAME
    no_symlinks(path)
    return path


def state_path(config) -> Path:
    config.validate()
    path = config.directory / STATE_NAME
    no_symlinks(path)
    return path


def schedule_path(config) -> Path:
    config.validate()
    path = config.directory / SCHEDULE_NAME
    no_symlinks(path)
    return path


def _private_json_path(path: Path, *, max_size: int) -> None:
    if path.is_symlink() or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("brief_auto_prepare_symlink_rejected")
    if path.is_file() and (path.stat().st_mode & 0o077 or path.stat().st_size > max_size):
        raise ValueError("brief_auto_prepare_private_bounded_required")


def load_enrollment(config) -> PrepareEnrollment | None:
    path = enrollment_path(config)
    if not path.is_file():
        return None
    _private_json_path(path, max_size=4096)
    return PrepareEnrollment.from_dict(json.loads(path.read_text()))


def save_enrollment(config, enrollment: PrepareEnrollment) -> None:
    path = enrollment_path(config)
    body = {
        "schema": 1,
        "profile": "biggy",
        "routine_id": PREPARE_ROUTINE,
        "enabled": enrollment.enabled,
        "routine_session_id": enrollment.routine_session_id,
        "lead_local_time": enrollment.lead_local_time.strftime("%H:%M"),
        "ready_by_local_time": enrollment.ready_by_local_time.strftime("%H:%M"),
        "timezone": "America/Chicago",
    }
    _atomic_write_private(path, body)


def _read_state(path: Path) -> dict:
    if not path.is_file():
        return {"schema": "pa.brief.auto_prepare.state.v1", "days": {}}
    _private_json_path(path, max_size=65536)
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("brief_auto_prepare_state_binding")
    if data.get("schema") != "pa.brief.auto_prepare.state.v1":
        raise ValueError("brief_auto_prepare_state_binding")
    days = data.get("days")
    if not isinstance(days, dict):
        raise ValueError("brief_auto_prepare_state_binding")
    return data


def _trim_days(days: dict, today: str) -> dict:
    keep = sorted(k for k in days if isinstance(k, str) and k <= today)[-MAX_RETAINED_DAYS:]
    return {k: days[k] for k in keep if k in days}


def _save_state(path: Path, data: dict) -> None:
    if data.get("schema") != "pa.brief.auto_prepare.state.v1" or not isinstance(data.get("days"), dict):
        raise ValueError("brief_auto_prepare_state_binding")
    _atomic_write_private(path, data)


def _atomic_write_private(path: Path, body: dict) -> None:
    raw = _canonical(body).encode()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    temp_fd, temp = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(temp_fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def local_date(clock: Clock = Clock()) -> str:
    return clock.now().astimezone(ZONE).date().isoformat()


def collect_window_open(
    now: datetime,
    *,
    lead_at: time = DEFAULT_LEAD_TIME,
    ready_at: time = DEFAULT_READY_BY,
    tz: ZoneInfo = ZONE,
) -> bool:
    if now.tzinfo is None:
        raise ValueError("timezone-aware timestamp required")
    local = now.astimezone(tz)
    if ready_at <= lead_at:
        raise ValueError("brief_auto_prepare_window_invalid")
    # Work backward in elapsed UTC time from the real 03:00 occurrence. The
    # 02:30 wall clock does not exist on spring-forward day; this opens at
    # 01:30 CST then, giving the same thirty actual minutes before 03:00 CDT.
    target = local.replace(hour=ready_at.hour, minute=ready_at.minute,
                           second=0, microsecond=0).astimezone(timezone.utc)
    minutes = (ready_at.hour * 60 + ready_at.minute) - (lead_at.hour * 60 + lead_at.minute)
    return now.astimezone(timezone.utc) >= target - timedelta(minutes=minutes)


def today_brief_status(config, clock: Clock = Clock()) -> dict[str, Any]:
    from api.pa_brief_current_refresh import _path, _read

    today = local_date(clock)
    store = _read(_path(config, missing_ok=True), config)
    base = {
        "schema": "pa.brief.auto_prepare.status.v1",
        "profile": config.profile,
        "local_date": today,
        "readiness": "missing",
        "committed_request_id": None,
        "blocked_request_id": None,
        "blocked_reason": None,
        "source_complete": None,
        "saved_readiness": "missing",
        "committed_at": None,
    }
    if not store:
        return base
    committed = []
    for rid, row in store.get("revisions", {}).items():
        intent = store["intents"].get(rid)
        if intent and intent.get("local_date") == today:
            committed.append((intent.get("reserved_at", ""), rid, row))
    if committed:
        rid = max(committed, key=lambda item: item[0])[1]
        row = max(committed, key=lambda item: item[0])[2]
        complete = None
        try:
            body = json.loads(row.get("body", "{}"))
            complete = body.get("source_complete")
        except (TypeError, json.JSONDecodeError):
            complete = None
        readiness = "ready" if complete is True else "partial"
        base.update(readiness=readiness, saved_readiness=readiness,
            committed_request_id=rid, source_complete=complete, committed_at=row.get('committed_at'))
    for rid, intent in sorted(store.get("intents", {}).items(), key=lambda item:item[1].get("reserved_at", ""), reverse=True):
        if intent.get("local_date") != today:
            continue
        if rid in store.get("revisions", {}):
            continue
        if committed and intent.get("reserved_at", "") <= max(committed, key=lambda item:item[0])[0]:
            continue  # Earlier unresolved work remains retained; a newer explicit success owns current status.
        if rid in store.get("interpretation_outcomes", {}) or rid in store.get(
            "preadmission_outcomes", {}
        ) or rid in store.get("start_failures", {}):
            return {
                **base,
                "readiness": "failed",
                "blocked_request_id": rid,
                "blocked_reason": "terminal_or_refused",
            }
        return {
            **base,
            "readiness": "uncertain",
            "blocked_request_id": rid,
            "blocked_reason": "collection_uncertain_no_auto_replay",
        }
    return base


def prepared_request_id(config, clock: Clock = Clock()) -> str | None:
    status = today_brief_status(config, clock)
    rid = status.get("committed_request_id")
    if status.get("saved_readiness", status["readiness"]) in {"ready", "partial"} and isinstance(rid, str) and rid:
        return rid
    return None


def auto_prepare_public_view(
    config, clock: Clock = Clock(), enrollment: PrepareEnrollment | None = None
) -> dict[str, Any]:
    enrollment = enrollment if enrollment is not None else load_enrollment(config)
    status = today_brief_status(config, clock)
    state = _read_state(state_path(config))
    day_state = (state.get("days") or {}).get(status["local_date"], {})
    due = False
    if enrollment and enrollment.enabled:
        due = (
            collect_window_open(clock.now(), lead_at=enrollment.lead_local_time,
                                ready_at=enrollment.ready_by_local_time)
            and status["readiness"] == "missing"
            and day_state.get("blocked") is not True
        )
    return {
        "schema": "pa.brief.auto_prepare.view.v1",
        "enabled": bool(enrollment and enrollment.enabled),
        "enrolled": enrollment is not None,
        "lead_local_time": (
            enrollment.lead_local_time.strftime("%H:%M") if enrollment else DEFAULT_LEAD_TIME.strftime("%H:%M")
        ),
        "ready_by_local_time": (
            enrollment.ready_by_local_time.strftime("%H:%M")
            if enrollment
            else DEFAULT_READY_BY.strftime("%H:%M")
        ),
        "timezone": "America/Chicago",
        "due": due,
        "preparing": day_state.get("in_flight_request_id") is not None,
        "today": status,
        "prepared_request_id": prepared_request_id(config, clock),
        "last_tick_at": day_state.get("last_tick_at"),
        "last_outcome": day_state.get("last_outcome"),
        "blocked_reason": day_state.get("blocked_reason") if day_state.get("blocked") is True else None,
    }


def attach_auto_prepare_metadata(preview: dict, config, clock: Clock = Clock()) -> dict:
    if not isinstance(preview, dict) or preview.get("profile") != "biggy":
        return preview
    out = dict(preview)
    out["auto_prepare"] = auto_prepare_public_view(config, clock)
    return out


def _qualified_session(session, session_id: str) -> bool:
    return (
        getattr(session, "session_id", None) == session_id
        and getattr(session, "profile", None) == "biggy"
        and not getattr(session, "readonly", False)
        and not getattr(session, "parent_session_id", None)
        and not getattr(session, "active_stream_id", None)
        and not getattr(session, "pending_user_message", None)
    )


def _day_record(state: dict, today: str) -> dict:
    days = state.setdefault("days", {})
    rec = days.get(today)
    if not isinstance(rec, dict):
        rec = {}
        days[today] = rec
    return rec


def _new_daily_routine_session():
    """Create a private saved session for one day's unattended native/Core read.

    No browser or window API is involved. The existing enrolled session remains
    untouched, including any unresolved native receipt bound to its scope.
    """
    from api.models import new_session

    session = new_session(profile="biggy")
    session.title = "Daily Brief automatic routine"
    session.source_tag = "daily_brief_auto_prepare"
    session.session_source = "daily_brief_auto_prepare"
    session.save()
    return session


def run_auto_prepare_tick(
    config,
    *,
    clock: Clock = Clock(),
    session_loader: Callable[[str], Any] | None = None,
    collect_fn: Callable[..., dict] | None = None,
    enrollment: PrepareEnrollment | None = None,
    session_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    from api.pa_brief_http import collect_current_refresh

    now = clock.now()
    today = local_date(clock)
    outcome = {
        "schema": "pa.brief.auto_prepare.tick.v1",
        "profile": config.profile,
        "local_date": today,
        "action": "skipped",
        "reason": None,
        "request_id": None,
        "collect_state": None,
    }
    state_path_file = state_path(config)
    lock_path = state_path_file.with_suffix(".lock")
    if lock_path.is_symlink():
        raise ValueError("brief_auto_prepare_lock_symlink")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            outcome["reason"] = "in_flight"
            return outcome
        enrollment = enrollment if enrollment is not None else load_enrollment(config)
        state = _read_state(state_path_file)
        state["days"] = _trim_days(state["days"], today)
        day = _day_record(state, today)
        status = today_brief_status(config, clock)

        if not enrollment or not enrollment.enabled:
            outcome["reason"] = "not_enrolled"
            return outcome
        if status["readiness"] in {"ready", "partial"}:
            day["last_outcome"] = "already_ready"
            day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
            _save_state(state_path_file, state)
            outcome["reason"] = "already_ready"
            return outcome
        if status["readiness"] in {"uncertain", "failed"}:
            outcome["action"] = "error"
            day["blocked"] = True
            day["blocked_reason"] = status.get("blocked_reason") or status["readiness"]
            day["blocked_request_id"] = status.get("blocked_request_id")
            day["last_outcome"] = day["blocked_reason"]
            day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
            _save_state(state_path_file, state)
            outcome["reason"] = day["blocked_reason"]
            outcome["request_id"] = status.get("blocked_request_id")
            return outcome
        if day.get("blocked"):
            outcome["action"] = "error"
            outcome["reason"] = day.get("blocked_reason") or "blocked_no_replay"
            outcome["request_id"] = day.get("blocked_request_id")
            return outcome
        if day.get("in_flight_request_id"):
            # The nonblocking file lock is ours now. An in-flight marker from
            # a prior process is therefore an uncertain abandoned attempt.
            # Preserve its exact UUID and never manufacture a retry.
            day["blocked"] = True
            day["blocked_reason"] = "in_flight_uncertain_no_auto_replay"
            day["blocked_request_id"] = day["in_flight_request_id"]
            day["last_outcome"] = day["blocked_reason"]
            day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
            _save_state(state_path_file, state)
            outcome["action"] = "error"
            outcome["reason"] = day["blocked_reason"]
            outcome["request_id"] = day.get("in_flight_request_id")
            return outcome
        if not collect_window_open(now, lead_at=enrollment.lead_local_time,
                                   ready_at=enrollment.ready_by_local_time):
            outcome["reason"] = "before_lead_window"
            return outcome

        if session_loader is None:
            from api.models import get_session

            session_loader = get_session
        sid = day.get("routine_session_id")
        if sid is None:
            create = session_factory or _new_daily_routine_session
            session = create()
            sid = getattr(session, "session_id", None)
            if not isinstance(sid, str) or not sid or not _qualified_session(session, sid):
                outcome["action"] = "error"
                outcome["reason"] = "daily_routine_session_unqualified"
                return outcome
            # Durably bind this date before any collection can be admitted.
            day["routine_session_id"] = sid
            _save_state(state_path_file, state)
        else:
            session = session_loader(sid)
        if not _qualified_session(session, sid):
            outcome["action"] = "error"
            outcome["reason"] = "routine_session_not_qualified"
            day["last_outcome"] = outcome["reason"]
            day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
            _save_state(state_path_file, state)
            return outcome

        from api.pa_brief_auto_prepare_preflight import preflight_collect_route

        try:
            preflight_collect_route(config, session)
        except ValueError as exc:
            outcome["action"] = "error"
            outcome["reason"] = "collect_route_preflight_failed"
            outcome["phase"] = "preflight_collect_route"
            msg = str(exc).strip()
            if msg:
                outcome["error_code"] = msg[:240]
            day["last_outcome"] = outcome["reason"]
            day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
            _save_state(state_path_file, state)
            return outcome

        rid = str(uuid.uuid4())
        day["in_flight_request_id"] = rid
        day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
        _save_state(state_path_file, state)

        collect = collect_fn or collect_current_refresh
        payload = {
            "mode": "current_refresh",
            "session_id": sid,
            "request_id": rid,
        }
        outcome["action"] = "collect"
        outcome["request_id"] = rid
        try:
            result = collect(config, payload, session_loader=session_loader)
        except Exception as exc:
            day.pop("in_flight_request_id", None)
            day["blocked"] = True
            day["blocked_reason"] = "collect_exception_no_replay"
            day["last_outcome"] = type(exc).__name__
            day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
            _save_state(state_path_file, state)
            outcome["action"] = "error"
            outcome["reason"] = type(exc).__name__
            msg = str(exc).strip()
            if msg and msg != outcome["reason"]:
                outcome["error_code"] = msg[:240]
            outcome["phase"] = "collect_current_refresh"
            return outcome

        status = today_brief_status(config, clock)
        day.pop("in_flight_request_id", None)
        outcome["collect_state"] = result.get("state") if isinstance(result, dict) else None
        day["last_outcome"] = outcome["collect_state"] or "unknown"
        day["last_tick_at"] = now.astimezone(timezone.utc).isoformat()
        if outcome["collect_state"] == "collection_uncertain":
            day["blocked"] = True
            day["blocked_reason"] = "collection_uncertain_no_auto_replay"
            day["blocked_request_id"] = rid
            outcome["action"] = "error"
            outcome["reason"] = day["blocked_reason"]
        elif outcome["collect_state"] not in {"ready", "partial"} or status["readiness"] not in {"ready", "partial"}:
            day["blocked"] = True
            day["blocked_reason"] = "collection_failed_no_auto_replay"
            day["blocked_request_id"] = rid
            outcome["action"] = "error"
            outcome["reason"] = day["blocked_reason"]
        elif status["readiness"] in {"uncertain", "failed"}:
            day["blocked"] = True
            day["blocked_reason"] = status.get("blocked_reason")
            day["blocked_request_id"] = status.get("blocked_request_id")
        _save_state(state_path_file, state)
        return outcome
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def default_cron_job_spec(webui_root: Path, profile_home: Path) -> dict:
    """Hermes cron no_agent script job — script path is profile-relative (HERMES_HOME/scripts/)."""
    return {
        "id": CRON_JOB_ID,
        "name": "Daily Brief auto-prepare tick",
        "profile": "biggy",
        "enabled": True,
        "no_agent": True,
        "script": "daily_brief_prepare_tick.py",
        "workdir": str(webui_root.resolve()),
        "schedule": {
            "kind": "cron",
            "expr": "* * * * *",
            "tz": "America/Chicago",
            "display": "every minute America/Chicago (collect gate opens 30 elapsed minutes before 03:00; ready by 03:00)",
        },
        "notes": {
            "hermes_home": str(profile_home.resolve()),
            "webui_state_dir": str((profile_home / "webui-state").resolve()),
            "webui_root": str(webui_root.resolve()),
            "env_inheritance": (
                "Cron subprocess inherits profile HERMES_HOME via scheduler profile isolation; "
                "HERMES_WEBUI_STATE_DIR defaults to <HERMES_HOME>/webui-state in tick script."
            ),
        },
    }


