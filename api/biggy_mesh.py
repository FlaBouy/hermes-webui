"""VULCAN Design and Review: manual part tools for STL meshes (Rick 2026-12-17, 06:08 CST).

Parts import 1:1 exactly as designed. Every tool writes a NEW version of the part; nothing is changed in place,
and the imported starting file is never touched. All geometry here is plain numpy, so every result can be
re-checked deterministically (envelope, volume, triangle count are logged with each version).

Storage, inside the project folder:
  parts/<part>/v0001.stl ...   one binary STL per version (v0001 is a byte copy of the starting file)
  parts/<part>/log.json        {part, source, versions:[{v, op, args, from, at, n, size_mm, volume_mm3, area_mm2}]}

Rule after every geometry tool: the part is re-seated so its lowest point is Z=0 and its XY centre is where it was
(Center on bed moves the XY centre to the Ender bed centre, 110 x 110 mm). Units are mm after any conversion.
"""
import datetime as dt
import json
import os
import re
import struct
from pathlib import Path

import numpy as np

PARTS = 'parts'
PART = re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._()+,-]{0,119}')
MAX_TRIS = 2_000_000
BED = (220.0, 220.0, 300.0)
OPS = ('scale', 'rotate', 'mirror', 'layflat', 'center', 'units', 'split', 'revert')


# ---------- geometry ----------
def parse(data: bytes) -> np.ndarray:
    """STL bytes -> (n,3,3) float64. Binary when the size matches the header count, else ASCII."""
    if len(data) >= 84:
        n = struct.unpack_from('<I', data, 80)[0]
        if n and 84 + 50 * n == len(data):
            rec = np.frombuffer(data, dtype=np.dtype([('n', '<f4', 3), ('v', '<f4', 9), ('a', '<u2')]), count=n, offset=84)
            return rec['v'].reshape(n, 3, 3).astype(np.float64)
    text = data.decode('latin-1')
    v = re.findall(r'vertex\s+(\S+)\s+(\S+)\s+(\S+)', text)
    if not v or len(v) % 3:
        raise ValueError('Not a readable STL.')
    t = np.array(v, dtype=np.float64).reshape(-1, 3, 3)
    if not np.isfinite(t).all():
        raise ValueError('The STL has invalid numbers.')
    return t


def dump(t: np.ndarray, label='VULCAN part') -> bytes:
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    nrm = np.cross(b - a, c - a)
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
    rec = np.zeros(len(t), dtype=np.dtype([('n', '<f4', 3), ('v', '<f4', 9), ('a', '<u2')]))
    rec['n'] = nrm
    rec['v'] = t.reshape(-1, 9)
    return label.encode('ascii', 'replace')[:80].ljust(80, b' ') + struct.pack('<I', len(t)) + rec.tobytes()


def stats(t: np.ndarray) -> dict:
    lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    vol = abs(float(np.einsum('ij,ij->i', a, np.cross(b, c)).sum() / 6))
    area = float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)
    return {'n': int(len(t)), 'lo_mm': lo.round(6).tolist(), 'size_mm': (hi - lo).round(6).tolist(),
            'volume_mm3': round(vol, 4), 'area_mm2': round(area, 4)}


def seat(t, centre=None):
    """Lowest point to Z=0; XY centre kept (or moved to `centre`)."""
    p = t.reshape(-1, 3)
    lo, hi = p.min(0), p.max(0)
    c = (lo + hi) / 2 if centre is None else np.array([centre[0], centre[1], 0.0])
    return t + np.array([c[0] - (lo[0] + hi[0]) / 2, c[1] - (lo[1] + hi[1]) / 2, -lo[2]])


def about_centre(t, M):
    p = t.reshape(-1, 3)
    c = (p.min(0) + p.max(0)) / 2
    out = (t - c) @ M.T + c
    if np.linalg.det(M) < 0:          # a reflection turns the faces inside out: restore the winding
        out = out[:, ::-1]
    return seat(out, ((p.min(0) + p.max(0)) / 2)[:2])


def rot(axis, deg):
    r = np.radians(deg)
    c, s = np.cos(r), np.sin(r)
    if abs(deg % 90) < 1e-12:          # exact quarter turns stay exact
        c, s = round(c), round(s)
    i = 'xyz'.index(axis)
    M = np.eye(3)
    j, k = [x for x in range(3) if x != i]
    M[j, j], M[j, k], M[k, j], M[k, k] = c, -s, s, c
    return M


