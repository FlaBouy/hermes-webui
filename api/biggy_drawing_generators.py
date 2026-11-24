"""Project Reviews drawing generators (2026-11-24).

Runs the ODA generator (/Users/rick/Projects/oda-generator, private FlaBouy/oda-generator) for a project folder
that holds oda-generator.json. Available at any point in a review. A run never overwrites a drawing: it writes the
next "<base> GENERATED-n.dwg" into the project's output folder, reads it back and writes a check report.

HTTP (through api/biggy_projects.py, prefix /api/biggy/projects):
  POST /generate        {rel, kind}   start a run, returns {job}
  GET  /generate/status?job=          {state: running|done|failed, result}
  GET  /generate/report?job=          the run's check report text
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

GEN_HOME = Path(os.environ.get('ODA_GENERATOR_HOME', '/Users/rick/Projects/oda-generator'))
GEN_PY = GEN_HOME / '.venv' / 'bin' / 'python'
LABELS = {'single-line': 'Single line', 'elevation': 'MCC elevation'}
TIMEOUT = 1200
_jobs: dict = {}
_lock = threading.Lock()


def available(proj: Path) -> list:
    cfg = proj / 'oda-generator.json'
    if not cfg.is_file():
        return []
    try:
        data = json.loads(cfg.read_text())
    except (OSError, ValueError):
        return []
    return [{'kind': k, 'label': LABELS[k]} for k in LABELS if isinstance(data.get(k), dict)]


def start(proj: Path, kind: str) -> dict:
    if kind not in {g['kind'] for g in available(proj)}:
        raise ValueError(f'no {kind} generator set up for this project (oda-generator.json)')
    if not GEN_PY.exists():
        raise ValueError(f'ODA generator not installed at {GEN_HOME}')
    with _lock:
        for j in _jobs.values():
            if j['state'] == 'running' and j['project'] == str(proj):
                return {'job': j['id'], 'state': 'running', 'kind': j['kind'], 'already_running': True}
        jid = uuid.uuid4().hex[:12]
        job = {'id': jid, 'project': str(proj), 'kind': kind, 'state': 'running', 'started': time.time(), 'result': None}
        _jobs[jid] = job
    threading.Thread(target=_run, args=(job,), daemon=True, name=f'oda-gen-{jid}').start()
    return {'job': jid, 'state': 'running', 'kind': kind}


def _run(job):
    try:
        r = subprocess.run([str(GEN_PY), '-m', 'oda_generator', job['kind'], '--project', job['project']],
                           cwd=str(GEN_HOME), capture_output=True, text=True, timeout=TIMEOUT)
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
    job['result'] = res
    job['state'] = 'done' if res.get('ok') else 'failed'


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
