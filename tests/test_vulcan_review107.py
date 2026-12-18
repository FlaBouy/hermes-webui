"""GPT review 107 (hermes side): unknown heater targets need force_heat even with force, live() carries every busy
flag, the file signature does not depend on the endpoint, cutoff confirmation and the graph ignore future-stamped rows,
an explicit file name is exact, and the history keeps bed-only rows."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_k8_unknown_targets_need_force_heat():
    src = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    go = src.index("!='GO': sys.exit(8)")
    tail = src[go:go + 3500]
    assert "for n in ('tool0','bed')) and not FORCE_HEAT: sys.exit(7)" in tail
    assert "except Exception:\\n\"\n          \"  if not (FORCE or FORCE_HEAT)" not in tail
    assert "if not (isinstance(f2,dict) and f2) and not (FORCE or FORCE_HEAT): sys.exit(4)" in tail


def test_live_busy_flags_and_signature():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "'cancelling', 'resuming', 'finishing')},   # review 107" in src
    # review 108: one identity for both endpoints by taking the listing's (hash included) for the selected file
    assert "'sig': _listing_sig(f.get('path')) if f.get('path') else None" in src


def test_rows_on_clock():
    t = {'history': [{'time': 90.0 + i, 'tool0': {'actual': 30, 'target': 0}, 'bed': {'target': 0}} for i in range(5)]
         + [{'time': 130.0, 'tool0': {'actual': 200, 'target': 0}, 'bed': {'target': 0}}], '_k8_now': 100.0}
    assert max(x['time'] for x in vc._rows_on_clock(t)) <= 101
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "rr = [x for x in rr if x['time'] <= k8_now + 1]" in src
    assert "rows0 = _rows_on_clock(t0)" in src and "rows = _rows_on_clock(t)" in src


def test_page_exact_name_and_history():
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "f.path.toLowerCase()===e||f.path.toLowerCase().split('/').pop()===e" in js
    assert "hist=h.history.filter(x=>Number.isFinite(x[1])||Number.isFinite(x[3]))" in js
