"""GPT review 101 (hermes side): the conditional cutoff fails closed, compact G-code, accepted-only heat marks, unique job
tokens, a bounded file list, the microscope's stop check, and a complete scope reading."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_compact_gcode():
    assert vc._gcode_heaters({'commands': ['G1X10']}) == ()
    assert vc._gcode_heaters({'commands': ['M104S200']}) == ('tool',)
    assert vc._gcode_heaters({'commands': ['N10M140S60']}) == ('bed',)


def test_heat_mark_only_after_acceptance():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    i, j = src.index('raise error.HTTPError(pb.base_url() + url'), src.index('# review 98/101: only an accepted heat write')
    assert i < j


def test_page_fixes():
    js = (ROOT / 'static' / 'biggy-printer.js').read_text(encoding='utf-8')
    assert "const jobToken=()=>{const t='j'+jobNonce+(++jobSeq);" in js
    glue = (ROOT / 'static' / 'voicemodule-glue.js').read_text(encoding='utf-8')
    assert "if (!(await liveTurn())) return {ok: false, detail: 'the turn was stopped; nothing was opened'};" in glue
    assert 'room = Math.floor(room * 0.75)' in glue
    scope = (ROOT / 'static' / 'biggy-scope.js').read_text(encoding='utf-8')
    assert "num(d[`c${n}offset`]) == null);" in scope
