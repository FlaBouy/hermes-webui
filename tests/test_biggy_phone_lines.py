"""Two phone lines that never stand in for each other: Rick's own number (handset) and Biggy's number (Twilio)."""

import json
import types
from datetime import datetime, timezone
from email.utils import format_datetime

import pytest

from api import biggy_phone


TO = "+18505550101"


class Handset:
    """Stands in for api.pa_phone_handset."""

    def __init__(self):
        self.linked, self.text_error, self.rows = True, None, []
        self.text_result = {"ok": True, "line": "rick", "transport": "handset", "status": "sent", "detail": "sent from your own number"}
        self.texts, self.calls = [], []

    def enabled(self):
        return True

    def device_name(self, device=""):
        return "Rick's S26 Ultra" if self.linked else ""

    def status(self):
        return {"ready": True, "device_name": self.device_name(), "detail": "linked"} if self.linked else {"ready": False, "detail": "Your phone is not linked."}

    def history(self, limit=20):
        return list(self.rows)[:limit]

    def text(self, number, body):
        self.texts.append((number, body))
        if self.text_error:
            raise self.text_error
        return dict(self.text_result)

    def call(self, number):
        self.calls.append(number)
        if not self.linked:
            raise RuntimeError("your phone is not linked")
        return {"ok": True, "line": "rick", "transport": "handset", "status": "dialing", "detail": "calling from your own number"}


@pytest.fixture
def wire(monkeypatch, tmp_path):
    biggy_phone._CHECKS.clear()
    ns = types.SimpleNamespace(handset=Handset(), use_handset=True, twilio=[], messages=[], calls=[])

    def config(**overrides):
        payload = {"device_label": "Old label", "carrier": "Verizon", "account_sid": "AC1234567890", "auth_token": "secret-token",
                   "from_number": "+18505550100", "twilio_sms_enabled": True, "bridge_device_number": "+18505550199"}
        payload.update(overrides)
        path = tmp_path / "biggy-phone.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", path)

    def twilio(cfg, resource, *, method="GET", data=None):
        ns.twilio.append((resource, method, data))
        if resource.startswith("Messages.json?"):
            return {"messages": ns.messages}
        if resource.startswith("Calls.json?"):
            return {"calls": ns.calls}
        return {"sid": "X123", "status": "queued"}

    ns.config = config
    config()
    monkeypatch.setattr(biggy_phone, "_handset", lambda: ns.handset if ns.use_handset else None)
    monkeypatch.setattr(biggy_phone, "_twilio_request", twilio)
    monkeypatch.setattr("api.pa_rolodex.people_with_phones", lambda: None)
    yield ns
    biggy_phone._CHECKS.clear()


def _sms(line=None, **extra):
    body = {"to": "(850) 555-0101", "body": "Test", "confirmed": True, **extra}
    if line is not None:
        body["line"] = line
    return biggy_phone.send_sms(body)


def _call(line=None):
    body = {"to": TO, "confirmed": True}
    if line is not None:
        body["line"] = line
    return biggy_phone.start_call(body)


# ── texts ────────────────────────────────────────────────────────────────────

def test_my_number_text_goes_through_the_handset_only(wire):
    result = _sms("rick")
    assert (result["schema"], result["line"], result["transport"], result["status"]) == ("biggy.phone.sms.v1", "rick", "handset", "sent")
    assert wire.handset.texts == [(TO, "Test")]
    assert wire.twilio == []


@pytest.mark.parametrize("error, said", [(RuntimeError("your phone is not linked"), "Your phone is not linked"),
                                         (PermissionError("the phone is locked; unlock it yourself"), "The phone is locked"),
                                         (RuntimeError("the draft did not appear in Messages"), "The draft did not appear")])
def test_my_number_never_falls_to_biggys_number(wire, error, said):
    wire.handset.text_error = error
    with pytest.raises(RuntimeError) as failure:
        _sms("rick")
    message = str(failure.value)
    assert message.startswith("Nothing was sent. " + said)
    assert message.endswith("Biggy's number is a separate choice.")
    assert wire.twilio == []


def test_uncertain_handset_text_is_not_sent_a_second_time(wire):
    wire.handset.text_result = {"ok": False, "line": "rick", "transport": "handset", "status": "uncertain", "detail": "check the phone"}
    result = _sms("rick")
    assert (result["ok"], result["status"]) == (False, "uncertain")
    assert wire.handset.texts == [(TO, "Test")] and wire.twilio == []


def test_my_number_without_a_handset_link_sends_nothing(wire):
    wire.use_handset = False
    with pytest.raises(RuntimeError, match="Nothing was sent. Your phone is not linked"):
        _sms("rick")
    assert wire.twilio == []


