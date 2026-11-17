"""Owner-only Agent Operations projection over existing authoritative sources.

No database, provider invocation, task transition, lease renewal or auto retry.
No production fixture authority/verifier is installed. Missing interfaces fail closed.
"""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import threading
from urllib.request import Request

RELEASE = 'agent-operations-20261025-v3-codex'
PREFIX = '/api/biggy/agent-operations/'
FLEET = Path('/Users/rick/Mounts/Z/DATA/n8n_share/fleet-coordination/registry')
NODES = ('SMEDLEY', 'HAL9000', 'THUNDERDOME', 'PROMETHEUS', 'PLATO')
LOCK = threading.Lock()
ID = re.compile(r'^[A-Za-z0-9_.:-]{1,160}$')


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def bounded_json(path):
    with path.open('rb') as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise ValueError('source_too_large')
    return json.loads(raw), digest(raw)


def workspace_snapshot():
    from api.biggy_workspace_embed import load_upstream_origin, _owner_session_token, _upstream_opener
    origin = load_upstream_origin()
    if not origin:
        raise ValueError('workspace_unavailable')
    request = Request(origin + '/api/v1/chief-coordination/snapshot',
                      headers={'Cookie': 'biggy_owner_session=' + _owner_session_token(), 'Accept': 'application/json'})
    with _upstream_opener().open(request, timeout=10) as response:
        raw = response.read(1_000_001)
        if response.status != 200 or len(raw) > 1_000_000:
            raise ValueError('workspace_unavailable')
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('schema') != 'armory.lifecycle-view.v1' or not isinstance(data.get('tasks'), list):
        raise ValueError('workspace_schema_unqualified')
    return data, digest(raw)


def tracking_snapshot():
    # Installed supported read CLI; no agent run/assignment/model is invoked.
    result = subprocess.run(['/Users/rick/.local/bin/hermes', 'kanban', '--board', 'fleet-coordination',
                             'list', '--json'], capture_output=True, timeout=8, check=False)
    if result.returncode or len(result.stdout) > 2_000_000:
        raise ValueError('tracking_unavailable')
    data = json.loads(result.stdout)
    rows = data if isinstance(data, list) else data.get('tasks')
    if not isinstance(rows, list):
        raise ValueError('tracking_schema_unqualified')
    return rows[:200], digest(result.stdout), len(rows) > 200


def age_state(timestamp, current):
    try:
        point = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        age = (datetime.fromisoformat(current) - point).total_seconds()
        return 'fresh_report' if 0 <= age <= 180 else 'stale_or_clock_mismatch'
    except (ValueError, TypeError, AttributeError):
        return 'unknown_timestamp'


def fleet_observations(current, root=FLEET):
    rows = []
    for node in NODES:
        path = root / (node + '-worker-status.json')
        try:
            data, sha = bounded_json(path)
            if not isinstance(data, dict):
                raise ValueError('invalid_report')
            stamp = data.get('updated_at')
            state = data.get('state')
            rows.append(dict(worker_id=node, provider='nats_fleet', host=node,
                source_reference=str(path), source_sha256=sha, observed_at=stamp,
                freshness=age_state(stamp, current), native_state=state if isinstance(state, str) else None,
                execution_observation='worker_report_only', qualification='unverified',
                capabilities=['reported_status'], permissions=[], cancellation='unknown',
                native_task_id=None, job_key=None, evidence_class='fresh_read_only',
                note='Stored report; not fresh NATS communication, process proof or dispatch authority.'))
        except (OSError, ValueError, TypeError):
            rows.append(dict(worker_id=node, provider='nats_fleet', host=node,
                source_reference=str(path), source_sha256=None, observed_at=None, freshness='unavailable',
                native_state=None, execution_observation='unknown', qualification='unverified',
                capabilities=[], permissions=[], cancellation='unknown', native_task_id=None, job_key=None,
                evidence_class='fresh_read_only', note='No usable current source report.'))
    return rows


def tracked_workers(tasks, sha, observed):
    rows = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        body = task.get('body')
        if not isinstance(body, str) or not body.startswith('[external-worker-tracking:v1] '):
            continue
        try:
            metadata = json.loads(body.splitlines()[0].split(' ', 1)[1])
            thread, host = metadata['thread_id'], metadata['host']
            if not isinstance(thread, str) or not ID.fullmatch(thread) or not isinstance(host, str) or len(host) > 100:
                continue
            kind = metadata.get('kind')
            provider = 'codex_local' if kind == 'codex' else 'cloud_extension'
            rows.append(dict(worker_id=thread, provider=provider, host=host, source_reference='hermes:fleet-coordination',
                source_sha256=sha, observed_at=observed, freshness='fresh_tracking_read',
                native_state=task.get('status'), execution_observation='tracking_only', qualification='unverified',
                capabilities=['tracking_metadata'], permissions=[], cancellation='unknown',
                card_id=task.get('id'), native_task_id=None, job_key=task.get('idempotency_key'),
                evidence_class='fresh_read_only', note='Existing tracking identity; card state does not prove agent execution or physical visibility.'))
        except (ValueError, KeyError, TypeError, IndexError):
            continue
    return rows


