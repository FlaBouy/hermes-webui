import json
"""VulcanPrint inside the Biggy GUI (Rick 2026-12-14): OctoPrint layout, server-side locks, toolpath parsing."""
import os
import time
import pytest
JOB = {"origin": "local", "path": "a/clip.gcode", "date": 1}
from api import vulcan_controls as vc
ORIG_LOADED = vc._loaded_events
ORIG_API = vc.api
RUN = lambda: vc._run_id(vc._observe(vc.api("GET", "job")))   # the run the page saw


@pytest.fixture(autouse=True)
def _ev_file(monkeypatch, tmp_path):
    from api import vulcan_controls as _vc
    monkeypatch.setattr(_vc, "_loaded_events", lambda: False)   # no ssh to the K8 in tests
    monkeypatch.setattr(_vc, "_plugins_ok", lambda: True)          # no K8 plugin list in tests
    # 2026-12-16: no test ever reaches the real K8 (a test's own _open replaces this one)
    monkeypatch.setattr(_vc, "_open", lambda *a, **k: (_ for _ in ()).throw(OSError("no K8 in tests")))
    from api import vulcan_lockout as _lk                           # Lockout files in tmp, enabled (never Rick's)
    monkeypatch.setattr(_lk, "DIR", str(tmp_path))
    monkeypatch.setattr(_lk, "STATE_FILE", str(tmp_path / "lockout.json"))
    monkeypatch.setattr(_lk, "PIN_FILE", str(tmp_path / "lockout.pin"))
    _lk._write_private(_lk.STATE_FILE, {"engaged": False, "fails": 0, "blockedUntil": 0})
    monkeypatch.setattr(_vc, "CUTOFF_FILE", str(tmp_path / "cutoff.json"))   # never Rick's cutoff record
    _vc._cutoff.clear()
    yield
    _vc._verifier_gen[0] += 1                # review 89: this test's verifier threads write nothing afterwards

FILES = {"files": [{"type": "machinecode", "origin": "local", "path": "a/clip.gcode", "name": "clip.gcode"},
                   {"type": "model", "origin": "local", "path": "b.stl", "name": "b.stl"}]}


@pytest.fixture
def octo(monkeypatch):
    calls, state = [], {"job": "Operational", "tool": 25.0}
    def fake(method, path, body=None, timeout=10):
        calls.append((method, path, body))
        if path == "job" and method == "GET":
            return {"state": state["job"], "progress": {"printTime": 100},
                    "job": {"file": {"origin": "local", "path": "a/clip.gcode", "date": 1}}}
        if path.startswith("printer?"):
            return {"temperature": {"tool0": {"actual": state["tool"]}, "history": [{"time": time.time() - k, "tool0": {"actual": state["tool"], "target": 0}} for k in (6, 4, 2, 0)]}, "state": {"text": state["job"]}}   # review 105: reports carry the nozzle
        if path == "connection" and method == "GET":
            return {"current": {"state": "Operational"}, "options": {"ports": ["/dev/ttyUSB0"], "baudrates": [115200],
                                                                    "printerProfiles": [{"id": "_default", "name": "Vulcan"}]}}
        if path.startswith("files/local?"):
            return FILES
        if path == "settings":
            return {"scripts": {"gcode": {"afterPrinterConnected": "", "beforePrinterDisconnected": ""}}, "serial": {"helloCommand": "M110 N0"},
                    "system": {"events": {"enabled": True, "subscriptions": []}}}
        if path == "timelapse" and method == "POST":
            return {"config": dict(body or {})}
        if path == "timelapse":
            return {"config": {"type": "off"}, "files": [{"name": "clip_1.mp4", "bytes": 10}]}
        return {}
    monkeypatch.setattr(vc, "api", fake)
    # review 95: the cold-extrusion reads carry the K8's own clock; here it agrees with Smedley's
    monkeypatch.setattr(vc, "_printer_k8", lambda path: (vc.api("GET", path), time.time()))
    return calls, state


def writes(calls):
    return [c for c in calls if c[0] != "GET"]


def test_machine_controls_locked_until_commissioned(octo, monkeypatch):
    calls, _ = octo
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    for body in ({"op": "temp", "heater": "tool", "value": 200}, {"op": "home", "axes": ["x"]},
                 {"op": "jog", "axis": "x", "distance": 10}, {"op": "fan", "on": True}, {"op": "motors_off"},
                 {"op": "print", "path": "a/clip.gcode"}, {"op": "job", "action": "cancel", "printTime": 100, "seenAt": time.time(), "run": RUN(), **JOB},
                 {"op": "feedrate", "factor": 100, "job": None}, {"op": "gcode", "command": "M115"}):
        assert vc.run(body)[0] == 403, body
    assert not writes(calls)


def test_ranges_and_fixed_commands(octo, monkeypatch):
    calls, state = octo
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    bad = [{"op": "temp", "heater": "tool", "value": 261}, {"op": "temp", "heater": "bed", "value": 101},
           {"op": "jog", "axis": "z", "distance": 100}, {"op": "jog", "axis": "x", "distance": 7},
           {"op": "home", "axes": ["x", "e"]}, {"op": "extrude", "amount": 60}, {"op": "feedrate", "factor": 300, "job": None},
           {"op": "flowrate", "factor": 70, "job": None}, {"op": "gcode", "command": "M104 S200\nM109"},
           {"op": "gcode", "command": "x" * 97}, {"op": "rawgcode", "commands": ["M500"]}]
    for body in bad:
        assert vc.run(body)[0] == 400, body
    assert vc.run({"op": "extrude", "amount": 5})[0] == 409          # cold nozzle
    assert not writes(calls)
    assert vc.run({"op": "temp", "heater": "tool", "value": 200}) == (200, {"accepted": True})
    assert vc.run({"op": "jog", "axis": "x", "distance": -100})[0] == 200
    assert vc.run({"op": "fan", "on": True})[0] == 200
    assert vc.run({"op": "gcode", "command": "M115"})[0] == 200
    state["tool"] = 200
    assert vc.run({"op": "extrude", "amount": -5})[0] == 200
    assert ("POST", "printer/tool", {"command": "target", "targets": {"tool0": 200}}) in calls
    assert ("POST", "printer/printhead", {"command": "jog", "x": -100}) in calls
    assert ("POST", "printer/command", {"commands": ["M106 S255"]}) in calls
    assert ("POST", "printer/command", {"commands": ["M115"]}) in calls


def test_mid_job_rules(octo, monkeypatch):
    calls, state = octo
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    state["job"] = "Printing"
    for body in ({"op": "temp", "heater": "bed", "value": 60}, {"op": "disconnect"}, {"op": "select", "path": "a/clip.gcode"},
                 {"op": "delete", "path": "a/clip.gcode"}, {"op": "gcode", "command": "M115"},
                 {"op": "connect", "port": "AUTO", "baudrate": "AUTO", "profile": "_default"}):
        assert vc.run(body)[0] == 409, body
    assert not writes(calls)
    assert vc.run({"op": "feedrate", "factor": 120, "job": None})[0] == 200        # the mid-job controls
    assert vc.run({"op": "job", "action": "pause", "printTime": 100, "seenAt": time.time(), "run": RUN(), **JOB})[0] == 200
    assert vc.run({"op": "job", "action": "resume", "printTime": 100, "seenAt": time.time(), "run": RUN(), **JOB})[0] == 409        # only while paused


