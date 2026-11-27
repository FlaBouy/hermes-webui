from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from api import biggy_pa_sources


def test_google_reader_uses_the_running_biggy_python(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("PYTHON", raising=False)
    script = tmp_path / "skills" / "productivity" / "google-workspace" / "scripts" / "google_api.py"
    script.parent.mkdir(parents=True)
    script.write_text("", encoding="utf-8")
    (tmp_path / "google_token.json").write_text("{}", encoding="utf-8")
    captured = {}

    def fake_run(command, **_kwargs):
        captured["command"] = command
        return SimpleNamespace(returncode=0, stdout="[]", stderr="")

    monkeypatch.setattr(biggy_pa_sources.subprocess, "run", fake_run)
    assert biggy_pa_sources._run_google(["gmail", "search", "in:inbox"]) == []
    assert captured["command"][0] == biggy_pa_sources.sys.executable


def test_google_sources_fail_closed_without_profile_token(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    biggy_pa_sources._CACHE.clear()
    mail = biggy_pa_sources.mail_snapshot()
    calendar = biggy_pa_sources.calendar_snapshot()
    assert mail["connected"] is False
    assert mail["messages"] == []
    assert calendar["connected"] is False
    assert calendar["events"] == []


def test_revoked_calendar_token_becomes_reconnect_state(monkeypatch, tmp_path: Path):
    # Calendar uses the authenticated paged client, not the retired CLI reader.
    _reader(monkeypatch, tmp_path, events={"primary": RuntimeError("invalid_grant: Token has been expired or revoked")})
    result = biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00-06:00", "2026-11-25T00:00:00-06:00")
    assert result["connected"] is False
    assert result["configured"] is True
    assert result["reconnect_required"] is True
    assert result["reason"] == "token_expired_or_revoked"
    assert result["operational_state"] == "not_connected"
    assert result["coverage"]["complete"] is False
    assert "primary" in result["coverage"]["failed"]
    assert "invalid_grant" not in result["error"]


def test_google_reconnect_starts_in_biggy_profile_without_exposing_secrets(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    scripts = tmp_path / "skills" / "productivity" / "google-workspace" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "setup.py").write_text("", encoding="utf-8")
    (tmp_path / "google_client_secret.json").write_text("{}", encoding="utf-8")
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(command=command, kwargs=kwargs)
        return SimpleNamespace(returncode=0, stdout="https://accounts.google.com/o/oauth2/auth?state=safe\n", stderr="")

    monkeypatch.setattr(biggy_pa_sources.subprocess, "run", fake_run)
    result = biggy_pa_sources.begin_google_reconnect()

    assert result == {"ok": True, "auth_url": "https://accounts.google.com/o/oauth2/auth?state=safe", "profile": tmp_path.name}
    assert captured["command"][-1] == "--auth-url"
    assert captured["kwargs"]["env"]["HERMES_HOME"] == str(tmp_path)
    assert "client_secret" not in str(result).lower()


def test_google_reconnect_preserves_callback_for_state_and_scope_validation(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    scripts = tmp_path / "skills" / "productivity" / "google-workspace" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "setup.py").write_text("", encoding="utf-8")
    callback = "http://localhost:1/?state=expected&code=abc123&scope=calendar.events%20gmail.compose"
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(command=command, kwargs=kwargs)
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr(biggy_pa_sources.subprocess, "run", fake_run)
    from api import google_unified_connect
    adoption = {"youtube":"not_granted", "services":{"Mail":True,"Calendar":False,"Contacts":False,"YouTube":False}}
    monkeypatch.setattr(google_unified_connect, "after_reconnect", lambda: adoption)
    biggy_pa_sources._CACHE["calendar"] = (1.0, {"stale": True})
    result = biggy_pa_sources.complete_google_reconnect(callback)

    assert result == {"ok": True, "connected": True, "profile": tmp_path.name, **adoption}
    assert result["services"]["Calendar"] is False  # Sign-in is not Calendar permission/health.
    assert captured["command"][-2:] == ["--auth-code", callback]
    assert biggy_pa_sources._CACHE == {}


@pytest.mark.parametrize("value", ["https://localhost:1/no-query", "file:///tmp/callback?code=x"])
def test_google_reconnect_rejects_invalid_callback_urls(value):
    with pytest.raises(ValueError):
        biggy_pa_sources.complete_google_reconnect(value)


def test_google_source_routes_include_guarded_write_contracts(monkeypatch):
    # Exercise delegated reads; exact source spelling is not the route contract.
    # Mail mutation/owner gates are exercised by the separate installed Mail suites.
    from api import routes
    from urllib.parse import urlsplit
    calls = []
    def snapshot(*args):
        calls.append(("normal", args));return {"schema":"fixture-calendar","events":[]}
    def visual(*args):
        calls.append(("visual", args));return {"schema":"fixture-visual","events":[]}
    monkeypatch.setattr(biggy_pa_sources, "calendar_snapshot", snapshot)
    monkeypatch.setattr(biggy_pa_sources, "calendar_visual_snapshot", visual)
    monkeypatch.setattr(routes, "j", lambda _handler,payload,status=200: (status,payload))
    handler=SimpleNamespace(headers={})
    for flag,name in [("","normal"),("&visual_context=1","visual")]:
        status,payload=routes.handle_get(handler,urlsplit("/api/biggy/pa/calendar?start=2026-11-24T00:00:00Z&end=2026-11-25T00:00:00Z&calendar_id=primary&calendar_id=overlay@example.com"+flag))
        assert status==200 and payload["events"]==[]
        assert calls[-1]==(name,("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",["primary","overlay@example.com"]))
    status,payload=routes.handle_get(handler,urlsplit("/api/biggy/pa/calendar?visual_context=0"))
    assert status==400 and len(calls)==2


def test_argus_calendar_adapter_reads_every_enabled_calendar_without_aborting(monkeypatch,tmp_path):
    from api import routes
    service=_reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True},{"id":"work@example.com","selected":True},{"id":"hidden@example.com","selected":False}],events={"primary":{"items":[]},"work@example.com":{"items":[_event("work_1")]}})
    monkeypatch.setattr(routes,"_jarvis_ii_authenticated",lambda _handler:True)
    monkeypatch.setattr(routes,"j",lambda _handler,payload,status=200:(status,payload))
    status,payload=routes._handle_jarvis_ii_pa_calendar(SimpleNamespace(headers={}),{"time_min":"2026-11-24T00:00:00Z","time_max":"2026-11-25T00:00:00Z"})
    assert status==200 and payload["ok"] is True and payload["outcome"]=="conflicts" and payload["event_count"]==1
    assert {call[1]["calendarId"] for call in service.calls if call[0]=="events"}=={"primary","work@example.com"}