def test_biggys_number_text_never_touches_rick_s_routes(wire):
    result = _sms("biggy")
    assert (result["line"], result["transport"]) == ("biggy", "twilio")
    assert "Biggy's number, not yours" in result["detail"]
    assert wire.handset.texts == []
    assert wire.twilio == [("Messages.json", "POST", {"To": TO, "From": "+18505550100", "Body": "Test"})]


def test_biggys_number_blocked_sends_nothing_anywhere(wire):
    wire.config(twilio_sms_enabled=False, twilio_sms_block_reason="A2P registration pending.")
    with pytest.raises(RuntimeError, match="A2P registration pending"):
        _sms("biggy")
    assert wire.handset.texts == [] and wire.twilio == []


@pytest.mark.parametrize("line", ["verizon", "both", "auto"])
def test_unknown_line_is_rejected_before_anything_is_sent(wire, line):
    with pytest.raises(ValueError, match="rick or biggy"):
        _sms(line)
    with pytest.raises(ValueError, match="rick or biggy"):
        _call(line)
    assert wire.handset.texts == [] and wire.handset.calls == [] and wire.twilio == []


def test_line_names_are_forgiving(wire):
    assert _sms("Mine")["line"] == "rick"
    assert _sms(" TWILIO ")["line"] == "biggy"


def test_no_line_means_ricks_own_number(wire):
    assert (_sms()["line"], _call()["line"]) == ("rick", "rick")
    assert wire.handset.texts == [(TO, "Test")] and wire.handset.calls == [TO] and wire.twilio == []
    wire.handset.text_error = RuntimeError("your phone is not linked")
    with pytest.raises(RuntimeError, match="Nothing was sent"):
        _sms()
    assert wire.twilio == []


def test_confirmation_is_still_required_on_every_line(wire):
    for line in ("rick", "biggy"):
        with pytest.raises(PermissionError, match="confirmation"):
            biggy_phone.send_sms({"to": TO, "body": "Test", "line": line, "confirmed": False})
        with pytest.raises(PermissionError, match="confirmation"):
            biggy_phone.start_call({"to": TO, "line": line})
    assert wire.handset.texts == [] and wire.handset.calls == [] and wire.twilio == []


# ── calls ────────────────────────────────────────────────────────────────────

def test_my_number_call_is_placed_by_the_handset(wire):
    result = _call("rick")
    assert (result["schema"], result["line"], result["transport"]) == ("biggy.phone.call.v1", "rick", "handset")
    assert wire.handset.calls == [TO] and wire.twilio == []


def test_my_number_call_without_the_phone_dials_nothing(wire):
    wire.use_handset = False
    with pytest.raises(RuntimeError, match="Nothing was dialled"):
        _call("rick")
    wire.use_handset, wire.handset.linked = True, False
    with pytest.raises(RuntimeError, match="Nothing was dialled. Your phone is not linked. Biggy's number is a separate choice."):
        _call("rick")
    assert wire.twilio == []


def test_biggys_number_call_rings_ricks_phone_first(wire):
    result = _call("biggy")
    assert (result["line"], result["transport"]) == ("biggy", "twilio_click_to_call")
    assert "They will see Biggy's number" in result["detail"]
    assert wire.handset.calls == []
    resource, method, data = wire.twilio[0]
    assert (resource, method, data["To"], data["From"]) == ("Calls.json", "POST", "+18505550199", "+18505550100")


# ── status, contacts, history ────────────────────────────────────────────────

def test_status_shows_both_lines_and_the_phones_own_name(wire):
    status = biggy_phone.phone_status()
    assert status["device_label"] == "Rick's S26 Ultra"
    assert status["lines"]["rick"] == {"label": "My number", "sms_ready": True, "voice_ready": True, "via": "handset", "detail": "linked"}
    assert status["lines"]["biggy"]["via"] == "twilio" and status["lines"]["biggy"]["sms_ready"] is True
    assert (status["sms_transport"], status["voice_transport"]) == ("handset", "handset")
    assert "secret-token" not in json.dumps(status)


def test_status_without_the_phone_linked(wire):
    wire.handset.linked = False
    status = biggy_phone.phone_status()
    assert status["device_label"] == "Old label"
    assert (status["lines"]["rick"]["sms_ready"], status["lines"]["rick"]["voice_ready"], status["lines"]["rick"]["via"]) == (False, False, None)
    assert (status["sms_transport"], status["voice_transport"]) == ("twilio", "twilio_click_to_call")
    assert status["connected"] is True      # Biggy's number still works; the panel shows each line separately