def align(n, target=(0, 0, -1)):
    """Rotation taking unit vector n onto target (Rodrigues)."""
    n = np.asarray(n, float)
    n = n / np.linalg.norm(n)
    t = np.asarray(target, float)
    v, c = np.cross(n, t), float(np.dot(n, t))
    if c > 1 - 1e-12:
        return np.eye(3)
    if c < -1 + 1e-12:                 # opposite: half turn about any perpendicular axis
        p = np.array([1.0, 0, 0]) if abs(n[0]) < .9 else np.array([0, 1.0, 0])
        a = np.cross(n, p)
        a /= np.linalg.norm(a)
        return 2 * np.outer(a, a) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def split(t, axis, value):
    """Cut on the plane coord[axis]=value. Returns (lower, upper), each closed with a flat cap."""
    from shapely import LineString, MultiLineString, build_area, constrained_delaunay_triangles, unary_union
    i = 'xyz'.index(axis)
    j, k = [x for x in range(3) if x != i]
    d = t[:, :, i] - value
    d = np.where(np.abs(d) < 1e-9, 1e-9, d)                 # nothing lies exactly on the plane
    pos = d > 0
    cnt = pos.sum(1)
    lower, upper, segs = [t[cnt == 0]], [t[cnt == 3]], []

    def cut(p, q):                                          # same point from either neighbouring triangle
        a, b = (p, q) if tuple(p) <= tuple(q) else (q, p)
        s = (value - a[i]) / (b[i] - a[i])
        r = a + s * (b - a)
        r[i] = value
        r[j], r[k] = round(float(r[j]), 5), round(float(r[k]), 5)   # on the same grid as the cap, so the halves stay closed
        return r

    for tri, pp in zip(t[(cnt == 1) | (cnt == 2)], pos[(cnt == 1) | (cnt == 2)]):
        lone = int(np.where(pp == (pp.sum() == 1))[0][0])   # the vertex alone on its side
        a, b, c = tri[lone], tri[(lone + 1) % 3], tri[(lone + 2) % 3]
        ab, ac = cut(a, b), cut(a, c)
        one, two = (upper, lower) if pp[lone] else (lower, upper)
        one.append(np.array([[a, ab, ac]]))
        two.append(np.array([[ab, b, c], [ab, c, ac]]))
        segs.append((ab, ac))
    if not segs:
        raise ValueError('The cut plane does not cross the part.')
    snap = lambda x: round(float(x), 5)                     # 10 nm: joins vertices that STL exporters left a hair apart
    lines = unary_union(MultiLineString([s for s in ([(snap(p[j]), snap(p[k])), (snap(q[j]), snap(q[k]))] for p, q in segs) if s[0] != s[1]]))
    area = build_area(lines)
    if area.is_empty:
        raise ValueError('The cut outline is not closed, so the halves cannot be capped. Check the mesh is watertight.')
    caps = []
    for g in getattr(constrained_delaunay_triangles(area), 'geoms', []):
        xy = np.array(g.exterior.coords[:3])
        tri = np.zeros((3, 3))
        tri[:, j], tri[:, k], tri[:, i] = xy[:, 0], xy[:, 1], value
        caps.append(tri)
    caps = np.array(caps)
    if not len(caps):
        raise ValueError('The cut outline could not be filled.')
    nrm = np.cross(caps[:, 1] - caps[:, 0], caps[:, 2] - caps[:, 0])[:, i]
    up = np.where((nrm > 0)[:, None, None], caps, caps[:, ::-1])    # normal +axis: closes the lower half
    down = up[:, ::-1]
    lo, hi = np.concatenate(lower + [up]), np.concatenate(upper + [down])
    if len(lo) == len(up) or len(hi) == len(down):
        raise ValueError('The cut plane does not cross the part.')
    return lo, hi