def _write_token(tmp_path: Path) -> None:
    (tmp_path / "google_token.json").write_text(
        '{"scopes":["https://www.googleapis.com/auth/gmail.readonly",'
        '"https://www.googleapis.com/auth/gmail.compose",'
        '"https://www.googleapis.com/auth/calendar.events"]}',
        encoding="utf-8",
    )


class _Execute:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class _Drafts:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(("create", kwargs))
        return _Execute({"id": "draft_123"})

    def send(self, **kwargs):
        self.calls.append(("send", kwargs))
        return _Execute({"id": "message_123", "threadId": "thread_123"})

    def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))
        return _Execute({})


class _Gmail:
    def __init__(self):
        self.drafts_api = _Drafts()

    def users(self):
        return self

    def drafts(self):
        return self.drafts_api


class _Events:
    def __init__(self):
        self.calls = []

    def insert(self, **kwargs):
        self.calls.append(("insert", kwargs))
        return _Execute({"id": "event_123", "summary": kwargs["body"]["summary"]})

    def patch(self, **kwargs):
        self.calls.append(("patch", kwargs))
        return _Execute({"id": kwargs["eventId"], "summary": kwargs["body"].get("summary", "")})

    def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))
        return _Execute({})


class _Calendar:
    def __init__(self):
        self.events_api = _Events()

    def events(self):
        return self.events_api


def test_mail_is_draft_first_and_send_requires_confirmation(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path));_write_token(tmp_path)
    gmail = _Gmail();monkeypatch.setattr(biggy_pa_sources,"_google_service",lambda *_args:gmail)
    drafted=biggy_pa_sources.create_mail_draft({"to":"owner@example.com","subject":"Schedule review","body":"Please review the schedule."})
    assert drafted["status"]=="drafted"
    for payload in [{"draft_id":"draft_123"},{"draft_id":"draft_123","confirmed":True}]:
        with pytest.raises(PermissionError,match="signed-in owner Mail review"):
            biggy_pa_sources.send_mail_draft(payload)
    assert [name for name,_kwargs in gmail.drafts_api.calls]==["create"]


