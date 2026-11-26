"""Project Reviews: Create 3D (2026-11-25).

Builds a 3D model of a project's steel (and placed equipment) from its 2D sheet drawing, for review in the GUI viewer.
Working revisions stay with the project (<project>/_Project/create-3d/rev-NNN); only an approved revision is written
out as a DWG, into the project's drawing folder, and never over an existing drawing.

Runs the generator in /Users/rick/Projects/oda-generator (oda_generator/steel3d/run.py). Plan and state:
/Users/rick/Mounts/Z/DATA/Build Docs/PA-Module/PLAN-CREATE-3D-PANE-2026-11-25.md

HTTP (through api/biggy_projects.py, prefix /api/biggy/projects):
  GET  /create3d/info?rel=            settings, candidate drawings, revisions, running build
  POST /create3d/config {rel, config} save settings
  POST /create3d/start  {rel}         start a build, returns {job}
  GET  /create3d/status?job=          {state: running|done|failed, result}
  GET  /create3d/viewer?rel=&rev=     the revision's viewer file (JSON)
  POST /create3d/approve {rel, rev}   write the approved DWG and its member table
  GET/POST /create3d/chat             the pane's dialog (api/biggy_create3d_chat.py)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

GEN_HOME = Path(os.environ.get('ODA_GENERATOR_HOME', '/Users/rick/Projects/oda-generator'))
GEN_PY = GEN_HOME / '.venv' / 'bin' / 'python'
JOBS_DIR = GEN_HOME / 'oda_generator' / 'steel3d' / 'jobs'
# Routine changes made from the pane's dialog are held in this copy, never in GEN_HOME. A revision built from it
# is marked and cannot be approved until the change has been reviewed and taken into the generator itself.
WORK_HOME = Path(os.environ.get('C3D_WORK_HOME', str(GEN_HOME.parent / 'oda-generator-work')))
WORK = Path('_Project') / 'create-3d'
TIMEOUT = 1200
_jobs: dict = {}
_lock = threading.Lock()


def _work(proj: Path) -> Path:
    return proj / WORK


def _cfg(proj: Path) -> dict:
    try:
        return json.loads((_work(proj) / 'settings.json').read_text())
    except (OSError, ValueError):
        return {}


def _job_file(proj: Path):
    """The project's own job file if it has one, else the one kept with the generator for this job number."""
    own = _work(proj) / 'job.json'
    if own.is_file():
        return own
    kept = JOBS_DIR / f'{proj.name}.json'
    return kept if kept.is_file() else None


def _dwgs(proj: Path) -> list:
    out = []
    for dirpath, dirnames, filenames in os.walk(proj):
        dirnames[:] = [d for d in dirnames if not d.startswith(('.', '_')) and d not in ('Generator Reports', 'oda-generator')]
        for fn in filenames:
            if fn.lower().endswith('.dwg') and not fn.startswith(('~$', '.')) and 'GENERATED' not in fn and 'APPROVED' not in fn:
                out.append(str((Path(dirpath) / fn).relative_to(proj)))
    return sorted(out, key=str.lower)


def _revisions(proj: Path) -> list:
    out = []
    for d in sorted(_work(proj).glob('rev-*')):
        try:
            s = json.loads((d / 'summary.json').read_text())
        except (OSError, ValueError):
            continue
        out.append({'rev': d.name, 'built': s.get('built'), 'solids': s.get('solids'), 'bad': s.get('bad'), 'members': s.get('members'),
                    'to_check': s.get('to_check'), 'seconds': s.get('seconds'), 'approved': s.get('approved'), 'routine': s.get('routine')})
    return out


def info(proj: Path) -> dict:
    cfg = _cfg(proj); dwgs = _dwgs(proj)
    pick = lambda *pats: next((x for p in pats for x in dwgs if re.search(p, x, re.I)), '')
    sug = {'sheet_drawing': pick(r'structural/.*-s\d+\.dwg', r'-s\d+\.dwg'),
           'output_dir': os.path.dirname(pick(r'e&i/.*-e\d+\.dwg', r'-e\d+\.dwg')) or 'Eng Dwgs',
           'base_name': f'{proj.name}-S 3D MODEL'}
    merged = {**sug, **{k: v for k, v in cfg.items() if v}}
    running = next((j['id'] for j in _jobs.values() if j['state'] == 'running' and j['project'] == str(proj)), None)
    return {'config': merged, 'saved': bool(cfg), 'dwgs': dwgs, 'job_file': bool(_job_file(proj)),
            'revisions': _revisions(proj), 'running': running}


def save_config(proj: Path, new: dict) -> dict:
    if not isinstance(new, dict):
        raise ValueError('config must be an object')
    cfg = _cfg(proj)
    for k in ('sheet_drawing', 'output_dir', 'base_name'):
        if k in new:
            cfg[k] = str(new[k] or '').strip()
    if cfg.get('sheet_drawing') and not (proj / cfg['sheet_drawing']).is_file():
        raise ValueError(f"sheet drawing not found in the project folder: {cfg['sheet_drawing']}")
    if '..' in Path(cfg.get('output_dir') or '').parts:
        raise ValueError('the output folder must be inside the project folder')
    _work(proj).mkdir(parents=True, exist_ok=True)
    tmp = _work(proj) / 'settings.json.tmp'
    tmp.write_text(json.dumps(cfg, indent=2) + '\n'); tmp.replace(_work(proj) / 'settings.json')
    return info(proj)


