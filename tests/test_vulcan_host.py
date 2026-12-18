"""VULCAN K8 shutdown/restart (Rick 2026-12-14 11:04): fixed commands, refused while a job runs."""
import io, json, subprocess, types
import pytest
from api import printer_bridge as pb


@pytest.fixture(autouse=True)
def _ev_file(monkeypatch, tmp_path):
    from api import vulcan_controls as _vc
    monkeypatch.setattr(_vc, "_loaded_events", lambda: False)   # no ssh to the K8 in tests
    monkeypatch.setattr(_vc, "_plugins_ok", lambda: True)          # no K8 plugin list in tests
    from api import vulcan_lockout as _lk                           # Lockout files in tmp, enabled (never Rick's)
    monkeypatch.setattr(_lk, "DIR", str(tmp_path))
    monkeypatch.setattr(_lk, "STATE_FILE", str(tmp_path / "lockout.json"))
    monkeypatch.setattr(_lk, "PIN_FILE", str(tmp_path / "lockout.pin"))
    _lk._write_private(_lk.STATE_FILE, {"engaged": False, "fails": 0, "blockedUntil": 0})


def _handler(body):
    raw = json.dumps(body).encode()
    h = types.SimpleNamespace(rfile=io.BytesIO(raw))
    h.headers = types.SimpleNamespace(get=lambda k, d=None: str(len(raw)) if k == "Content-Length" else d,
                                      get_content_type=lambda: "application/json")
    return h


def _call(body, monkeypatch, state="Operational", rc=0, scripts=False, events=False):
    sent, ran = {}, []
    monkeypatch.setattr(pb, "api_key", lambda: "" if state == "Not configured" else "k")
    monkeypatch.setattr(pb, "octo", lambda path, body=None: {"state": state})
    from api import vulcan_controls as vc
    monkeypatch.setattr(vc, "_connection_scripts", lambda live=True: scripts)
    monkeypatch.setattr(vc, "_gcode_events", lambda settings=None, live=True: events)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=rc))
    monkeypatch.setattr(pb, "_power_run", lambda cmd, key, t, ok: subprocess.run(cmd) if ok() or True else None)   # review 94: two-step run
    def respond(h, payload, status=200):
        sent.update(payload=payload, status=status)
    pb.host_power(_handler(body), "POST", respond)
    return sent, ran


def test_restart_and_shutdown_send_fixed_commands(monkeypatch):
    sent, ran = _call({"action": "restart", "confirm": True}, monkeypatch)
    assert sent["payload"] == {"accepted": True, "action": "restart"}
    assert ran[0][-2] == "flabouy@192.168.0.127" and "reboot" in ran[0][-1] and "poweroff" not in ran[0][-1]
    assert "StrictHostKeyChecking=yes" in ran[0] and "BatchMode=yes" in ran[0]
    sent, ran = _call({"action": "shutdown", "confirm": True}, monkeypatch)
    assert "poweroff" in ran[0][-1] and "reboot" not in ran[0][-1]


def test_refused_while_printing_or_unconfirmed(monkeypatch):
    sent, ran = _call({"action": "shutdown", "confirm": True}, monkeypatch, state="Printing")
    assert sent["status"] == 409 and not ran
    sent, ran = _call({"action": "shutdown"}, monkeypatch)
    assert sent["status"] == 400 and not ran
    sent, ran = _call({"action": "rm -rf", "confirm": True}, monkeypatch)
    assert sent["status"] == 400 and not ran


def test_k8_rejects(monkeypatch):
    sent, _ = _call({"action": "restart", "confirm": True}, monkeypatch, rc=1)
    assert sent["status"] == 502


def test_buttons_and_route_wired():
    js = open("static/biggy-printer.js").read()
    assert 'data-host="restart"' in js and 'data-host="shutdown"' in js and "/api/biggy/printer/host" in js
    routes = open("api/routes.py").read()
    assert "'/api/biggy/printer/host'" in routes and "from api.printer_bridge import host_power" in routes


def test_power_fails_closed(monkeypatch):
    sent, ran = _call({"action": "restart", "confirm": True}, monkeypatch, state="Not configured")
    assert sent["status"] == 409 and not ran
    sent, _ = _call({"action": "restart", "confirm": True}, monkeypatch, rc=255)
    assert sent["status"] == 502


def test_power_reads_job_state_and_force(monkeypatch):
    from urllib import error
    sent, ran = _call({"action": "restart", "confirm": True}, monkeypatch, state="Printing")
    assert sent["status"] == 409 and not ran
    def down(path, body=None):
        raise error.URLError("no route")
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")         # unknown connect G-code: Restart needs commissioning
    for force, want in ((False, 409), (True, 200)):
        monkeypatch.setattr(pb, "api_key", lambda: "k")
        monkeypatch.setattr(pb, "octo", down)
        ran = []
        monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0))
        monkeypatch.setattr(pb, "_power_run", lambda cmd, key, t, ok: subprocess.run(cmd) if ok() or True else None)   # review 94: two-step run
        out = {}
        pb.host_power(_handler({"action": "restart", "confirm": True, "force": force}), "POST",
                      lambda h, payload, status=200: out.update(payload=payload, status=status))
        assert out["status"] == want and bool(ran) == force


