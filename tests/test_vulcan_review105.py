"""GPT review 105 (hermes side): the K8's last check reads flags and heaters (and lets a forced Offline shutdown
through), heaters are read from their own newest report, arcs are bounded, the graph skips a missing nozzle value,
and the page's stop request is bounded."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_k8_last_check():
    src = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    go = src.index("!='GO': sys.exit(8)")
    tail = src[go:go + 2500]
    assert "if not (isinstance(f2,dict) and f2)" in tail   # review 107 form
    assert "v['target']!=0 for v in tt2.values()): sys.exit(6)" in tail
    assert "and not (FORCE or FORCE_HEAT): sys.exit(4)" in tail


def test_report_actual_is_per_heater():
    hist = [{'time': 1.0 + i, 'tool0': {'target': 0}, 'bed': {'actual': 50.0, 'target': 0}} for i in range(4)]
    assert vc._report_actual(hist, 'tool0') is None
    assert vc._report_actual(hist, 'bed') == 50.0


def test_extrude_and_baseline_use_reports():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "(start.get(_HKEY[h]) or {}).get('actual')" not in src
    assert "t2 = _report_actual(t.get('history'), 'tool0', k8_now)" in src   # review 106: on the K8 clock


def test_arc_bounded():
    pieces = vc._arc_pieces(b'G2', {'X': 10.0, 'Y': 0.0, 'I': -10.0, 'J': 0.0, 'P': 10 ** 9}, 10.0, 0.0, 0.0, 0.0,
                            0.0, 0.0, 0.0, True, False)
    assert len(pieces) <= 20000


def test_graph_and_stop():
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "Number.isFinite(L.tempPoint[1])||Number.isFinite(L.tempPoint[3])" in js   # review 106: a bed-only row is kept
    assert "Actual T: ${Number.isFinite(last[1])" in js
    cl = (ROOT / 'static' / 'voicemodule-client.js').read_text(encoding='utf-8')
    assert "}, 10000).catch(function () { return null; });   // review 105" in cl