def apply(t, op, a):
    """One manual tool. `a` comes from the page; every number is checked here."""
    num = lambda k, lo, hi: (lambda x: x if lo <= x <= hi else (_ for _ in ()).throw(ValueError(f'{k} must be {lo} to {hi}.')))(float(a[k]))
    ax = lambda: a['axis'] if a.get('axis') in ('x', 'y', 'z') else (_ for _ in ()).throw(ValueError('Pick X, Y or Z.'))
    if op == 'scale':
        f = [num(k, .001, 1000) for k in ('x', 'y', 'z')]
        return about_centre(t, np.diag(f))
    if op == 'rotate':
        return about_centre(t, rot(ax(), num('deg', -360, 360)))
    if op == 'mirror':
        M = np.eye(3)
        M['xyz'.index(ax()), 'xyz'.index(ax())] = -1
        return about_centre(t, M)
    if op == 'layflat':
        n = [float(a['normal'][q]) for q in range(3)]
        if not np.isfinite(n).all() or np.linalg.norm(n) < 1e-9:
            raise ValueError('Pick a face first.')
        return about_centre(t, align(n))
    if op == 'center':
        return seat(t, (BED[0] / 2, BED[1] / 2))
    if op == 'units':
        f = {'in_to_mm': 25.4, 'mm_to_in': 1 / 25.4}.get(a.get('to'))
        if not f:
            raise ValueError('Pick a conversion.')
        return about_centre(t, np.eye(3) * f)
    raise ValueError('Unknown tool.')


# ---------- storage ----------
def _now():
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def parts_dir(bp, name, make=False):
    d = bp.project(name) / PARTS
    if d.is_symlink():
        raise ValueError('Linked part folders are disabled.')
    if make:
        d.mkdir(exist_ok=True)
    return d


def _part_dir(bp, name, part, make=False):
    if not isinstance(part, str) or not PART.fullmatch(part) or '..' in part:
        raise ValueError('Invalid part name.')
    d = parts_dir(bp, name, make) / part
    if d.is_symlink():
        raise ValueError('Linked part folders are disabled.')
    return d


def read_log(d):
    return json.loads((d / 'log.json').read_text())


def _write(d, log, t, entry):
    v = len(log['versions']) + 1
    data = dump(t, f"VULCAN {log['part']} v{v}")
    f = d / f'v{v:04d}.stl'
    with open(f, 'xb') as h:               # never overwrite a version
        h.write(data)
    entry = {'v': v, 'at': _now(), **entry, **stats(t)}
    log['versions'].append(entry)
    tmp = d / 'log.json.tmp'
    tmp.write_text(json.dumps(log, indent=1))
    tmp.replace(d / 'log.json')
    return entry


def new_part(bp, name, part, t, source, entry):
    d = _part_dir(bp, name, part, make=True)
    d.mkdir()                                # FileExistsError if the part exists
    log = {'part': part, 'source': source, 'versions': []}
    _write(d, log, t, entry)
    return log


def free_name(bp, name, base):
    base = re.sub(r'[^A-Za-z0-9 ._()+,-]', '_', base)[:100] or 'part'
    root = parts_dir(bp, name, make=True)
    for k in range(1, 1000):
        cand = base if k == 1 else f'{base} ({k})'
        if not (root / cand).exists():
            return cand
    raise ValueError('Too many parts with that name.')


def list_parts(bp, name):
    root = parts_dir(bp, name)
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and not d.is_symlink() and (d / 'log.json').is_file():
            out.append(read_log(d))
    return out


def import_part(bp, name, fn):
    """First tool on a starting-file STL: copy it 1:1 as v1 of a part of the same stem."""
    if not isinstance(fn, str) or not bp.FILE.fullmatch(fn) or not fn.lower().endswith('.stl'):
        raise ValueError('Pick an STL starting file.')
    src = bp.file_dir(name) / fn
    if src.is_symlink() or not src.is_file():
        raise ValueError('No such starting file.')
    raw = src.read_bytes()
    t = parse(raw)
    if len(t) > MAX_TRIS:
        raise ValueError('The STL has too many triangles for the part tools.')
    stem = fn[:-4]
    for p in list_parts(bp, name):
        if p['source'] == f'{bp.FILES}/{fn}':
            return p['part'], _part_dir(bp, name, p['part'])
    part = free_name(bp, name, stem)
    d = _part_dir(bp, name, part, make=True)
    d.mkdir()
    log = {'part': part, 'source': f'{bp.FILES}/{fn}', 'versions': []}
    (d / 'v0001.stl').write_bytes(raw)         # the import is the file itself, byte for byte
    log['versions'].append({'v': 1, 'at': _now(), 'op': 'import', 'args': {'file': fn}, 'from': None, **stats(t)})
    (d / 'log.json').write_text(json.dumps(log, indent=1))
    return part, d


