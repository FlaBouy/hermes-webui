"""Contracts for Biggy's phone cockpit: status, confirmation, Biggy's Twilio line, and the panel wiring.

Rick's own line through the handset is covered in test_pa_phone_handset.py; the rule that the two
lines never stand in for each other is covered in test_biggy_phone_lines.py. Inside a test run the
handset link is off, so "My number" is unavailable here by design.
"""

import inspect
import json
from pathlib import Path

import pytest

from api import biggy_phone


ROOT = Path(__file__).resolve().parents[1]
BRAND = (ROOT / "static" / "biggy-brand.js").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _fresh_status_checks():
    """phone_status keeps its slow checks for 30 s; each test supplies its own."""
    biggy_phone._CHECKS.clear()
    yield
    biggy_phone._CHECKS.clear()


def _config(tmp_path: Path, **overrides) -> Path:
    payload = {
        "device_label": "Galaxy S25 Ultra",
        "carrier": "Verizon",
        "account_sid": "AC1234567890",
        "auth_token": "secret-token",
        "from_number": "+18505550100",
        "twilio_sms_enabled": True,
        "voice_url": "https://example.invalid/twiml",
        "bridge_device_number": "+18505550199",
    }
    payload.update(overrides)
    path = tmp_path / "biggy-phone.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _no_twilio(*_args, **_kwargs):
    raise AssertionError("Twilio must not be contacted")


def test_phone_is_disconnected_without_profile_config(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", tmp_path / "missing.json")
    status = biggy_phone.phone_status()
    assert status["state"] == "disconnected"
    assert status["connected"] is False
    assert status["device_label"] == "Phone"      # no hard-coded handset model: the linked phone names itself
    assert status["carrier"] == "Verizon"
    assert status["lines"]["biggy"]["detail"] == "Biggy's line is not configured."
    assert "auth_token" not in json.dumps(status)


def test_phone_status_never_exposes_twilio_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path, contacts={"EGS": [{"name": "Dispatch", "number": "(850) 555-0102"}], "Personal": []}))
    status = biggy_phone.phone_status()
    rendered = json.dumps(status)
    assert status["state"] == "ready"
    assert status["connected"] is True
    assert status["sms_transport"] == "twilio"
    assert status["lines"]["rick"]["via"] is None
    assert status["lines"]["biggy"] == {"label": "Biggy's number", "sms_ready": True, "voice_ready": True, "via": "twilio", "detail": "ready"}
    assert "secret-token" not in rendered
    assert "account_sid" not in rendered
    assert status["contacts"] == {"EGS": [], "Personal": []}      # the hand-kept list is retired; Google Contacts is off inside a test run


def test_google_messages_is_retired():
    assert not (ROOT / "api" / "google_messages_bridge.py").exists()
    assert not (ROOT / "scripts" / "biggy_google_messages_bridge.mjs").exists()
    assert not (ROOT / "scripts" / "launch_biggy_google_messages.sh").exists()
    source = inspect.getsource(biggy_phone)
    assert "google_messages" not in source and "send_google_message" not in source
    assert "google_messages" not in BRAND and "Google Messages" not in BRAND


