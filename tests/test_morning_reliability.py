"""Morning Brief and Goal reliability contract checks."""
import importlib
import fcntl
import os
import threading
from concurrent.futures import ThreadPoolExecutor
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

NOW = datetime(2026, 11, 4, 8, 30, tzinfo=timezone.utc)  # 02:30 Chicago


def candidate(name):
    return importlib.import_module("api." + name)


def config(tmp_path):
    from api.pa_brief_http import PreviewConfig, COMPLETED_ROUTINE
    home = tmp_path / "biggy"
    root = home / "webui-state"
    root.mkdir(parents=True)
    conf = PreviewConfig(home, root, "biggy", COMPLETED_ROUTINE)
    conf.directory.mkdir(mode=0o700)
    return conf


def test_goal_is_saved_once_and_owner_text_survives(tmp_path):
    from api.daily_goal import GoalStore
    m = candidate("daily_goal_auto_prepare")
    store = GoalStore(tmp_path / "biggy")
    day = "2026-11-04"
    original = store.read(day)
    owner_request = {"operation_id": str(uuid.uuid4()), "binding_id": original["binding_id"],
                     "store_identity": original["store_identity"], "date": day,
                     "revision": 0, "owner_revision": 0, "action": "owner_edit", "text": "Rick's goal"}
    store.write(owner_request)
    calls = []
    def collect(home, now):
        calls.append(now)
        return {"observed_at": datetime.now(timezone.utc).isoformat(), "tasks": [],
                "coverage": {"complete": False, "gaps": ["calendar_unavailable"],
                             "saved_projects": [], "project_clock_meaning": "registry_read_not_project_change",
                             "project_source_observed_at": datetime.now(timezone.utc).isoformat(),
                             "excluded_task_dispositions": []}}
    out = m.run_goal_tick(store.home, now=NOW, store=store, collector=collect)
    assert out["action"] == "contribute" and out["owner_edit_preserved"]
    saved = store.read(day)
    assert saved["display_text"] == "Rick's goal"
    assert saved["generated"]["coverage"]["gaps"] == ["calendar_unavailable"]
    assert m.run_goal_tick(store.home, now=NOW + timedelta(minutes=1), store=store,
                           collector=collect)["reason"] == "already_ready"
    assert len(calls) == 1


def test_goal_time_gate_handles_chicago_dst(tmp_path):
    m = candidate("daily_goal_auto_prepare")
    before = datetime(2026, 11, 1, 8, 29, tzinfo=timezone.utc)  # 02:29 CST
    after = datetime(2026, 11, 1, 8, 30, tzinfo=timezone.utc)   # 02:30 CST
    spring_before = datetime(2027, 3, 14, 7, 29, tzinfo=timezone.utc)  # 01:29 CST
    spring_gate = datetime(2027, 3, 14, 7, 30, tzinfo=timezone.utc)    # 01:30 CST
    class EmptyStore:
        home = tmp_path
        def read(self, day):
            return {"generated": {"already": True}}
    assert m.run_goal_tick(tmp_path, now=before, store=EmptyStore())["reason"] == "before_lead_window"
    assert m.run_goal_tick(tmp_path, now=after, store=EmptyStore())["reason"] == "already_ready"
    assert m.run_goal_tick(tmp_path, now=spring_before, store=EmptyStore())["reason"] == "before_lead_window"
    assert m.run_goal_tick(tmp_path, now=spring_gate, store=EmptyStore())["reason"] == "already_ready"


def test_brief_binds_new_day_scope_and_blocks_failed_replay(tmp_path):
    m = candidate("pa_brief_auto_prepare")
    c = config(tmp_path)
    enrollment = m.PrepareEnrollment("biggy", True, "old-unresolved-session", m.DEFAULT_LEAD_TIME,
                                    m.DEFAULT_READY_BY, "America/Chicago")
    sessions = {}
    def create():
        s = SimpleNamespace(session_id=uuid.uuid4().hex[:12], profile="biggy", messages=[])
        sessions[s.session_id] = s
        return s
    captured = []
    def collect(conf, payload, **kwargs):
        captured.append(payload)
        return {"state": "collection_failed", "pre_admission_refusal": "scope_unresolved"}
    missing = {"readiness": "missing"}
    with patch("api.pa_brief_http.collect_current_refresh", collect), \
         patch("api.pa_brief_auto_prepare_preflight.preflight_collect_route", lambda *a: None), \
         patch.object(m, "today_brief_status", return_value=missing):
        out = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW),
                                      session_loader=sessions.get, collect_fn=collect,
                                      enrollment=enrollment, session_factory=create)
        again = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW+timedelta(minutes=1)),
                                        session_loader=sessions.get, collect_fn=collect,
                                        enrollment=enrollment, session_factory=create)
    assert out["action"] == "error" and out["collect_state"] == "collection_failed"
    assert captured[0]["session_id"] != enrollment.routine_session_id
    assert again["action"] == "error" and again["reason"] == "collection_failed_no_auto_replay"
    assert len(captured) == len(sessions) == 1


