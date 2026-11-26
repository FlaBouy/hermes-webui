"""Project Reviews drawing generators (2026-11-24).

Runs the ODA generator (/Users/rick/Projects/oda-generator, private FlaBouy/oda-generator) for a project folder.
Every generator button shows on every project (Rick 2026-11-24); a project without settings for a generator is
set up from the button first (settings saved to <project>/oda-generator.json). A run never overwrites a drawing:
it writes the next "<base> GENERATED-n.dwg" into the project's output folder, reads it back and writes a check report.

HTTP (through api/biggy_projects.py, prefix /api/biggy/projects):
  GET  /generate/config?rel=          saved settings, or suggested settings from the project's files
  POST /generate/config {rel, config} save settings
  POST /generate        {rel, kind}   start a run, returns {job}
  GET  /generate/status?job=          {state: running|done|failed, result}
  GET  /generate/report?job=          the run's check report text
  GET  /generate/last?rel=&kind=      the newest check report on disk for that generator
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
# Catalog of drawing generators. More kinds (I/O wiring, cable interconnects, block diagrams) are added here
# as oda-generator gains them; each shows as a button on every project.
CATALOG = [
    {'kind': 'single-line', 'label': 'Single line', 'extra': ['source_note', 'panel_secondary']},
    {'kind': 'elevation', 'label': 'MCC elevation', 'extra': []},
]
COMMON = ['job_no', 'mcc_tag', 'rockwell_submittal', 'motor_list', 'badge_source', 'output_dir']
PER_KIND = ['template', 'base_name']
CFG_NAME = 'oda-generator.json'
TIMEOUT = 1200
_jobs: dict = {}
_lock = threading.Lock()


def _load(proj: Path) -> dict:
    try:
        return json.loads((proj / CFG_NAME).read_text())
    except (OSError, ValueError):
        return {}


def _ready(cfg: dict, kind: str) -> bool:
    sec = cfg.get(kind)
    return all(cfg.get(k) for k in COMMON) and isinstance(sec, dict) and all(sec.get(k) for k in PER_KIND)


def available(proj: Path) -> list:
    cfg = _load(proj)
    return [{'kind': g['kind'], 'label': g['label'], 'configured': _ready(cfg, g['kind'])} for g in CATALOG]


def _files(proj: Path, exts) -> list:
    out = []
    for dirpath, dirnames, filenames in os.walk(proj):
        dirnames[:] = [d for d in dirnames if not d.startswith(('.', '_')) and d not in ('Generator Reports', 'oda-generator')]
        for fn in filenames:
            if fn.lower().endswith(exts) and not fn.startswith(('~$', '.')) and 'GENERATED' not in fn and ' TEST' not in fn:
                out.append(str((Path(dirpath) / fn).relative_to(proj)))
    return sorted(out, key=str.lower)


def config(proj: Path) -> dict:
    """Saved settings plus the project's candidate files, with suggestions for anything not yet set."""
    cfg = _load(proj)
    docs, xls, dwgs = _files(proj, ('.docx',)), _files(proj, ('.xlsx', '.xlsm')), _files(proj, ('.dwg',))
    pick = lambda items, *pats: next((x for p in pats for x in items if re.search(p, x, re.I)), '')
    sug = {
        'job_no': proj.name, 'mcc_tag': '', 'old_mcc_text': '',
        'rockwell_submittal': pick(docs, r'rockwell', r'\d{7}'),
        'motor_list': pick(xls, r'motor list'), 'motor_list_sheet': '',
        'badge_source': pick(dwgs, r'structural/.*-s\d+', r'-s\d+\.dwg'),
        'output_dir': os.path.dirname(pick(dwgs, r'e&i/.*-e\d+\.dwg', r'-e\d+\.dwg')) or 'Eng Dwgs',
        'single-line': {'template': pick(dwgs, r'-e01\.dwg', r'single line'), 'base_name': '', 'source_note': '', 'panel_secondary': ''},
        'elevation': {'template': pick(dwgs, r'-e02\.dwg', r'elevation'), 'base_name': ''},
    }
    for k in ('single-line', 'elevation'):
        t = sug[k]['template']
        sug[k]['base_name'] = Path(t).stem if t else ''
    merged = {**sug, **{k: v for k, v in cfg.items() if not isinstance(v, dict)}}
    for g in CATALOG:
        merged[g['kind']] = {**sug.get(g['kind'], {}), **(cfg.get(g['kind']) or {})}
    return {'config': merged, 'saved': bool(cfg), 'files': {'docx': docs, 'xlsx': xls, 'dwg': dwgs},
            'catalog': CATALOG, 'common': COMMON, 'per_kind': PER_KIND}


