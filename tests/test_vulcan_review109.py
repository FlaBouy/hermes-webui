"""GPT review 109 (hermes side): an incomplete printer reading is unread at the K8's last check, targets are taken from
the report (live and cooling), Resume counts as heating, a scope write waits at most 6 s for its lock, the face needs a
read slope, split-arc recovery matches deposition, and the orb marks only the current sample."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_k8_incomplete_is_unread():
    src = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    assert "type(f2.get('printing')) is bool and isinstance(pt2,str) and pt2): f2=None" in src


def test_target_of():
    assert vc._target_of(200, 0) == 200
    assert vc._target_of(None, 200) == 200
    assert vc._target_of(0, 0) == 0
    assert vc._target_of(0, None) == 0
    assert vc._target_of(None, 0) is None


def test_cooling_report_target_without_top(monkeypatch):
    now = 1000.0
    hist = [{'time': now - 4 + i, 'tool0': {'actual': 100.0, 'target': 200}, 'bed': {'target': 0}} for i in range(5)]
    t = {'tool0': {'actual': 100.0}, 'bed': {'target': 0}, 'history': hist, '_k8_now': now}
    monkeypatch.setattr(vc, '_readings', lambda: (t, True))
    monkeypatch.setattr(vc, '_save_cutoff', lambda: None)
    monkeypatch.setattr(vc, '_cutoff', {'tool': {'at': 5.0, 'start': 150.0, 'checked': 0.0, 'cooling': None, 'targetsZero': True}})
    vc._verify_cooling(['tool'], 5.0, 0)
    assert vc._cutoff['tool']['cooling'] is False


def test_sources():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "(cmd or {}).get('action') == 'resume'" in src
    assert "elif d > (0.0 if arc_split else 1e-6) and retracted > 0:" in src
    assert "target=_target_of(" in src
    bs = (ROOT / 'api' / 'bench_scope.py').read_text(encoding='utf-8')
    assert "if not _write_lock.acquire(timeout=6):" in bs
    sc = (ROOT / 'static' / 'biggy-scope.js').read_text(encoding='utf-8')
    assert "!/^(RIS|FALL|ALT)/i.test(String(d.tslope || '').trim())" in sc
    pr = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "last[0]===L.tempAt&&linked()" in pr


def test_split_arc_recovery():
    d = vc._parse(b'G90\nM83\nG0 X10 Y0 Z0.2\nG1 E-1\nG2 X10 Y0 Z1.2 I-10 J0 E0.001 P33\n')
    assert len(d['layers']) == 0                      # the whole helix is still recovering the retraction
