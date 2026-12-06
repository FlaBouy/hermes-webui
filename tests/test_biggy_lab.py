"""TOOLS > LAB status: scope probe parsing, caching, printer placeholder, route wiring."""
import types

from api import biggy_lab


def _runner(stdout):
    calls = []

    def run(args, **kw):
        calls.append(args)
        return types.SimpleNamespace(stdout=stdout, returncode=0)
    return run, calls


def test_scope_states():
    for out, state, label in (("SCOPE=1 SHARPCAP=1\r\n", "ready", "READY"),
                              ("SCOPE=1 SHARPCAP=0", "app_off", "APP OFF"),
                              ("SCOPE=0 SHARPCAP=1", "not_seen", "NOT SEEN"),
                              ("", "td_unreachable", "TD ?")):
        run, calls = _runner(out)
        r = biggy_lab._probe_scope(run=run)
        assert (r["state"], r["label"]) == (state, label)
        assert calls[0][0] == "/usr/bin/ssh" and "td" in calls[0] and "BatchMode=yes" in calls[0]


def test_probe_exception_is_unreachable():
    def boom(*a, **k):
        raise TimeoutError
    assert biggy_lab._probe_scope(run=boom)["state"] == "td_unreachable"


def test_cache_holds_30s():
    biggy_lab._cache.update(at=0.0, value=None)
    n = {"calls": 0}

    def probe():
        n["calls"] += 1
        return {"state": "ready", "label": "READY", "detail": "x"}
    biggy_lab.scope_status(now=1000.0, probe=probe)
    biggy_lab.scope_status(now=1020.0, probe=probe)
    assert n["calls"] == 1
    biggy_lab.scope_status(now=1031.0, probe=probe)
    assert n["calls"] == 2


def test_printer_not_onboarded():
    assert biggy_lab.printer_status()["state"] == "not_onboarded"


def test_handle_only_its_path():
    sent = {}
    biggy_lab._cache.update(at=1e12, value={"state": "ready", "label": "READY", "detail": "x"})
    assert biggy_lab.handle(None, types.SimpleNamespace(path="/api/biggy/lab/other"), None) is False
    assert biggy_lab.handle("h", types.SimpleNamespace(path="/api/biggy/lab/status"),
                            lambda h, payload: sent.update(payload)) is True
    assert sent["scope"]["state"] == "ready" and sent["printer"]["state"] == "not_onboarded"
    biggy_lab._cache.update(at=0.0, value=None)


def test_route_and_frontend_wired():
    routes = open("api/routes.py").read()
    assert "'/api/biggy/lab/status'" in routes and "from api.biggy_lab import handle" in routes
    js = open("static/biggy-brand.js").read()
    assert "function appendBiggyLabTools(body)" in js and "appendBiggyLabTools(body);" in js
    assert "'/api/biggy/lab/status'" in js


def test_jetson_states():
    class R:
        def __init__(self, out): self.stdout = out
    on = biggy_lab._probe_jetson(run=lambda *a, **k: R("L4T=36.5.0 CUDA=12.6 UP=7200 LOAD=0.10\n"))
    assert on["state"] == "online" and "L4T R36.5.0" in on["detail"] and "CUDA 12.6" in on["detail"] and "up 2h" in on["detail"]
    wifi = biggy_lab._probe_jetson(run=lambda *a, **k: R("L4T=36.5.0 CUDA=12.6 UP=7200 LOAD=0.10 VIA=192.168.0.77\n"))
    assert wifi["state"] == "online" and wifi["detail"].startswith("192.168.0.77 · ")
    assert biggy_lab.JETSON_SSH == "jetson"
    off = biggy_lab._probe_jetson(run=lambda *a, **k: R(""))
    assert off["state"] == "offline"
    def boom(*a, **k): raise OSError("no route")
    assert biggy_lab._probe_jetson(run=boom)["state"] == "offline"


def test_jetson_button_wired():
    import pathlib; src = (pathlib.Path(__file__).resolve().parents[1] / "static/biggy-brand.js").read_text()
    assert "make('JETSON')" in src and "paint(jetson, data.jetson)" in src
    assert "openLabDevPane('machine-jetson', 'JETSON')" in src and "session=${kind}&host=${hostId}" in src


def test_pi5_button_wired():
    import pathlib; src = (pathlib.Path(__file__).resolve().parents[1] / "static/biggy-brand.js").read_text()
    assert "make('PI5')" in src and "paint(pi5, data.pi5)" in src
    assert "openLabDevPane('machine-pi5', 'PI5')" in src
    # 2026-12-06: the microscope moved to INSTRUMENTS and ROSPIDER joined LAB after PRINTER
    assert "group.append(heading, jetson, pi5, printer, robot, status)" in src


def test_pi5_states():
    class R:
        def __init__(self, out): self.stdout = out
    on = biggy_lab._probe_pi5(run=lambda *a, **k: R("OS=trixie UP=7200 LOAD=0.05\n"))
    assert on["state"] == "online" and "trixie" in on["detail"] and "up 2h" in on["detail"]
    assert biggy_lab._probe_pi5(run=lambda *a, **k: R(""))["state"] == "offline"
    def boom(*a, **k): raise OSError("no route")
    assert biggy_lab._probe_pi5(run=boom)["state"] == "offline"
    n = {"calls": 0}
    def probe():
        n["calls"] += 1; return {"state": "online", "label": "ONLINE", "detail": "x"}
    biggy_lab._pcache.update(at=0.0, value=None)
    biggy_lab.pi5_status(now=1000.0, probe=probe); biggy_lab.pi5_status(now=1010.0, probe=probe)
    assert n["calls"] == 1
    biggy_lab._pcache.update(at=0.0, value=None)
