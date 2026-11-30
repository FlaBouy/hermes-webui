"""Project Reviews: CAD import for Visual IES (2026-11-30).

Reads a project drawing's line work so Visual IES can show it under the lighting plan. The drawing is only ever read.
The line work is kept with the project (<project>/_Project/cad-import/<key>.json) and reused until the drawing changes.

Runs the reader in /Users/rick/Projects/oda-generator (oda_generator/cadview.py).

HTTP (through api/biggy_projects.py, prefix /api/biggy/projects):
  GET  /cad/drawings?rel=          the project's drawings (.dwg, .dxf)
  POST /cad/start {rel, name, space?}  read a drawing; returns {state: done, key, meta} or {state: running, job}
  GET  /cad/status?job=            {state: running|done|failed, key?, meta?, error?}
  GET  /cad/linework?rel=&key=     the line work (JSON)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

try:
    from api import biggy_create3d as c3d
except ImportError:  # pragma: no cover - run from api/
    import biggy_create3d as c3d

WORK = Path('_Project') / 'cad-import'
MAX_DRAWING_BYTES = 200 * 1024 * 1024
KEEP_JOBS = 40
_jobs: dict = {}
_lock = threading.Lock()


def drawings(proj: Path) -> dict:
    out = []
    for dirpath, dirnames, filenames in os.walk(proj):
        dirnames[:] = [d for d in dirnames if not d.startswith(('.', '_'))]
        for fn in filenames:
            if fn.lower().endswith(('.dwg', '.dxf')) and not fn.startswith(('~$', '.')):
                p = Path(dirpath) / fn
                try:
                    size = p.stat().st_size
                except OSError:
                    continue
                out.append({'name': str(p.relative_to(proj)), 'bytes': size})
    return {'drawings': sorted(out, key=lambda d: d['name'].lower())}


def _drawing(proj: Path, name) -> Path:
    name = str(name or '').strip()
    if not name or name.startswith('/') or '..' in Path(name).parts or '\x00' in name:
        raise ValueError('bad drawing name')
    p = (proj / name).resolve()
    if proj.resolve() not in p.parents:
        raise ValueError('the drawing must be inside the project folder')
    if not p.is_file():
        raise FileNotFoundError('no such drawing in the project folder')
    if p.suffix.lower() not in ('.dwg', '.dxf'):
        raise ValueError('the drawing must be a .dwg or .dxf')
    if p.stat().st_size > MAX_DRAWING_BYTES:
        raise ValueError('the drawing is larger than 200 MB')
    return p


def _space(space) -> str:
    space = str(space or 'Model').strip() or 'Model'
    if len(space) > 255 or any(c in space for c in '\x00\r\n'):
        raise ValueError('bad space name')
    return space


def _key(dwg: Path, name: str, space: str) -> str:
    st = dwg.stat()
    return hashlib.sha256(json.dumps([name, space, st.st_size, st.st_mtime_ns]).encode()).hexdigest()[:24]


def _meta(path: Path):
    """The small facts about a stored reading (everything but the line work), or None if it cannot be used."""
    try:
        d = json.loads((path.with_suffix('.meta.json')).read_text())
        return d if isinstance(d, dict) and path.is_file() else None
    except (OSError, ValueError):
        return None


def start(proj: Path, name, space=None) -> dict:
    dwg = _drawing(proj, name); space = _space(space); name = str(dwg.relative_to(proj.resolve()))
    key = _key(dwg, name, space)
    out = proj / WORK / f'{key}.json'
    meta = _meta(out)
    if meta:
        return {'state': 'done', 'key': key, 'meta': meta}
    if not c3d.GEN_PY.exists():
        raise ValueError(f'the drawing reader is not installed at {c3d.GEN_HOME}')
    with _lock:
        for j in _jobs.values():
            if j['state'] == 'running' and j['key'] == key and j['project'] == str(proj):
                return {'state': 'running', 'job': j['id']}
        for old in sorted((j for j in _jobs.values() if j['state'] != 'running'), key=lambda j: j['started'])[:-KEEP_JOBS]:
            _jobs.pop(old['id'], None)
        jid = uuid.uuid4().hex[:12]
        job = {'id': jid, 'project': str(proj), 'key': key, 'name': name, 'space': space, 'state': 'running', 'started': time.time(),
               'out': str(out), 'error': None, 'meta': None,
               'cmd': [str(c3d.GEN_PY), '-m', 'oda_generator.cadview', '--dwg', str(dwg), '--out', str(out), '--space', space]}
        _jobs[jid] = job
    threading.Thread(target=_run, args=(job,), daemon=True, name=f'cad-import-{jid}').start()
    return {'state': 'running', 'job': jid}


def _run(job):
    out = Path(job['out'])
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        res = c3d._call(job['cmd'])
        if res.get('ok') and out.is_file():
            meta = {'name': job['name'], 'space': res.get('space'), 'spaces': res.get('spaces') or [], 'units': res.get('units') or {},
                    'box': res.get('box'), 'focus': res.get('focus'), 'prims': res.get('prims'), 'layers': res.get('layers'),
                    'text': res.get('text'), 'hatch': res.get('hatch'), 'truncated': bool(res.get('truncated')),
                    'read': time.strftime('%Y-%m-%d %H:%M:%S')}
            tmp = out.with_suffix('.meta.json.tmp'); tmp.write_text(json.dumps(meta)); tmp.replace(out.with_suffix('.meta.json'))
            job['meta'] = meta; job['state'] = 'done'
        else:
            job['error'] = str(res.get('error') or 'the drawing could not be read')[:400]; job['state'] = 'failed'
    except Exception as e:  # the job must never stay "running" after its thread has ended
        job['error'] = str(e)[:400]; job['state'] = 'failed'


def status(jid) -> dict:
    j = _jobs.get(str(jid or ''))
    if not j:
        raise FileNotFoundError('no such drawing read')
    out = {'job': j['id'], 'state': j['state'], 'elapsed': round(time.time() - j['started'])}
    if j['state'] == 'done':
        out.update(key=j['key'], meta=j['meta'])
    if j['state'] == 'failed':
        out['error'] = j['error']
    return out


def linework_path(proj: Path, key) -> Path:
    if not re.fullmatch(r'[0-9a-f]{24}', str(key or '')):
        raise ValueError('bad key')
    p = proj / WORK / f'{key}.json'
    if not _meta(p):
        raise FileNotFoundError('that drawing has not been read, or has changed since; import it again')
    return p
