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
                              ("", "td_unreachable", "TESLA ?")):
        run, calls = _runner(out)
        r = biggy_lab._probe_scope(run=run)
        assert (r["state"], r["label"]) == (state, label)
        assert calls[0][0] == "/usr/bin/ssh" and "porch critter@192.168.0.220" in calls[0] and "BatchMode=yes" in calls[0]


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


def test_printer_status_from_vulcanprint_and_cached():
    class Reply:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    calls = []
    on = biggy_lab._probe_printer(open_url=lambda url, timeout: calls.append(url) or Reply())
    assert on["state"] == "online" and "192.168.0.127" in on["detail"] and calls == ["http://192.168.0.127:5000/"]
    def boom(url, timeout): raise OSError("no route")
    assert biggy_lab._probe_printer(open_url=boom)["state"] == "offline"
    n = {"calls": 0}
    def probe():
        n["calls"] += 1
        return {"state": "online", "label": "ONLINE", "detail": "x"}
    biggy_lab._prcache.update(at=0.0, value=None)
    biggy_lab.printer_status(now=1000.0, probe=probe); biggy_lab.printer_status(now=1020.0, probe=probe)
    assert n["calls"] == 1
    biggy_lab._prcache.update(at=0.0, value=None)


def test_handle_only_its_path():
    sent = {}
    biggy_lab._cache.update(at=1e12, value={"state": "ready", "label": "READY", "detail": "x"})
    biggy_lab._prcache.update(at=1e12, value={"state": "online", "label": "ONLINE", "detail": "y"})
    assert biggy_lab.handle(None, types.SimpleNamespace(path="/api/biggy/lab/other"), None) is False
    assert biggy_lab.handle("h", types.SimpleNamespace(path="/api/biggy/lab/status"),
                            lambda h, payload: sent.update(payload)) is True
    assert sent["scope"]["state"] == "ready" and sent["printer"]["state"] == "online" and "jetson" not in sent
    biggy_lab._cache.update(at=0.0, value=None)
    biggy_lab._prcache.update(at=0.0, value=None)


def test_route_and_frontend_wired():
    routes = open("api/routes.py").read()
    assert "'/api/biggy/lab/status'" in routes and "from api.biggy_lab import handle" in routes
    js = open("static/biggy-brand.js").read()
    assert "function appendBiggyLabTools(body)" in js and "appendBiggyLabTools(body);" in js
    assert "'/api/biggy/lab/status'" in js


def test_jetson_left_lab_and_printer_is_vulcan():
    import pathlib; src = (pathlib.Path(__file__).resolve().parents[1] / "static/biggy-brand.js").read_text()
    lab = src[src.index("function appendBiggyLabTools(body)"):src.index("group.append(heading, pi5, tesla, printer, robot, status)")]
    assert "make('JETSON')" not in lab and "jetson" not in lab and "make('VULCAN')" in lab
    assert not hasattr(biggy_lab, "jetson_status")


def test_pi5_button_wired():
    import pathlib; src = (pathlib.Path(__file__).resolve().parents[1] / "static/biggy-brand.js").read_text()
    assert "make('PI5')" in src and "paint(pi5, data.pi5)" in src
    assert "openLabDevPane('machine-pi5', 'PI5')" in src
    # 2026-12-06: the microscope moved to INSTRUMENTS and ROSPIDER joined LAB after PRINTER
    assert "group.append(heading, pi5, tesla, printer, robot, status)" in src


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


def test_review81_scope_write_needs_an_error_status(monkeypatch):
    import io, json as _j
    from api import bench_scope as bs
    calls = []
    def q(cmd, read, timeout=4.0):
        calls.append(cmd)
        if not read:
            return None
        return '0,"No error"' if len(calls) == 1 else ""      # queue clear before; no status after the write
    monkeypatch.setattr(bs, "_query", q)
    raw = _j.dumps({"cmd": ":TIMebase:SCALe 1E-3"}).encode()
    class H:
        rfile = io.BytesIO(raw)
        headers = {"Content-Length": str(len(raw))}
    out = {}
    bs.handle(H(), type("P", (), {"query": ""})(), "POST", lambda h, p, status=200: out.update(st=status, p=p))
    assert out["st"] == 502 and "no error status" in out["p"]["error"]


def test_review82_old_errors_block_the_write(monkeypatch):
    import io, json as _j
    from api import bench_scope as bs
    calls = []
    def q(cmd, read, timeout=4.0):
        calls.append(cmd)
        return '-113,"Undefined header"' if read else None
    monkeypatch.setattr(bs, "_query", q)
    raw = _j.dumps({"cmd": ":TIMebase:SCALe 1E-3"}).encode()
    class H:
        rfile = io.BytesIO(raw)
        headers = {"Content-Length": str(len(raw))}
    out = {}
    bs.handle(H(), type("P", (), {"query": ""})(), "POST", lambda h, p, status=200: out.update(st=status, p=p))
    assert out["st"] == 503 and ":TIMebase:SCALe 1E-3" not in calls


def test_review83_mixed_write_and_query_refused(monkeypatch):
    import io, json as _j
    from api import bench_scope as bs
    calls = []
    monkeypatch.setattr(bs, "_query", lambda cmd, read, timeout=4.0: calls.append(cmd) or "x")
    raw = _j.dumps({"cmd": ":FOO 1;:TIMebase:SCALe?"}).encode()
    class H:
        rfile = io.BytesIO(raw)
        headers = {"Content-Length": str(len(raw))}
    out = {}
    bs.handle(H(), type("P", (), {"query": ""})(), "POST", lambda h, p, status=200: out.update(st=status, p=p))
    assert out["st"] == 400 and not calls


def test_tesla_button_wired():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    assert "make('TESLA')" in src and "paint(tesla, data.tesla)" in src
    assert "openLabDevPane('machine-tesla', 'TESLA')" in src



def test_microscope_button_opens_tesla_desktop():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    assert "/api/biggy/lab/microscope/open" in src
    assert "openLabDevPane('machine-tesla', 'MICROSCOPE', 'desktop')" in src


def test_open_microscope_runs_tesla_task():
    from api import biggy_lab as bl
    seen = {}
    def run(cmd, **kw):
        seen["cmd"] = cmd
        return type("R", (), {"returncode": 0, "stdout": "SUCCESS: Attempted to run the scheduled task \"BiggySharpCap\".", "stderr": ""})()
    out = bl.open_microscope(run=run)
    assert out["ok"] is True
    assert seen["cmd"][-1] == "schtasks /run /tn BiggySharpCap" and bl.SCOPE_SSH_HOST in seen["cmd"]
    fail = bl.open_microscope(run=lambda cmd, **kw: type("R", (), {"returncode": 1, "stdout": "", "stderr": "x"})())
    assert fail["ok"] is False