def test_calendar_create_update_and_confirmed_delete(monkeypatch, tmp_path: Path):
    # Legacy booleans never replace the bound Calendar contract; real writes
    # are qualified in the separate create/update owner-workflow cohort.
    monkeypatch.setenv("HERMES_HOME",str(tmp_path));_write_token(tmp_path)
    calendar=_Calendar();monkeypatch.setattr(biggy_pa_sources,"_google_service",lambda *_args:calendar)
    for fn,payload in [(biggy_pa_sources.create_calendar_event,{"summary":"Synthetic","start":"2026-11-24T09:00:00-06:00","end":"2026-11-24T10:00:00-06:00"}),(biggy_pa_sources.update_calendar_event,{"event_id":"event_123","summary":"Changed"})]:
        with pytest.raises(ValueError,match="Bound Calendar write contract required"):fn(payload)
    for payload in [{"event_id":"event_123"},{"event_id":"event_123","confirmed":True}]:
        with pytest.raises(PermissionError,match="deletion is unavailable"):
            biggy_pa_sources.delete_calendar_event(payload)
    assert calendar.events_api.calls==[]


def test_calendar_update_requires_start_and_end_together():
    # Retained pure field validation, not a legacy write shortcut.
    with pytest.raises(ValueError,match="start and end"):
        biggy_pa_sources._calendar_event_body({"start":"2026-11-24T09:00:00-06:00"},partial=True)


def test_calendar_snapshot_accepts_bounded_ranges_and_calendar_overlays(monkeypatch, tmp_path: Path):
    service=_reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True},{"id":"auburn@example.com","selected":True}],events={"primary":{"items":[_event("first")]},"auburn@example.com":{"items":[_event("second")]}})
    result=biggy_pa_sources.calendar_snapshot("2026-11-01T00:00:00-05:00","2026-12-01T00:00:00-06:00",["primary","auburn@example.com"])
    assert result["schema"]=="biggy.pa.calendar.v3" and result["coverage"]["complete"] is True
    assert result["selected_calendar_ids"]==["primary","auburn@example.com"]
    assert {event["calendar_id"] for event in result["events"]}=={"primary","auburn@example.com"}
    for kind,params in service.calls:
        if kind=="events":
            assert params["timeMin"]=="2026-11-01T00:00:00-05:00" and params["timeMax"]=="2026-12-01T00:00:00-06:00"
            assert params["singleEvents"] is True and params["orderBy"]=="startTime"


def test_calendar_snapshot_rejects_unbounded_or_invalid_ranges():
    with pytest.raises(ValueError, match="62 days"):
        biggy_pa_sources.calendar_snapshot(
            "2026-01-01T00:00:00-06:00",
            "2026-04-01T00:00:00-05:00",
        )
    with pytest.raises(ValueError, match="timezone"):
        biggy_pa_sources.calendar_snapshot("2026-09-01T00:00:00", "2026-09-02T00:00:00")


def test_write_actions_fail_closed_without_upgraded_scopes(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "google_token.json").write_text(
        '{"scopes":["https://www.googleapis.com/auth/gmail.readonly",'
        '"https://www.googleapis.com/auth/calendar.readonly"]}',
        encoding="utf-8",
    )
    with pytest.raises(PermissionError, match="upgraded"):
        biggy_pa_sources.create_mail_draft({"to": "owner@example.com", "subject": "x", "body": "y"})
    with pytest.raises(PermissionError, match="upgraded"):
        biggy_pa_sources._require_scope(biggy_pa_sources.CALENDAR_EVENTS_SCOPE)
    with pytest.raises(ValueError, match="Bound Calendar write contract required"):
        biggy_pa_sources.create_calendar_event({})


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"to": "not-an-email", "subject": "x", "body": "y"}, "invalid to"),
        ({"to": "owner@example.com", "subject": "", "body": "y"}, "subject is required"),
        ({"to": "owner@example.com", "subject": "x", "body": ""}, "body is required"),
    ],
)
def test_mail_draft_rejects_invalid_input(monkeypatch, tmp_path: Path, payload, message):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    _write_token(tmp_path)
    with pytest.raises(ValueError, match=message):
        biggy_pa_sources.create_mail_draft(payload)


