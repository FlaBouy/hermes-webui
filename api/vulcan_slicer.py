"""VULCAN FORGE slicing (Rick 2026-12-17, 06:12 CST): a saved FORGE design -> G-code, locally, with PrusaSlicer's CLI.

Input is forge/design-NNNN.stl (the solid the server already re-measured). Output is forge/design-NNNN-sKK.gcode plus a
.json record of the settings, print time, filament and the extent of every extruding move, checked against the bed.
Nothing here talks to the printer; sending uses VULCAN's own upload route from the page, which never starts a print.
"""
import json
import os
import re
import subprocess
import threading
from pathlib import Path

PRUSA = os.environ.get('HEPH_PRUSASLICER', str(Path.home() / '.local/share/vulcan-forge/PrusaSlicer.app/Contents/MacOS/PrusaSlicer'))
PROFILES = Path(__file__).with_name('vulcan_slicer_profiles')
QUALITY = {'0.12': 'Detail 0.12 mm', '0.16': 'Optimal 0.16 mm', '0.20': 'Normal 0.20 mm', '0.28': 'Draft 0.28 mm'}
MATERIAL = ('PLA', 'PETG')
SUPPORTS = ('none', 'buildplate', 'everywhere')
BED = (220.0, 220.0, 300.0)
RUN = threading.Lock()          # one slice at a time
TIMEOUT = 900


def available():
    return os.access(PRUSA, os.X_OK)


def parse_gcode(path):
    """Read back what PrusaSlicer wrote: its footer numbers, plus our own count of layers and extruding-move extent."""
    info, lo, hi = {}, [1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]
    x = y = z = 0.0
    layers = 0
    rel_e = False
    e_last = 0.0
    with open(path, 'r', errors='replace') as f:
        for line in f:
            if line.startswith(';'):
                if line.startswith(';LAYER_CHANGE'):
                    layers += 1
                m = re.match(r'; (estimated printing time \(normal mode\)|filament used \[mm\]|filament used \[g\]|filament used \[cm3\]|layer_height|fill_density|filament_type|temperature|bed_temperature|support_material|brim_width) = (.*)', line)
                if m:
                    info[m.group(1)] = m.group(2).strip()
                continue
            c = line.split(';', 1)[0].split()
            if not c:
                continue
            if c[0] == 'M83':
                rel_e = True
            elif c[0] == 'M82':
                rel_e = False
            elif c[0] in ('G0', 'G1'):
                w = {t[0]: t[1:] for t in c[1:] if t[:1] in 'XYZEF'}
                px, py, pz = x, y, z                 # an extruding move prints from here
                try:
                    x = float(w['X']) if 'X' in w else x
                    y = float(w['Y']) if 'Y' in w else y
                    z = float(w['Z']) if 'Z' in w else z
                    e = float(w['E']) if 'E' in w else None
                except ValueError:
                    continue
                extruding = e is not None and ((e > 0) if rel_e else (e > e_last))
                if e is not None and not rel_e:
                    e_last = e
                if extruding:
                    for pt in ((px, py, pz), (x, y, z)):
                        for i, v in enumerate(pt):
                            lo[i], hi[i] = min(lo[i], v), max(hi[i], v)
    t = info.get('estimated printing time (normal mode)', '')
    secs = sum(int(n) * {'d': 86400, 'h': 3600, 'm': 60, 's': 1}[u] for n, u in re.findall(r'(\d+)([dhms])', t))
    ext = None if lo[0] > hi[0] else {'min': [round(v, 3) for v in lo], 'max': [round(v, 3) for v in hi]}
    inside = bool(ext and all(ext['min'][i] >= -0.001 and ext['max'][i] <= BED[i] + 0.001 for i in range(3)))
    return {'time_text': t, 'time_s': secs, 'filament_mm': _f(info.get('filament used [mm]')), 'filament_g': _f(info.get('filament used [g]')),
            'filament_cm3': _f(info.get('filament used [cm3]')), 'layers': layers, 'extent_mm': ext, 'inside_bed': inside,
            'as_written': {k: info.get(k) for k in ('layer_height', 'fill_density', 'filament_type', 'temperature', 'bed_temperature', 'support_material', 'brim_width')}}


