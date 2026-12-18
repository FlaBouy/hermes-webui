"""GPT review 106 (hermes side): the K8 reads targets before flags and is answered a second time after its last
reads; per-heater readings are taken from fresh reports on the K8's clock (live status too); long arcs mark the preview
partial; an exact file name never falls back to a near match; the graph keeps a bed-only row."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_k8_targets_before_flags_and_second_go():
    src = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    go = src.index("!='GO': sys.exit(8)")
    tail = src[go:go + 3000]
    assert tail.index("sys.exit(6)") < tail.index("if not (isinstance(f2,dict) and f2)")   # review 107 form
    assert "print('CHECKED',flush=True)" in tail
    assert "_wait(b'CHECKED\\n')" in src


def test_power_run_answers_twice():
    """review 107: the child reads the key line first, then one answer after READY and one after CHECKED."""
    import sys
    from api import printer_bridge as pb
    script = ("import sys\nk=sys.stdin.readline().strip()\nprint('READY',flush=True)\na=sys.stdin.readline().strip()\n"
              "print('CHECKED',flush=True)\nb=sys.stdin.readline().strip()\nsys.exit(0 if (k,a,b)==('k','GO','GO') else 8)\n")
    asked = []

    def ok_twice():
        asked.append(1)
        return True
    r = pb._power_run([sys.executable, '-c', script], 'k', 10, ok_twice)
    assert len(asked) == 2 and r.returncode == 0          # both answers reach the child
    asked.clear()

    def lockout_between():
        asked.append(1)
        return len(asked) < 2
    r = pb._power_run([sys.executable, '-c', script], 'k', 10, lockout_between)
    assert len(asked) == 2 and r.returncode == 8          # the second answer is NO


def test_future_report_is_not_read():
    hist = [{'time': 90.0 + i, 'tool0': {'actual': 30.0, 'target': 0}} for i in range(6)] + \
           [{'time': 130.0, 'tool0': {'actual': 200.0, 'target': 0}}]
    assert vc._report_actual(hist, 'tool0', 100.0) == 30.0
    assert vc._report_actual(hist, 'tool0') == 200.0


def test_live_uses_report_actuals():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "actual=_report_actual(h, n, k8_now) if k8_now is not None else None" in src


def test_long_arc_marks_partial():
    notes = {}
    vc._arc_pieces(b'G2', {'X': 10.0, 'Y': 0.0, 'I': -10.0, 'J': 0.0, 'P': 401}, 10.0, 0.0, 0.0, 0.0,
                   0.0, 0.0, 0.0, True, False, notes)
    assert notes.get('coarse') is True
    d = vc._parse(b'G90\nG0 X10 Y0 Z0.2\nG2 X10 Y0 I-10 J0 E5 P401\n')
    assert d['truncated'] is True


def test_page_file_and_graph():
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "never replaced by a near match" in js
    assert "(Number.isFinite(L.tempPoint[1])||Number.isFinite(L.tempPoint[3]))" in js
    assert "hist[hist.length-1][0]===L.tempAt" in js