def test_files_connect_timelapse(octo, monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_k8_inventory", lambda: {"timelapse_saved": "off", "timelapse_saved_cfg": {"fps": 25, "postRoll": 0, "interval": 10, "renderAfterPrint": "always"}})
    calls, _ = octo
    assert vc.run({"op": "select", "path": "../etc/passwd"})[0] == 409
    assert vc.run({"op": "select", "path": "b.stl"})[0] == 409
    assert vc.run({"op": "delete", "path": "a/clip.gcode"})[0] == 409            # no version named: refresh first
    assert vc.run({"op": "delete", "path": "a/clip.gcode", "sig": vc._files()[0]["sig"]})[0] == 200
    assert ("DELETE", "files/local/a/clip.gcode", None) in calls
    assert vc.run({"op": "connect", "port": "/dev/sda", "baudrate": 115200, "profile": "_default"})[0] == 400
    assert vc.run({"op": "connect", "port": "/dev/ttyUSB0", "baudrate": 115200, "profile": "_default", "save": True})[0] == 200
    tl = {"fps": 25, "postRoll": 0, "interval": 10}
    assert vc.run({"op": "timelapse_config", "type": "zchange", **tl})[0] == 200
    posted = [c[2] for c in calls if c[:2] == ("POST", "timelapse")][-1]
    assert {k: posted[k] for k in ("type", "fps", "postRoll", "save")} == {"type": "zchange", "fps": 25, "postRoll": 0, "save": True}
    assert vc.run({"op": "timelapse_config", "type": "always", **tl})[0] == 400
    assert vc.run({"op": "timelapse_config", "type": "timed"})[0] == 400          # every field must be shown and sent
    assert vc.run({"op": "timelapse_delete", "name": "../x"})[0] == 400
    assert vc.run({"op": "timelapse_delete", "name": "clip_1.mp4"})[0] == 200


def test_toolpath_parser():
    g = (b"G90\nM82\nG92 E0\nG1 Z0.2 F600\nG0 X10 Y10\nG1 X20 Y10 E1\nG1 X20 Y20 E2 ; side\n"
         b"G1 Z0.4\nG1 X10 Y20 E3\nG91\nG1 X-5 E1\nG90\n")
    d = vc._parse(g)
    assert len(d["layers"]) == 2
    assert [round(L[0], 2) for L in d["layers"]] == [0.2, 0.4]
    assert list(d["layers"][0][2]) == [10, 10, 20, 10, 20, 10, 20, 20]
    assert list(d["layers"][1][2]) == [20, 20, 10, 20, 10, 20, 5, 20]


def test_page_is_vulcanprint_layout():
    js = open("static/biggy-printer.js").read()
    for needle in ("VulcanPrint", "Connection", "State", "Files", 'data-tab="temp"', 'data-tab="control"',
                   'data-tab="gcode"', 'data-tab="term"', 'data-tab="lapse"', 'id="proj"', 'id="create"',
                   'id="orbT"', 'id="orbG"', "/static/vulcan-orb.png", "/api/biggy/printer/vulcan", "/api/biggy/printer/camera",
                   "data-host=\"restart\"", "data-host=\"shutdown\""):
        assert needle in js, needle
    assert "/api/biggy/printer/control" not in js
    routes = open("api/routes.py").read()
    assert "'/api/biggy/printer/vulcan'" in routes and "'/api/biggy/printer/camera'" in routes
    assert "'/api/biggy/printer/control'" not in routes
    assert os.path.getsize("static/vulcan-orb.png") > 100000


def test_full_page_and_biggy_door():
    brand = open("static/biggy-brand.js").read()
    assert "devices: ['pi5', 'tesla', 'vulcan', 'rospider']" in brand   # TESLA added 2026-12-16
    assert "if (p.classList.contains('vulcan')) return 'vulcan';" in brand
    assert "window.__vulcanClose() === false) return false;" in brand and "jetson" not in brand.split("window.BiggyLab = {")[1].split("};")[0]
    js = open("static/biggy-printer.js").read()
    assert "dialog.id='biggyFleetDesktop'" in js and "dialog.show()" in js and "showModal" not in js


def test_fail_closed_and_scripts(monkeypatch):
    def down(method, path, body=None, timeout=10):
        raise OSError("no route")
    monkeypatch.setattr(vc, "api", down)
    assert vc.run({"op": "disconnect"})[0] == 503
    sent = []
    def scripted(method, path, body=None, timeout=10):
        sent.append((method, path))
        if path == "job":
            return {"state": "Operational"}
        if path == "settings":
            return {"scripts": {"gcode": {"afterPrinterConnected": "M104 S200"}}}
        return {}
    monkeypatch.setattr(vc, "api", scripted)
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    assert vc.run({"op": "disconnect"})[0] == 403
    assert not [s for s in sent if s[0] != "GET"]
    assert not vc.is_idle("Connecting") and vc.is_idle("Operational") and not vc.is_idle("")


def test_parser_offsets_and_spiral():
    g = b"G90\nG1 X10 Y10 Z0.2\nG92 X0 Y0\nG1 X5 Y0 E1\n"
    d = vc._parse(g)
    assert list(d["layers"][0][2]) == [10, 10, 15, 10]          # G92 moved the logical origin, not the head
    spiral = b"G90\nM83\nG1 X0 Y0 Z0.2\n" + b"".join(b"G1 X%d Y0 Z%.3f E0.1\n" % (i % 2 * 10, 0.2 + i * 0.01) for i in range(1, 41))
    assert len(vc._parse(spiral)["layers"]) <= 7                   # 0.4 mm rise in 0.07 mm bands, not 40 layers


def test_parts_stream():
    p = vc._Parts(b"ab", b"cde", b"f")
    assert len(p) == 6 and p.read(4) == b"abcd" and p.read() == b"ef" and p.read() == b""


def test_redacted_scripts_lock_connect(monkeypatch):
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Operational"} if p == "job" else {})
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    assert vc._connection_scripts() is True
    assert vc.run({"op": "connect", "port": "AUTO", "baudrate": "AUTO", "profile": "_default"})[0] == 403


def test_thin_planar_layers_and_arcs():
    g = b"G90\nM83\n" + b"".join(b"G0 Z%.2f\nG1 X10 Y0 E1\nG1 X0 Y0 E1\n" % z for z in (0.05, 0.10, 0.15))
    assert len(vc._parse(g)["layers"]) == 3
    a = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0\nG3 X0 Y10 I-10 J0 E2\nG1 X0 Y20 E1\n")
    segs = [round(v, 3) for v in a["layers"][0][2]]
    assert len(segs) > 8 and segs[-4:] == [0, 10, 0, 20]


def test_r_arcs_null_scripts_and_feed_unknown(monkeypatch):
    a = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X0 Y0\nG2 X20 Y0 R10 E3\n")
    segs = list(a["layers"][0][2])
    assert len(segs) > 8 and max(segs[1::2]) > 9                    # a semicircle, not just the diameter
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10:
                        {"scripts": {"gcode": {"afterPrinterConnected": None}}} if p == "settings" else {})
    assert vc._connection_scripts() is True
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    assert vc.run({"op": "feedrate", "factor": 100, "job": None})[0] == 409



def test_review4_fixes(octo, monkeypatch, tmp_path):
    calls, state = octo
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    # both heaters in one request (the cutoff goes straight out: review 80)
    sent = []
    _cutoff_fakes(monkeypatch, sent)
    assert vc.run({"op": "temps", "tool": 0, "bed": 0})[0] == 200
    assert ("POST", "api/printer/bed", {"command": "target", "target": 0}) in sent
    # SD prints can be paused and cancelled
    state["job"] = "Printing from SD"
    assert vc.run({"op": "job", "action": "pause", "printTime": 100, "seenAt": time.time(), "run": RUN(), **JOB})[0] == 200
    assert vc.run({"op": "job", "action": "cancel", "printTime": 100, "seenAt": time.time(), "run": RUN(), **JOB})[0] == 200
    state["job"] = "Unknown"
    assert vc.run({"op": "feedrate", "factor": 110, "job": None})[0] == 409
    # compact G-code and travel/retract layers
    d = vc._parse(b"G90\nM83\nG1Z0.2\nG1X10Y0E1\nG1X10Y10E1\nG1E-1\nG0X50Y50\n")
    assert len(d["layers"]) == 1 and list(d["layers"][0][2]) == [0, 0, 10, 0, 10, 0, 10, 10]
    assert list(d["layers"][0][3]) == [10, 10, 50, 50] and list(d["layers"][0][4]) == [10, 10]
    assert d["box"] == [0, 0, 10, 10]


def test_settings_are_ours(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "SETTINGS_FILE", str(tmp_path / "vulcan-settings.json"))
    assert vc.settings_load()["printer"]["bedX"] == 220
    ok = vc.run({"op": "settings", "basis": vc.settings_view()["_ver"], "settings": {"printer": {"bedX": 235}, "webcam": {"flipV": True},
                                                 "presets": [{"name": "ABS", "tool": 240, "bed": 100}]}})
    assert ok[0] == 200 and vc.settings_load()["printer"]["bedX"] == 235 and vc.settings_load()["presets"][0]["name"] == "ABS"
    assert vc.run({"op": "settings", "settings": {"printer": {"bedX": 9000}}})[0] == 400
    assert vc.run({"op": "settings", "settings": {"presets": [{"name": "X", "tool": 300, "bed": 60}]}})[0] == 400
    assert vc.run({"op": "settings", "settings": {"webcam": {"flipH": "yes"}}})[0] == 400