def _f(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def slices(d, n):
    out = []
    for f in sorted(d.glob(f'design-{n:04d}-s[0-9][0-9].json')):
        out.append({'k': int(f.stem[-2:]), **json.loads(f.read_text())})
    return out


def gcode_name(project, n, k):
    base = re.sub(r'[^A-Za-z0-9_-]+', '_', project).strip('_')[:60] or 'FORGE'
    return f'{base}_D{n}_S{k}.gcode'


def handle(bp, mesh, handler, q, method, respond):
    name = q['name'][0]
    d = mesh.forge_dir(bp, name)
    if method == 'GET':
        n = int(q['n'][0])
        if 'raw' in q:
            k = int(q['k'][0])
            f = d / f'design-{n:04d}-s{k:02d}.gcode'
            if not 1 <= k <= 99 or f.is_symlink() or not f.is_file():
                raise ValueError('No such G-code.')
            size = f.stat().st_size
            handler.send_response(200)
            handler.send_header('Content-Type', 'text/plain; charset=utf-8')
            handler.send_header('Content-Length', str(size))
            handler.send_header('Cache-Control', 'no-store')
            handler.send_header('Content-Disposition', f'attachment; filename="{gcode_name(name, n, k)}"')
            handler.end_headers()
            with open(f, 'rb') as h:
                while True:
                    b = h.read(1 << 20)
                    if not b:
                        break
                    handler.wfile.write(b)
            return None
        return respond(handler, {'available': available(), 'slices': slices(d, n), 'quality': QUALITY, 'material': MATERIAL, 'supports': SUPPORTS})
    if method != 'POST':
        return respond(handler, {'error': 'Method unavailable.'}, status=405)
    size = int(handler.headers.get('Content-Length', '0'))
    if not 2 <= size <= 4000 or handler.headers.get_content_type() != 'application/json':
        raise ValueError('Expected slice settings.')
    s = json.loads(handler.rfile.read(size).decode('utf-8'))
    n = int(s.get('n', 0))
    qual, mat, sup = str(s.get('quality')), s.get('material'), s.get('supports', 'none')
    infill, brim = float(s.get('infill', 20)), bool(s.get('brim', False))
    if qual not in QUALITY or mat not in MATERIAL or sup not in SUPPORTS or not 0 <= infill <= 100:
        raise ValueError('Check the slice settings.')
    src = d / f'design-{n:04d}.stl'
    if not src.is_file() or src.is_symlink():
        raise ValueError('Save the design before slicing it.')
    if not available():
        return respond(handler, {'error': 'The slicer is not installed on Smedley.'}, status=503)
    if not RUN.acquire(timeout=1):
        return respond(handler, {'error': 'Another slice is running. Try again when it finishes.'}, status=409)
    try:
        with bp.LOCK:
            k = len(list(d.glob(f'design-{n:04d}-s[0-9][0-9].json'))) + 1
            if k > 99:
                raise ValueError('Too many slices of this design. Save a new design.')
            out = d / f'design-{n:04d}-s{k:02d}.gcode'
            tmp = d / f'.slicing-{n:04d}-{k:02d}.gcode'
        args = [PRUSA, '--export-gcode', '--load', str(PROFILES / 'printer.ini'), '--load', str(PROFILES / f'quality-{qual}.ini'),
                '--load', str(PROFILES / f'{mat}.ini'), '--fill-density', f'{infill:g}%', '--dont-arrange', '--output', str(tmp)]
        if sup != 'none':
            args += ['--support-material', '--support-material-auto']
            if sup == 'buildplate':
                args += ['--support-material-buildplate-only']
        if brim:
            args += ['--brim-width', '5']
        args.append(str(src))
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT, cwd=str(d))
        except subprocess.TimeoutExpired:
            tmp.unlink(missing_ok=True)
            return respond(handler, {'error': 'The slicer took longer than 15 minutes and was stopped.'}, status=504)
        if r.returncode or not tmp.is_file():
            tmp.unlink(missing_ok=True)
            why = (r.stderr or r.stdout or '').strip().splitlines()[-3:]
            return respond(handler, {'error': 'The slicer refused this design: ' + ' '.join(why)[:600]}, status=422)
        info = parse_gcode(tmp)
        rec = {'n': n, 'settings': {'quality': qual, 'material': mat, 'infill': infill, 'supports': sup, 'brim': brim},
               'slicer': 'PrusaSlicer 2.9.8 CLI', 'profiles': 'api/vulcan_slicer_profiles', 'bytes': tmp.stat().st_size,
               'vulcan_name': gcode_name(name, n, k), **info,
               'warnings': [l for l in (r.stdout + '\n' + r.stderr).splitlines() if re.search(r'(?i)warn|consider|outside|empty', l)][:8]}
        with bp.LOCK:
            os.link(tmp, out)              # fails if it exists: a slice is never replaced
            tmp.unlink()
            with open(d / f'design-{n:04d}-s{k:02d}.json', 'x') as h:
                json.dump(rec, h, indent=1)
        return respond(handler, {'k': k, **rec})
    finally:
        RUN.release()
