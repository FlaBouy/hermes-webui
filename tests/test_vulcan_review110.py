"""GPT review 110 (hermes side): false is no zero target, a stale reading with a non-zero target fails cooling, split
arcs count small retractions, late scope writes are refused, voice receipts don't wait on a poll, Query keeps its
argument."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_stale_nonzero_target_fails(monkeypatch):
    t = {'tool0': {'actual': 100.0, 'target': 200}, 'bed': {'target': 0}, 'history': [], '_k8_now': 1000.0}
    monkeypatch.setattr(vc, '_readings', lambda: (t, False))
    monkeypatch.setattr(vc, '_save_cutoff', lambda: None)
    monkeypatch.setattr(vc, '_cutoff', {'tool': {'at': 5.0, 'start': 150.0, 'checked': 0.0, 'cooling': None, 'targetsZero': True}})
    vc._verify_cooling(['tool'], 5.0, 0)
    assert vc._cutoff['tool']['cooling'] is False


def test_sources():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "zero = lambda v: type(v) in (int, float) and v == 0" in src
    assert "retract = d < -(0.0 if arc_split else 1e-6)" in src
    bs = (ROOT / 'api' / 'bench_scope.py').read_text(encoding='utf-8')
    assert "if time.monotonic() - t_in > 8:" in bs
    pr = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "finally{busyPost=false;pollLive();" in pr
    sc = (ROOT / 'static' / 'biggy-scope.js').read_text(encoding='utf-8')
    assert "exec(/\\?/.test(v) ? v : v + '?', true)" in sc


def test_split_arc_small_retraction():
    d = vc._parse(b'G90\nM83\nG0 X10 Y0 Z0.2\nG2 X10 Y0 Z1.2 I-10 J0 E-0.001 P33\nG1 X20 Y0 E0.001\n')
    assert len(d['layers']) == 0                     # the straight move only recovers the retraction