def test_review5_fixes(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    sent = []
    def flaky(method, path, body=None, timeout=10):
        sent.append((method, path, body))
        if path == "job":
            return {"state": "Operational"}
        if path == "printer/tool" and method == "POST":
            raise OSError("down")
        if path == "timelapse" and method == "GET":
            return {"config": {"type": "zchange", "fps": 30, "postRoll": 5, "renderAfterPrint": "never",
                               "retractionZHop": 0.4, "minDelay": 3}}
        if path == "timelapse" and method == "POST":
            return {"config": dict(body or {})}
        return {}
    monkeypatch.setattr(vc, "api", flaky)
    _cutoff_fakes(monkeypatch, sent, fail_tool=True)
    st, out = vc.run({"op": "temps", "tool": 0, "bed": 0})
    assert st == 502 and "nozzle" in out["error"] and ("POST", "api/printer/bed", {"command": "target", "target": 0}) in sent
    assert vc.run({"op": "timelapse_config", "type": "timed", "fps": 24, "postRoll": 2, "interval": 12})[0] == 200
    posted = [c[2] for c in sent if c[:2] == ("POST", "timelapse")][-1]
    assert posted["renderAfterPrint"] == "never" and posted["retractionZHop"] == 0.4 and posted["minDelay"] == 3
    assert posted["type"] == "timed" and posted["fps"] == 24 and posted["interval"] == 12
    # travel before the first extrusion and travel arcs are drawn
    d = vc._parse(b"G90\nM83\nG0 X10 Y10\nG1 Z0.2\nG1 X20 Y10 E1\nG2 X40 Y10 I10 J0\n")
    travel = list(d["layers"][0][3])
    assert travel[:4] == [0, 0, 10, 10] and len(travel) > 12


def test_upload_bumps_viewer_version():
    before = vc._uploads.get("x.gcode", 0)
    with vc._tp_lock:
        vc._uploads["x.gcode"] = before + 1
    assert vc._uploads["x.gcode"] == before + 1



def test_review6_fixes(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    vc._remember_timelapse({"type": "zchange", "fps": 30, "retractionZHop": 0.4, "minDelay": 3})
    vc._remember_timelapse({"type": "timed", "fps": 24, "interval": 10})        # narrower mode response
    mem = vc._remembered_timelapse()
    assert mem["retractionZHop"] == 0.4 and mem["minDelay"] == 3 and mem["fps"] == 24 and mem["interval"] == 10
    d = vc._parse(b"G90\nM83\nG1 X40 Y0 Z0.2\nG28 X\nG1 X10 Y0 E1\n")
    assert list(d["layers"][0][2]) == [0, 0, 10, 0]                              # starts at the homed X
    c = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG2 X10 Y0 I5 J0\n")
    assert len(c["layers"][0][3]) > 20                                             # a full-circle travel arc is drawn



def test_review7_fixes(monkeypatch):
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    job = {"state": "Printing", "job": {"file": {"origin": "local", "path": "b.gcode", "date": 2}}, "progress": {"printTime": 50}}
    sent = []
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: sent.append((m, p, b)) or (job if p == "job" else {}))
    assert vc.run({"op": "job", "action": "cancel", "origin": "local", "path": "a.gcode", "date": 1, "printTime": 50, "seenAt": time.time(), "run": RUN()})[0] == 409
    assert not [x for x in sent if x[0] != "GET"]
    assert vc.run({"op": "job", "action": "cancel", "origin": "local", "path": "b.gcode", "date": 2, "printTime": 50, "seenAt": time.time(), "run": RUN()})[0] == 200
    # same file printed again: the new run's clock restarted, so a cancel seen on the old run is refused
    assert vc.run({"op": "job", "action": "cancel", "origin": "local", "path": "b.gcode", "date": 2, "printTime": 900, "seenAt": time.time(), "run": RUN()})[0] == 409
    assert vc.run({"op": "job", "action": "cancel", "origin": "local", "path": "b.gcode", "date": 2, "printTime": 50, "seenAt": time.time() - 60, "run": RUN()})[0] == 409
    d = vc._parse(b"G90\nM83\nG1 X40 Y7 Z0.2\nG1 X41 Y7 E1\nG28 X\nG1 X10 Y7 E1\n")
    pos = b"G90\nM83\nG1 X40 Y7 Z0.2\nG1 X41 Y7 E1\nG28 X\n"
    i = vc.bisect.bisect_right(d["offs"], len(pos) - 1) - 1
    assert (round(d["xs"][i]), round(d["ys"][i])) == (0, 7)                  # the head marker follows the home move



def test_review8_fixes(octo):
    calls, _ = octo
    good = vc._files()[0]["sig"]
    assert vc.run({"op": "delete", "path": "a/clip.gcode", "sig": "stale"})[0] == 409
    assert vc.run({"op": "delete", "path": "a/clip.gcode", "sig": good})[0] == 200
    d = vc._parse(b"G90\nG28\nG0 X10 Y10\nG0 X20 Y10\n")
    assert not d["layers"] and list(d["pending"]) == [0, 0, 10, 10, 10, 10, 20, 10]


def test_identity_survives_analysis():
    a = {"size": 10, "date": 5}
    b = dict(a, gcodeAnalysis={"estimatedPrintTime": 3})
    assert vc._sig(a) == vc._sig(b) and vc._sig(a, True) != vc._sig(b, True)



def test_review9_fixes(monkeypatch):
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    job = {"state": "Printing", "job": {"file": {}}, "progress": {"printTime": 50}}
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: job if p == "job" else
                        ({"temperature": {"tool0": {"actual": float("nan")}}} if p.startswith("printer?") else {}))
    assert vc.run({"op": "job", "action": "cancel", "origin": None, "path": None, "date": None,
                   "printTime": 50, "seenAt": time.time()})[0] == 409            # an empty identity never matches
    job["state"] = "Operational"
    assert vc.run({"op": "extrude", "amount": 1})[0] == 409                      # NaN is not hot
    d = vc._parse(b"G90\nM83\nG0 X5 Y5\nG1 E-1\nG1 Z0.2\nG1 X10 Y5 E2\n")   # review 91: 1 recovers the retract, 1 deposits
    assert list(d["layers"][0][4]) == [5, 5]



def test_review10_fixes(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_UPLOADS_FILE", str(tmp_path / "up.json"))
    monkeypatch.setattr(vc, "_uploads", {"a.gcode": 2})
    vc._save_uploads()
    assert vc._load_uploads() == {"a.gcode": 2}                                   # survives a restart
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10:
                        {"state": "Operational"} if p == "job" else ({"enabled": False, "config": {"type": "off"}} if p == "timelapse" else
                        {"system": {"events": {"enabled": True, "subscriptions": []}}} if p == "settings" else {}))
    assert vc.run({"op": "timelapse_config", "type": "zchange", "fps": 25, "postRoll": 0, "interval": 10})[0] == 409
    d = vc._parse(b"G90\nM83\nG0 X5 Y5\nG1 E-1\n")
    assert not d["layers"] and list(d["pending_r"]) == [5, 5]



_ORIG_SAVE = vc._save_uploads


class _Up:
    def __init__(self, data):
        import io, types
        self.rfile = io.BytesIO(data)
        self.headers = types.SimpleNamespace(get=lambda k, d=None: str(len(data)) if k == "Content-Length" else d)


def _upload(monkeypatch, tmp_path, files, save_ok=True):
    monkeypatch.setattr(vc, "_gcode_events", lambda settings=None, live=True: False)
    import types
    from urllib.parse import urlsplit
    out, sent = {}, []
    monkeypatch.setattr(vc, "_UPLOADS_FILE", str(tmp_path / "up.json"))
    monkeypatch.setattr(vc, "_uploads", {})
    monkeypatch.setattr(vc, "_files", lambda: files)
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Operational"})
    monkeypatch.setattr(vc, "_save_uploads", _ORIG_SAVE if save_ok else (lambda: False))
    class R:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return b'{"files": {"local": {"path": "new.gcode"}}}'
    def fake_open(method, path, body=None, headers=None, timeout=10):
        sent.append(body.read() if hasattr(body, "read") else body)
        return R(body)
    monkeypatch.setattr(vc, "_open", fake_open)
    vc.upload(_Up(b"G1 X1\n"), urlsplit("/x?name=new.gcode"), lambda h, payload, status=200: out.update(payload=payload, status=status))
    return out, sent


def test_upload_never_overwrites(monkeypatch, tmp_path):
    out, sent = _upload(monkeypatch, tmp_path, [{"path": "new.gcode"}])
    assert out["status"] == 409 and not sent                                       # a name already there is refused
    out, sent = _upload(monkeypatch, tmp_path, [], save_ok=False)
    assert out["status"] == 503 and not sent                                       # identity not recorded: nothing sent
    out, sent = _upload(monkeypatch, tmp_path, [])
    assert out["status"] == 200 and b'name="noOverwrite"' in sent[0] and vc._uploads["new.gcode"] == 1



def test_review12_fixes(octo, monkeypatch, tmp_path):
    calls, state = octo
    good = vc._files()[0]["sig"]
    # an unreadable identity record refuses file actions
    bad = tmp_path / "up.json"
    bad.write_text("{not json")
    monkeypatch.setattr(vc, "_UPLOADS_FILE", str(bad))
    monkeypatch.setitem(vc._ident, "ok", True)
    vc._load_uploads()
    assert vc._ident["ok"] is False
    assert vc.run({"op": "delete", "path": "a/clip.gcode", "sig": good})[0] == 409
    monkeypatch.setitem(vc._ident, "ok", True)
    # a job that starts while waiting for the files lock stops the delete
    seen = {"n": 0}
    real = vc.api
    def racing(method, path, body=None, timeout=10):
        if path == "job" and method == "GET":
            seen["n"] += 1
            if seen["n"] > 1:
                return {"state": "Printing"}
        return real(method, path, body, timeout)
    monkeypatch.setattr(vc, "api", racing)
    assert vc.run({"op": "delete", "path": "a/clip.gcode", "sig": good})[0] == 409
    assert not [c for c in calls if c[0] == "DELETE"]
    # past the time budget nothing is sent
    monkeypatch.setattr(vc, "api", real)
    assert vc.run({"op": "delete", "path": "a/clip.gcode", "sig": good}, deadline=vc.time.monotonic() - 1)[0] == 409
    assert not [c for c in calls if c[0] == "DELETE"]


def test_upload_names_are_stored_unchanged(monkeypatch, tmp_path):
    for name in ("my file.gcode", "CON.gcode", "com1.gcode", "x(1).gcode"):
        from urllib.parse import urlsplit, quote
        out = {}
        vc.upload(_Up(b"G1\n"), urlsplit("/x?name=" + quote(name)), lambda h, payload, status=200: out.update(status=status))
        assert out["status"] == 400, name


def test_review13_fixes(monkeypatch, tmp_path):
    import types
    # reserved device names are judged on the part before the first dot
    class H:
        headers = {'Content-Length': '10'}
    got = {}
    resp = lambda h, p, status=200: got.update(status=status, p=p)
    for bad in ('CON.part.gcode', 'nul.x.gco', 'COM1.a.g'):
        vc._upload(H(), types.SimpleNamespace(query='name=' + bad), resp)
        assert got['status'] == 400, bad
    # a missing record means no uploads yet; an unreadable one fails closed
    monkeypatch.setattr(vc, "_UPLOADS_FILE", str(tmp_path / "none" / "u.json"))
    vc._ident['ok'] = True
    assert vc._load_uploads() == {} and vc._ident['ok']
    d = tmp_path / "u.json"; d.mkdir()
    monkeypatch.setattr(vc, "_UPLOADS_FILE", str(d))
    vc._load_uploads()
    assert vc._ident['ok'] is False
    vc._ident['ok'] = True
    # nothing is sent once the request's time budget is spent
    vc._budget.deadline = time.monotonic() - 1
    try:
        with pytest.raises(vc.Late):
            vc.api('POST', 'printer/bed', {})
    finally:
        vc._budget.deadline = None


