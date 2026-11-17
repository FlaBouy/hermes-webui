"""Rick's own line through the linked handset. Fake adb and a fake phone agent: never a real phone."""

import json
import sys
import types
from email.utils import parsedate_to_datetime

import pytest

from api import pa_phone_handset as H


NUM = "+18505550101"
STARTED = "Starting: Intent { act=android.intent.action.VIEW }\n"
REFUSED = "java.lang.SecurityException: Permission Denial: starting Intent requires android.permission.CALL_PHONE\n"


def node(label, x=0, y=0, clickable=False, editable=False):
    return {"label": label, "x": x, "y": y, "clickable": clickable, "editable": editable}


def composer(body):
    return [node("Recipient"), node(body, 500, 2100, True, True), node("Send SMS", 990, 2100, True)]


EMPTY = [node("Text message", 500, 2100, True, True), node("Send SMS", 990, 2100, True)]


class Agent:
    """Stands in for api.pa_phone_agent: which phone, is it unlocked, what is on screen."""

    def __init__(self):
        self.device, self.locked, self.screens, self.fail_after = "SER1", False, [EMPTY], None
        self.reads = self.signals = 0

    def _device(self):
        return self.device

    def _ready(self, device):
        if self.locked:
            raise PermissionError("the phone is locked; unlock it yourself")

    def _nodes(self, device):
        self.reads += 1
        if self.fail_after is not None and self.reads > self.fail_after:
            raise RuntimeError("adb: device offline")
        return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]

    def _signal(self, device, want_open=True):
        self.signals += 1