class _ReadRequest:
    def __init__(self,value):self.value=value
    def execute(self,**kwargs):
        assert kwargs=={"num_retries":0}
        if isinstance(self.value,Exception):raise self.value
        return self.value

class _Reader:
    def __init__(self,calendars,events):self.calendars=calendars;self.data=events;self.calls=[]
    def calendarList(self):return SimpleNamespace(list=lambda **kw:self.request("calendars",kw))
    def events(self):return SimpleNamespace(list=lambda **kw:self.request("events",kw))
    def request(self,kind,params):
        self.calls.append((kind,params))
        if kind=="calendars":value=self.calendars
        else:value=self.data.get(params["calendarId"],{"items":[]})
        if callable(value):value=value(params)
        return _ReadRequest(value)

def _reader(monkeypatch,tmp_path,calendars=None,events=None):
    monkeypatch.setenv("HERMES_HOME",str(tmp_path));_write_token(tmp_path)
    script=tmp_path/"skills/productivity/google-workspace/scripts/google_api.py";script.parent.mkdir(parents=True);script.write_text("")
    monkeypatch.setattr(biggy_pa_sources,"_token_scopes",lambda:{biggy_pa_sources.CALENDAR_LIST_SCOPE,biggy_pa_sources.CALENDAR_EVENTS_SCOPE})
    service=_Reader({"items":calendars if calendars is not None else [{"id":"primary","primary":True,"selected":True}]},events or {})
    monkeypatch.setattr(biggy_pa_sources,"_google_service",lambda api,version:service)
    biggy_pa_sources._CACHE.clear();return service

def _event(ident):return {"id":ident,"summary":"Synthetic appointment","start":{"dateTime":"2026-11-24T09:00:00-06:00"},"end":{"dateTime":"2026-11-24T10:00:00-06:00"},"transparency":"opaque"}

def test_omitted_calendar_selection_is_not_enabled(monkeypatch,tmp_path):
    service=_reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True},{"id":"selected@example.com","selected":True},{"id":"not-selected@example.com"}])
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert result["selected_calendar_ids"]==["primary","selected@example.com"]
    assert all(call[1].get("calendarId")!="not-selected@example.com" for call in service.calls)


def test_calendar_partial_overlay_failure_retains_other_events(monkeypatch,tmp_path):
    _reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True},{"id":"work@example.com","selected":True}],events={"primary":{"items":[_event("kept")]},"work@example.com":RuntimeError("Calendar temporarily unavailable")})
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert [row["id"] for row in result["events"]]==["kept"]
    assert result["connected"] is True and result["operational_state"]=="degraded"
    assert result["coverage"]["complete"] is False and result["coverage"]["loaded"]==["primary"]
    assert "work@example.com" in result["coverage"]["failed"]


def test_calendar_permission_failure_does_not_revoke_other_services(monkeypatch,tmp_path):
    _reader(monkeypatch,tmp_path,events={"primary":RuntimeError("403 insufficientPermissions")})
    before=(tmp_path/"google_token.json").read_bytes()
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z")
    assert result["configured"] is True and result["connected"] is True
    assert result["operational_state"]=="degraded" and result["coverage"]["complete"] is False
    assert result.get("reconnect_required") is not True
    assert (tmp_path/"google_token.json").read_bytes()==before


def test_revoked_calendar_list_grant_is_not_a_successful_empty_read(monkeypatch,tmp_path):
    service=_reader(monkeypatch,tmp_path);service.calendars=RuntimeError("invalid_grant: expired or revoked")
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert result["connected"] is False and result["reconnect_required"] is True
    assert result["overlays_ready"] is False and result["coverage"]["complete"] is False


def test_calendar_list_and_event_pages_are_read_to_completion(monkeypatch,tmp_path):
    service=_reader(monkeypatch,tmp_path)
    service.calendars=lambda kw: {"items":[{"id":"primary","primary":True,"selected":True}],"nextPageToken":"next"} if not kw.get("pageToken") else {"items":[{"id":"extra@example.com","selected":True}]}
    service.data={"primary":lambda kw:{"items":[_event("first")],"nextPageToken":"more"} if not kw.get("pageToken") else {"items":[_event("second")]}}
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert result["coverage"]["complete"] is True
    assert {row["id"] for row in result["events"]}=={"first","second"}
    assert set(result["selected_calendar_ids"])=={"primary","extra@example.com"}
    assert any(kind=="calendars" and kw.get("pageToken")=="next" for kind,kw in service.calls)
    assert any(kind=="events" and kw.get("pageToken")=="more" for kind,kw in service.calls)


