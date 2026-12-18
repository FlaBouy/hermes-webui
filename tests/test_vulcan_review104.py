"""GPT review 104 (hermes side): the K8 asks the job again after GO, cooling is verified on each heater's own fresh
reports, Marlin's P reaches the viewer from a file, and the live scope face never shows an old or simulated trace."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_k8_asks_again_after_go():
    src = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    go = src.index("!='GO': sys.exit(8)")
    assert src.index("st2=get('/api/job')", go) > go
    assert src.index("'printing','paused'", go) > go


def _cool(monkeypatch, bed_hist_actual):
    now = 1000.0
    hist = []
    for i in range(5):
        row = {'time': now - 4 + i, 'tool0': {'actual': 30.0, 'target': 0}, 'bed': {'target': 0}}
        if bed_hist_actual is not None:
            row['bed']['actual'] = bed_hist_actual
        hist.append(row)
    t = {'tool0': {'actual': 30.0, 'target': 0}, 'bed': {'actual': 42.0, 'target': 0}, 'history': hist}
    monkeypatch.setattr(vc, '_readings', lambda: (t, True))
    monkeypatch.setattr(vc, '_save_cutoff', lambda: None)
    monkeypatch.setattr(vc, '_cutoff', {'bed': {'at': 5.0, 'start': 60.0, 'checked': 0.0, 'cooling': None, 'targetsZero': True}})
    vc._verify_cooling(['bed'], 5.0, 0)
    return vc._cutoff['bed']['cooling']


def test_bed_needs_its_own_reports(monkeypatch):
    assert _cool(monkeypatch, None) is None          # no bed in the reports: unverified, never "cooling"
    assert _cool(monkeypatch, 40.0) is True          # its own fresh reports, below the start


def test_arc_turns_from_a_file():
    assert (b'P', b'2') in vc._num.findall(b'G2 X10 Y0 I-10 J0 P2')
    base = b'G90\nG0 X10 Y0 Z0.2\nG1 E1\n'
    p0 = vc._parse(base + b'G2 X10 Y0 I-10 J0 E5 P0\n')
    p2 = vc._parse(base + b'G2 X10 Y0 I-10 J0 E5 P2\n')
    assert len(p2['xs']) > len(p0['xs'])


def test_live_scope_never_shows_old_frame():
    js = (ROOT / 'static' / 'biggy-scope.js').read_text(encoding='utf-8')
    assert 'No current screen from the scope' in js
    assert "performance.now() - (this.live.at || 0) > 4000" in js
