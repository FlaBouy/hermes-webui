import io
import json
from urllib.parse import urlsplit

import pytest

from api import auth, biggy_pa_tools, office_planner
from api import pa_planner_writes as planner
from test_pa_planner_writes import home, request, counts, create


class Handler:
    def __init__(self, headers=None, payload=None, path="/api/biggy/pa/planner-action"):
        raw = json.dumps(payload).encode() if payload is not None else b""
        self.headers = {
            "Host": "127.0.0.1:19128",
            "Origin": "http://127.0.0.1:19128",
            "Content-Type": "application/json",
            "Content-Length": str(len(raw)),
            **(headers or {}),
        }
        self.rfile = io.BytesIO(raw)
        self.wfile = io.BytesIO()
        self.path = path
        self.status = None

    def send_response(self, status):
        self.status = status

    def send_header(self, *args):
        pass

    def end_headers(self):
        pass


def owner_headers(auth_type=None):
    cookie = auth.create_session(auth_type=auth_type)
    return {
        "Cookie": f"{auth.COOKIE_NAME}={cookie}",
        auth.CSRF_HEADER_NAME: auth.csrf_token_for_session(cookie),
    }


def test_actual_signed_legacy_session_http_create(home):
    from api.pa_planner_http import handle

    handler = Handler(owner_headers(), request())
    handle(handler, urlsplit(handler.path), post=True)
    assert handler.status == 200
    assert json.loads(handler.wfile.getvalue())["ok"] is True
    assert counts() == (1, 1)


@pytest.mark.parametrize(
    "case",
    [
        "no_cookie",
        "trusted",
        "cross_origin",
        "missing_csrf",
        "old_payload",
        "wrong_type",
        "partial_voice_identity",
    ],
)
def test_http_denials_do_not_initialize_store(home, case):
    from api.pa_planner_http import handle

    headers = owner_headers("trusted") if case == "trusted" else owner_headers()
    payload = request()
    if case == "no_cookie":
        headers = {}
    if case == "cross_origin":
        headers["Origin"] = "https://untrusted.example"
    if case == "missing_csrf":
        headers.pop(auth.CSRF_HEADER_NAME)
    if case == "old_payload":
        payload = {"action": "create", "task": {"title": "Legacy shortcut"}}
    if case == "wrong_type":
        headers["Content-Type"] = "text/plain"
    if case == "partial_voice_identity":
        headers["X-Biggy-Planner-Owner"] = "forged"
    handler = Handler(headers, payload)
    handle(handler, urlsplit(handler.path), post=True)
    assert handler.status >= 400
    assert handler.close_connection
    assert not office_planner.store().path.exists()


def test_hermes_context_create_update_check_and_no_unrequested_clear(home):
    created_context = json.loads(biggy_pa_tools.planner_context({}))
    create_args = {
        "context_id": created_context["context_id"],
        "fields": {
            "title": "Hermes task",
            "notes": "Keep notes",
            "due": "2026-11-24",
            "priority": None,
            "status": None,
            "timezone": None,
        },
    }
    created = json.loads(biggy_pa_tools.planner_bound_create(create_args))
    assert created["ok"]
    edit_context = json.loads(
        biggy_pa_tools.planner_context({"id": created["task"]["id"]})
    )
    edit_args = {
        "context_id": edit_context["context_id"],
        "action": "update",
        "fields": {"priority": "high", "notes": "", "due": None},
        "changed_fields": ["priority"],
    }
    updated = json.loads(biggy_pa_tools.planner_bound_change(edit_args))
    assert updated["ok"]
    assert updated["task"]["notes"] == "Keep notes"
    assert updated["task"]["due"] == "2026-11-24"
    assert updated["task"]["priority"] == "high"
    checked = json.loads(
        biggy_pa_tools.planner_check({"context_id": edit_context["context_id"]})
    )
    assert checked["replayed"] is True
    assert counts() == (1, 2)


