"""GPT review 108 (hermes side): the K8 also reads the printer's state text, cooling is judged on one report's actual
and target, a clockless read gives no cutoff baseline, the selected file's identity is the listing's, split arcs keep
their extrusion, an extension name is never matched by base name, and the orb skips a missing heater."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_k8_state_text():
    src = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    go = src.index("!='GO': sys.exit(8)")
    tail = src[go:go + 4000]
    assert "pt2=ps2.get('text') if isinstance(ps2,dict) else None" in tail
    assert "type(f2.get('printing')) is bool" in tail   # review 109 form


def test_cooling_uses_the_reports_target(monkeypatch):
    now = 1000.0
    hist = [{'time': now - 4 + i, 'tool0': {'actual': 100.0, 'target': 200}, 'bed': {'target': 0}} for i in range(5)]
    t = {'tool0': {'actual': 100.0, 'target': 0}, 'bed': {'target': 0}, 'history': hist, '_k8_now': now}
    monkeypatch.setattr(vc, '_readings', lambda: (t, True))
    monkeypatch.setattr(vc, '_save_cutoff', lambda: None)
    monkeypatch.setattr(vc, '_cutoff', {'tool': {'at': 5.0, 'start': 150.0, 'checked': 0.0, 'cooling': None, 'targetsZero': True}})
    vc._verify_cooling(['tool'], 5.0, 0)
    assert vc._cutoff['tool']['cooling'] is False


def test_clockless_baseline_and_identity():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "base_t = rows0[-1]['time'] if rows0 and t0.get('_k8_now') is not None else None" in src
    assert "'sig': _listing_sig(f.get('path')) if f.get('path') else None" in src


def test_split_arc_extrudes():
    d = vc._parse(b'G90\nM82\nG0 X10 Y0 Z0.2\nG92 E0\nG2 X10 Y0 Z1.2 I-10 J0 E0.001 P33\n')
    assert len(d['layers']) > 0                          # the helix is drawn as extrusion
    d0 = vc._parse(b'G90\nM82\nG0 X10 Y0 Z0.2\nG92 E0\nG2 X10 Y0 Z1.2 I-10 J0 P33\n')
    assert len(d0['layers']) == 0                        # without E it is travel


def test_page():
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "review 108: never for a name with an extension" in js
    assert "if(!Number.isFinite(last[i]))i=i===1?3:1" in js