def save_config(proj: Path, new: dict) -> dict:
    if not isinstance(new, dict):
        raise ValueError('config must be an object')
    cfg = _load(proj)
    for k in COMMON + ['old_mcc_text', 'motor_list_sheet', 'report_dir']:
        if k in new:
            cfg[k] = str(new[k] or '').strip()
    for g in CATALOG:
        sec = new.get(g['kind'])
        if isinstance(sec, dict):
            keep = {k: str(sec.get(k) or '').strip() for k in PER_KIND + g['extra'] if k in sec}
            cfg[g['kind']] = {**(cfg.get(g['kind']) or {}), **keep}
    for k in ('rockwell_submittal', 'motor_list', 'badge_source'):
        if cfg.get(k) and not (proj / cfg[k]).is_file():
            raise ValueError(f'{k}: file not found in the project folder: {cfg[k]}')
    for g in CATALOG:
        t = (cfg.get(g['kind']) or {}).get('template')
        if t and not (proj / t).is_file():
            raise ValueError(f"{g['label']} template not found in the project folder: {t}")
    tmp = proj / (CFG_NAME + '.tmp')
    tmp.write_text(json.dumps(cfg, indent=2) + '\n')
    tmp.replace(proj / CFG_NAME)
    return {'ok': True, 'generators': available(proj)}


def start(proj: Path, kind: str, work: bool = False) -> dict:
    if kind not in {g['kind'] for g in CATALOG}:
        raise ValueError(f'unknown generator: {kind}')
    if not _ready(_load(proj), kind):
        raise ValueError('set up this generator for the project first')
    if not GEN_PY.exists():
        raise ValueError(f'ODA generator not installed at {GEN_HOME}')
    with _lock:
        for j in _jobs.values():
            if j['state'] == 'running' and j['project'] == str(proj):
                return {'job': j['id'], 'state': 'running', 'kind': j['kind'], 'already_running': True}
        jid = uuid.uuid4().hex[:12]
        job = {'id': jid, 'project': str(proj), 'kind': kind, 'state': 'running', 'started': time.time(), 'result': None,
               'cwd': str(_work_home() if work else GEN_HOME), 'work': bool(work)}
        _jobs[jid] = job
    threading.Thread(target=_run, args=(job,), daemon=True, name=f'oda-gen-{jid}').start()
    return {'job': jid, 'state': 'running', 'kind': kind}


def _run(job):
    try:
        r = subprocess.run([str(GEN_PY), '-m', 'oda_generator', job['kind'], '--project', job['project']],
                           cwd=job.get('cwd') or str(GEN_HOME), capture_output=True, text=True, timeout=TIMEOUT)
        last = (r.stdout.strip().splitlines() or ['{}'])[-1]
        try:
            res = json.loads(last)
        except ValueError:
            res = {'ok': False, 'error': (r.stderr.strip().splitlines() or ['generator failed'])[-1]}
    except subprocess.TimeoutExpired:
        res = {'ok': False, 'error': f'generator timed out after {TIMEOUT // 60} minutes'}
    except OSError as e:
        res = {'ok': False, 'error': str(e)}
    res['seconds'] = round(time.time() - job['started'])
    if job.get('work'):
        res['routine'] = 'work copy'      # run from the routine copy the dialog may change, not the generator itself
    job['result'] = res
    job['state'] = 'done' if res.get('ok') else 'failed'


def _work_home() -> Path:
    try:
        from api import biggy_create3d as _c3d
    except ImportError:  # pragma: no cover - run from api/
        import biggy_create3d as _c3d
    return _c3d.WORK_HOME


def last(proj: Path, kind: str) -> dict:
    """The newest check report this generator has left for the project, or {}."""
    if kind not in {g['kind'] for g in CATALOG}:
        raise ValueError(f'unknown generator: {kind}')
    cfg = _load(proj); base = (cfg.get(kind) or {}).get('base_name') if isinstance(cfg.get(kind), dict) else ''
    if not base or not cfg.get('output_dir'):
        return {}
    d = proj / cfg['output_dir'] / (cfg.get('report_dir') or 'Generator Reports')
    found = sorted((p for p in d.glob('*GENERATED* - check report.md') if p.name.startswith(base + ' GENERATED')), key=lambda p: p.stat().st_mtime) if d.is_dir() else []
    if not found:                      # drawings made before reports were kept: name the newest drawing, with no report text
        out = proj / cfg['output_dir']
        dwgs = sorted((p for p in out.glob(base + ' GENERATED*.dwg') if re.fullmatch(r' GENERATED(-\d+)?\.dwg', p.name[len(base):])), key=lambda p: p.stat().st_mtime) if out.is_dir() else []
        return {'dwg': dwgs[-1].name, 'text': '', 'at': time.strftime('%Y-%m-%d %H:%M', time.localtime(dwgs[-1].stat().st_mtime))} if dwgs else {}
    p = found[-1]
    return {'name': p.name, 'path': str(p), 'text': p.read_text(errors='replace'), 'dwg': p.name.replace(' - check report.md', '.dwg'),
            'at': time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime))}


def status(jid: str) -> dict:
    j = _jobs.get(jid or '')
    if not j:
        raise FileNotFoundError('no such generator run')
    return {'job': j['id'], 'kind': j['kind'], 'state': j['state'], 'result': j['result'],
            'elapsed': round(time.time() - j['started'])}


def report(jid: str) -> dict:
    j = _jobs.get(jid or '')
    if not j or not j.get('result') or not j['result'].get('report'):
        raise FileNotFoundError('no report for this run')
    p = Path(j['result']['report'])
    return {'name': p.name, 'path': str(p), 'text': p.read_text(errors='replace')}