@pytest.mark.parametrize("pages",["repeat","bound"])
def test_calendar_page_loop_and_limit_report_partial(monkeypatch,tmp_path,pages):
    service=_reader(monkeypatch,tmp_path)
    counter=[0]
    def next_page(kw):
        counter[0]+=1
        return {"items":[_event("event_"+str(counter[0]))],"nextPageToken":"repeat" if pages=="repeat" else str(counter[0])}
    service.data={"primary":next_page}
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z")
    assert result["coverage"]["complete"] is False and result["coverage"]["truncated"]==["primary"]
    assert result["events"] and counter[0]<=(2 if pages=="repeat" else 10)


def test_calendar_selected_scope_and_explicit_overlay_are_distinct(monkeypatch,tmp_path):
    _reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True},{"id":"off@example.com","selected":False}],events={"off@example.com":{"items":[_event("explicit")]}})
    start,end="2026-11-24T00:00:00Z","2026-11-25T00:00:00Z"
    selected=biggy_pa_sources.calendar_snapshot(start,end,selected_only=True)
    explicit=biggy_pa_sources.calendar_snapshot(start,end,["off@example.com"])
    assert selected["selected_calendar_ids"]==["primary"]
    assert explicit["selected_calendar_ids"]==["off@example.com"] and explicit["events"][0]["id"]=="explicit"


def test_reconnect_failure_keeps_cache_and_does_not_adopt_services(monkeypatch,tmp_path):
    monkeypatch.setenv("HERMES_HOME",str(tmp_path));calls=[]
    monkeypatch.setattr(biggy_pa_sources.subprocess,"run",lambda *a,**kw:SimpleNamespace(returncode=1,stdout="not accepted",stderr="synthetic private error"))
    from api import google_unified_connect
    monkeypatch.setattr(google_unified_connect,"after_reconnect",lambda:calls.append(True))
    biggy_pa_sources._CACHE["fixture-reconnect"]=(1,{"preserved":True})
    with pytest.raises(RuntimeError,match="Google authorization was not accepted"):
        biggy_pa_sources.complete_google_reconnect("http://localhost:1/?state=expected&code=fixture&scope=calendar.events")
    assert not calls and "fixture-reconnect" in biggy_pa_sources._CACHE
    biggy_pa_sources._CACHE.clear()


def test_service_scope_coverage_is_not_a_successful_provider_read():
    from api.google_unified_connect import coverage
    permissions=coverage(["https://www.googleapis.com/auth/gmail.readonly","https://www.googleapis.com/auth/gmail.compose"])
    assert permissions=={"Mail":True,"Calendar":False,"Contacts":False,"YouTube":False}


def test_calendar_list_permission_missing_keeps_primary_read_degraded(monkeypatch,tmp_path):
    service=_reader(monkeypatch,tmp_path)
    monkeypatch.setattr(biggy_pa_sources,"_token_scopes",lambda:{biggy_pa_sources.CALENDAR_EVENTS_SCOPE})
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert result["selected_calendar_ids"]==["primary"] and result["connected"] is True
    assert result["overlays_ready"] is False and result["coverage"]["complete"] is False
    assert not any(kind=="calendars" for kind,_params in service.calls)


@pytest.mark.parametrize("selected",[False,None,"false",0])
def test_only_explicit_boolean_selected_enables_overlay(monkeypatch,tmp_path,selected):
    _reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True},{"id":"off@example.com","selected":selected}])
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert result["selected_calendar_ids"]==["primary"]


def test_calendar_overlay_limit_is_explicit_partial_coverage(monkeypatch,tmp_path):
    service=_reader(monkeypatch,tmp_path,calendars=[{"id":"primary","primary":True,"selected":True}]+[{"id":f"overlay{i}@example.com","selected":True} for i in range(15)])
    result=biggy_pa_sources.calendar_snapshot("2026-11-24T00:00:00Z","2026-11-25T00:00:00Z",selected_only=True)
    assert len(result["selected_calendar_ids"])==12 and len(result["coverage"]["omitted"])==4
    assert result["coverage"]["complete"] is False and len([call for call in service.calls if call[0]=="events"])==12