def handle(bp, handler, q, method, respond):
    name = q['name'][0]
    if method == 'GET' and 'raw' in q:
        with bp.LOCK:
            d = _part_dir(bp, name, q['p'][0])
            v = int(q['v'][0])
            f = d / f'v{v:04d}.stl'
            if not 1 <= v <= 9999 or f.is_symlink() or not f.is_file():
                raise ValueError('No such part version.')
            data = f.read_bytes()
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/octet-stream')
        handler.send_header('Content-Length', str(len(data)))
        handler.send_header('Cache-Control', 'no-store')
        handler.send_header('Content-Disposition', f'attachment; filename="{q["p"][0]} v{v}.stl"')
        handler.end_headers()
        handler.wfile.write(data)
        return None
    if method == 'GET':
        with bp.LOCK:
            return respond(handler, {'parts': list_parts(bp, name)})
    if method != 'POST':
        return respond(handler, {'error': 'Method unavailable.'}, status=405)
    size = int(handler.headers.get('Content-Length', '0'))
    if not 1 <= size <= 20000 or handler.headers.get_content_type() != 'application/json':
        raise ValueError('Expected a small JSON request.')
    body = json.loads(handler.rfile.read(size).decode('utf-8'))
    op, a = body.get('op'), body.get('args') or {}
    if op not in OPS or not isinstance(a, dict):
        raise ValueError('Unknown tool.')
    with bp.LOCK:
        if body.get('file'):
            part, d = import_part(bp, name, body['file'])
        else:
            part, d = body.get('part'), _part_dir(bp, name, body.get('part'))
        if not (d / 'log.json').is_file():
            raise ValueError('No such part.')
        log = read_log(d)
        last = len(log['versions'])
        if body.get('base') not in (None, last):
            raise FileExistsError('This part changed since you loaded it. Reload it first.')
        if op == 'revert':
            to = int(a.get('to', 0))
            if not 1 <= to < last + 1:
                raise ValueError('No such version.')
            t = parse((d / f'v{to:04d}.stl').read_bytes())
            entry = _write(d, log, t, {'op': 'revert', 'args': {'to': to}, 'from': last})
            return respond(handler, {'part': part, 'log': log, 'made': [entry]})
        t = parse((d / f'v{last:04d}.stl').read_bytes())
        if op == 'split':
            axis = a.get('axis')
            if axis not in ('x', 'y', 'z'):
                raise ValueError('Pick X, Y or Z.')
            value = float(a['at'])
            lo, hi = split(t, axis, value)
            made = []
            for half, label in ((lo, 'below'), (hi, 'above')):
                child = free_name(bp, name, f'{part} {axis.upper()}{"%g" % value} {label}')
                lg = new_part(bp, name, child, seat(half), f'{PARTS}/{part}/v{last:04d}.stl',
                              {'op': 'split', 'args': {'axis': axis, 'at': value, 'half': label}, 'from': None})
                made.append({'part': child, **lg['versions'][-1]})
            return respond(handler, {'part': part, 'log': log, 'made': made})
        out = apply(t, op, a)
        args = {k: a[k] for k in a if k in ('x', 'y', 'z', 'axis', 'deg', 'normal', 'to')}
        entry = _write(d, log, out, {'op': op, 'args': args, 'from': last})
        return respond(handler, {'part': part, 'log': log, 'made': [entry]})


# ---------- FORGE editor scenes (Rick 2026-12-17 06:12 CST) ----------
# forge/scene-NNNN.json   the editor's body tree (sources, shapes, holes, groups, splits, transforms), append-only
# forge/design-NNNN.stl   the solid exported from that scene, for slicing; its stats are recomputed here
FORGE = 'forge'
SCENE_MAX = 2_000_000
STL_MAX = 100 * 1024 * 1024


def forge_dir(bp, name, make=False):
    d = bp.project(name) / FORGE
    if d.is_symlink():
        raise ValueError('Linked folders are disabled.')
    if make:
        d.mkdir(exist_ok=True)
    return d


def tombs(d):
    return sorted(int(f.name[6:10]) for f in d.glob('scene-[0-9][0-9][0-9][0-9].deleted')) if d.is_dir() else []


def delete_design(d, n):
    """Rick's Delete design: the design's files move to forge/deleted/ (recoverable by hand) and its number is never reused.
    Imports and starting files live elsewhere and are never touched."""
    if n not in scenes(d):
        raise ValueError('That design does not exist.')
    bin_ = d / 'deleted'
    bin_.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    moved = []
    for f in sorted(d.glob(f'scene-{n:04d}.json')) + sorted(d.glob(f'design-{n:04d}.*')) + sorted(d.glob(f'design-{n:04d}-s*')):
        if f.is_file() and not f.is_symlink():
            os.replace(f, bin_ / f'{stamp}-{f.name}')
            moved.append(f.name)
    (d / f'scene-{n:04d}.deleted').write_text(json.dumps({'deleted': _now(), 'moved_to': 'deleted/', 'files': moved}, indent=1))
    return moved