def test_history_is_ready_from_the_handset_journal_without_twilio(wire, tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", tmp_path / "missing.json")
    assert biggy_phone.phone_status()["history_ready"] is False
    wire.handset.rows = [{"kind": "call", "direction": "outbound-handset", "from": "Your number (this phone)", "to": TO, "status": "dialing",
                          "date": format_datetime(datetime(2026, 11, 12, 14, 0, tzinfo=timezone.utc))}]
    assert biggy_phone.phone_status()["history_ready"] is True
    assert [i["status"] for i in biggy_phone.phone_history()["items"]] == ["dialing"]
    assert wire.twilio == []


def test_history_merges_both_lines_newest_first_by_real_time(wire):
    wire.handset.rows = [{"kind": "sms", "direction": "outbound-handset", "from": "Your number (this phone)", "to": TO, "status": "sent",
                          "date": format_datetime(datetime(2026, 11, 12, 14, 0, tzinfo=timezone.utc))}]
    wire.messages = [{"direction": "outbound-api", "from": "+18505550100", "to": TO, "body": "old", "status": "delivered", "date_sent": "Wed, 26 Aug 2026 15:00:00 +0000"},
                     {"direction": "outbound-api", "from": "+18505550100", "to": TO, "body": "newer", "status": "delivered", "date_sent": "Mon, 02 Nov 2026 09:00:00 +0000"}]
    wire.calls = [{"direction": "outbound-api", "from": "+18505550100", "to": TO, "status": "completed", "duration": "12", "start_time": "Tue, 10 Nov 2026 18:30:00 +0000"}]
    items = biggy_phone.phone_history()["items"]
    assert [i["date"][5:11] for i in items] == ["12 Nov", "10 Nov", "02 Nov", "26 Aug"]
    assert items[0]["direction"] == "outbound-handset"


def test_contacts_come_from_the_rolodex_grouped_by_org_or_label(wire, monkeypatch):
    monkeypatch.setattr("api.pa_rolodex.people_with_phones", lambda: [
        {"name": "Tom Example", "phones": [{"label": "work", "number": "(205) 555-0199"}, {"label": "home", "number": "205-555-0198"}], "org": "EGS", "labels": []},
        {"name": "Pat Label", "phones": [{"number": "850-555-0142"}], "org": "", "labels": ["EGS Work"]},
        {"name": "Long Form", "phones": [{"number": "8505550144"}], "org": "Engineering Group of the Southeast", "labels": []},
        {"name": "Neighbor", "phones": [{"number": "8505550143"}], "org": "Legs Diamond LLC", "labels": ["Family"]},
        {"name": "Bad Number", "phones": [{"number": "12"}], "org": "EGS", "labels": []},
    ])
    contacts = biggy_phone.phone_status()["contacts"]
    assert contacts == {
        "EGS": [{"name": "Long Form", "number": "+18505550144"}, {"name": "Pat Label", "number": "+18505550142"},
                {"name": "Tom Example", "number": "+12055550199"}],
        "Personal": [{"name": "Neighbor", "number": "+18505550143"}],
    }


def test_hand_kept_list_is_retired(wire, monkeypatch):
    wire.config(contacts={
        "EGS": [{"name": "Only On The Old List", "number": "850-555-0151"}],
        "Personal": [{"name": "Old Personal", "number": "8505550152"}],
    })
    monkeypatch.setattr("api.pa_rolodex.people_with_phones", lambda: [
        {"name": "Sam Current", "phones": [{"number": "611"}, {"number": "850-555-0160"}, {"number": "1-850-555-0150"}], "org": "", "labels": ["EGS", "EGS Dothan"]},
        {"name": "Zed Google", "phones": [{"number": "18505550152"}], "org": "", "labels": ["Work"]},
        {"name": "Short Code", "phones": [{"number": "611"}, {"number": "555-0100"}], "org": "", "labels": []},
    ])
    assert biggy_phone.phone_status()["contacts"] == {
        "EGS": [{"name": "Sam Current", "number": "+18505550160"}],
        "Personal": [{"name": "Zed Google", "number": "+18505550152"}],
    }


def test_contacts_are_empty_not_stale_when_the_rolodex_is_unavailable(wire):
    wire.config(contacts={"EGS": [{"name": "Dispatch", "number": "(850) 555-0102"}], "Personal": []})
    assert biggy_phone.phone_status()["contacts"] == {"EGS": [], "Personal": []}


@pytest.mark.parametrize("given, expected", [("(850) 555-0101", "+18505550101"), ("1-850-555-0101", "+18505550101"),
                                             ("+44 20 7946 0958", "+442079460958")])
def test_numbers_are_normalised(given, expected):
    assert biggy_phone._phone(given) == expected


@pytest.mark.parametrize("given", ["611", "555-0100", "28505550101", ""])
def test_numbers_that_cannot_be_dialled_are_refused(given):
    with pytest.raises(ValueError):
        biggy_phone._phone(given)