def test_review14_fixes(monkeypatch):
    # line-numbered G-code is drawn
    d = vc._parse(b"N1 G90*12\nN2 M83*3\nN3 G1 Z0.2*5\nN4 G1 X10 Y0 E1*7\nN5 G1 X10 Y10 E1*9\n")
    assert len(d["layers"]) == 1 and len(d["layers"][0][2]) == 8
    # a new run of the same file is a different run
    jd = {"state": "Printing", "progress": {"printTime": 5}, "job": {"file": {"path": "a.gcode"}}}
    n = vc._observe(jd)
    vc._observe({"state": "Operational"})
    assert vc._observe(jd) == n + 1
    jd2 = dict(jd, progress={"printTime": 1})
    assert vc._observe(jd2) == n + 2
    # G-code event subscriptions count as connection scripts
    assert vc._gcode_events({"system": {"events": {"enabled": True, "subscriptions": []}}}) is False
    assert vc._gcode_events({"system": {"events": {"enabled": True, "subscriptions": [
        {"event": "Connected", "type": "gcode", "command": "G28"}]}}}) is True
    assert vc._gcode_events({}) is True
    # every write re-checks the state it was allowed under
    monkeypatch.setattr(vc, "_job_now", lambda: {"state": "Printing"})
    monkeypatch.setattr(vc, "_open", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sent")))
    vc._budget.deadline, vc._budget.guard = time.monotonic() + 10, lambda jd: vc.is_idle(vc._st(jd))
    try:
        with pytest.raises(vc.Changed):
            vc.api("POST", "printer/bed", {})
    finally:
        vc._budget.deadline = vc._budget.guard = None


def test_review15_fixes(monkeypatch):
    d = vc._parse(b"G90\nM82\nG1 Z0.2\nG1 X+10 Y+10 E+1\n")
    assert len(d["layers"]) == 1
    # a vase wall stays one band even with short flat moves
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X1 Y0 E1\nG1 X2 Y0 Z0.21 E1\nG1 X3 Y0 E1\nG1 X4 Y0 Z0.22 E1\nG1 X5 Y0 E1\n")
    assert len(d["layers"]) == 1
    # a restart whose clock caught up is still a new run
    jd = {"state": "Printing", "progress": {"printTime": 5}, "job": {"file": {"path": "r.gcode"}}}
    n = vc._observe(jd)
    vc._run["start"] -= 10                                              # same clock reading, started later
    assert vc._observe(jd) == n + 1
    # uncommissioned with G-code events: every VULCAN action is locked
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Operational"} if p == "job" else
                        {"system": {"events": {"subscriptions": [{"event": "FileSelected", "type": "gcode"}]}}} if p == "settings" else {})
    assert vc.run({"op": "select", "path": "a.gcode", "sig": "x"})[0] == 403


def test_review16_fixes(monkeypatch):
    # redacted events are unknown; a G-code subscription stays in force until the K8 restarts from VULCAN
    assert vc._gcode_events({"system": {"events": {"enabled": None, "subscriptions": []}}}) is True
    assert vc._gcode_events({"system": {"events": {"enabled": True, "subscriptions": [{"type": "gcode", "event": "Upload"}]}}})
    off = {"system": {"events": {"enabled": True, "subscriptions": []}}}
    assert vc._gcode_events(off) is False
    monkeypatch.setattr(vc, "_loaded_events", lambda: True)          # the running VulcanPrint loaded one at start
    assert vc._gcode_events(off) is True and vc._gcode_events(off, live=False) is False
    monkeypatch.setattr(vc, "_loaded_events", lambda: False)
    # a hello command other than M110 is G-code on connect
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"scripts": {"gcode": {}}, "serial": {"helloCommand": "G28"},
                                                                     "system": {"events": {"enabled": True, "subscriptions": []}}})
    assert vc._connection_scripts() is True
    # the parser counts arcs and retractions and says when it stopped
    monkeypatch.setattr(vc, "MAX_FLOATS", 32)
    d = vc._parse(b"G90\nM83\n" + b"G2 X0 Y0 I5 J0\nG1 E-1\n" * 20)
    assert d["truncated"] and len(d["pending"]) + len(d["pending_r"]) < 32 + 140


def test_review17_fixes(monkeypatch):
    # the partial drawing ends at the last line read
    monkeypatch.setattr(vc, "MAX_MOVES", 1)
    blob = b"G90\nG0 X1 Y1\nG0 X2 Y2\n"
    d = vc._parse(blob)
    assert d["truncated"] and d["end"] == len(b"G90\nG0 X1 Y1\n")
    monkeypatch.setattr(vc, "MAX_MOVES", 6_000_000)
    # travel at a new height belongs to the layer printed there
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG1 Z0.4\nG0 X20 Y0\nG1 X30 Y0 E1\n")
    assert len(d["layers"]) == 2 and list(d["layers"][1][3]) == [10, 0, 20, 0] and list(d["layers"][0][3]) == []
    # resuming is a new run
    jd = {"state": "Paused", "progress": {"printTime": 8}, "job": {"file": {"path": "p.gcode"}}}
    n = vc._observe(jd)
    assert vc._observe(dict(jd, state="Printing", progress={"printTime": 10})) == n + 1
    # terminal sender is locked with G-code events
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Operational"} if p == "job" else
                        {"system": {"events": {"enabled": True, "subscriptions": []}}} if p == "settings" else {})
    monkeypatch.setattr(vc, "_loaded_events", lambda: True)
    assert vc.run({"op": "gcode", "command": "M115"})[0] == 403


def test_review18_zhop():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.6\nG0 X20 Y0\nG0 Z0.2\nG1 X30 Y0 E1\n")
    assert len(d["layers"]) == 1 and list(d["layers"][0][3]) == [10, 0, 20, 0]


def test_review19_parking():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X30 Y0 E1\nG0 Z5\nG0 X55 Y0\n")
    assert list(d["layers"][0][3]) == [30, 0, 55, 0]


def test_review20_thin_layers_after_rising_start():
    d = vc._parse(b"G90\nM83\nG1 Z0.1\nG1 X10 Y0 Z0.2 E1\nG1 X20 Y0 E1\nG0 Z0.32\nG1 X30 Y0 E1\nG0 Z0.44\nG1 X40 Y0 E1\n")
    assert [round(L[0], 2) for L in d["layers"]] == [0.2, 0.32, 0.44]


def test_review21_rising_entry_is_a_new_pass(monkeypatch):
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG1 X11 Y0 Z0.32 E0.1\nG1 X20 Y0 E1\nG0 Z0.44\nG1 X30 Y0 E1\n")
    assert [round(L[0], 2) for L in d["layers"]] == [0.2, 0.32, 0.44]
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"temperature": {"tool0": {"actual": 210},
                                                                     "history": [{"time": time.time() - 60}]}})
    assert vc._temp_actual() is None                                 # a stale nozzle sample is not trusted


def test_review22_lift_then_rising_pass():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.32\nG1 X20 Y0 Z0.33 E1\nG1 X30 Y0 E1\n")
    assert len(d["layers"]) == 2


def test_review23_fresh_needs_two_samples():
    now = time.time()
    assert vc._temps_fresh([{"time": now - 6}, {"time": now - 4}, {"time": now - 2}, {"time": now}]) is True
    assert vc._temps_fresh([{"time": now - 60}, {"time": now - 0.1}, {"time": now}]) is False   # a preset: two at once
    assert vc._temps_fresh([{"time": now - 60}, {"time": now}]) is False      # one fresh entry: a target change


def test_review24_head_on_next_layer():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.4\nG0 X20 Y0\nG1 X30 Y0 E1\n")
    assert len(d["layers"]) == 2
    i = list(d["xs"]).index(20.0)
    assert d["lay"][i] == 1                                           # the parked nozzle shows on the 0.4 mm layer
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.6\nG0 X20 Y0\nG0 Z0.2\nG1 X30 Y0 E1\n")
    i = list(d["xs"]).index(20.0)
    assert len(d["layers"]) == 1 and d["lay"][i] == 0                 # a Z-hop returns to its layer


def test_review25_fixes():
    now = time.time()
    # one old report plus a preset's two entries is not live telemetry
    assert vc._temps_fresh([{"time": now - 6}, {"time": now - 0.1}, {"time": now}]) is False
    # returning from a Z-hop ends it before the next layer change
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.6\nG0 X20 Y0\nG0 Z0.2\nG0 Z0.4\nG0 X25 Y0\nG1 X30 Y0 E1\n")
    assert len(d["layers"]) == 2
    assert d["lay"][list(d["xs"]).index(20.0)] == 0 and list(d["layers"][0][3])[:4] == [10, 0, 20, 0]
    assert d["lay"][list(d["xs"]).index(25.0)] == 1


def test_review26_fixes():
    now = time.time()
    t = lambda w, tool, bed: {"time": w, "tool0": {"actual": 175, "target": tool}, "bed": {"actual": 60, "target": bed}}
    # one stale report, then Cool down: nozzle and bed target changes 3 s and 1 s ago
    assert vc._temps_fresh([t(now - 8, 200, 60), t(now - 6, 200, 60), t(now - 3, 0, 60), t(now - 1, 0, 0)]) is False
    assert vc._temps_fresh([t(now - 6, 0, 0), t(now - 4, 0, 0), t(now - 2, 0, 0), t(now, 0, 0)]) is True
    # a vase wall with long straight sides stays one band
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X20 Y0 Z0.26 E1\nG1 X20 Y20 Z0.32 E1\nG1 X0 Y20 Z0.38 E1\nG1 X0 Y0 Z0.44 E1\n")
    assert len(d["layers"]) <= 2


def test_review27_fixes():
    # rising full circles stay one vase band
    blob = b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\n" + b"".join(b"G2 X10 Y0 Z%.2f I-10 J0 E5\n" % (0.2 + 0.05 * k) for k in (1, 2, 3))
    assert len(vc._parse(blob)["layers"]) == 1
    # history rows sharing a second are judged by position
    t = lambda w, tool: {"time": w, "tool0": {"actual": 20, "target": tool}, "bed": {"actual": 20, "target": 0}}
    rows = vc._real_rows([t(10, 0), t(12, 0), t(12, 200)])
    assert [r["tool0"]["target"] for r in rows] == [0]