def test_brief_success_and_overlapping_tick(tmp_path):
    m = candidate("pa_brief_auto_prepare")
    c = config(tmp_path)
    enrollment = m.PrepareEnrollment("biggy", True, "old-session", m.DEFAULT_LEAD_TIME,
                                    m.DEFAULT_READY_BY, "America/Chicago")
    sessions = {}
    current = {"2026-11-04": "missing", "2026-11-05": "missing"}
    active_day = ["2026-11-04"]
    def create():
        s = SimpleNamespace(session_id=uuid.uuid4().hex[:12], profile="biggy", messages=[])
        sessions[s.session_id] = s
        return s
    def collect(conf, payload, **kwargs):
        current[active_day[0]] = "ready"
        return {"state": "ready"}
    lock = m.state_path(c).with_suffix(".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        concurrent = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW),
                                              session_loader=sessions.get, collect_fn=collect,
                                              enrollment=enrollment, session_factory=create)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert concurrent == {"schema": "pa.brief.auto_prepare.tick.v1", "profile": "biggy",
                          "local_date": "2026-11-04", "action": "skipped", "reason": "in_flight",
                          "request_id": None, "collect_state": None}
    def status(_conf, clock):
        day = clock.now().astimezone(m.ZONE).date().isoformat()
        return {"readiness": current[day]}
    with patch("api.pa_brief_auto_prepare_preflight.preflight_collect_route", lambda *a: None), \
         patch.object(m, "today_brief_status", side_effect=status):
        result = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW),
                                         session_loader=sessions.get, collect_fn=collect,
                                         enrollment=enrollment, session_factory=create)
        duplicate = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW+timedelta(minutes=1)),
                                         session_loader=sessions.get, collect_fn=collect,
                                         enrollment=enrollment, session_factory=create)
        active_day[0] = "2026-11-05"
        second = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW+timedelta(days=1)),
                                         session_loader=sessions.get, collect_fn=collect,
                                         enrollment=enrollment, session_factory=create)
    assert result["collect_state"] == "ready" and result["action"] == "collect"
    assert duplicate["reason"] == "already_ready"
    assert second["collect_state"] == "ready"
    assert len(sessions) == 2
    assert len({row["routine_session_id"] for row in m._read_state(m.state_path(c))["days"].values()}) == 2


def test_real_reservation_preserves_prior_day_unresolved_intent(tmp_path):
    from api.pa_brief_current_refresh import _empty, _path, _save, _read, reserve_current_refresh, canonical_hash
    c = config(tmp_path)
    old, fresh = str(uuid.uuid4()), str(uuid.uuid4())
    store = _empty(c)
    from api.pa_daily_brief import ZONE
    yesterday = (datetime.now(timezone.utc).astimezone(ZONE).date() - timedelta(days=1)).isoformat()
    prior = {"request_id": old, "session_id": "old-unresolved-session", "profile": "biggy",
             "local_date": yesterday, "reserved_at": "2026-11-03T08:30:00+00:00"}
    prior["input_hash"] = canonical_hash({k: prior[k] for k in
                                           ("request_id", "session_id", "profile", "local_date")})
    store["intents"][old] = prior
    _save(_path(c), store)
    with patch("api.biggy_gpt_readiness.scope_readiness",
               return_value={"clean": True, "reason": "ready", "request_absent": True}):
        result = reserve_current_refresh(c, fresh, "new-day-clean-session")
        other = str(uuid.uuid4())
        refused = reserve_current_refresh(c, other, "another-clean-session")
    retained = _read(_path(c), c)
    assert result["owned"] is True
    assert result["intent"]["session_id"] == "new-day-clean-session"
    assert retained["intents"][old] == prior
    assert fresh in retained["intents"]
    assert refused["owned"] is False and "independent_required" in refused
    assert other not in retained["intents"]


def test_goal_concurrent_ticks_save_one_contribution(tmp_path):
    from api.daily_goal import GoalStore
    m = candidate("daily_goal_auto_prepare")
    home = tmp_path / "biggy"
    barrier = threading.Barrier(2)
    def collect(_home, _now):
        barrier.wait(timeout=5)
        return {"observed_at": datetime.now(timezone.utc).isoformat(), "tasks": [],
                "coverage": {"complete": True, "gaps": []}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: m.run_goal_tick(home, now=NOW, collector=collect), range(2)))
    assert sorted(r["action"] for r in results) == ["contribute", "skipped"]
    assert GoalStore(home).read("2026-11-04")["revision"] == 1


def test_crashed_brief_marker_is_error_without_replay(tmp_path):
    m = candidate("pa_brief_auto_prepare")
    c = config(tmp_path)
    m._save_state(m.state_path(c), {"schema": "pa.brief.auto_prepare.state.v1",
                                    "days": {"2026-11-04": {"routine_session_id": "saved-session",
                                                            "in_flight_request_id": str(uuid.uuid4())}}})
    enrollment = m.PrepareEnrollment("biggy", True, "old", m.DEFAULT_LEAD_TIME,
                                    m.DEFAULT_READY_BY, "America/Chicago")
    with patch.object(m, "today_brief_status", return_value={"readiness": "missing"}):
        out = m.run_auto_prepare_tick(c, clock=SimpleNamespace(now=lambda: NOW),
                                      enrollment=enrollment, session_loader=lambda _: None,
                                      collect_fn=lambda *a, **k: pytest.fail("must not collect"))
    assert out["action"] == "error" and out["reason"] == "in_flight_uncertain_no_auto_replay"
    assert m._read_state(m.state_path(c))["days"]["2026-11-04"]["blocked"] is True
