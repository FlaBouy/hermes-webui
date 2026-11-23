"""Regression tests for Planner Android adb phone-device connection."""

from types import SimpleNamespace

import pytest

from api import pa_phone_device as phone


class _Proc:
    def __init__(self, stdout=b"", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


_DUMP = (
    '<?xml version="1.0"?>'
    '<hierarchy rotation="0">'
    '<node text="Inbox" password="false" content-desc=""/>'
    "</hierarchy>"
)


def _authorized_run(dump=_DUMP):
    def fake_run(args, *, check=True):
        joined = " ".join(args)
        if args == ["devices"]:
            return "List of devices attached\nSERIAL\tdevice\n"
        if "uiautomator" in joined:
            return ""
        if "cat" in joined:
            return dump
        raise AssertionError(f"unexpected adb args: {args}")

    return fake_run


def test_devices_returns_structured_status_when_adb_list_fails(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")

    def boom(*_a, **_k):
        raise ValueError("Phone command failed. Check that the phone is connected, unlocked and authorized.")

    monkeypatch.setattr(phone, "run", boom)
    status = phone.devices()
    assert status["devices"] == []
    assert status["ready"] is False
    assert "USB" in status["detail"] or "authorized" in status["detail"].lower()


def test_devices_reports_unauthorized_without_ready(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(
        phone,
        "run",
        lambda *_a, **_k: "List of devices attached\nSERIAL\tunauthorized\n",
    )
    status = phone.devices()
    assert status["ready"] is False
    assert status["devices"] == [{"id": "SERIAL", "state": "unauthorized", "name": ""}]   # unknown serial: no name
    assert "debugging prompt" in status["detail"]


def test_known_devices_get_meaningful_names():
    assert phone.device_name("adb-R3GL90K2ZZV-y9PVK4._adb-tls-connect._tcp") == "S26 phone"
    assert phone.device_name("adb-RFAT807PHHD-NjQkAQ._adb-tls-connect._tcp") == "Watch5 Pro"
    assert phone.device_name("R3GL90K2ZZV") == "S26 phone"


def test_read_succeeds_when_cleanup_rm_fails_and_surfaces_warning(monkeypatch):
    """Successful accessibility dump must not be discarded by a failed temp cleanup."""
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(phone, "run", _authorized_run())
    monkeypatch.setattr(phone, "_cleanup_window_dump", lambda _ident: False)
    result = phone.operate({"device": "SERIAL", "action": "read"})
    assert "Inbox" in result["text"]
    assert "warning" in result
    assert "argus-window.xml" in result["warning"]
    assert "cleanup failed" in result["detail"].lower()


def test_read_cleanup_success_omits_warning(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(phone, "run", _authorized_run())
    monkeypatch.setattr(phone, "_cleanup_window_dump", lambda _ident: True)
    result = phone.operate({"device": "SERIAL", "action": "read"})
    assert "Inbox" in result["text"]
    assert "warning" not in result
    assert "cleanup failed" not in result["detail"].lower()


def test_read_still_cleans_up_after_dump_failure(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    cleaned = {"called": False}

    def fake_run(args, *, check=True):
        joined = " ".join(args)
        if args == ["devices"]:
            return "List of devices attached\nSERIAL\tdevice\n"
        if "uiautomator" in joined:
            raise ValueError("Phone command failed. Check that the phone is connected, unlocked and authorized.")
        raise AssertionError(f"unexpected adb args: {args}")

    def fake_cleanup(_ident):
        cleaned["called"] = True
        return True

    monkeypatch.setattr(phone, "run", fake_run)
    monkeypatch.setattr(phone, "_cleanup_window_dump", fake_cleanup)
    with pytest.raises(ValueError, match="Phone command failed"):
        phone.operate({"device": "SERIAL", "action": "read"})
    assert cleaned["called"] is True


def test_cleanup_window_dump_false_on_nonzero(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(
        phone.subprocess,
        "run",
        lambda *_a, **_k: _Proc(stdout=b"", returncode=1),
    )
    assert phone._cleanup_window_dump("SERIAL") is False


def test_cleanup_window_dump_true_on_zero(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(
        phone.subprocess,
        "run",
        lambda *_a, **_k: _Proc(stdout=b"", returncode=0),
    )
    assert phone._cleanup_window_dump("SERIAL") is True


def test_run_check_false_does_not_raise_on_nonzero(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(
        phone.subprocess,
        "run",
        lambda *_a, **_k: _Proc(stdout=b"", returncode=1),
    )
    assert phone.run(["shell", "rm", "-f", "/sdcard/argus-window.xml"], check=False) == ""


def test_parse_endpoint_rejects_public_ip():
    with pytest.raises(ValueError, match="private LAN"):
        phone._parse_endpoint("8.8.8.8:5555")


def test_parse_endpoint_accepts_rfc1918():
    assert phone._parse_endpoint("192.168.0.189:42827") == "192.168.0.189:42827"


def test_wireless_connect_uses_adb_connect(monkeypatch):
    captured = []

    def fake_run(args, *, check=True):
        captured.append(args)
        if args[:1] == ["connect"]:
            return "connected to 192.168.0.189:42827\n"
        if args == ["devices"]:
            return "List of devices attached\n192.168.0.189:42827\tdevice\n"
        return ""

    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(phone, "run", fake_run)
    monkeypatch.setattr(phone, "_bonjour_wireless_endpoints", lambda: [])
    status = phone.operate({"action": "connect", "endpoint": "192.168.0.189:42827"})
    assert ["connect", "192.168.0.189:42827"] in captured
    assert status["ready"] is True
    assert status["devices"][0]["id"] == "192.168.0.189:42827"


def test_wireless_pair_requires_six_digit_code(monkeypatch):
    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    with pytest.raises(ValueError, match="6-digit"):
        phone.operate({"action": "pair", "endpoint": "192.168.0.189:37123", "pair_code": "12"})


def test_devices_reconnects_when_empty(monkeypatch):
    calls = {"n": 0}

    def fake_run(args, *, check=True):
        if args == ["devices"]:
            calls["n"] += 1
            if calls["n"] == 1:
                return "List of devices attached\n"
            return "List of devices attached\n192.168.0.189:42827\tdevice\n"
        if args[:1] == ["connect"]:
            return "connected to 192.168.0.189:42827\n"
        return ""

    monkeypatch.setattr(phone, "adb_path", lambda: "/fake/adb")
    monkeypatch.setattr(phone, "run", fake_run)
    monkeypatch.setattr(phone, "_bonjour_wireless_endpoints", lambda: ["192.168.0.189:42827"])
    status = phone.devices()
    assert status["ready"] is True
    assert status["devices"][0]["id"] == "192.168.0.189:42827"


def test_handle_get_returns_devices_payload_not_400_on_list_failure(monkeypatch):
    monkeypatch.setattr(
        phone,
        "devices",
        lambda: {"devices": [], "ready": False, "detail": "No phone detected."},
    )
    captured = {}

    def fake_j(_handler, payload, status=200, **_k):
        captured["payload"] = payload
        captured["status"] = status
        return payload

    monkeypatch.setattr("api.helpers.j", fake_j)
    handler = SimpleNamespace(headers={}, rfile=SimpleNamespace(read=lambda _n: b""))
    phone.handle(handler, parsed=None, post=False)
    assert captured["status"] == 200
    assert captured["payload"]["ready"] is False
    assert captured["payload"]["devices"] == []