def test_restart_locked_when_connect_runs_gcode(monkeypatch):
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    sent, ran = _call({"action": "restart", "confirm": True}, monkeypatch, scripts=True)
    assert sent["status"] == 403 and not ran
    sent, ran = _call({"action": "shutdown", "confirm": True}, monkeypatch, scripts=True)
    assert sent["payload"] == {"accepted": True, "action": "shutdown"}


def test_power_events_and_unreachable_restart(monkeypatch):
    from urllib import error
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    sent, ran = _call({"action": "shutdown", "confirm": True}, monkeypatch, events=True)
    assert sent["status"] == 403 and not ran                         # Shutdown event can send G-code
    def down(path, body=None):
        raise error.URLError("no route")
    for action, want in (("restart", 403), ("shutdown", 200)):
        monkeypatch.setattr(pb, "octo", down)
        ran = []
        monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0))
        monkeypatch.setattr(pb, "_power_run", lambda cmd, key, t, ok: subprocess.run(cmd) if ok() or True else None)   # review 94: two-step run
        out = {}
        pb.host_power(_handler({"action": action, "confirm": True, "force": True}), "POST",
                      lambda h, payload, status=200: out.update(payload=payload, status=status))
        assert out["status"] == want and bool(ran) == (want == 200)


def test_power_reads_state_again(monkeypatch):
    seq = iter(["Operational", "Printing"])
    sent, ran = {}, []
    monkeypatch.setattr(pb, "api_key", lambda: "k")
    monkeypatch.setattr(pb, "octo", lambda path, body=None: {"state": next(seq)})
    from api import vulcan_controls as vc
    monkeypatch.setattr(vc, "_connection_scripts", lambda live=True: False)
    monkeypatch.setattr(vc, "_gcode_events", lambda settings=None, live=True: False)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0))
    monkeypatch.setattr(pb, "_power_run", lambda cmd, key, t, ok: subprocess.run(cmd) if ok() or True else None)   # review 94: two-step run
    pb.host_power(_handler({"action": "shutdown", "confirm": True}), "POST",
                  lambda h, payload, status=200: sent.update(payload=payload, status=status))
    assert sent["status"] == 409 and not ran


def test_power_state_must_agree(monkeypatch):
    from urllib import error
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    calls = iter([{"state": "Operational"}, None])
    def octo(path, body=None):
        v = next(calls)
        if v is None:
            raise error.URLError("gone")
        return v
    sent, ran = {}, []
    monkeypatch.setattr(pb, "api_key", lambda: "k")
    monkeypatch.setattr(pb, "octo", octo)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0))
    monkeypatch.setattr(pb, "_power_run", lambda cmd, key, t, ok: subprocess.run(cmd) if ok() or True else None)   # review 94: two-step run
    pb.host_power(_handler({"action": "restart", "confirm": True, "force": True}), "POST",
                  lambda h, payload, status=200: sent.update(payload=payload, status=status))
    assert sent["status"] == 409 and not ran


def test_remote_power_checks_on_the_k8():
    import shlex
    raw = {}
    orig = shlex.quote
    shlex.quote = lambda c: raw.setdefault("c", c)
    try:
        pb.remote_power("shutdown", 123.0, False)
    finally:
        shlex.quote = orig
    c = raw["c"]
    assert "sys.stdin.readline()" in c and "/api/job" in c and "'poweroff'" in c and "123.0" in c
    assert "X-Api-Key':k" in c                                     # the key comes from stdin, not the command line


def test_power_waits_for_uploads(monkeypatch):
    from api import vulcan_controls as vc
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    monkeypatch.setattr(pb, "time", __import__("types").SimpleNamespace(monotonic=lambda: 0.0, time=__import__("time").time))
    vc._files_lock.acquire()
    try:
        held = {"t": 0.0}
        import time as real
        pb.time.monotonic = lambda: held.__setitem__("t", held["t"] + 20) or held["t"]   # budget spent while waiting
        sent, ran = _call({"action": "restart", "confirm": True}, monkeypatch)
    finally:
        vc._files_lock.release()
    assert sent["status"] == 409 and not ran


def test_remote_power_checks_gcode_when_locked():
    import shlex
    raw = {}
    orig = shlex.quote
    shlex.quote = lambda c: raw.setdefault("c", c)
    try:
        pb.remote_power("restart", 1.0, False, True)
    finally:
        shlex.quote = orig
    c = raw["c"]
    assert "config-at-start.yaml" in c and "/api/settings" in c and "afterPrinterConnected" in c and "sys.exit(5)" in c


def test_review55_slow_checks_refused_in_time(monkeypatch):
    import time as _t
    from api import vulcan_controls as vc
    monkeypatch.setattr(vc, "commissioned", lambda: False)
    t = _t.monotonic()
    sent, ran = _call({"action": "restart", "confirm": True}, monkeypatch)
    monkeypatch.setattr(vc, "_connection_scripts", lambda live=True: _t.sleep(20) or False)
    sent, ran = {}, []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0))
    monkeypatch.setattr(pb, "_power_run", lambda cmd, key, t, ok: subprocess.run(cmd) if ok() or True else None)   # review 94: two-step run
    t = _t.monotonic()
    pb.host_power(_handler({"action": "restart", "confirm": True}), "POST",
                  lambda h, payload, status=200: sent.update(payload=payload, status=status))
    took = _t.monotonic() - t
    assert sent["status"] == 409 and "Nothing was sent" in sent["payload"]["error"] and not ran
    assert took < 16                                    # the page gives up at 25 s