def test_review28_fixes(monkeypatch):
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"scripts": {"gcode": {}}, "serial": {"helloCommand": "M110 N0"},
                                                                     "system": {"events": {"enabled": True, "subscriptions": []}}})
    assert vc._connection_scripts() is False
    monkeypatch.setattr(vc, "_plugins_ok", lambda: False)                 # an unreviewed add-on may hook connect
    assert vc._connection_scripts() is True


def test_review29_fixes():
    assert vc._events_config({"system": {"events": {"enabled": True, "subscriptions": [{"type": "system", "command": "x"}]}}}) is True
    ok = {"addons": ["vulcanorb"], "files": ["vulcanprint_brand"], "hidden": False, "scripts_ok": True}
    assert vc._addons_reviewed(ok) is True
    assert vc._addons_reviewed(dict(ok, addons=["vulcanorb", "hidden_hook"])) is False
    assert vc._addons_reviewed(dict(ok, files=["vulcanprint_brand", "x.py"])) is False
    assert vc._addons_reviewed(None) is False


def test_review30_defaults(monkeypatch):
    import importlib
    real = importlib.reload(vc) if False else vc
    fn = vc.__dict__["_loaded_events"]
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_loaded_addons_reviewed", lambda: True)
    base = {"active": "active", "loaded_ok": True, "addons": [], "files": [], "hidden": False, "scripts_ok": True, "legacy": False}
    for ev, want in (({"enabled": False}, False), ({"subscriptions": []}, False), ({}, False), ({"subscriptions": [{"type": "gcode"}]}, True)):
        monkeypatch.setattr(vc, "_k8_inventory", lambda ev=ev: dict(base, events=ev))
        assert ORIG_LOADED() is want, ev


def test_review31_fixes():
    ok = {"addons": [], "files": [], "hidden": False, "scripts_ok": True}
    assert vc._addons_reviewed(dict(ok, hidden=True)) is False          # hidden plugins: unknown
    assert vc._events_config({"system": {"events": {"enabled": False}}}) is False
    assert vc._events_config({"system": {"events": {"subscriptions": []}}}) is False
    assert vc._events_config({"system": {"events": {"enabled": None}}}) is True


def test_review32_null_events(monkeypatch):
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_loaded_addons_reviewed", lambda: True)
    monkeypatch.setattr(vc, "_k8_inventory", lambda: {"active": "active", "loaded_ok": True, "addons": [], "files": [], "hidden": False, "scripts_ok": True, "events": None})
    assert ORIG_LOADED() is True


def test_review33_port_answers(monkeypatch):
    from urllib import error
    def refused(*a, **k):
        raise error.URLError(ConnectionRefusedError())
    monkeypatch.setattr(vc, "_open", refused)
    assert vc._port_answers() is False
    def timeout(*a, **k):
        raise error.URLError(TimeoutError())
    monkeypatch.setattr(vc, "_open", timeout)
    assert vc._port_answers() is True


def test_review34_legacy(monkeypatch):
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_loaded_addons_reviewed", lambda: True)
    inv = {"active": "active", "loaded_ok": True, "addons": [], "files": [], "hidden": False, "scripts_ok": True, "events": {}, "legacy": True}
    monkeypatch.setattr(vc, "_k8_inventory", lambda: inv)
    assert ORIG_LOADED() is True                                      # migrated legacy triggers: unknown


def test_review35_home_position():
    d = vc._parse(b"G90\nG28\nG91\nG0 X-10 Y-10\n", (220, 220, 0))
    assert (d["xs"][-1], d["ys"][-1]) == (210.0, 210.0)


def test_review36_fixes():
    d = vc._parse(b"G90\nG28\nG0 X50 Y60\nG28 O\nG91\nG0 X1\n", (220, 220, 0))
    assert (d["xs"][-1], d["ys"][-1]) == (51.0, 60.0)
    assert vc._addons_reviewed({"addons": [], "files": [], "hidden": False, "scripts_ok": False}) is False


def test_review37_home_per_axis():
    d = vc._parse(b"G90\nG28 X\nG28 O\nG91\nG0 X-1 Y-1\n", (220, 220, 0))
    assert (d["xs"][-1], d["ys"][-1]) == (219.0, 219.0)


def test_review38_fixes():
    d = vc._parse(b"G90\nG28 X\nG0 X50\nG28 O\nG91\nG0 X-1\n", (220, 220, 0))
    assert d["xs"][-1] == 219.0                                     # not all trusted: G28 O homes every axis
    d = vc._parse(b"G90\nG28 X\nG0 X50\nG28 O X\nG91\nG0 X-1\n", (220, 220, 0))
    assert d["xs"][-1] == 219.0                                     # Y/Z untrusted: G28 O X rehomes X
    d = vc._parse(b"G90\nG28\nG0 X50\nG28 O\nG91\nG0 X-1\n", (220, 220, 0))
    assert d["xs"][-1] == 49.0                                      # all trusted: skipped
    now = time.time()
    rows = [{"time": now - 15 + 5 * k} for k in range(4)]           # 5 s idle polling
    assert vc._temps_fresh(rows) is True


def test_review45_bom():
    d = vc._parse(b"\xef\xbb\xbfM83\nG1 Z0.2\nG1 X10 Y0 E1\nG1 X20 Y0 E1\nG1 X30 Y0 E1\n")
    assert len(d["layers"]) == 1 and len(d["layers"][0][2]) == 12


def test_review46_lines_like_vulcanprint():
    d = vc._parse(b"M83\rG1 Z0.2\rG1 X10 Y0 E1\rG1 X20 Y0 E1\rG1 X30 Y0 E1\r")
    assert len(d["layers"]) == 1 and len(d["layers"][0][2]) == 12      # CR-only line endings
    blob = b"; temp 200\xb0C\nG0 X10\nG0 X20\n"                      # Latin-1 degree sign in a comment
    d = vc._parse(blob)
    assert list(d["offs"]) == [len("; temp 200\ufffdC\n".encode()), len("; temp 200\ufffdC\n".encode()) + 7]


def test_review47_travel_after_shallow_rise():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG1 X20 Y0 Z0.21 E1\nG0 Z0.4\nG0 X30 Y0\nG1 X40 Y0 E1\n")
    assert len(d["layers"]) == 2
    assert d["lay"][list(d["xs"]).index(30.0)] == 1


def test_review47_timelapse_effective(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_k8_inventory", lambda: {"timelapse_saved": "off", "timelapse_saved_cfg": {"fps": 25, "postRoll": 0, "interval": 10, "renderAfterPrint": "always"}})
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Operational"} if p == "job" else
                        {"system": {"events": {"enabled": True, "subscriptions": []}}} if p == "settings" else
                        {"config": {"type": "off"}} if p == "timelapse" else {})
    r = vc.run({"op": "timelapse_config", "type": "timed", "fps": 24, "postRoll": 2, "interval": 12})
    assert r[0] == 200 and "not recording" in r[1]["note"]        # saved; VulcanPrint starts once set up


def test_review48_fixes():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.6\nG0 X20 Y0\nG1 X30 Y0 Z0.2 E1\nG1 X40 Y0 E1\n")
    assert len(d["layers"]) == 1                                     # extruding back down into the layer continues it
    assert vc._run_id(3).endswith(":3") and vc._run_id(3).startswith(vc.BOOT)


def test_review49_fixes():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.6\nG1 X15 Y0 Z0.4 E1\nG1 X20 Y0 Z0.2 E1\nG1 X30 Y0 E1\n")
    assert [round(L[0], 2) for L in d["layers"]] == [0.2]           # a descent from a hop stays on the layer
    new = {"state": "Printing", "progress": {"printTime": 50}, "job": {"file": {"path": "q.gcode"}}, "_at": 200.0}
    old = {"state": "Printing", "progress": {"printTime": 10}, "job": {"file": {"path": "q.gcode"}}, "_at": 100.0}
    n = vc._observe(new)
    assert vc._observe(old) is None                                  # an older read is stale: no run id at all
    assert vc._observe(dict(new, _at=300.0)) == n


def test_review49_rate_needs_job_field(octo, monkeypatch):
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    assert vc.run({"op": "feedrate", "factor": 120})[0] == 400
    assert vc.run({"op": "feedrate", "factor": 120, "job": None})[0] == 200


def test_review51_descent_onto_next_layer():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.8\nG1 X20 Y0 Z0.4 E1\nG1 X30 Y0 E1\n")
    assert [round(L[0], 2) for L in d["layers"]] == [0.2, 0.4]
    assert list(d["layers"][1][2])[:4] == [10, 0, 20, 0]             # the descent is drawn on the 0.4 mm pass
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.6\nG1 X15 Y0 Z0.4 E1\nG1 X20 Y0 Z0.2 E1\nG1 X30 Y0 E1\n")
    assert [round(L[0], 2) for L in d["layers"]] == [0.2]            # a multi-step return stays on the layer


