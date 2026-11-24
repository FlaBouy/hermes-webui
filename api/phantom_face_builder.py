"""Phantom pane, Watch view: the face builder (Rick 2026-11-24: our own Watch Face Studio-style tool).

A face made here is a design (layers of parts) kept as faces/<id>/design.json beside the generated face folder, so the
existing Install / Delete buttons and the build-sign-validate pipeline treat it like any other face. Hand-written
faces (no design.json) are never opened or overwritten by the builder.

Reached through the Watch view's existing routes (api/phantom_watch.py):
GET  /api/biggy/pa/phantom/watch?design=ID      -> that face's design + the builder catalog
GET  /api/biggy/pa/phantom/watch?preset=analog  -> a starting design (analog | digital | blank) + the catalog
POST /api/biggy/pa/phantom/watch/rpc {"op":"design_preview","design",...} -> PNG of the design as it would be built
POST /api/biggy/pa/phantom/watch/rpc {"op":"design_save","design","new"}  -> writes the face folder
"""
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

FACES = Path('/Users/rick/Projects/phantom/watchfaces')
OPS = {'design_preview', 'design_save'}
MAX_FACES = 60
_ID = re.compile(r'^[a-z][a-z0-9-]{0,40}$')
_lock = threading.Lock()          # the generator and the preview renderer are not written for two callers at once
_mods = {}


def _mod(name):
    """face_design / render_preview from the Phantom project, reloaded when the file changes."""
    path = FACES / (name + '.py')
    stamp = path.stat().st_mtime
    hit = _mods.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    if str(FACES) not in sys.path:
        sys.path.insert(0, str(FACES))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod          # face_design imports render_preview and face_helpers by these names
    spec.loader.exec_module(mod)
    _mods[name] = (stamp, mod)
    return mod


def design_of(face):
    """The saved design of a builder-made face, or None for a hand-written face."""
    if not isinstance(face, str) or not _ID.match(face):
        return None
    path = FACES / 'faces' / face / 'design.json'
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def get(face=None, preset=None) -> dict:
    fd = _mod('face_design')
    if face:
        raw = design_of(face)
        if raw is None:
            return {'ok': False, 'error': 'That face was not made in the builder.'}
        design = fd.clean(raw)
        design['id'] = face
        return {'ok': True, 'design': design, 'new': False, 'catalog': fd.catalog()}
    design = fd.preset(preset if preset in ('analog', 'digital', 'blank') else 'analog')
    return {'ok': True, 'design': design, 'new': True, 'catalog': fd.catalog()}


def preview(design, at=None, battery=None, ambient=False) -> bytes:
    """PNG of the design exactly as the generator would build it, with today's date and the given time/battery."""
    fd, rp = _mod('face_design'), _mod('render_preview')
    now = time.localtime()
    over = {'DAY': now.tm_mday, 'DAY_OF_WEEK_S': time.strftime('%a', now).upper(), 'DAY_OF_WEEK_F': time.strftime('%A', now),
            'MONTH': now.tm_mon, 'MONTH_S': time.strftime('%b', now).upper(), 'MONTH_F': time.strftime('%B', now),
            'YEAR': now.tm_year, 'WEEK_IN_YEAR': int(time.strftime('%V', now))}
    if isinstance(battery, int) and not isinstance(battery, bool) and 0 <= battery <= 100:
        over['BATTERY_PERCENT'] = battery
    if not (isinstance(at, list) and len(at) == 3 and all(isinstance(v, int) and not isinstance(v, bool) for v in at)
            and 0 <= at[0] < 24 and 0 <= at[1] < 60 and 0 <= at[2] < 60):
        at = [now.tm_hour, now.tm_min, now.tm_sec]
    tmp = Path(tempfile.mkdtemp(prefix='phantom-face-'))
    try:
        with _lock:
            fd.generate(design, tmp, preview=False)
            out = rp.render(tmp, overrides=over, target=tmp / 'p.png', at=tuple(at), ambient=ambient is True)
        return Path(out).read_bytes()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def save(design, new=False) -> dict:
    fd = _mod('face_design')
    try:
        design = fd.clean(design)
    except ValueError:
        return {'ok': False, 'error': 'That is not a face design.'}
    root = FACES / 'faces'
    if new:
        if sum(1 for d in root.iterdir() if d.is_dir() and not d.name.startswith('_')) >= MAX_FACES:
            return {'ok': False, 'error': 'The face library is full; delete a face first.'}
        base = fd.slug(design['name'])
        fid, n = base, 2
        while (root / fid).exists():
            fid, n = '%s-%d' % (base[:36], n), n + 1
        design['id'] = fid
    else:
        fid = design['id']
        if design_of(fid) is None:
            return {'ok': False, 'error': 'That face was not made in the builder, so it is left as it is.'}
    if not _ID.match(fid):
        return {'ok': False, 'error': 'That name cannot be used for a face.'}
    staging = root / ('_new-' + fid)          # names starting with "_" are never listed as faces
    with _lock:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            design, _package = fd.generate(design, staging)
            target = root / fid
            if target.exists():
                shutil.rmtree(target)             # builder-made folder only (checked above); the design is in staging
            staging.rename(target)
        except Exception as exc:
            shutil.rmtree(staging, ignore_errors=True)
            return {'ok': False, 'error': 'The face could not be written (%s).' % type(exc).__name__}
    return {'ok': True, 'face': fid, 'design': design}


def rpc(body) -> dict:
    """design_save only; design_preview answers with a picture and is served by phantom_watch.handle."""
    return save(body.get('design'), new=body.get('new') is True)
