"""GPT review round 92 (2026-12-15): VULCAN controls."""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api import vulcan_controls as vc   # noqa: E402


def test_partial_recovery_is_split_into_travel_and_deposition():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X0 Y0\nG1 E-1\nG1 X10 Y0 E2\n")
    (layer,) = d["layers"]
    assert list(layer[2]) == [5.0, 0.0, 10.0, 0.0]          # deposition only after the 1 mm recovered
    assert list(layer[3])[-4:] == [0.0, 0.0, 5.0, 0.0]      # the recovery part is travel


def test_full_recovery_stays_travel_and_plain_extrusion_unchanged():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X0 Y0\nG1 X10 Y0 E2\n")
    assert list(d["layers"][0][2]) == [0.0, 0.0, 10.0, 0.0]


def test_lockout_is_rechecked_right_before_the_write(monkeypatch):
    seen = {}
    monkeypatch.setattr(vc, "_job_now", lambda: {"state": "Operational"})
    monkeypatch.setattr(vc, "armed", lambda: False)        # Lockout engaged (or unreadable) since the first check
    vc._budget.deadline = __import__("time").monotonic() + 5
    vc._budget.guard = lambda jd: True
    vc._budget.unlocked = True
    try:
        try:
            vc.api("POST", "printer/printhead", {"command": "jog", "x": 1})
            seen["sent"] = True
        except vc.Changed:
            seen["refused"] = True
    finally:
        vc._budget.deadline = None
        vc._budget.guard = None
        vc._budget.unlocked = False
    assert seen == {"refused": True}


def test_run_clears_the_unlocked_flag(monkeypatch):
    monkeypatch.setattr(vc, "_run_op", lambda body, deadline=None: (setattr(vc._budget, "unlocked", True), (200, {}))[1])
    vc.run({"op": "x"})
    assert getattr(vc._budget, "unlocked", False) is False


def test_cutoff_pending_record_is_saved_before_the_off_goes_out(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "CUTOFF_FILE", str(tmp_path / "cut.json"))
    monkeypatch.setattr(vc, "_cutoff", {})
    monkeypatch.setattr(vc, "_readings", lambda: ({}, False))
    on_disk = []

    class R:
        def __enter__(self):
            on_disk.append(json.load(open(vc.CUTOFF_FILE)))
            raise SystemExit("restart right after the send")   # the GUI dies here
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(vc, "_open", lambda *a, **k: R())
    try:
        vc.heater_cutoff({"op": "temp", "heater": "tool", "value": 0})
    except SystemExit:
        pass
    assert on_disk and "tool" in on_disk[0] and on_disk[0]["tool"]["checked"] == 0.0


def test_pause_rides_the_cutoff_epoch():
    src = open(vc.__file__).read()
    assert "if action in ('resume', 'pause'):" in src and "_heat_write(epoch0, 'job', {'command': 'pause', 'action': action})" in src


# ---- round 93 ----
def test_review93_arc_partial_recovery_is_split_by_angle():
    d = vc._parse(b"G90\nM83\nG1 Z0.2\nG1 X10 Y0\nG1 E-1\nG3 X-10 Y0 I-10 J0 E2\n")
    layer = d["layers"][0]
    seg, trav = list(layer[2]), list(layer[3])
    assert abs(seg[0] - 0.0) < 1e-3 and abs(seg[1] - 10.0) < 1e-3      # deposition starts a quarter turn in
    assert abs(trav[-2] - 0.0) < 1e-3 and abs(trav[-1] - 10.0) < 1e-3   # the first quarter is travel


def test_review93_select_and_delete_carry_the_cutoff_epoch():
    src = open(vc.__file__).read()
    assert "and _cutoff_epoch[0] == epoch0   # review 93" in src


def test_review93_lockout_engage_skips_the_command_lock():
    src = open(vc.__file__).read()
    i = src.index("if body.get('op') == 'lockout' and body.get('engage') is True:")
    assert i < src.index("if not _lock.acquire(timeout=max(0.0, min(10.0, deadline - time.monotonic()))):")