def start(proj: Path, work: bool = False) -> dict:
    cfg = info(proj)['config']
    if not cfg.get('sheet_drawing') or not (proj / cfg['sheet_drawing']).is_file():
        raise ValueError('pick the steel sheet drawing first')
    jf = _job_file(proj)
    if not jf:
        raise ValueError('no job file for this project yet: the grids, levels and view map have not been set up')
    if not GEN_PY.exists():
        raise ValueError(f'generator not installed at {GEN_HOME}')
    with _lock:
        for j in _jobs.values():
            if j['state'] == 'running' and j['project'] == str(proj):
                return {'job': j['id'], 'state': 'running', 'already_running': True}
        n = max([int(d.name[4:]) for d in _work(proj).glob('rev-*') if d.name[4:].isdigit()] or [0]) + 1
        rev = _work(proj) / f'rev-{n:03d}'
        jid = uuid.uuid4().hex[:12]
        job = {'id': jid, 'project': str(proj), 'state': 'running', 'started': time.time(), 'result': None, 'rev': rev.name,
               'cwd': str(WORK_HOME if work else GEN_HOME), 'work': bool(work), 'rev_dir': str(rev),
               'cmd': [str(GEN_PY), '-m', 'oda_generator.steel3d.run', 'build', '--sheet', str(proj / cfg['sheet_drawing']),
                       '--job', str(jf), '--out', str(rev)]}
        _jobs[jid] = job
    threading.Thread(target=_run, args=(job,), daemon=True, name=f'create3d-{jid}').start()
    return {'job': jid, 'state': 'running', 'rev': rev.name}


def _call(cmd, cwd=None):
    try:
        r = subprocess.run(cmd, cwd=str(cwd or GEN_HOME), capture_output=True, text=True, timeout=TIMEOUT)
        last = (r.stdout.strip().splitlines() or ['{}'])[-1]
        try:
            res = json.loads(last)
        except ValueError:
            res = None
        if not isinstance(res, dict) or 'ok' not in res:       # no result line: say why, never a bare failure
            return {'ok': False, 'error': (r.stderr.strip().splitlines() or ['the generator gave no result'])[-1][:400]}
        return res
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': f'timed out after {TIMEOUT // 60} minutes'}
    except OSError as e:
        return {'ok': False, 'error': str(e)}


def _run(job):
    res = _call(job['cmd'], job.get('cwd'))
    res['seconds'] = round(time.time() - job['started'])
    if res.get('ok') and job.get('work'):
        try:
            sp = Path(job['rev_dir']) / 'summary.json'; s = json.loads(sp.read_text()); s['routine'] = 'work copy'
            sp.write_text(json.dumps(s, indent=1))
        except (OSError, ValueError):
            res = {'ok': False, 'error': 'built, but the revision could not be marked as a work-copy build'}
    res['rev'] = job['rev']
    job['result'] = res
    job['state'] = 'done' if res.get('ok') else 'failed'


def status(jid: str) -> dict:
    j = _jobs.get(jid or '')
    if not j:
        raise FileNotFoundError('no such build')
    return {'job': j['id'], 'state': j['state'], 'result': j['result'], 'rev': j['rev'], 'elapsed': round(time.time() - j['started'])}


def _rev_dir(proj: Path, rev: str) -> Path:
    if not re.fullmatch(r'rev-\d{3,}', str(rev or '')):
        raise ValueError('bad revision')
    d = _work(proj) / rev
    if not d.is_dir():
        raise FileNotFoundError('no such revision')
    return d


def viewer_path(proj: Path, rev: str) -> Path:
    p = _rev_dir(proj, rev) / 'model.viewer.json'
    if not p.is_file():
        raise FileNotFoundError('this revision has no viewer file')
    return p


def approve(proj: Path, rev: str) -> dict:
    d = _rev_dir(proj, rev); cfg = info(proj)['config']
    out_dir = proj / (cfg.get('output_dir') or '')
    if not out_dir.is_dir():
        raise ValueError(f"output folder not found in the project: {cfg.get('output_dir')}")
    base = cfg.get('base_name') or f'{proj.name} 3D MODEL'
    n = 1
    while (out_dir / f'{base} APPROVED-{n}.dwg').exists():
        n += 1
    dest = out_dir / f'{base} APPROVED-{n}.dwg'
    try:
        if json.loads((d / 'summary.json').read_text()).get('routine'):
            raise ValueError('this revision was built with routine changes that are not accepted yet; it cannot be approved')
    except OSError:
        raise ValueError('this revision has no summary')
    res = _call([str(GEN_PY), '-m', 'oda_generator.steel3d.run', 'approve', '--rev', str(d), '--dest', str(dest)])
    if not res.get('ok'):
        raise ValueError(res.get('error') or 'approval failed')
    s = json.loads((d / 'summary.json').read_text())
    s['approved'] = {'dwg': str(dest), 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'autocad_check': res.get('autocad_check')}
    (d / 'summary.json').write_text(json.dumps(s, indent=1))
    return {**res, 'revisions': _revisions(proj)}