def scenes(d):
    return sorted(int(f.name[6:10]) for f in d.glob('scene-[0-9][0-9][0-9][0-9].json')) if d.is_dir() else []


def _depth(x, n=0):
    if n > 64:
        raise ValueError('The scene is nested too deeply.')
    if isinstance(x, dict):
        for v in x.values():
            _depth(v, n + 1)
    elif isinstance(x, list):
        for v in x:
            _depth(v, n + 1)


def handle_scene(bp, handler, q, method, respond):
    name = q['name'][0]
    if method == 'GET':
        with bp.LOCK:
            d = forge_dir(bp, name)
            ns = scenes(d)
            n = int(q.get('n', [ns[-1] if ns else 0])[0])
            if 'stl' in q:
                f = d / f'design-{n:04d}.stl'
                if not f.is_file() or f.is_symlink():
                    raise ValueError('No exported solid for that design.')
                data = f.read_bytes()
                handler.send_response(200)
                handler.send_header('Content-Type', 'application/octet-stream')
                handler.send_header('Content-Length', str(len(data)))
                handler.send_header('Cache-Control', 'no-store')
                handler.send_header('Content-Disposition', f'attachment; filename="{name} D{n}.stl"')
                handler.end_headers()
                handler.wfile.write(data)
                return None
            scene = json.loads((d / f'scene-{n:04d}.json').read_text()) if n in ns else None
            rows = []
            for k in ns:
                meta = d / f'design-{k:04d}.json'
                m = json.loads(meta.read_text()) if meta.is_file() else {}
                rows.append({**m, 'triangles': m.get('n'), 'n': k})
            return respond(handler, {'designs': rows, 'n': n if scene else 0, 'scene': scene})
    if method != 'POST':
        return respond(handler, {'error': 'Method unavailable.'}, status=405)
    size = int(handler.headers.get('Content-Length', '0'))
    if 'delete' in q:
        n = int(q['delete'][0])
        body = json.loads(handler.rfile.read(size).decode('utf-8')) if 0 < size <= 1000 else {}
        if body.get('confirm') != n:
            raise ValueError('Confirm which design to delete.')
        with bp.LOCK:
            moved = delete_design(forge_dir(bp, name), n)
        return respond(handler, {'deleted': n, 'files': moved})
    if 'stl' in q:                       # the solid for a saved scene, written once
        n = int(q['n'][0])
        if not 84 <= size <= STL_MAX:
            raise ValueError('Expected an STL file.')
        data = handler.rfile.read(size)
        t = parse(data)
        with bp.LOCK:
            d = forge_dir(bp, name)
            if n not in scenes(d):
                raise ValueError('Save the design first.')
            with open(d / f'design-{n:04d}.stl', 'xb') as h:
                h.write(data)
            s = stats(t)
            meta = {'at': _now(), 'stl_bytes': len(data), **s,
                    'bed_fit': bool(all(x <= b + 1e-6 for x, b in zip(s['size_mm'], BED)))}
            (d / f'design-{n:04d}.json').write_text(json.dumps(meta, indent=1))
        return respond(handler, {'n': n, 'check': meta})
    if not 2 <= size <= SCENE_MAX or handler.headers.get_content_type() != 'application/json':
        raise ValueError('Expected a design scene.')
    body = json.loads(handler.rfile.read(size).decode('utf-8'))
    scene = body.get('scene')
    if not isinstance(scene, dict) or not isinstance(scene.get('bodies'), list) or len(scene['bodies']) > 2000:
        raise ValueError('Expected a design scene.')
    _depth(scene)
    with bp.LOCK:
        d = forge_dir(bp, name, make=True)
        ns = scenes(d)
        last = ns[-1] if ns else 0
        if body.get('base') != last:
            raise FileExistsError('A later design was saved. Reload it first.')
        n = max(ns + tombs(d) + [0]) + 1          # deleted numbers are never reused
        with open(d / f'scene-{n:04d}.json', 'x') as h:
            json.dump({**scene, 'saved': _now(), 'n': n}, h, indent=1)
    return respond(handler, {'n': n})