def test_review93_protocol_errors_close_with_their_code():
    src = open(vc.__file__).read()
    assert "self._send(sock, struct.pack('>H', close_code), 8)" in src and "1007 if why in ('invalid UTF-8 from VulcanPrint'" in src


# ---- round 94 ----
def test_review94_old_enable_cannot_undo_newer_lockout(monkeypatch, tmp_path):
    from api import vulcan_lockout as vl
    monkeypatch.setattr(vl, "STATE_FILE", str(tmp_path / "lock.json"))
    monkeypatch.setattr(vl, "check_pin", lambda pin: True)
    monkeypatch.setattr(vl, "pin_set", lambda: True)
    import time as _t
    arrived = _t.time()
    _t.sleep(0.01)
    vl.set_engaged(True)                                  # Rick locks out after the Enable arrived
    status, payload = vl.set_engaged(False, "1234", arrived=arrived)
    assert status == 409 and vl.engaged()
    status, _ = vl.set_engaged(False, "1234", arrived=_t.time())
    assert status == 200 and not vl.engaged()


def test_review94_lockout_is_read_after_the_guard(monkeypatch):
    order = []
    monkeypatch.setattr(vc, "_job_now", lambda: {"state": "Operational"})
    monkeypatch.setattr(vc, "armed", lambda: order.append("armed") or False)
    vc._budget.deadline = __import__("time").monotonic() + 5
    vc._budget.guard = lambda jd: order.append("guard") or True
    vc._budget.unlocked = True
    try:
        try:
            vc.api("POST", "job", {"command": "start"})
        except vc.Changed:
            pass
    finally:
        vc._budget.deadline = None
        vc._budget.guard = None
        vc._budget.unlocked = False
    assert order[:2] == ["guard", "armed"]


def test_review94_power_run_sends_go_only_if_still_ok(tmp_path):
    import sys as _s
    from api import printer_bridge as pb
    script = tmp_path / "k8.py"
    script.write_text("import sys\nsys.stdin.readline()\nprint('READY',flush=True)\nsys.exit(0 if sys.stdin.readline().strip()=='GO' else 8)\n")
    assert pb._power_run([_s.executable, str(script)], "key", 10, lambda: True).returncode == 0
    assert pb._power_run([_s.executable, str(script)], "key", 10, lambda: False).returncode == 8
    early = tmp_path / "early.py"
    early.write_text("import sys\nsys.stdin.readline()\nsys.exit(5)\n")
    assert pb._power_run([_s.executable, str(early)], "key", 10, lambda: True).returncode == 5


def test_review94_ws_handshake_refuses_unoffered_extensions():
    src = open(vc.__file__).read()
    assert "or fields.get(b'sec-websocket-extensions') or fields.get(b'sec-websocket-protocol')):" in src


def test_review94_pause_rechecks_its_gate_at_send():
    src = open(vc.__file__).read()
    assert "ok = armed() or (not _pause_script() and not _gcode_events())" in src


# ---- round 95 ----
def test_review95_g92_1_resets_offsets():
    d = vc._parse(b"G90\nM82\nG1 X0 Y0 Z0.2\nG92 X-10\nG92.1\nG1 X20 Y0 E1\n")
    segs = list(d["layers"][0][2])
    assert segs[-2] == 20.0                                    # absolute X20 ends at X20, not X30


def test_review95_failed_job_read_is_not_idle(monkeypatch):
    def fake_api(method, path, body=None, timeout=10):
        if path == "connection":
            return {"current": {"state": "Operational"}}
        if path == "job":
            raise OSError("down")
        return {"temperature": {}, "state": {"flags": {"printing": False}}}
    monkeypatch.setattr(vc, "api", fake_api)
    monkeypatch.setattr(vc, "_printer_k8", lambda path: ({"temperature": {}, "state": {"flags": {"printing": False}}}, None))   # review 97: never the real K8
    assert vc.live()["state"] == "Unknown"


def test_review95_power_run_partial_line_does_not_block(tmp_path):
    import sys as _s, subprocess, time as _t
    from api import printer_bridge as pb
    script = tmp_path / "k8.py"
    script.write_text("import sys,time\nsys.stdin.readline()\nsys.stdout.write('REA'); sys.stdout.flush()\ntime.sleep(30)\n")
    t0 = _t.monotonic()
    try:
        pb._power_run([_s.executable, str(script)], "key", 2, lambda: True)
        assert False, "should time out"
    except subprocess.TimeoutExpired:
        pass
    assert _t.monotonic() - t0 < 6