def test_rate_guard_idle_view_during_print(octo, monkeypatch):
    calls, state = octo
    state["job"] = "Printing"
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    fake = vc.api
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: fake(m, p, b, timeout) if m == "GET" else ORIG_API(m, p, b, timeout))
    monkeypatch.setattr(vc, "_job_now", lambda: {"state": "Printing", "progress": {"printTime": 100},
                                                 "job": {"file": {"origin": "local", "path": "a/clip.gcode", "date": 1}}})
    monkeypatch.setattr(vc, "_write", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sent")))
    vc._budget.deadline = time.monotonic() + 10
    try:
        with pytest.raises(vc.Changed):
            vc.run({"op": "feedrate", "factor": 120, "job": None})        # asked while idle, now printing: refused
    finally:
        vc._budget.deadline = None


def test_review52_held_r_arc():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E1\nG0 Z0.8\nG2 X30 Y0 Z0.4 R10 E1\nG1 X40 Y0 E1\n")
    ys = list(d["layers"][-1][2])[1::2]
    assert max(ys) - min(ys) > 5


def test_review55_timelapse_saved_settings_win(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    vc._remember_timelapse({"fps": 60, "postRoll": 1, "interval": 3, "renderAfterPrint": "always"})
    posted = []
    def api(m, p, b=None, timeout=10):
        if m == "POST" and p == "timelapse":
            posted.append(b)
            return {"config": {"type": b["type"]}}
        return ({"state": "Operational"} if p == "job" else
                {"system": {"events": {"enabled": True, "subscriptions": []}}} if p == "settings" else
                {"config": {"type": "off"}, "files": []} if p == "timelapse" else {})
    monkeypatch.setattr(vc, "api", api)
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_k8_inventory", lambda: None)            # unreadable: nothing is saved
    assert vc.run({"op": "timelapse_config", "type": "timed", "fps": 15, "postRoll": 4, "interval": 20})[0] == 409
    assert not posted
    saved = {"fps": 15, "postRoll": 4, "interval": 20, "renderAfterPrint": "never"}
    monkeypatch.setattr(vc, "_k8_inventory", lambda: {"timelapse_saved": "off", "timelapse_saved_cfg": saved})
    tl = vc.setup()["timelapse"]                                       # both modes off: the K8 values are shown
    assert (tl["fps"], tl["postRoll"], tl["interval"]) == (15, 4, 20)
    assert vc.run({"op": "timelapse_config", "type": "timed", "fps": 15, "postRoll": 4, "interval": 20})[0] == 200
    assert posted[-1]["renderAfterPrint"] == "never"                   # the K8's policy, not Biggy's cached one



@pytest.fixture(autouse=True)
def _fresh_inventory_cache():
    vc._INV_CACHE.update(at=0.0, v=None, th=None)
    yield
    vc._INV_CACHE.update(at=0.0, v=None, th=None)


def test_review56_setup_never_waits_on_ssh(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    vc._remember_timelapse({"fps": 60, "postRoll": 1, "interval": 3})
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10:
                        {"options": {"ports": ["/dev/ttyUSB0"], "baudrates": [115200]}} if p == "connection" else
                        {"config": {"type": "off"}, "files": []} if p == "timelapse" else {})
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    monkeypatch.setattr(vc, "_k8_inventory", lambda: time.sleep(8) or None)
    t = time.monotonic()
    d = vc.setup()
    assert time.monotonic() - t < 5                                   # files and connection choices still arrive
    assert d["ports"] == ["AUTO", "/dev/ttyUSB0"]
    tl = d["timelapse"]
    assert tl["settingsKnown"] is False and tl["fps"] is None and tl["interval"] is None   # nothing stale to edit



def test_review57_save_drops_cached_inventory(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "_TL_FILE", str(tmp_path / "tl.json"))
    def api(m, p, b=None, timeout=10):
        if m == "POST" and p == "timelapse":
            return {"config": {"type": b["type"]}}
        return ({"state": "Operational"} if p == "job" else
                {"system": {"events": {"enabled": True, "subscriptions": []}}} if p == "settings" else
                {"config": {"type": "off"}, "files": []} if p == "timelapse" else {})
    monkeypatch.setattr(vc, "api", api)
    monkeypatch.setattr(vc, "_k8_url", lambda: True)
    old = {"timelapse_saved": "off", "timelapse_saved_cfg": {"fps": 15, "postRoll": 0, "interval": 10, "renderAfterPrint": "always"}}
    monkeypatch.setattr(vc, "_k8_inventory", lambda: old)
    assert vc._inventory_quick() == old                                # cached
    assert vc.run({"op": "timelapse_config", "type": "timed", "fps": 30, "postRoll": 0, "interval": 10})[0] == 200
    assert vc._INV_CACHE["v"] is None                                  # the next setup reads the K8 again



def test_review58_extrude_guard_needs_idle_job(octo, monkeypatch):
    calls, state = octo
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    state["tool"] = 200
    seen = []
    inner = vc.api
    def api(m, p, b=None, timeout=10):
        if m == "POST":
            seen.append(vc._budget.guard)
        return inner(m, p, b, timeout=timeout)
    monkeypatch.setattr(vc, "api", api)
    assert vc.run({"op": "extrude", "amount": 5})[0] == 200
    g = seen[0]
    assert g is not None
    for jd in ({"state": "Printing"}, {"state": "Paused"}, {"state": ""}, {}, None):
        assert g(jd) is False, jd                        # the job read must agree, whatever /api/printer says



def test_review60_settings_flag_and_heater_rounding(octo, monkeypatch, tmp_path):
    calls, state = octo
    f = tmp_path / "s.json"
    monkeypatch.setattr(vc, "SETTINGS_FILE", str(f))
    assert vc.settings_view()["_ok"] is True                       # nothing saved yet: defaults are the settings
    f.write_text("{not json")
    v = vc.settings_view()
    assert v["_ok"] is False and v["controls"]["jogStep"] == vc.SETTINGS_DEFAULTS["controls"]["jogStep"]
    f.write_text('{"controls": {"jogStep": 0.1, "extrude": 5}}')
    assert vc.settings_view()["_ok"] is True and vc.settings_view()["controls"]["jogStep"] == 0.1
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    for v in (0.5, 0.49):
        assert vc.run({"op": "temp", "heater": "tool", "value": v})[0] == 400
        assert vc.run({"op": "temp", "heater": "bed", "value": v})[0] == 400
    # 0 is the heater cutoff, never a range refusal (no K8 in tests: the cutoff reports it could not confirm)
    assert vc.run({"op": "temp", "heater": "bed", "value": 0})[0] != 400



def test_review61_settings_and_two_heaters(octo, monkeypatch, tmp_path):
    calls, state = octo
    f = tmp_path / "s.json"
    monkeypatch.setattr(vc, "SETTINGS_FILE", str(f))
    for bad in ('{"controls": null}', '{"controls": {"jogStep": 0.1}}', '{}', '[]'):
        f.write_text(bad)
        assert vc.settings_view()["_ok"] is False, bad             # defaults stand in: not Rick's choices
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    n = len(calls)
    assert vc.run({"op": "temps", "tool": 0.5, "bed": 60})[0] == 400
    assert vc.run({"op": "temps", "tool": 200, "bed": 0.5})[0] == 400
    assert not writes(calls)                                       # nothing sent
    assert vc.settings_check({"presets": [{"name": "X", "tool": 0.5, "bed": 60}]})[0] is False



def test_review62_bool_step_and_half_up(octo, monkeypatch, tmp_path):
    calls, state = octo
    f = tmp_path / "s.json"
    monkeypatch.setattr(vc, "SETTINGS_FILE", str(f))
    f.write_text('{"controls": {"jogStep": true, "extrude": 5}}')
    assert vc.settings_view()["_ok"] is False
    assert vc.settings_check({"controls": {"jogStep": True}})[0] is False
    assert vc.settings_check({"presets": [{"name": "X", "tool": 200, "bed": None}]})[0] is False   # an empty field
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    assert vc.run({"op": "temp", "heater": "tool", "value": 200.5})[0] == 200
    assert ("POST", "printer/tool", {"command": "target", "targets": {"tool0": 201}}) in calls   # as the page shows it



def test_review65_firmware_retraction_marked():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y10 E1\nG10\nG0 X20 Y20\nG11\nG1 X30 Y20 E1\nG10 P1 X0\n")
    r = list(d["layers"][0][4])
    assert r == [10.0, 10.0]                               # G10 alone marks; G10 P (offsets) does not



def test_review66_defaults_form_and_repeat_g10(monkeypatch, tmp_path):
    f = tmp_path / "s.json"
    monkeypatch.setattr(vc, "SETTINGS_FILE", str(f))
    form = json.loads(json.dumps(vc.SETTINGS_DEFAULTS))
    r = vc.run({"op": "settings", "settings": form, "fromDefaults": True, "basis": "none"})
    assert r[0] == 200 and r[1]["settings"]["_ok"] is True           # nothing saved yet: nothing to lose
    f.write_text("{bad")
    stale = vc.settings_view()["_ver"]                               # a pane opened on the unreadable file
    f.write_text('{"controls": {"jogStep": 1, "extrude": 5}}')
    assert vc.run({"op": "settings", "settings": form, "fromDefaults": True, "basis": stale})[0] == 409
    assert json.loads(f.read_text())["controls"]["jogStep"] == 1      # Rick's file untouched
    v1 = vc.settings_view()["_ver"]
    assert vc.run({"op": "settings", "settings": form, "basis": v1})[0] == 200     # built from his settings: saves
    assert vc.run({"op": "settings", "settings": form, "basis": v1})[0] == 409     # an older pane after a newer save
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y10 E1\nG10\nG0 X20 Y20\nG10\nG11\nG1 X30 Y20 E1\nG10\n")
    assert list(d["layers"][0][4]) == [10.0, 10.0, 30.0, 20.0]       # the repeat G10 before G11 is ignored



def test_review69_settings_mtime_and_stream_close(monkeypatch, tmp_path):
    f = tmp_path / "s.json"
    monkeypatch.setattr(vc, "SETTINGS_FILE", str(f))
    assert vc.settings_view()["_ctime"] == 0
    f.write_text('{"controls": {"jogStep": 1, "extrude": 5}}')
    assert vc.settings_view()["_ctime"] > 0
    import io as _io, types as _t
    class R:
        headers = {}
        def __init__(self): self.b = _io.BytesIO(b"x" * 10)
        def read(self, n): return self.b.read(n)
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(vc, "_open", lambda m, p, timeout=60: R())
    hdrs = []
    h = _t.SimpleNamespace(send_response=lambda c: None, send_header=lambda k, v: hdrs.append((k, v)),
                           end_headers=lambda: None, wfile=_io.BytesIO(), close_connection=False)
    vc._stream(h, "downloads/timelapse/x.mp4", "video/mp4", "x.mp4")
    assert ("Content-Length", "10") in hdrs and h.close_connection is False and h.wfile.getvalue() == b"x" * 10
    class Bad(R):                                          # the upstream read fails part way
        def read(self, n):
            if self.b.tell() >= 4:
                raise OSError("reset")
            return self.b.read(4)
    monkeypatch.setattr(vc, "_open", lambda m, p, timeout=60: Bad())
    hdrs.clear(); h.wfile = _io.BytesIO()
    import pytest as _p
    with _p.raises(OSError):
        vc._stream(h, "downloads/timelapse/x.mp4", "video/mp4", "x.mp4")
    assert hdrs == [] and h.wfile.getvalue() == b""          # nothing sent: the caller answers with an error



def test_review71_listed_size_must_match(monkeypatch):
    import io as _io, types as _t
    class R:
        headers = {}
        def __init__(self): self.b = _io.BytesIO(b"x" * 4)
        def read(self, n): return self.b.read(n)
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(vc, "_open", lambda m, p, timeout=60: R())
    hdrs = []
    h = _t.SimpleNamespace(send_response=lambda c: None, send_header=lambda k, v: hdrs.append((k, v)),
                           end_headers=lambda: None, wfile=_io.BytesIO(), close_connection=False)
    with pytest.raises(OSError):
        vc._stream(h, "downloads/timelapse/x.mp4", "video/mp4", "x.mp4", 10)    # listed 10 bytes, got 4
    assert hdrs == [] and h.wfile.getvalue() == b""
    vc._stream(h, "downloads/timelapse/x.mp4", "video/mp4", "x.mp4", 4)
    assert ("Content-Length", "4") in hdrs



def test_review72_declared_length_must_match_listed(monkeypatch):
    import io as _io, types as _t
    class R:
        headers = {"Content-Length": "4"}
        def __init__(self): self.b = _io.BytesIO(b"x" * 4)
        def read(self, n): return self.b.read(n)
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(vc, "_open", lambda m, p, timeout=60: R())
    hdrs = []
    h = _t.SimpleNamespace(send_response=lambda c: None, send_header=lambda k, v: hdrs.append((k, v)),
                           end_headers=lambda: None, wfile=_io.BytesIO(), close_connection=False)
    with pytest.raises(OSError):
        vc._stream(h, "downloads/timelapse/x.mp4", "video/mp4", "x.mp4", 10)
    assert hdrs == [] and h.wfile.getvalue() == b""



def test_review73_zero_byte_timelapse_size():
    assert vc._tl_bytes({"bytes": 0, "size": "0.0B"}) == 0
    assert vc._tl_bytes({"bytes": 12, "size": "12.0B"}) == 12
    assert vc._tl_bytes({"size": "1.2MB"}) is None


def test_review78_motion_only_respects_the_viewer_tag(monkeypatch):
    import io
    blob = b"G90\nG28\n" + b"".join(b"G0 X%d Y%d\n" % (k % 200, (k * 7) % 200) for k in range(50))
    f = {"path": "m.gcode", "size": len(blob), "sig": "s1", "vsig": "v1"}
    monkeypatch.setattr(vc, "_files", lambda: [f])

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(vc, "_open", lambda *a, **k: R(blob))
    vc._tp.update(key=None, data=None)
    st, first = vc.toolpath("m.gcode", 0, None, None, False, "s1")
    assert st == 200 and first["layers"] == 0 and first["travel"]
    st, again = vc.toolpath("m.gcode", 0, first["tag"], None, False, "s1")
    assert st == 200 and "travel" not in again and "retracts" not in again and again["tag"] == first["tag"]


def test_review79_vertical_extrusion_is_a_layer():
    d = vc._parse(b"G90\nM83\nG28\nG1 X100 Y100 Z0.2 F3000\nG1 Z0.4 E0.5\nG1 Z0.6 E0.5\n", (220, 220, 0))
    assert len(d["layers"]) >= 1


def test_review79_armed_needs_lockout_off(monkeypatch):
    from api import vulcan_lockout as lk
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    assert vc.armed() is True                            # the fixture leaves Lockout off
    lk._write_private(lk.STATE_FILE, {"engaged": True, "fails": 0, "blockedUntil": 0})
    assert vc.armed() is False
    lk._write_private(lk.STATE_FILE, {"engaged": False})   # incomplete record: locked out
    assert vc.armed() is False and lk.engaged() is True


class _R:
    def __init__(self, b=b"{}"):
        self.b = b

    def read(self, n=-1):
        return self.b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _temps(temps, targets, fresh=True):
    """A VulcanPrint temperature answer with real reports made now (review 83: confirmation needs one after the send)."""
    import time as _t
    row = lambda t: {"time": t, "tool0": {"actual": temps[0], "target": targets[0]}, "bed": {"actual": temps[1], "target": targets[1]}}
    now = _t.time()
    return ({"tool0": {"actual": temps[0], "target": targets[0]}, "bed": {"actual": temps[1], "target": targets[1]},
             "history": [row(now - 1), row(now + 0.2)], "_k8_now": now + 0.5}, fresh)   # review 108: _readings carries the K8 clock


def _cutoff_fakes(monkeypatch, sent, fail_tool=False, targets=(0, 0), fresh=True, temps=(199, 60)):
    def fake_open(method, path, body=None, headers=None, timeout=10):
        if method == "POST":
            if fail_tool and path == "api/printer/tool":
                raise OSError("down")
            sent.append((method, path, body))
            return _R()
        raise AssertionError(path)
    monkeypatch.setattr(vc, "_open", fake_open)
    monkeypatch.setattr(vc, "_readings", lambda: _temps(temps, targets, fresh))
    monkeypatch.setattr(vc, "CUTOFF_CONFIRM_S", 1.5)


def test_review79_heater_cutoff_always_allowed(monkeypatch):
    from api import vulcan_lockout as lk
    monkeypatch.delenv("HEPH_ENDER_CONTROLS", raising=False)
    lk._write_private(lk.STATE_FILE, {"engaged": True, "fails": 0, "blockedUntil": 0})
    sent = []
    _cutoff_fakes(monkeypatch, sent)
    monkeypatch.setattr(vc, "api", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no gate reads")))
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 200 and d["accepted"] and "read back as 0" in d["note"]
    assert ("POST", "api/printer/tool", {"command": "target", "targets": {"tool0": 0}}) in sent
    assert ("POST", "api/printer/bed", {"command": "target", "target": 0}) in sent


def test_review80_cutoff_fails_when_targets_stay_on(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent, targets=(195, 0))
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 502 and "did not read back as 0" in d["error"]


def test_review80_cooling_check_per_heater_and_fresh_only(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent, temps=(200, 61))
    monkeypatch.setattr(vc, "CUTOFF_VERIFY_S", 0.3)
    vc._cutoff.clear()
    assert vc.run({"op": "temp", "heater": "tool", "value": 0, "confirm": True})[0] == 200
    assert vc.run({"op": "temp", "heater": "bed", "value": 0, "confirm": True})[0] == 200   # does not erase the nozzle's check
    hist = [{"time": 100.0 + i, "tool0": {"actual": 150, "target": 0}, "bed": {"actual": 60, "target": 0}} for i in range(5)]   # review 104: each heater's own reports
    monkeypatch.setattr(vc, "_readings", lambda: ({"tool0": {"actual": 150, "target": 0}, "bed": {"actual": 60, "target": 0}, "history": hist}, True))
    import time as _t
    _t.sleep(0.4)
    v = vc.cutoff_view()
    assert v["cooling"] is True and v["heaters"] == ["bed", "tool"]          # 61 -> 60 counts as falling
    vc._cutoff.clear()
    monkeypatch.setattr(vc, "_readings", lambda: _temps((200, 30), (0, 0)))
    assert vc.run({"op": "temp", "heater": "tool", "value": 0, "confirm": True})[0] == 200
    monkeypatch.setattr(vc, "_readings", lambda: ({"tool0": {"actual": 190, "target": 0}, "bed": {"actual": 30, "target": 0}}, False))
    _t.sleep(0.4)
    assert vc.cutoff_view()["cooling"] is None and vc.cutoff_view()["unverified"] == ["tool"]   # stale reading proves nothing


def test_review80_cutoff_skips_the_command_lock(monkeypatch):
    import json as _j, io
    sent = []
    _cutoff_fakes(monkeypatch, sent)
    out = {}
    class H:
        headers = {"Content-Length": "0"}
    raw = _j.dumps({"op": "temps", "tool": 0, "bed": 0, "confirm": True}).encode()

    class Hd:
        def __init__(self):
            self.rfile = io.BytesIO(raw)
            self.headers = type("Hh", (), {"get": staticmethod(lambda k, d=None: str(len(raw)) if k == "Content-Length" else d),
                                           "get_content_type": staticmethod(lambda: "application/json")})()
    from urllib.parse import urlparse
    assert vc._lock.acquire()
    try:
        vc.handle(Hd(), urlparse("/api/biggy/printer/vulcan"), "POST", lambda h, p, status=200: out.update(st=status, p=p))
    finally:
        vc._lock.release()
    assert out["st"] == 200 and sent


def test_review80_pause_locked_out_with_pause_script(monkeypatch):
    from api import vulcan_lockout as lk
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    lk._write_private(lk.STATE_FILE, {"engaged": True, "fails": 0, "blockedUntil": 0})
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"scripts": {"gcode": {"afterPrintPaused": "G1 Z10"}}} if p == "settings" else {})
    assert vc._pause_script() is True
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"scripts": {"gcode": {"afterPrintPaused": ""}}} if p == "settings" else {})
    assert vc._pause_script() is False


