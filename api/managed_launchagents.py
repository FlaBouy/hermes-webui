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
import sqlite3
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
    if not isinstance(rows, list) or len(rows) > 100:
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


def _tail(path, limit=8192):
    with Path(path).open('rb') as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - limit))
        return f.read().decode('utf-8', 'replace')


def _iso(timestamp):
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat()


def _observe_json_publisher(service, row, errors):
    try:
        with Path(service['snapshot']).open('rb') as f:
            raw = f.read(524289)
        if len(raw) > 524288:
            raise ValueError('output exceeds observation size limit')
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get('schema') != service['output_schema']:
            raise ValueError('output schema mismatch')
        if data.get('observed') is not True:
            raise ValueError('output does not confirm observation')
        stamp = data.get('updated')
        if not isinstance(stamp, str):
            raise ValueError('output timestamp missing')
        parsed = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError('output timestamp timezone missing')
        age = time.time() - parsed.timestamp()
        row['output_reported_at'] = stamp
        row['output_reported_age_seconds'] = round(age, 1)
        row['last_run_at'] = stamp
        row['application_status'] = 'Published'
        if not -5 <= age <= service.get('stale_after_seconds', 60):
            raise ValueError('embedded output timestamp is stale or in the future')
        totals = data.get('totals')
        row['application_counts'] = {str(k): v for k, v in (totals or {}).items()
                                     if isinstance(v, (int, float)) and not isinstance(v, bool)} if isinstance(totals, dict) else {}
        live = row['application_counts'].get('sources_live')
        expected = row['application_counts'].get('sources_expected')
        if live is not None and expected is not None and live < expected:
            row['application_status'] = 'Published; partial source coverage'
    except (OSError, ValueError, TypeError) as exc:
        row['snapshot_fresh'] = False
        row['application_status'] = 'Output unverified'
        errors.append('Publisher output: ' + str(exc))


def _queue_counts(service):
    # Observe directory entries only. Never load, execute, move or delete requests.
    root = next((Path(p) for p in service.get('queue_roots', [])
                 if (Path(p) / 'data/kanban').is_dir()), None)
    if root is None:
        raise OSError('Queue root unavailable')
    result = {}
    cap = min(2000, max(1, int(service.get('queue_entry_limit', 1000))))
    for kind in ('operator-actions', 'operator-acks'):
        for state in ('pending', 'processed'):
            count = 0
            scanned = 0
            with os.scandir(root / 'data/kanban' / kind / state) as entries:
                for entry in entries:
                    scanned += 1
                    if entry.name.endswith('.json'):
                        count += 1
                    if scanned >= cap:
                        break
            result[kind + '/' + state] = f'at least {count} (scan capped)' if scanned >= cap else count
    return result


def _observe_executor(service, row, errors):
    row.update(application_status='Unknown', queue_counts=None, executor_last_summary=None,
               executor_pass_started_at=None, executor_last_completed_at=None,
               executor_current_failure_count=0, failed_target_statuses=None)
    try:
        sample = _tail(service['log'], limit=131072)
        summaries = list(re.finditer(r'^done processed=(\d+) executed=(\d+) no_hermes=(\d+) skipped=(\d+) failed=(\d+)\s*$', sample, re.M))
        starts = list(re.finditer(r'^(\S+) executor pass dashboard=.*$', sample, re.M))
        if starts:
            row['executor_pass_started_at'] = starts[-1].group(1)
        latest = summaries[-1] if summaries else None
        if latest:
            names = ('processed', 'executed', 'no_hermes', 'skipped', 'failed')
            row['executor_last_summary'] = dict(zip(names, map(int, latest.groups()), strict=True))
            end = re.search(r'^(\S+) executor exit=.*$', sample[latest.end():], re.M)
            row['executor_last_completed_at'] = end.group(1) if end else None
            row['application_status'] = 'Failed actions' if row['executor_last_summary']['failed'] else 'Completed pass'
        current = sample[starts[-1].end():] if starts and (not latest or starts[-1].start() > latest.start()) else ''
        current_errors = re.findall(r'^.*(?:ERROR FAIL|malformed pending file|fatal:).*$', current, re.M)
        row['executor_current_failure_count'] = len(current_errors)
        if current_errors:
            row['application_status'] = 'Failed actions'
        if row['application_status'] == 'Failed actions':
            errors.append('Executor application failures remain pending; wrapper exit 0 does not mean success')
        elif not latest:
            errors.append('Completed executor outcome unavailable in bounded log sample')
        targets = list(dict.fromkeys(re.findall(r'archive (t_[0-9a-f]{8}) failed', sample)))[:10]
        if targets and service.get('board_db'):
            with sqlite3.connect(Path(service['board_db']).as_uri() + '?mode=ro', uri=True, timeout=0.2) as conn:
                statuses = {}
                for tid in targets:
                    found = conn.execute('SELECT status FROM tasks WHERE id=?', (tid,)).fetchone()
                    state = found[0] if found else 'missing'
                    statuses[state] = statuses.get(state, 0) + 1
                row['failed_target_statuses'] = statuses
        if row.get('log_age_seconds') is None or row['log_age_seconds'] > service.get('stale_after_seconds', 120):
            errors.append('Executor log activity is stale or unavailable')
    except (OSError, ValueError, sqlite3.Error) as exc:
        errors.append('Executor observation: ' + str(exc))
    try:
        row['queue_counts'] = _queue_counts(service)
    except OSError as exc:
        errors.append('Queue observation: ' + str(exc))


