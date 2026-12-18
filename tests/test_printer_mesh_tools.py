import io, json, sys, struct
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import biggy_mesh as bm


def box(x0, y0, z0, x1, y1, z1):
    v = np.array([[x0,y0,z0],[x1,y0,z0],[x1,y1,z0],[x0,y1,z0],[x0,y0,z1],[x1,y0,z1],[x1,y1,z1],[x0,y1,z1]], float)
    F = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),(0,1,5),(0,5,4),(1,2,6),(1,6,5),(2,3,7),(2,7,6),(3,0,4),(3,4,7)]
    return v[np.array(F)]


def ring(R=20, r=5, h=10, n=64):     # tube with a hole: cap must keep the hole
    t = np.linspace(0, 2*np.pi, n+1)
    T = []
    for i in range(n):
        o0, o1 = [R*np.cos(t[i]), R*np.sin(t[i])], [R*np.cos(t[i+1]), R*np.sin(t[i+1])]
        i0, i1 = [r*np.cos(t[i]), r*np.sin(t[i])], [r*np.cos(t[i+1]), r*np.sin(t[i+1])]
        T += [[[*o0,0],[*o1,0],[*o1,h]],[[*o0,0],[*o1,h],[*o0,h]],[[*i1,0],[*i0,0],[*i0,h]],[[*i1,0],[*i0,h],[*i1,h]],
              [[*o0,h],[*o1,h],[*i1,h]],[[*o0,h],[*i1,h],[*i0,h]],[[*o1,0],[*o0,0],[*i0,0]],[[*o1,0],[*i0,0],[*i1,0]]]
    return np.array(T, float)


def test_roundtrip_and_stats():
    t = box(0, 0, 0, 40, 20, 6)
    s = bm.stats(bm.parse(bm.dump(t)))
    assert s['n'] == 12 and s['size_mm'] == [40, 20, 6] and abs(s['volume_mm3'] - 4800) < 1e-3 and abs(s['area_mm2'] - 2*(800+240+120)) < 1e-3
    ascii_ = 'solid a\n' + ''.join('facet normal 0 0 0\nouter loop\n' + ''.join(f'vertex {x} {y} {z}\n' for x, y, z in tri) + 'endloop\nendfacet\n' for tri in t) + 'endsolid a\n'
    assert np.allclose(bm.parse(ascii_.encode()), t)


def test_tools_keep_volume_and_seat():
    t = box(10, 10, 5, 50, 30, 11)
    for op, a, vol, size in [('rotate', {'axis': 'x', 'deg': 90}, 4800, [40, 6, 20]),
                             ('mirror', {'axis': 'y'}, 4800, [40, 20, 6]),
                             ('scale', {'x': 2, 'y': 1, 'z': .5}, 4800, [80, 20, 3]),
                             ('units', {'to': 'in_to_mm'}, 4800*25.4**3, [1016, 508, 152.4]),
                             ('layflat', {'normal': [1, 0, 0]}, 4800, [6, 20, 40])]:
        out = bm.apply(t, op, a)
        s = bm.stats(out)
        assert abs(s['volume_mm3'] - vol) / vol < 1e-9, op
        assert np.allclose(s['size_mm'], size), (op, s['size_mm'])
        assert abs(s['lo_mm'][2]) < 1e-9, op                    # resting on the bed
        signed = np.einsum('ij,ij->i', out[:, 0], np.cross(out[:, 1], out[:, 2])).sum() / 6
        assert signed > 0, op                                   # faces still point out
    c = bm.stats(bm.apply(t, 'center', {}))
    assert np.allclose(c['lo_mm'], [90, 100, 0])
    with pytest.raises(ValueError):
        bm.apply(t, 'scale', {'x': 0, 'y': 1, 'z': 1})


def test_split_caps_both_halves():
    t = ring()
    whole = bm.stats(t)['volume_mm3']
    lo, hi = bm.split(t, 'z', 4)
    a, b = bm.stats(lo), bm.stats(hi)
    assert abs(a['volume_mm3'] + b['volume_mm3'] - whole) / whole < 1e-6
    assert abs(a['size_mm'][2] - 4) < 1e-6 and abs(b['size_mm'][2] - 6) < 1e-6
    for h in (lo, hi):   # closed: every edge used twice, opposite directions
        e = {}
        for tri in np.round(h, 6):
            for k in range(3):
                p, q = tuple(tri[k]), tuple(tri[(k+1) % 3]); e[(p, q)] = e.get((p, q), 0) + 1
        assert all(e.get((q, p), 0) == n for (p, q), n in e.items())
    lo, hi = bm.split(box(0, 0, 0, 40, 20, 6), 'x', 15)
    assert np.allclose([bm.stats(lo)['volume_mm3'], bm.stats(hi)['volume_mm3']], [15*120, 25*120])
    with pytest.raises(ValueError):
        bm.split(box(0, 0, 0, 40, 20, 6), 'z', 50)


def test_scene_store(tmp_path, monkeypatch):
    from api import biggy_printer as bp
    monkeypatch.setattr(bp, 'ROOT', tmp_path)
    (tmp_path / 'P').mkdir(); (tmp_path / 'P' / 'rev-000001.json').write_text('{}')
    from urllib.parse import parse_qs
    class Hd(dict):
        def get_content_type(self): return self['Content-Type']
    def call(q, method, body=b'', ctype='application/json'):
        out = {}
        class H:
            headers = Hd({'Content-Length': str(len(body)), 'Content-Type': ctype})
            rfile = io.BytesIO(body); wfile = io.BytesIO()
            def send_response(s, c): out['code'] = c
            def send_header(s, k, v): pass
            def end_headers(s): pass
        h = H()
        r = bm.handle_scene(bp, h, parse_qs(q), method, lambda hh, o, status=200: out.update(json=o, status=status))
        return out, h.wfile.getvalue()
    o, _ = call('name=P', 'POST', json.dumps({'base': 0, 'scene': {'bodies': [{'kind': 'box'}]}}).encode())
    assert o['json'] == {'n': 1}
    with pytest.raises(FileExistsError):
        call('name=P', 'POST', json.dumps({'base': 0, 'scene': {'bodies': []}}).encode())
    stl = bm.dump(box(0, 0, 0, 30, 20, 10))
    o, _ = call('name=P&stl=1&n=1', 'POST', stl, 'application/octet-stream')
    assert o['json']['check']['size_mm'] == [30, 20, 10] and o['json']['check']['bed_fit']
    with pytest.raises(FileExistsError):      # a saved solid is never replaced
        call('name=P&stl=1&n=1', 'POST', stl, 'application/octet-stream')
    o, _ = call('name=P', 'GET')
    assert o['json']['n'] == 1 and o['json']['designs'][0]['n'] == 1 and o['json']['designs'][0]['triangles'] == 12
    o, raw = call('name=P&n=1&stl=1', 'GET')
    assert raw == stl
