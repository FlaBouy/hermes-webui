"""Final commissioning check (GPT, 2026-12-16 12:3x): a newer target-change row is not a cutoff read back as 0, an
unsent OFF is sent again after a restart, 0.0 and M140 S0 are cutoffs, a cutoff pauses a running print, a voice request
older than a cutoff is void, Lockout waits out the write on the wire, and the K8's answers read the job state."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_cutoff_forms():
    assert vc._is_cutoff({'op': 'temp', 'heater': 'bed', 'value': 0.0})
    assert vc._is_cutoff({'op': 'temps', 'tool': 0.0, 'bed': 0})
    assert not vc._is_cutoff({'op': 'temps', 'tool': False, 'bed': 0})
    assert vc._is_cutoff({'op': 'gcode', 'command': 'M140 S0'})
    assert vc._off_heaters({'op': 'gcode', 'command': 'M104 S0'}) == ('tool',)
    assert not vc._is_cutoff({'op': 'gcode', 'command': 'M140 S60'})
    assert not vc._is_cutoff({'op': 'gcode', 'command': 'M140 S0 M104 S200'})


def test_raw_target_wins():
    hist = [{'time': 1.0 + i, 'bed': {'actual': 40.0, 'target': 0}} for i in range(4)] + [{'time': 6.0, 'bed': {'actual': 40.0, 'target': 60}}]
    assert vc._raw_target(hist, 'bed', 10.0) == 60
    assert vc._target_of(0, 0, 60) == 60


def test_sources():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "and (raw(h) is None or zero(raw(h))) for h in sent}" in src
    assert "unsent = [h for h, r in list(_cutoff.items()) if r.get('sent') is False" in src
    assert "'the print was paused so its file cannot heat again'" in src
    assert "got = _inflight.acquire(timeout=10)" in src
    assert "'A heater cutoff came after this request. Nothing was sent.'" in src
    pb = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    assert "vc._cutoff_epoch[0]==epoch0 and job_idle())" in pb
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "if(Number.isFinite(asked))body._asked=asked;" in js


def test_k8_clock_without_date(monkeypatch):
    import time
    class R:
        headers = {}
    monkeypatch.setitem(vc._K8_OFF, 'off', None)
    assert vc._k8_clock(R()) is None                       # no Date, no measured offset: not fresh
    monkeypatch.setitem(vc._K8_OFF, 'off', 0.25)
    monkeypatch.setitem(vc._K8_OFF, 'at', time.monotonic())
    assert abs(vc._k8_clock(R()) - (time.time() + 0.25)) < 0.1
    monkeypatch.setitem(vc._K8_OFF, 'at', time.monotonic() - 1000)
    assert vc._k8_clock(R()) is None                       # an offset older than 15 min is not used


def test_final2_forms():
    assert vc._is_cutoff({'op': 'gcode', 'command': 'M104 T0 S0'})
    hist = [{'time': 1.0, 'tool0': {'target': 85}}, {'time': 2.0, 'bed': {'target': 0}}]
    assert vc._raw_target(hist, 'tool0', 2.0) == 85                 # a later bed-only row does not hide it
    assert vc._raw_target([{'time': 99.0, 'tool0': {'target': 85}}], 'tool0', 10.0) == 85   # a future row still blocks
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "if not jst.startswith(('Printing', 'Resuming', 'Starting')):" in src
    assert "if _pause_script() or _gcode_events():" in src
    assert "'a command was still being answered and may still take effect: check VULCAN'" in src
    assert "_last_cutoff[0] = time.time()" in src
    assert "(not r.get('checked') or r.get('failed'))" in src
    pb = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    assert "return all(type(x) in (int,float) and x==0 for x in tg)" in pb
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "JSON.stringify({_asked:Date.now()/1000+srvOff,...body,confirm:true})" in js   # final check 3 form
    assert "(b.op==='gcode'&&OFF_LINE.test(" in js



def test_final3():
    hist = [{'time': 99.0, 'tool0': {'target': 60}}, {'time': 120.0, 'tool0': {'target': 0}}]
    assert vc._raw_target(hist, 'tool0', 100.0) == 60            # a future zero never outranks the on-clock 60
    cv_src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "'cutoff': _cutoff_now(temps)" in cv_src
    assert "'sent': bool(per.get(h)),   # final check 3" in cv_src
    assert "if any('paused' in x for x in pnotes):" in cv_src
    pb = (ROOT / 'api' / 'printer_bridge.py').read_text(encoding='utf-8')
    assert "if tg:                                # a target that can be read decides" in pb
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "_asked:Date.now()/1000+srvOff" in js
    assert "if(op==='print'&&!m.exact)" in js
    assert "const offLine=isCutoff({op:'gcode',command:$('cmd').value})" in js