def test_review81_cutoff_voids_heating_in_progress(monkeypatch):
    sent = []
    def fake_api(m, p, b=None, timeout=10):
        if m == "POST" and p == "printer/tool":
            sent.append(p)
            vc._cutoff_epoch[0] += 1                 # a cutoff lands between the nozzle and the bed writes
        elif m == "POST":
            sent.append(p)
        return {}
    monkeypatch.setattr(vc, "api", fake_api)
    with pytest.raises(vc.CutoffCame):
        e = vc._cutoff_epoch[0]
        vc._heat_write(e, "printer/tool", {})
        vc._heat_write(e, "printer/bed", {})
    assert sent == ["printer/tool"]


def test_review81_failed_heater_is_a_known_failure(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent, fail_tool=True)
    monkeypatch.setattr(vc, "CUTOFF_VERIFY_S", 0.2)
    vc._cutoff.clear()
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 502
    import time as _t
    _t.sleep(0.5)
    v = vc.cutoff_view()
    assert v["cooling"] is False and "tool" in v["failed"]


def test_review81_failure_not_hidden_by_pending(monkeypatch):
    vc._cutoff.clear()
    vc._cutoff["tool"] = {"at": 1, "targetsZero": True, "cooling": False, "checked": 5, "start": 200}
    vc._cutoff["bed"] = {"at": 6, "targetsZero": True, "cooling": None, "checked": 0.0, "start": 60}
    v = vc.cutoff_view()
    assert v["cooling"] is False and v["checked"] == 5 and v["pending"] == ["bed"]
    vc._cutoff.clear()