@pytest.fixture
def phone(monkeypatch, tmp_path):
    runs, replies, agent = [], {}, Agent()

    def run(args):
        runs.append(list(args))
        for key, value in replies.items():
            if key in args:
                return value
        return STARTED

    monkeypatch.setattr(H, "enabled", lambda: True)
    monkeypatch.setattr(H, "_agent", lambda: agent)
    monkeypatch.setattr(H, "_run", run)
    monkeypatch.setattr(H.time, "sleep", lambda _s: None)
    monkeypatch.setitem(sys.modules, "api.config", types.SimpleNamespace(STATE_DIR=tmp_path))
    H._names.clear()
    journal = tmp_path / H._JOURNAL
    return types.SimpleNamespace(
        agent=agent, runs=runs, replies=replies, journal=journal,
        rows=lambda: [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else [],
    )


def _starts(runs, action):
    return [r for r in runs if action in r]


def test_handset_is_off_inside_a_test_run_and_by_switch(monkeypatch):
    monkeypatch.setattr(H, "_agent", lambda: Agent())
    assert H.enabled() is False
    assert H.reachable() == ""
    assert H.status()["ready"] is False
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setenv("BIGGY_PHONE_HANDSET", "off")
    assert H.enabled() is False
    monkeypatch.delenv("BIGGY_PHONE_HANDSET")
    assert H.enabled() is True


def test_call_dials_from_the_phone_and_is_journaled(phone):
    result = H.call(NUM)
    assert (result["ok"], result["line"], result["transport"], result["status"]) == (True, "rick", "handset", "dialing")
    assert "your own number" in result["detail"]
    assert phone.runs == [["-s", "SER1", "shell", "am", "start", "-a", "android.intent.action.CALL", "-d", "tel:" + NUM]]
    assert phone.agent.signals == 1
    assert [(r["kind"], r["to"], r["status"]) for r in phone.rows()] == [("call", NUM, "dialing")]


def test_call_falls_back_to_the_dialer_when_direct_calling_is_refused(phone):
    phone.replies["android.intent.action.CALL"] = REFUSED
    result = H.call(NUM)
    assert (result["ok"], result["status"]) == (True, "ready_to_dial")
    assert "Press the call button" in result["detail"]
    assert len(_starts(phone.runs, "android.intent.action.DIAL")) == 1
    assert phone.rows()[0]["status"] == "ready_to_dial"


def test_text_is_drafted_sent_and_confirmed(phone):
    body = "it's a test from the panel"
    phone.agent.screens = [composer(body), EMPTY]
    result = H.text(NUM, body)
    assert (result["ok"], result["line"], result["transport"], result["status"]) == (True, "rick", "handset", "sent")
    start = _starts(phone.runs, "android.intent.action.SENDTO")[0]
    assert "sms:" + NUM in start
    assert start[-3:] == ["--es", "sms_body", "'it'\\''s a test from the panel'"]
    assert ["-s", "SER1", "shell", "input", "tap", "990", "2100"] in phone.runs
    assert [(r["kind"], r["to"], r["status"]) for r in phone.rows()] == [("sms", NUM, "sent")]


def test_journal_never_holds_the_message_text(phone):
    body = "private words nobody should log"
    phone.agent.screens = [composer(body), EMPTY]
    H.text(NUM, body)
    written = phone.journal.read_text(encoding="utf-8")
    assert "private" not in written and "nobody" not in written
    assert set(phone.rows()[0]) == {"at", "kind", "to", "status"}


def test_text_still_in_the_box_is_reported_uncertain(phone):
    body = "stuck message"
    phone.agent.screens = [composer(body)]
    result = H.text(NUM, body)
    assert (result["ok"], result["status"]) == (False, "uncertain")
    assert "Check the phone" in result["detail"]
    assert phone.rows()[0]["status"] == "uncertain"


def test_failure_after_send_is_pressed_is_uncertain_not_an_error(phone):
    """An error here must not reach the caller: it would try a second route and send twice."""
    body = "pressed then lost the link"
    phone.agent.screens = [composer(body)]
    phone.agent.fail_after = 1
    result = H.text(NUM, body)
    assert (result["ok"], result["status"]) == (False, "uncertain")
    assert phone.rows()[0]["status"] == "uncertain"


def test_missing_draft_sends_nothing(phone):
    with pytest.raises(RuntimeError, match="nothing was sent"):
        H.text(NUM, "never drawn")
    assert not [r for r in phone.runs if "tap" in r]
    assert phone.rows() == []
    assert phone.agent.signals == 1


def test_messages_app_refusing_to_open_sends_nothing(phone):
    phone.replies["android.intent.action.SENDTO"] = "Error: Activity not started, unable to resolve Intent\n"
    with pytest.raises(RuntimeError, match="would not open"):
        H.text(NUM, "hello")
    assert not [r for r in phone.runs if "tap" in r]
    assert phone.rows() == []


def test_locked_phone_is_never_touched(phone):
    phone.agent.locked = True
    with pytest.raises(PermissionError, match="locked"):
        H.text(NUM, "hello")
    with pytest.raises(PermissionError, match="locked"):
        H.call(NUM)
    assert phone.runs == []
    assert phone.rows() == []


def test_unlinked_phone_is_reported(phone):
    phone.agent.device = ""
    assert H.status()["ready"] is False
    with pytest.raises(RuntimeError, match="not linked"):
        H.call(NUM)
    with pytest.raises(RuntimeError, match="not linked"):
        H.text(NUM, "hello")
    assert phone.runs == []


@pytest.mark.parametrize("body", ["", "x" * 1601, "bell\x07inside"])
def test_bad_message_body_is_rejected_before_the_phone(phone, body):
    with pytest.raises(ValueError):
        H.text(NUM, body)
    assert phone.runs == []


def test_phone_names_itself_and_a_new_handset_is_picked_up(phone):
    phone.replies["device_name"] = "Rick's S26 Ultra\n"
    status = H.status()
    assert status["ready"] is True
    assert status["device_name"] == "Rick's S26 Ultra"
    phone.agent.device = "SER2"
    phone.replies["device_name"] = "null\n"
    phone.replies["ro.product.model"] = "SM-S948U\n"
    assert H.device_name() == "SM-S948U"


def test_history_reads_back_what_the_handset_did(phone):
    body = "history row"
    phone.agent.screens = [composer(body), EMPTY]
    H.call(NUM)
    H.text(NUM, body)
    items = H.history()
    assert [(i["kind"], i["status"], i["direction"]) for i in items] == [
        ("call", "dialing", "outbound-handset"), ("sms", "sent", "outbound-handset")]
    assert all("body" not in i for i in items)
    assert all(parsedate_to_datetime(i["date"]).year >= 2026 for i in items)
