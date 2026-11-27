import copy, json, uuid, sqlite3
from pathlib import Path
from types import SimpleNamespace
from contextlib import closing
from datetime import datetime, timezone
import pytest
from api import pa_planner_writes as planner, office_planner as office


@pytest.fixture
def home(tmp_path, monkeypatch):
    import api.profiles

    h = tmp_path / "profiles/biggy"
    h.mkdir(parents=True)
    monkeypatch.setenv("HERMES_WEBUI_STATE_DIR", str(h / "webui-state"))
    monkeypatch.setattr(api.profiles, "get_active_hermes_home", lambda: h)
    monkeypatch.setattr(api.profiles, "get_active_profile_name", lambda: "biggy")
    return h


def request(action="create", task_id=None, fields=None):
    return {
        "schema": planner.SCHEMA,
        "operation_id": str(uuid.uuid4()),
        "expected": planner.context(task_id)["expected"],
        "action": action,
        "fields": {"title": "Task proof", "due": "2026-11-24"}
        if fields is None
        else fields,
        "mode": "save",
    }


def tasks():
    return office.store().snapshot()["tasks"]


def counts():
    with closing(sqlite3.connect(office.store().path)) as db:
        return db.execute("SELECT count(*) FROM tasks").fetchone()[0], db.execute(
            "SELECT count(*) FROM history"
        ).fetchone()[0]


def create():
    p = request()
    r = planner.action(p)
    assert r["ok"]
    return p, r


def test_context_and_list_do_not_initialize_store(home):
    assert planner.context()["expected"]["store_identity"] == "absent"
    assert planner.listing()["tasks"] == []
    assert not office.store().path.exists()


def test_create_edit_wait_complete_reopen_same_id_and_legacy_reads(home):
    p, r = create()
    ident = r["task"]["id"]
    assert r["task"]["version"] == 1
    assert r["store_identity"] != "absent"
    q = request(
        "update",
        ident,
        {
            "priority": "high",
            "waiting_on": "Alex",
            "status": "waiting",
            "due": "2026-11-27",
        },
    )
    u = planner.action(q)
    assert u["task"]["id"] == ident
    assert u["task"]["version"] == 2
    assert u["task"]["title"] == "Task proof"
    assert planner.listing()["tasks"][0]["waiting_on"] == "Alex"
    done = planner.action(request("complete", ident, {}))
    assert done["task"]["status"] == "done"
    assert office.store().snapshot()["tasks"][0]["id"] == ident
    assert office.daily_snapshot("2026-11-27")["tasks"][0]["status"] == "done"
    reopened = planner.action(request("reopen", ident, {}))
    assert reopened["task"]["status"] == "open"
    assert counts() == (1, 4)


def test_same_operation_replay_across_new_connection_and_readonly_check(home):
    p, r = create()
    assert planner.action(copy.deepcopy(p))["task"]["id"] == r["task"]["id"]
    p["mode"] = "check"
    assert planner.action(p)["replayed"]
    assert counts() == (1, 1)


def test_same_operation_conflicting_payload_does_not_clobber(home):
    p, r = create()
    p["fields"]["title"] = "Changed operation"
    with pytest.raises(office.Conflict):
        planner.action(p)
    assert tasks()[0]["title"] == "Task proof"
    assert counts() == (1, 1)


def test_stale_task_version_does_not_overwrite(home):
    p, r = create()
    ident = r["task"]["id"]
    q = request("update", ident, {"title": "Stale"})
    office.store().act(
        {
            "action": "update",
            "id": ident,
            "version": 1,
            "task": {**r["task"], "title": "Other writer"},
        }
    )
    with pytest.raises(office.Conflict):
        planner.action(q)
    assert tasks()[0]["title"] == "Other writer"
    assert counts() == (1, 2)


def test_omitted_fields_and_unknown_metadata_preserved_empty_clear(home):
    p, r = create()
    ident = r["task"]["id"]
    row = {
        **r["task"],
        "notes": "Keep notes",
        "project": "Demo",
        "waiting_on": "Alex",
        "custom_extension": {"x": 1},
    }
    with closing(sqlite3.connect(office.store().path)) as db, db:
        db.execute("UPDATE tasks SET payload=? WHERE id=?", (json.dumps(row), ident))
    u = planner.action(request("update", ident, {"title": "Renamed", "waiting_on": ""}))
    assert u["task"]["notes"] == "Keep notes"
    assert u["task"]["project"] == "Demo"
    assert u["task"]["custom_extension"] == {"x": 1}
    assert u["task"]["waiting_on"] == ""


