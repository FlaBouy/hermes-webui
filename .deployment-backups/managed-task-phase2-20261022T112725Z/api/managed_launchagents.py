"""Profile-owned GUI adapters for explicitly registered, existing macOS jobs.

This is a projection/control adapter, never a second scheduler. Registration is
local operator configuration; HTTP clients cannot supply commands or paths.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import threading
import time

_CONTROL_LOCK = threading.Lock()


def registrations():
    from api.config import STATE_DIR
    path = Path(STATE_DIR) / 'managed-launchagents.json'
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    rows = data.get('services', [])
    if not isinstance(rows, list) or len(rows) > 20:
        raise ValueError('Invalid managed service registry')
    ids = [row['id'] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate managed service IDs')
    return rows


def _run(args):
    return subprocess.run(['/bin/launchctl', *args], capture_output=True,
                          text=True, timeout=12, check=False)


def _validated(service):
    label = service['label']
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', label):
        raise ValueError('Invalid registered service label')
    plist = Path(service['plist'])
    data = plistlib.loads(plist.read_bytes())
    if data.get('Label') != label or service['id'] != 'launchagent:' + label:
        raise ValueError('Registered service identity does not match its plist')
    return data


def _tail(path):
    with Path(path).open('rb') as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 8192))
        return f.read().decode('utf-8', 'replace')


def _iso(timestamp):
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat()


def status(service, active_profile):
    plist = _validated(service)
    row = dict(id=service['id'], name=service['name'], kind='launchagent',
               owner_profile=service['owner_profile'], profile=service['owner_profile'],
               read_only=active_profile.casefold() != service['owner_profile'].casefold(),
               no_agent=True, toast_notifications=False, next_run_at=None,
               service_label=service['label'], checked_at=_iso(time.time()),
               schedule_display=f"launchd: every {plist.get('StartInterval', '?')}s",
               enabled=None, state='unknown', last_error=None, last_exit_code=None,
               last_status='unknown', snapshot_fresh=None, snapshot_age_seconds=None,
               snapshot_modified_at=None, snapshot_bytes=None, log_tail='',
               service_runs=None, last_run_at=None, service_state='unknown')
    errors = []
    try:
        result = _run(['print', f"gui/{os.getuid()}/{service['label']}"])
        if result.returncode == 0:
            row['enabled'] = True
            match = re.search(r'^\s*state = (.+)$', result.stdout, re.M)
            row['service_state'] = match.group(1) if match else 'unknown'
            row['state'] = 'running' if row['service_state'] == 'running' else 'scheduled'
            match = re.search(r'^\s*last exit code = (-?\d+)', result.stdout, re.M)
            if match:
                row['last_exit_code'] = int(match.group(1))
                row['last_status'] = 'ok' if row['last_exit_code'] == 0 else 'error'
                if row['last_exit_code'] != 0:
                    errors.append(f"Last service exit code: {row['last_exit_code']}")
            match = re.search(r'^\s*runs = (\d+)', result.stdout, re.M)
            if match:
                row['service_runs'] = int(match.group(1))
        elif 'Could not find service' in result.stderr:
            row.update(enabled=False, state='paused', service_state='not loaded')
        else:
            errors.append('Unable to inspect launchd: ' + (result.stderr.strip() or str(result.returncode)))
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append('Unable to inspect launchd: ' + str(exc))
    try:
        stat = Path(service['snapshot']).stat()
        age = time.time() - stat.st_mtime
        row.update(snapshot_modified_at=_iso(stat.st_mtime), snapshot_bytes=stat.st_size,
                   snapshot_age_seconds=round(age, 1),
                   snapshot_fresh=stat.st_size > 0 and -5 <= age <= service.get('stale_after_seconds', 60))
        if not row['snapshot_fresh']:
            errors.append(f'Snapshot is stale or empty (age {round(age)}s)')
    except OSError as exc:
        row['snapshot_fresh'] = False
        errors.append('Snapshot unavailable: ' + str(exc))
    try:
        row['log_tail'] = _tail(service['log'])
        published = re.findall(r'^published (\S+)', row['log_tail'], re.M)
        if published:
            row['last_run_at'] = published[-1]
    except OSError as exc:
        errors.append('Publisher log unavailable: ' + str(exc))
    if row['enabled'] is True and errors:
        row['state'] = 'needs_attention'
    row['last_error'] = '\n'.join(errors) or None
    return row


def projected_rows(active_profile, visible_profiles):
    allowed = {name.casefold() for name in visible_profiles}
    return [status(s, active_profile) for s in registrations()
            if s['owner_profile'].casefold() in allowed]


def control(service, active_profile, action):
    if active_profile.casefold() != service['owner_profile'].casefold():
        raise PermissionError('Service controls require its owner profile to be active')
    if action not in ('pause', 'resume', 'run'):
        raise ValueError('Unsupported managed service action')
    _validated(service)
    # One host lock serializes two tabs/profiles. launchd remains the sole runner.
    with _CONTROL_LOCK:
        before = status(service, active_profile)
        if before['enabled'] is None:
            raise RuntimeError(before['last_error'] or 'Service state is unknown')
        target = f"gui/{os.getuid()}/{service['label']}"
        args = None
        if action == 'pause' and before['enabled']:
            args = ['bootout', target]
        elif action == 'resume' and not before['enabled']:
            args = ['bootstrap', f'gui/{os.getuid()}', service['plist']]
        elif action == 'run':
            if not before['enabled']:
                raise ValueError('Resume the service before running it')
            args = ['kickstart', target]  # Never -k: do not interrupt an active publish.
        if args:
            result = _run(args)
            if result.returncode:
                raise RuntimeError('launchctl failed: ' + (result.stderr.strip() or str(result.returncode)))
        after = status(service, active_profile)
        if after['enabled'] is None or (action == 'pause' and after['enabled']) or (action == 'resume' and not after['enabled']):
            raise RuntimeError('Requested service state could not be verified')
        return after


def handle_control(body, active_profile):
    service = next((s for s in registrations() if s['id'] == body.get('job_id')), None)
    if service is None:
        raise ValueError('Unknown registered managed service')
    return control(service, active_profile, body.get('action'))
