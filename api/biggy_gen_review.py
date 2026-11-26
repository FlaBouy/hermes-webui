"""Project Reviews: review revisions for the 2D drawing generators (single line, MCC elevation). Rick 2026-11-26.

Works as Create 3D does: GENERATE builds a revision kept with the project (<project>/_Project/generators/<kind>/rev-NNN),
the pane shows its line work for review, the dialog builds further revisions, and only APPROVE writes a DWG, into the
project's drawing folder as "<drawing number> APPROVED-n.dwg", never over an existing drawing.

Runs /Users/rick/Projects/oda-generator (oda_generator/review2d.py). Plan and state:
/Users/rick/Mounts/Z/DATA/Build Docs/PA-Module/PLAN-CREATE-3D-PANE-2026-11-25.md

HTTP (through api/biggy_projects.py, prefix /api/biggy/projects):
  GET  /genreview/info?rel=&kind=          revisions, running build, whether the generator is set up
  POST /genreview/start   {rel, kind}      start a build, returns {job}
  GET  /genreview/status?job=              {state: running|done|failed, result}
  GET  /genreview/viewer?rel=&kind=&rev=   the revision's line work (JSON)
  POST /genreview/approve {rel, kind, rev} write the approved DWG and its check report
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

try:
    from api import biggy_create3d as c3d
    from api import biggy_drawing_generators as gen
except ImportError:  # pragma: no cover - run from api/
    import biggy_create3d as c3d
    import biggy_drawing_generators as gen

WORK = Path('_Project') / 'generators'
_jobs: dict = {}
_lock = threading.Lock()


def _kind(kind) -> str:
    if kind not in {g['kind'] for g in gen.CATALOG}:
        raise ValueError(f'unknown generator: {kind}')
    return kind


def _dir(proj: Path, kind: str) -> Path:
    return proj / WORK / kind


def revisions(proj: Path, kind: str) -> list:
    out = []
    for d in sorted(_dir(proj, kind).glob('rev-*')):
        try:
            s = json.loads((d / 'summary.json').read_text())
        except (OSError, ValueError):
            continue
        out.append({'rev': d.name, 'built': s.get('built'), 'units': s.get('units'), 'found': s.get('found'), 'expected': s.get('expected'),
                    'missing': s.get('missing') or [], 'to_check': s.get('to_check'), 'seconds': s.get('seconds'),
                    'approved': s.get('approved'), 'routine': s.get('routine')})
    return out


def info(proj: Path, kind: str) -> dict:
    kind = _kind(kind); cfg = gen._load(proj)
    running = next((j['id'] for j in _jobs.values() if j['state'] == 'running' and j['project'] == str(proj) and j['kind'] == kind), None)
    return {'kind': kind, 'label': next(g['label'] for g in gen.CATALOG if g['kind'] == kind), 'configured': gen._ready(cfg, kind),
            'revisions': revisions(proj, kind), 'running': running}


def start(proj: Path, kind: str, work: bool = False) -> dict:
    kind = _kind(kind)
    if not gen._ready(gen._load(proj), kind):
        raise ValueError('set up this generator for the project first')
    if not gen.GEN_PY.exists():
        raise ValueError(f'ODA generator not installed at {gen.GEN_HOME}')
    with _lock:
        for j in _jobs.values():                      # one generator run per project at a time: they share the ODA converter
            if j['state'] == 'running' and j['project'] == str(proj):
                return {'job': j['id'], 'state': 'running', 'kind': j['kind'], 'already_running': True}
        d = _dir(proj, kind)
        n = max([int(x.name[4:]) for x in d.glob('rev-*') if x.name[4:].isdigit()] or [0]) + 1
        rev = d / f'rev-{n:03d}'; jid = uuid.uuid4().hex[:12]
        job = {'id': jid, 'project': str(proj), 'kind': kind, 'state': 'running', 'started': time.time(), 'result': None, 'rev': rev.name,
               'rev_dir': str(rev), 'work': bool(work), 'cwd': str(c3d.WORK_HOME if work else gen.GEN_HOME),
               'cmd': [str(gen.GEN_PY), '-m', 'oda_generator.review2d', 'build', '--kind', kind, '--project', str(proj), '--rev', str(rev)]}
        _jobs[jid] = job
    threading.Thread(target=_run, args=(job,), daemon=True, name=f'genreview-{jid}').start()
    return {'job': jid, 'state': 'running', 'kind': kind, 'rev': rev.name}


def _run(job):
    res = c3d._call(job['cmd'], job['cwd'])
    res['seconds'] = round(time.time() - job['started']); res['rev'] = job['rev']
    if res.get('ok') and job['work']:
        try:
            sp = Path(job['rev_dir']) / 'summary.json'; s = json.loads(sp.read_text()); s['routine'] = 'work copy'
            sp.write_text(json.dumps(s, indent=1))
        except (OSError, ValueError):
            res = {'ok': False, 'error': 'built, but the revision could not be marked as a work-copy build', 'rev': job['rev']}
    job['result'] = res
    job['state'] = 'done' if res.get('ok') else 'failed'


def status(jid: str) -> dict:
    j = _jobs.get(jid or '')
    if not j:
        raise FileNotFoundError('no such build')
    return {'job': j['id'], 'kind': j['kind'], 'state': j['state'], 'result': j['result'], 'rev': j['rev'], 'elapsed': round(time.time() - j['started'])}


def _rev_dir(proj: Path, kind: str, rev: str) -> Path:
    if not re.fullmatch(r'rev-\d{3,}', str(rev or '')):
        raise ValueError('bad revision')
    d = _dir(proj, _kind(kind)) / rev
    if not d.is_dir():
        raise FileNotFoundError('no such revision')
    return d


def viewer_path(proj: Path, kind: str, rev: str) -> Path:
    p = _rev_dir(proj, kind, rev) / 'drawing.viewer.json'
    if not p.is_file():
        raise FileNotFoundError('this revision has no line work to show')
    return p


def approve(proj: Path, kind: str, rev: str) -> dict:
    d = _rev_dir(proj, kind, rev); cfg = gen._load(proj)
    try:
        s = json.loads((d / 'summary.json').read_text())
    except (OSError, ValueError):
        raise ValueError('this revision has no summary')
    if s.get('routine'):
        raise ValueError('this revision was built with routine changes that are not accepted yet; it cannot be approved')
    if s.get('missing'):
        raise ValueError('units are missing from this revision; it cannot be approved')
    out_dir = proj / (cfg.get('output_dir') or '')
    if not cfg.get('output_dir') or not out_dir.is_dir():
        raise ValueError(f"output folder not found in the project: {cfg.get('output_dir')}")
    base = s.get('base_name') or (cfg.get(kind) or {}).get('base_name')
    n = 1
    while (out_dir / f'{base} APPROVED-{n}.dwg').exists():
        n += 1
    dest = out_dir / f'{base} APPROVED-{n}.dwg'
    res = c3d._call([str(gen.GEN_PY), '-m', 'oda_generator.review2d', 'approve', '--kind', kind, '--project', str(proj), '--rev', str(d), '--dest', str(dest)])
    if not res.get('ok'):
        raise ValueError(res.get('error') or 'approval failed')
    s['approved'] = {'dwg': str(dest), 'report': res.get('report'), 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'autocad_check': res.get('autocad_check')}
    (d / 'summary.json').write_text(json.dumps(s, indent=1))
    return {**res, 'revisions': revisions(proj, kind)}