def catalog():
    specs = [
        ('codex_local', 'Local Codex', 'documented', 'Native version, permission envelope and lifecycle adapter not qualified.'),
        ('codex_cloud', 'Codex Cloud', 'documented_experimental', 'Account/environment availability and native control receipts unverified.'),
        ('hosted_agents', 'Hosted agents', 'documented', 'Managed API access and task-owner integration unqualified.'),
        ('hermes', 'Hermes', 'prohibited_by_owner', 'Execution prohibited by the owner: Codex-only work.'),
        ('nats_fleet', 'FleetComms NATS', 'existing_reports', 'Reports are not fresh status replies or generic dispatch qualification.'),
        ('n8n', 'n8n workflows', 'source_inspected', 'Workflow/version/execution binding and cancellation unqualified.'),
        ('biggy', 'Biggy', 'existing_lifecycle_projection', 'Distinct authenticated peer and dispatch adapter unqualified.'),
        ('cloud_extension', 'Other cloud agents', 'contract_only', 'No provider configured or qualified.')]
    return [dict(provider=p, label=label, evidence=support, gap=gap, dispatch=False,
                 cancellation='unknown', qualified=False) for p, label, support, gap in specs]


def snapshot(*, lifecycle_reader=workspace_snapshot, tracking_reader=tracking_snapshot, fleet_reader=fleet_observations, clock=now):
    current = clock()
    errors, tasks = [], []
    lifecycle = dict(available=False, source='workspace.activity.chief_coordination_v1', source_sha256=None,
                     observed_at=None, truncated=None, authority='read_only_projection')
    try:
        data, sha = lifecycle_reader()
        if data.get('schema') != 'armory.lifecycle-view.v1' or data.get('authority') != 'read_only_projection' or not isinstance(data.get('tasks'), list):
            raise ValueError('invalid_lifecycle')
        lifecycle.update(available=True, source_sha256=sha, observed_at=data.get('observed_at'),
                         truncated=data.get('truncated'), source=data.get('source', lifecycle['source']))
        for task in data['tasks'][:50]:
            if not isinstance(task, dict) or not isinstance(task.get('task_id'), str):
                raise ValueError('invalid_task')
            tasks.append({k: task.get(k) for k in ('task_id', 'revision', 'state', 'display_state', 'worker_id',
                'heartbeat_at', 'native_task_id', 'native_run_id', 'job_key', 'lease_until', 'progress',
                'execution_observation', 'cancellation_observation', 'native_evidence_refs', 'recovery_history',
                'dependencies', 'evidence_refs', 'uncertain_request_ids', 'timestamp')})
    except Exception:
        tasks = []
        lifecycle['available'] = False
        errors.append('Authoritative coordination snapshot unavailable or unqualified. No task state inferred.')
    workers = fleet_reader(current)
    tracking = dict(available=False, source_sha256=None, observed_at=None, truncated=None)
    try:
        cards, sha, truncated = tracking_reader()
        workers.extend(tracked_workers(cards, sha, current))
        tracking.update(available=True, source_sha256=sha, observed_at=current, truncated=truncated)
    except Exception:
        errors.append('Current worker tracking unavailable; no tracking rows invented.')
    return dict(schema='agent-operations.live.v1', release=RELEASE, observed_at=current,
        authority='observations_only', lifecycle=lifecycle, tracking=tracking, tasks=tasks, workers=workers,
        providers=catalog(), source_errors=errors, dispatch_available=False, cancellation_available=False,
        permissions_added=[], auto_retry=False,
        limitations=['Registry observations never transition canonical tasks.',
            'Missing heartbeat/native mapping remains unknown. Lease expiry is not termination.',
            'Control adapters remain unavailable until qualified by the existing task owner.',
            'Recovery proposals never resend uncertain operations or claim cancellation.'])


def handle(handler, parsed, method, body, respond):
    from api.auth import check_auth, is_auth_enabled
    from api.profiles import get_active_profile_name
    if not is_auth_enabled() or not check_auth(handler, parsed) or get_active_profile_name() != 'biggy':
        return respond(handler, {'error': 'Authenticated Biggy owner profile required'}, status=403)
    if parsed.query or method != 'GET' or parsed.path != PREFIX + 'snapshot':
        return respond(handler, {'error': 'Agent Operations has no task mutation or control endpoint'}, status=404)
    if not LOCK.acquire(blocking=False):
        return respond(handler, {'error': 'Observation read in progress; preserve the current view'}, status=409)
    try:
        return respond(handler, snapshot())
    except Exception:
        return respond(handler, {'error': 'Observation sources unavailable; no action submitted'}, status=503)
    finally:
        LOCK.release()
