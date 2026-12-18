"""GPT review 103 (hermes side): the conditional cutoff is withdrawn (the runner sends none); Marlin's P turns on arcs."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_no_conditional_cutoff_left():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert 'if_idle' not in src and '_idle_now' not in src
    glue = (ROOT / 'static' / 'voicemodule-glue.js').read_text(encoding='utf-8')
    assert '__biggyQualificationPage' not in glue and 'if_idle' not in glue


def _sweep(pieces, cx=0.0, cy=0.0):
    import math
    total, prev = 0.0, None
    for _code, v in pieces:
        a = math.atan2(v['Y'] - cy, v['X'] - cx)
        if prev is not None:
            d = (a - prev + math.pi) % (2 * math.pi) - math.pi
            total += d
        prev = a
    return total


def test_p_adds_full_turns_planar_and_helical():
    import math
    base = dict(X=10.0, Y=0.0, I=-10.0, J=0.0)                 # start (10,0), centre (0,0), full circle
    p0 = vc._arc_pieces(b'G3', dict(base), 10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, False)
    p2 = vc._arc_pieces(b'G3', dict(base, P=2), 10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, False)
    assert len(p0) == 1                                          # planar with no P: drawn as the arc itself
    assert abs(_sweep(p2) - 2 * math.pi * 3) < 0.2               # P2: the circle plus two more
    h2 = vc._arc_pieces(b'G3', dict(base, P=2, Z=1.2), 10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, False)
    assert abs(h2[-1][1]['Z'] - 1.2) < 1e-9 and abs(_sweep(h2) - 2 * math.pi * 3) < 0.2
