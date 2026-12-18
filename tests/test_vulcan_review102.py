"""GPT review 102 (hermes side): the conditional cutoff holds the wire through its last check and send, the K8 power
window is measured on the K8, the microscope starts nothing when the pane stays shut, scope coupling names, and a fresh
microscope reading."""
from pathlib import Path

from api import printer_bridge as pb
from api import biggy_lab as bl

ROOT = Path(__file__).resolve().parents[1]


def test_k8_window_is_relative():
    cmd = pb.remote_power('restart', 9.0, False)
    assert 'DL=time.monotonic()+DL' in cmd and 'time.time()>DL' not in cmd


def test_microscope_checks_the_pane_first():
    js = (ROOT / 'static' / 'biggy-brand.js').read_text(encoding='utf-8')
    i, j = js.index("if (closeBiggyFleetDesktop() === false) return { ok: false, detail: 'the open pane was kept"), js.index("window.api('/api/biggy/lab/microscope/open'")
    assert i < j


def test_scope_coupling_names():
    js = (ROOT / 'static' / 'biggy-scope.js').read_text(encoding='utf-8')
    assert "/^(DC|D1M|D50)$/.test(cr) ? 'DC' : /^(AC|A1M|A50)$/.test(cr) ? 'AC'" in js


def test_fresh_reading_skips_cache():
    calls = []
    probe = lambda: calls.append(1) or {'state': 'app_off', 'label': 'APP OFF'}
    bl._cache.update(at=0.0, value=None)
    bl.scope_status(now=1000.0, probe=probe)
    bl.scope_status(now=1001.0, probe=probe)
    assert len(calls) == 1
    bl.scope_status(now=1002.0, probe=probe, fresh=True)
    assert len(calls) == 2