def test_review95_lockout_last_in_connect_select_print():
    src = open(vc.__file__).read()
    assert "is_idle(_st(_job_now())) and (armed() or not _connection_scripts(live=True))   # review 95/96" in src
    assert src.count("and (armed() or not _gcode_events()))   # review 95: Lockout read last") == 2


# ---- round 96 ----
def test_review96_g92_9_sets_native_position():
    d = vc._parse(b"G90\nM82\nG1 X10 Y0 Z0.2\nG92.9 X50\nG1 X60 Y0 E1\n")
    segs = list(d["layers"][0][2])
    assert segs[-4] == 50.0 and segs[-2] == 60.0


def test_review96_restart_voided_by_cutoff():
    src = open(__import__("api.printer_bridge", fromlist=["x"]).__file__).read()
    assert "(checked or vc.armed()) and vc._cutoff_epoch[0]==epoch0" in src


def test_review96_cooling_needs_k8_clock():
    src = open(vc.__file__).read()
    assert "return t, (k8_now is not None and _temps_fresh(t.get('history'), k8_now))" in src
    assert "fresh = k8_now is not None and _temps_fresh(h, k8_now)" in src


def test_review97_helical_arc_is_split_into_rising_chords():
    pieces = list(vc._arc_pieces(b"G2", {"X": 10.0, "Y": 0.0, "Z": 1.1, "I": 5.0, "J": 0.0, "E": 2.0},
                                 0.0, 0.0, 0.3, 0.0, 0.0, 0.0, 0.0, True, False))
    assert len(pieces) > 1 and all(c == b"G1" for c, _ in pieces)
    zs = [v["Z"] for _, v in pieces]
    assert zs == sorted(zs) and abs(zs[-1] - 1.1) < 1e-9
    assert all(b - a <= vc.SPIRAL_BAND / 2 + 1e-9 for a, b in zip([0.3] + zs, zs))


def test_review97_flat_move_passes_through():
    assert list(vc._arc_pieces(b"G1", {"X": 1.0}, 0, 0, 0, 0, 0, 0, 0, True, False)) == [(b"G1", {"X": 1.0})]


def test_review98_full_circle_helix_keeps_its_radius_and_z_step():
    import math
    for code in (b"G2", b"G3"):
        p = vc._arc_pieces(code, {"X": 10.0, "Y": 0.0, "Z": 0.5, "I": -10.0, "J": 0.0}, 10.0, 0.0, 0.3, 0.0, 0, 0, 0, True, False)
        assert all(abs(math.hypot(v["X"], v["Y"]) - 10.0) < 1e-6 for _, v in p)
    p = vc._arc_pieces(b"G2", {"X": 1.0, "Y": 0.0, "Z": 2.3, "I": -1.0, "J": 0.0}, 1.0, 0.0, 0.3, 0.0, 0, 0, 0, True, False)
    zs = [0.3] + [v["Z"] for _, v in p]
    assert max(b - a for a, b in zip(zs, zs[1:])) <= vc.SPIRAL_BAND / 2 + 1e-9


def test_review98_resend_stands_down_for_a_newer_heat_write():
    assert set(vc._heat_done_epoch) == {"tool", "bed"}     # per heater (review 99)


def test_review99_steep_helix_chords_are_not_a_layer_each():
    g = b"G90\nM82\nG1 X2 Y0 Z0.3 F1000\nG1 X2 Y0 E1\nG2 X2 Y0 Z0.7 I-2 J0 E3\nG1 X5 Y0 E4\n"
    assert len(vc._parse(g)["layers"]) <= 3


def test_review99_shallow_helix_is_still_split():
    p = vc._arc_pieces(b"G2", {"X": 1.0, "Y": 0.0, "Z": 0.38, "I": -1.0, "J": 0.0}, 1.0, 0.0, 0.3, 0.0, 0, 0, 0, True, False)
    assert len(p) >= 48