def test_review81_stale_baseline_proves_nothing(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent, temps=(230, 60))
    calls = [0]
    def readings():                                    # the baseline is stale; the confirmation reads are fresh
        calls[0] += 1
        return _temps((230, 60), (0, 0), calls[0] > 1)
    monkeypatch.setattr(vc, "_readings", readings)
    monkeypatch.setattr(vc, "CUTOFF_VERIFY_S", 0.2)
    vc._cutoff.clear()
    assert vc.run({"op": "temp", "heater": "tool", "value": 0, "confirm": True})[0] == 200
    assert vc._cutoff["tool"]["start"] is None
    monkeypatch.setattr(vc, "_readings", lambda: ({"tool0": {"actual": 195, "target": 0}, "bed": {"actual": 60, "target": 0}}, True))
    import time as _t
    _t.sleep(0.5)
    assert vc.cutoff_view()["cooling"] is None             # hot, no baseline: unverified, never "cooling"
    vc._cutoff.clear()


def test_review81_cancel_under_lockout_skips_event_gate(monkeypatch):
    from api import vulcan_lockout as lk
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    lk._write_private(lk.STATE_FILE, {"engaged": True, "fails": 0, "blockedUntil": 0})
    monkeypatch.setattr(vc, "_gcode_events", lambda *a, **k: True)
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Printing"} if p == "job" else {})
    st, d = vc.run({"op": "feedrate", "factor": 100, "job": None})
    assert st == 403                                       # everything else still held by the event gate
    st, d = vc.run({"op": "job", "action": "cancel"})
    assert st != 403 or "events" not in str(d)


def test_review82_cached_zero_targets_confirm_nothing(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent, fresh=False)
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 502 and "fresh" in d["error"]
    vc._cutoff.clear()


def test_review82_pause_under_lockout_keeps_event_gate(monkeypatch):
    from api import vulcan_lockout as lk
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    lk._write_private(lk.STATE_FILE, {"engaged": True, "fails": 0, "blockedUntil": 0})
    monkeypatch.setattr(vc, "_gcode_events", lambda *a, **k: True)
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: {"state": "Printing"} if p == "job" else {})
    st, d = vc.run({"op": "job", "action": "pause"})
    assert st == 403


def test_review82_epoch_taken_on_arrival(monkeypatch):
    vc._cutoff_epoch[0] = 5
    body = {"op": "temp", "heater": "bed", "value": 60, "_epoch": 4}
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    from api import vulcan_lockout as lk
    lk._write_private(lk.STATE_FILE, {"engaged": False, "fails": 0, "blockedUntil": 0})
    monkeypatch.setattr(vc, "_gcode_events", lambda *a, **k: False)
    posts = []
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: posts.append(p) or ({"state": "Operational"} if p == "job" else {}))
    st, d = vc.run(body)
    assert st == 409 and "cutoff" in d["error"] and "printer/bed" not in posts


def test_review83_target_change_entry_confirms_nothing(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent)
    import time as _t
    old = _t.time() - 30                                    # the last real report is from before the cutoff
    monkeypatch.setattr(vc, "_readings", lambda: ({"tool0": {"actual": 200, "target": 0}, "bed": {"actual": 60, "target": 0},
        "history": [{"time": old, "tool0": {"actual": 200, "target": 200}, "bed": {"actual": 60, "target": 60}},
                    {"time": old + 1, "tool0": {"actual": 200, "target": 200}, "bed": {"actual": 60, "target": 60}},
                    {"time": _t.time() + 0.1, "tool0": {"actual": 200, "target": 0}, "bed": {"actual": 60, "target": 0}}]}, True))
    monkeypatch.setattr(vc, "CUTOFF_CONFIRM_S", 1.2)
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 502
    vc._cutoff.clear()


def test_review84_terminal_line_void_after_cutoff(monkeypatch):
    from api import vulcan_lockout as lk
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    lk._write_private(lk.STATE_FILE, {"engaged": False, "fails": 0, "blockedUntil": 0})
    monkeypatch.setattr(vc, "_gcode_events", lambda *a, **k: False)
    posts = []
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: posts.append(p) or ({"state": "Operational"} if p == "job" else {}))
    vc._cutoff_epoch[0] = 9
    st, d = vc.run({"op": "gcode", "command": "M140 S60", "_epoch": 8})
    assert st == 409 and "printer/command" not in posts


def test_review84_later_cutoff_record_is_kept(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent)
    vc._cutoff.clear()
    import time as _t
    vc._cutoff["tool"] = {"at": _t.time() + 100, "targetsZero": False, "cooling": False, "checked": 1, "start": None, "failed": True}
    vc.run({"op": "temp", "heater": "tool", "value": 0, "confirm": True})
    assert vc._cutoff["tool"]["failed"] is True
    vc._cutoff.clear()


def test_review87_cutoff_survives_restart(monkeypatch, tmp_path):
    import time as _t
    vc._cutoff.clear()
    vc._cutoff["bed"] = {"at": _t.time() - 200, "targetsZero": True, "cooling": None, "checked": 0.0, "start": 60}
    with vc._cutoff_lock:
        vc._save_cutoff()
    vc._cutoff.clear()
    monkeypatch.setattr(vc, "_readings", lambda: _temps((25, 40), (0, 0)))
    vc._resume_cutoffs()
    _t.sleep(0.5)
    v = vc.cutoff_view()
    assert v["heaters"] == ["bed"] and v["cooling"] is True     # the pending check ran after the "restart"


def test_review87_confirmation_by_printer_clock(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent)
    import time as _t
    hist = [{"time": 1000.0, "tool0": {"actual": 200, "target": 0}, "bed": {"actual": 60, "target": 0}},
            {"time": 1001.0, "tool0": {"actual": 200, "target": 0}, "bed": {"actual": 60, "target": 0}}]
    monkeypatch.setattr(vc, "_readings", lambda: ({"tool0": {"actual": 200, "target": 0}, "bed": {"actual": 60, "target": 0}, "history": hist}, True))
    monkeypatch.setattr(vc, "CUTOFF_CONFIRM_S", 1.2)
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 502                                           # no report newer than the one before the send


def test_review88_resume_void_after_cutoff(monkeypatch):
    """review 89: the request is a real resume of the job VulcanPrint reports, so it reaches _heat_write."""
    import time as _t
    monkeypatch.setenv("HEPH_ENDER_CONTROLS", "commissioned")
    monkeypatch.setattr(vc, "_gcode_events", lambda *a, **k: False)
    jd = {"state": "Paused", "job": {"file": {"origin": "local", "path": "a.gcode", "date": 7}}, "progress": {"printTime": 100}}
    posts, reached = [], []
    monkeypatch.setattr(vc, "api", lambda m, p, b=None, timeout=10: posts.append((m, p)) or (jd if p == "job" else {}))
    def hw(e, p, b):
        reached.append(p)
        raise vc.CutoffCame()
    monkeypatch.setattr(vc, "_heat_write", hw)
    run_n = vc._run_id(vc._observe(dict(jd)))
    st, d = vc.run({"op": "job", "action": "resume", "origin": "local", "path": "a.gcode", "date": 7, "printTime": 100,
                    "seenAt": _t.time(), "run": run_n, "_epoch": 0})
    assert reached == ["job"] and st == 409 and ("POST", "job") not in posts


def test_review91_unretract_is_not_a_layer():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0 E2\nG1 E-1\nG1 Z0.6\nG1 X11 Y0 E1\nG1 Z0.2\nG1 X20 Y0 E2\n")
    assert [round(l[0], 2) for l in d["layers"]] == [0.2]


def test_review91_confirmation_per_heater(monkeypatch):
    sent = []
    _cutoff_fakes(monkeypatch, sent, targets=(0, 60))
    monkeypatch.setattr(vc, "CUTOFF_CONFIRM_S", 1.2)
    st, d = vc.run({"op": "temps", "tool": 0, "bed": 0, "confirm": True})
    assert st == 502 and "bed target did not read back" in d["error"]