def _schedule_display(plist):
    if plist.get('StartInterval'):
        return f"launchd: every {plist['StartInterval']}s"
    if plist.get('StartCalendarInterval'):
        return 'launchd calendar: ' + json.dumps(plist['StartCalendarInterval'], sort_keys=True)
    if plist.get('KeepAlive'):
        return 'launchd: keep alive (configured conditions)'
    if plist.get('RunAtLoad'):
        return 'launchd: at load; may also run on demand'
    return 'launchd: on demand'


def status(service, active_profile, *, metadata_only=False):
    plist = _validated(service)
    row = dict(id=service['id'], name=service['name'], kind='launchagent',
               owner_profile=service['owner_profile'], profile=service['owner_profile'],
               read_only=active_profile.casefold() != service['owner_profile'].casefold(),
               no_agent=True, toast_notifications=False, next_run_at=None,
               service_label=service['label'], checked_at=_iso(time.time()),
               schedule_display=_schedule_display(plist),
               enabled=None, state='unknown', last_error=None, last_exit_code=None,
               last_status='unknown', snapshot_fresh=None, snapshot_age_seconds=None,
               snapshot_modified_at=None, snapshot_bytes=None, log_tail='',
               service_runs=None, last_run_at=None, service_state='unknown',
               observer=service.get('observer', 'snapshot'),
               control_actions=[] if service.get('observer') == 'service_only' else service.get('control_actions', ['run', 'pause', 'resume']),
               execution_scope=service.get('execution_scope', 'Default Hermes home'),
               runtime_owner='Host LaunchAgent (uid ' + str(os.getuid()) + ')',
               application_status='Unknown (no application outcome probe)' if service.get('observer') == 'service_only' else 'Not separately observed', application_counts={},
               monitoring_only=service.get('observer') == 'service_only', log_observation=None,
               has_health_probe=bool(service.get('health_probe')),
               category=service.get('category', 'Managed automation'),
               log_bytes=None, log_modified_at=None, log_age_seconds=None,
               output_reported_at=None, output_reported_age_seconds=None)
    errors = []
    try:
        result = _run(['print', f"gui/{os.getuid()}/{service['label']}"])
        if result.returncode == 0:
            row['enabled'] = True
            match = re.search(r'^\s*state = (.+)$', result.stdout, re.M)
            row['service_state'] = match.group(1) if match else 'unknown'
            row['state'] = 'running' if row['service_state'] == 'running' else ('idle' if service.get('observer') == 'service_only' and not (plist.get('StartInterval') or plist.get('StartCalendarInterval') or plist.get('KeepAlive')) else 'scheduled')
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
            row.update(enabled=False, state='not_loaded' if service.get('observer') == 'service_only' else 'paused', service_state='not loaded')
        else:
            errors.append('Unable to inspect launchd: ' + (result.stderr.strip() or str(result.returncode)))
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append('Unable to inspect launchd: ' + str(exc))
    if metadata_only:
        return row
    if service.get('snapshot'):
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
        if not service.get('log'):
            raise OSError('No stdout log configured')
        log_stat = Path(service['log']).stat()
        row.update(log_bytes=log_stat.st_size, log_modified_at=_iso(log_stat.st_mtime),
                   log_age_seconds=round(time.time() - log_stat.st_mtime, 1))
        if service.get('observer') != 'service_only' and service.get('show_log_tail', True):
            row['log_tail'] = _tail(service['log'])
        else:
            row['log_observation'] = 'Metadata only; log content not exposed for unreviewed service'
        if log_stat.st_size > service.get('log_warning_bytes', 1073741824):
            errors.append('Log exceeds observation warning threshold; no retention or deletion performed')
        if service.get('observer') != 'service_only' and service.get('error_log') and service.get('show_log_tail', True):
            row['log_tail'] += '\n--- stderr ---\n' + _tail(service['error_log'])
        published = re.findall(r'^published (\S+)', row['log_tail'], re.M)
        if published:
            row['last_run_at'] = published[-1]
    except OSError as exc:
        if service.get('observer') == 'service_only':
            row['log_observation'] = 'Log metadata unavailable: ' + str(exc)
        else:
            errors.append('Publisher log unavailable: ' + str(exc))
    if service.get('observer') == 'json_publisher':
        _observe_json_publisher(service, row, errors)
    elif service.get('observer') == 'operator_executor':
        _observe_executor(service, row, errors)
    if service.get('observer') == 'service_only':
        from api.managed_health import observe
        observe(service, row, errors)
    if row['enabled'] is True and errors:
        row['state'] = 'needs_attention'
    row['last_error'] = '\n'.join(errors) or None
    return row


def projected_rows(active_profile, visible_profiles, *, metadata_only=False):
    allowed = {name.casefold() for name in visible_profiles}
    return [status(s, active_profile, metadata_only=metadata_only) for s in registrations()
            if s['owner_profile'].casefold() in allowed]


def control(service, active_profile, action):
    if active_profile.casefold() != service['owner_profile'].casefold():
        raise PermissionError('Service controls require its owner profile to be active')
    if action not in ('pause', 'resume', 'run'):
        raise ValueError('Unsupported managed service action')
    if service.get('observer') == 'service_only' or action not in service.get('control_actions', ['run', 'pause', 'resume']):
        raise PermissionError('This service is monitoring-only; controls have not been authorized')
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
