"""VULCAN Lockout (Rick 2026-12-15 04:43/04:53): lock without PIN, enable with Rick's PIN, fail closed."""
import json
import os
import time

import pytest

from api import vulcan_controls as vc
from api import vulcan_lockout as lk


@pytest.fixture(autouse=True)
def _tmp_lockout(monkeypatch, tmp_path):
    monkeypatch.setattr(lk, "DIR", str(tmp_path))
    monkeypatch.setattr(lk, "STATE_FILE", str(tmp_path / "lockout.json"))
    monkeypatch.setattr(lk, "PIN_FILE", str(tmp_path / "lockout.pin"))
    monkeypatch.setattr(lk, "SCRYPT", {"n": 2 ** 10, "r": 8, "p": 1})   # quick in tests
    monkeypatch.setattr(vc, "_loaded_events", lambda: False)
    monkeypatch.setattr(vc, "_plugins_ok", lambda: True)
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    sent = []

    def fake_api(method, path, body=None, timeout=10):
        if method == "GET" and path == "job":
            return {"state": "Operational"}
        if method == "GET" and path == "settings":
            return {"system": {"events": {"enabled": False}}}
        sent.append((method, path, body))
        return {}
    monkeypatch.setattr(vc, "api", fake_api)
    return sent


def _pin(p="2468"):
    lk._write_private(lk.PIN_FILE, lk.make_pin_record(p))


def test_default_is_locked_out():
    assert lk.engaged() is True
    assert lk.view()["engaged"] is True and lk.view()["pinSet"] is False


def test_loosened_or_bad_state_file_is_locked(tmp_path):
    lk._write_private(lk.STATE_FILE, {"engaged": False, "fails": 0, "blockedUntil": 0})
    assert lk.engaged() is False
    os.chmod(lk.STATE_FILE, 0o644)
    assert lk.engaged() is True
    os.chmod(lk.STATE_FILE, 0o600)
    with open(lk.STATE_FILE, "w") as fh:
        fh.write("not json")
    assert lk.engaged() is True


def test_enable_needs_pin_set_then_right_pin():
    assert lk.set_engaged(False, "2468")[0] == 409            # no PIN yet
    _pin()
    assert lk.set_engaged(False, "1111")[0] == 403
    assert lk.engaged() is True
    st, d = lk.set_engaged(False, "2468")
    assert st == 200 and lk.engaged() is False
    st, d = lk.set_engaged(True)                              # locking needs no PIN
    assert st == 200 and lk.engaged() is True


def test_five_wrong_pins_block_enable():
    _pin()
    for _ in range(5):
        assert lk.set_engaged(False, "0000")[0] == 403
    assert lk.set_engaged(False, "2468")[0] == 429            # even the right PIN waits
    assert lk.view()["blockedFor"] > 0
    s = json.load(open(lk.STATE_FILE))
    s["blockedUntil"] = time.time() - 1
    lk._write_private(lk.STATE_FILE, s)
    assert lk.set_engaged(False, "2468")[0] == 200


def test_pin_never_stored_plain():
    _pin("97531")
    assert "97531" not in open(lk.PIN_FILE).read()
    assert os.stat(lk.PIN_FILE).st_mode & 0o077 == 0


def test_machine_ops_refused_while_locked_out(_tmp_lockout):
    st, d = vc.run({"op": "fan", "on": True, "confirm": True})
    assert st == 403 and "locked out" in d["error"]
    st, d = vc.run({"op": "jog", "axis": "x", "step": 1, "confirm": True})
    assert st == 403 and "locked out" in d["error"]
    assert _tmp_lockout == []                                  # nothing reached VulcanPrint


def test_pause_and_cancel_pass_the_lockout_gate():
    st, d = vc.run({"op": "job", "action": "cancel", "confirm": True})
    assert "locked out" not in (d.get("error") or "")           # stopped later by its own checks, not the lockout
    st, d = vc.run({"op": "job", "action": "resume", "confirm": True})
    assert st == 403 and "locked out" in d["error"]


def test_enabled_and_commissioned_passes_gate(_tmp_lockout):
    _pin()
    lk.set_engaged(False, "2468")
    st, d = vc.run({"op": "fan", "on": True, "confirm": True})
    assert "locked out" not in (d.get("error") or "")


def test_not_commissioned_still_refused_when_enabled(monkeypatch):
    _pin()
    lk.set_engaged(False, "2468")
    monkeypatch.delenv("HEPH_ENDER_CONTROLS")
    st, d = vc.run({"op": "fan", "on": True, "confirm": True})
    assert st == 403


def test_lockout_op_through_run():
    _pin()
    st, d = vc.run({"op": "lockout", "engage": False, "pin": "2468", "confirm": True})
    assert st == 200 and d["lockout"]["engaged"] is False
    st, d = vc.run({"op": "lockout", "engage": True, "confirm": True})
    assert st == 200 and d["lockout"]["engaged"] is True
    assert vc.run({"op": "lockout", "confirm": True})[0] == 400


def test_page_fields():
    f = vc._lock_fields()
    assert f["commissionedEnv"] is True and f["commissioned"] is False and f["lockout"]["engaged"] is True


def test_review83_enabled_but_blocked_is_locked(tmp_path, monkeypatch):
    import time as _t
    from api import vulcan_lockout as lk
    lk._write_private(lk.STATE_FILE, {"engaged": False, "fails": 5, "blockedUntil": _t.time() + 900})
    assert lk.engaged() is True


def test_review86_enabled_with_failed_tries_is_locked(tmp_path, monkeypatch):
    from api import vulcan_lockout as lk
    lk._write_private(lk.STATE_FILE, {"engaged": False, "fails": 2, "blockedUntil": 0})
    assert lk.engaged() is True