def test_hermes_context_rejects_changed_content_and_stale_version(home):
    selected = json.loads(biggy_pa_tools.planner_context({}))
    args = {"context_id": selected["context_id"], "fields": {"title": "Original"}}
    first = json.loads(biggy_pa_tools.planner_bound_create(args))
    changed = json.loads(
        biggy_pa_tools.planner_bound_create({**args, "fields": {"title": "Different"}})
    )
    assert changed["ok"] is False
    selected = json.loads(biggy_pa_tools.planner_context({"id": first["task"]["id"]}))
    office_planner.store().act(
        {
            "action": "update",
            "id": first["task"]["id"],
            "version": 1,
            "task": {**first["task"], "title": "Other writer"},
        }
    )
    result = json.loads(
        biggy_pa_tools.planner_bound_change(
            {
                "context_id": selected["context_id"],
                "action": "update",
                "fields": {"title": "Stale"},
                "changed_fields": ["title"],
            }
        )
    )
    assert result["ok"] is False
    assert office_planner.store().snapshot()["tasks"][0]["title"] == "Other writer"
    assert counts() == (1, 2)


def test_legacy_hermes_list_schema_and_recurring_estimate_create_are_preserved(home):
    created = json.loads(
        biggy_pa_tools.planner_create(
            {
                "title": "Existing recurring caller",
                "due": "2026-11-24",
                "recurrence": "weekly",
                "estimate": 45,
                "priority": "low",
            }
        )
    )
    assert "task" in created and "schema" not in created
    assert created["task"]["recurrence"] == "weekly"
    assert created["task"]["estimate"] == 45
    listed = json.loads(biggy_pa_tools.planner_list({}))
    assert set(listed) == {"ok", "schema", "tasks", "server_time"}
    assert listed["schema"] == "office-planner-v1"
    assert listed["tasks"] == [created["task"]]
    completed = json.loads(
        biggy_pa_tools.planner_change(
            {
                "id": created["task"]["id"],
                "action": "complete",
            }
        )
    )
    assert completed["task"]["status"] == "done"
    rows = office_planner.store().snapshot()["tasks"]
    assert len(rows) == 2
    child = next(row for row in rows if row["id"] != created["task"]["id"])
    assert child["status"] == "open" and child["recurrence"] == "weekly"
    assert child["estimate"] == 45 and child["due"] == "2026-12-01"


def test_legacy_hermes_update_snooze_unsnooze_archive_preserve_effects_and_guards(home):
    created = json.loads(biggy_pa_tools.planner_create({"title": "Existing caller"}))
    task_id = created["task"]["id"]

    def change(action, **fields):
        return json.loads(
            biggy_pa_tools.planner_change({"id": task_id, "action": action, **fields})
        )

    assert (
        change("update", title="Renamed", priority="high")["task"]["title"] == "Renamed"
    )
    assert change("snooze", minutes=30)["task"]["snoozed_until"]
    assert change("unsnooze")["task"]["snoozed_until"] is None
    assert change("archive")["task"]["status"] == "archived"
    refused = change("reopen")
    assert refused["ok"] is False and "Archived" in refused["error"]
    assert counts() == (1, 5)


def test_legacy_tool_schemas_remain_available_alongside_distinct_bound_tools():
    tools = {
        name: (description, schema, function)
        for name, description, schema, function in biggy_pa_tools.TOOLS
    }
    assert tools["pa_planner_list"][1]["properties"] == {}
    old_create = tools["pa_planner_create"][1]
    assert old_create["required"] == ["title"]
    assert "context_id" not in old_create["properties"]
    assert {"recurrence", "estimate"} <= old_create["properties"].keys()
    old_change = tools["pa_planner_change"][1]
    assert old_change["required"] == ["id"]
    assert "snooze" in old_change["properties"]["action"]["description"]
    assert "minutes" in old_change["properties"]
    assert tools["pa_planner_bound_create"][2] is biggy_pa_tools.planner_bound_create
    assert tools["pa_planner_bound_change"][2] is biggy_pa_tools.planner_bound_change