def test_status_no_longer_reports_a_google_route(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    status = biggy_phone.phone_status()
    for retired in ("google_messages", "sms_primary", "twilio_fallback_ready", "twilio_fallback_detail"):
        assert retired not in status


def test_sms_requires_explicit_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    with pytest.raises(PermissionError, match="confirmation"):
        biggy_phone.send_sms({"to": "+18505550101", "body": "Test", "confirmed": False})


def test_call_requires_explicit_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    with pytest.raises(PermissionError, match="confirmation"):
        biggy_phone.start_call({"to": "+18505550101", "confirmed": False})


def test_text_with_no_line_means_ricks_number_and_never_biggys(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    monkeypatch.setattr(biggy_phone, "_twilio_request", _no_twilio)
    with pytest.raises(RuntimeError, match="Nothing was sent. Your phone is not linked"):
        biggy_phone.send_sms({"to": "(850) 555-0101", "body": "Test", "confirmed": True})


def test_call_with_no_line_means_ricks_number_and_never_biggys(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    monkeypatch.setattr(biggy_phone, "_twilio_request", _no_twilio)
    with pytest.raises(RuntimeError, match="Nothing was dialled. Your phone is not linked"):
        biggy_phone.start_call({"to": "+18505550101", "confirmed": True})


def test_confirmed_text_on_biggys_number_uses_twilio(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    captured = {}

    def fake_request(cfg, resource, *, method="GET", data=None):
        captured.update(resource=resource, method=method, data=data)
        return {"sid": "SM123", "status": "queued"}

    monkeypatch.setattr(biggy_phone, "_twilio_request", fake_request)
    result = biggy_phone.send_sms({"to": "(850) 555-0101", "body": "Test", "line": "biggy", "confirmed": True})

    assert result == {
        "schema": "biggy.phone.sms.v1",
        "ok": True,
        "transport": "twilio",
        "sid": "SM123",
        "status": "queued",
        "line": "biggy",
        "detail": "Text queued to +18505550101 from Biggy's number, not yours.",
    }
    assert captured == {
        "resource": "Messages.json",
        "method": "POST",
        "data": {"To": "+18505550101", "From": "+18505550100", "Body": "Test"},
    }


def test_biggys_number_includes_messaging_service_when_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(
        tmp_path,
        messaging_service_sid="MGaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    ))
    captured = {}

    def fake_request(cfg, resource, *, method="GET", data=None):
        captured.update(data=data)
        return {"sid": "SM123", "status": "queued"}

    monkeypatch.setattr(biggy_phone, "_twilio_request", fake_request)
    biggy_phone.send_sms({"to": "+18505550101", "body": "Test", "line": "biggy", "confirmed": True})
    assert captured["data"]["MessagingServiceSid"] == "MGaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def test_biggys_number_texts_are_blocked_until_carrier_registration_is_active(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(
        tmp_path,
        twilio_sms_enabled=False,
        twilio_sms_block_reason="A2P registration pending (Twilio 30034).",
    ))
    monkeypatch.setattr(biggy_phone, "_twilio_request", _no_twilio)
    status = biggy_phone.phone_status()
    assert status["sms_ready"] is False
    assert status["voice_ready"] is True
    assert status["twilio_configured"] is True
    assert status["lines"]["biggy"]["sms_ready"] is False
    assert "30034" in status["lines"]["biggy"]["detail"]
    with pytest.raises(RuntimeError, match="cannot text yet: A2P registration pending"):
        biggy_phone.send_sms({"to": "+18505550101", "body": "Test", "line": "biggy", "confirmed": True})


def test_confirmed_call_on_biggys_number_uses_click_to_call_bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(biggy_phone, "_PROFILE_CONFIG", _config(tmp_path))
    captured = {}

    def fake_request(cfg, resource, *, method="GET", data=None):
        captured.update(resource=resource, method=method, data=data)
        return {"sid": "CA123", "status": "queued"}

    monkeypatch.setattr(biggy_phone, "_twilio_request", fake_request)
    result = biggy_phone.start_call({"to": "+18505550101", "line": "biggy", "confirmed": True})

    assert result == {"schema": "biggy.phone.call.v1", "ok": True, "transport": "twilio_click_to_call", "sid": "CA123", "status": "queued", "line": "biggy",
                      "detail": "Biggy's number is ringing your phone first, then it will connect +18505550101. They will see Biggy's number."}
    assert captured == {
        "resource": "Calls.json",
        "method": "POST",
        "data": {
            "To": "+18505550199",
            "From": "+18505550100",
            "Twiml": '<Response><Say>Connecting your call.</Say><Dial callerId="+18505550100"><Number>+18505550101</Number></Dial></Response>',
        },
    }


def test_phone_rail_sits_directly_below_filter():
    categories = BRAND[BRAND.index("const TRAVEL_CATEGORIES"):]
    assert categories.index("'Filter'") < categories.index("'Phone'") < categories.index("'Travel'")
    assert 'data-biggy-operator-panel="phone"' in BRAND
    assert "/api/biggy/phone/status" in BRAND
    assert "/api/biggy/phone/history" in BRAND
    assert "/api/biggy/phone/sms/send" in BRAND
    assert "/api/biggy/phone/call/start" in BRAND
    assert "operatorHeading(String(phone.device_label || 'Phone'))" in BRAND
    assert "operatorHeading('Galaxy S25 Ultra')" not in BRAND
    assert "Verizon" in BRAND
    assert "window.confirm(`Send this text" in BRAND
    assert "`Call ${to} from ${phoneLineName(line)}?`" in BRAND
    assert "phoneLineField(phone, 'sms')" in BRAND
    assert "phoneLineField(phone, 'call')" in BRAND
    assert "'Send from' : 'Call from'" in BRAND
    assert "{ to, body, line, confirmed: true }" in BRAND
    assert "{ to, line, confirmed: true }" in BRAND
    assert "String(result.detail ||" in BRAND
    assert "My number ·" in BRAND
    assert "People see Biggy's number, not yours." in BRAND
    assert "renderPhoneContacts(panel, phone, [sms, call])" in BRAND
    assert "['EGS', 'Personal']" in BRAND
    assert "openPhoneContactCard(panel, label, contacts, forms)" in BRAND
    assert "biggy-phone-contact-card" in BRAND
    assert "Back to Phone" in BRAND
    assert "const primaryView = Array.from(panel.childNodes)" in BRAND