def test_readonly_missing_check_no_store(home):
    p = request()
    p["mode"] = "check"
    assert planner.action(p)["state"] == "not_found"
    assert not office.store().path.exists()


@pytest.mark.parametrize(
    "fields",
    [
        {"title": ""},
        {"title": "Task", "priority": "urgent"},
        {"title": "Task", "due": "2026-11-24T15:00:00-06:00"},
        {"title": "Task", "timezone": "Invalid/Zone"},
        {"title": "Task", "source": "forged authority"},
        {"title": "Task", "review_project_id": "forged"},
        {"title": "Task", "due": "2026-02-30"},
        {"title": "Task", "recurrence": "daily"},
    ],
)
def test_invalid_payloads_before_store_initialization(home, fields):
    with pytest.raises((ValueError, KeyError)):
        planner.action(request(fields=fields))
    assert not office.store().path.exists()


def test_wrong_binding_and_foreign_profile(home, monkeypatch):
    p = request()
    p["expected"]["binding_id"] = "wrong"
    with pytest.raises(office.Conflict):
        planner.action(p)
    import api.profiles

    monkeypatch.setattr(api.profiles, "get_active_profile_name", lambda: "other")
    with pytest.raises(PermissionError):
        planner.context()
    assert not office.store().path.exists()


def test_symlink_and_store_replacement_refused(home):
    p, r = create()
    old = office.store().path
    q = request("update", r["task"]["id"], {"title": "No"})
    old.rename(old.with_suffix(".previous"))
    office.store().snapshot()
    with pytest.raises(office.Conflict):
        planner.action(q)
    assert tasks() == []


def test_recurring_complete_refused_without_child(home):
    legacy = office.store().act(
        {
            "action": "create",
            "task": {"title": "Recurring", "due": "2026-11-24", "recurrence": "daily"},
        }
    )["task"]
    with pytest.raises(ValueError):
        planner.action(request("complete", legacy["id"], {}))
    assert counts() == (1, 1)


def test_concurrent_same_operation_one_task(home):
    from concurrent.futures import ThreadPoolExecutor

    office.store().snapshot()
    p = request()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: planner.action(copy.deepcopy(p)), range(2)))
    assert len({r["task"]["id"] for r in results}) == 1
    assert counts() == (1, 1)


def test_live_authority_revoked_before_commit_no_task_effect(home):
    p = request()
    calls = []

    def live():
        calls.append(1)
        if len(calls) >= 4:
            raise PermissionError("Revoked")

    with pytest.raises(PermissionError):
        planner.action(p, authority_check=live)
    assert not tasks()
    assert counts() == (0, 0)


def test_check_refuses_missing_original_store_without_initializing_replacement(home):
    _, created = create()
    pending = request("update", created["task"]["id"], {"title": "Pending"})
    office.store().path.unlink()
    pending["mode"] = "check"
    with pytest.raises(office.Conflict, match="Original Planner store"):
        planner.action(pending)
    assert not office.store().path.exists()


def test_postcommit_authority_loss_reports_unknown_then_exact_check_reconciles(home):
    _, created = create()
    pending = request("update", created["task"]["id"], {"title": "Committed edit"})

    def authority():
        with closing(sqlite3.connect(office.store().path)) as connection:
            payload = connection.execute(
                "SELECT payload FROM tasks WHERE id=?", (created["task"]["id"],)
            ).fetchone()[0]
        if json.loads(payload)["version"] == 2:
            raise PermissionError("Owner context changed after commit")

    uncertain = planner.action(pending, authority_check=authority)
    assert uncertain["state"] == "unknown"
    assert uncertain["operation_id"] == pending["operation_id"]
    reconciled = planner.action({**pending, "mode": "check"})
    assert reconciled["replayed"] is True
    assert reconciled["task"]["title"] == "Committed edit"
    assert counts() == (1, 2)
