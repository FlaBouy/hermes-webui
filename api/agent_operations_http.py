"""Owner-only Agent Operations projection over existing authoritative sources.

Read-only database projection; no provider invocation, task transition, lease renewal or auto retry.
No production fixture authority/verifier is installed. Missing interfaces fail closed.
"""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import os
import sqlite3
import time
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


def _tracking_db_path():
    # Match the installed Hermes resolver for this explicitly named board.
    override = os.environ.get('HERMES_KANBAN_DB', '').strip()
    if override:
        return Path(override).expanduser()
    root = os.environ.get('HERMES_KANBAN_HOME', '').strip()
    if root:
        root = Path(root).expanduser()
    else:
        from hermes_constants import get_default_hermes_root
        root = Path(get_default_hermes_root())
    return root / 'kanban' / 'boards' / 'fleet-coordination' / 'kanban.db'


def _tracking_readonly_connection(path):
    # No create/init/migrate, immutable snapshot, alternate copy or CLI fallback.
    conn = sqlite3.connect(Path(path).absolute().as_uri() + '?mode=ro', uri=True,
                           timeout=2, isolation_level=None)
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('PRAGMA trusted_schema=OFF')
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_TRANSACTION}
        def authorize(action, arg1, arg2, _database, _source):
            if action == sqlite3.SQLITE_PRAGMA:
                return sqlite3.SQLITE_OK if arg1 == 'table_info' and arg2 == 'tasks' else sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION:
                return sqlite3.SQLITE_OK if (arg2 or arg1) in {'substr', 'instr', 'char'} else sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ:
                return sqlite3.SQLITE_OK if arg1 in {'tasks', 'sqlite_master', 'sqlite_schema'} else sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY
        conn.set_authorizer(authorize)
        deadline = time.monotonic() + 2
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        conn.row_factory = sqlite3.Row
        conn.text_factory = lambda raw: raw.decode('utf-8', errors='replace')
        return conn
    except BaseException:
        conn.close()
        raise


def tracking_snapshot():
    # The list CLI recomputes readiness. This observer reads metadata only.
    conn = _tracking_readonly_connection(_tracking_db_path())
    try:
        conn.execute('BEGIN')
        table = conn.execute("SELECT type FROM sqlite_master WHERE name='tasks'").fetchone()
        if table is None or table[0] != 'table':
            raise ValueError('tracking_schema_unqualified')
        columns = {row['name'] for row in conn.execute('PRAGMA table_info(tasks)')}
        if not {'id', 'title', 'status'}.issubset(columns):
            raise ValueError('tracking_schema_unqualified')
        fields = ['id', 'title', 'status', 'project_id', 'project_name', 'project_source',
                  'project_url', 'last_activity_at', 'started_at', 'completed_at', 'idempotency_key']
        selected = [field for field in fields if field in columns]
        expressions = ['substr(title,1,240) AS title' if field == 'title' else field for field in selected]
        # Only the explicit identity header can cross this source boundary.
        prefix = '[external-worker-tracking:v1] '
        if 'body' in columns:
            expressions.append("CASE WHEN substr(body,1,?)=? THEN CASE WHEN instr(substr(body,1,4097),char(10))>0 THEN substr(body,1,instr(substr(body,1,4097),char(10))-1) ELSE substr(body,1,4097) END ELSE NULL END AS identity_header")
            params = [len(prefix), prefix]
        else:
            params = []
        order = ', '.join(field for field in ['priority DESC', 'created_at ASC', 'id ASC']
                          if field.split()[0] in columns)
        query = 'SELECT ' + ', '.join(expressions) + " FROM tasks WHERE status != 'archived' ORDER BY " + order + ' LIMIT 201'
        records = conn.execute(query, params).fetchall()
        rows = []
        for record in records[:200]:
            row = {field: record[field] for field in selected}
            header = record['identity_header'] if 'body' in columns else None
            row['body'] = None
            if isinstance(header, str):
                header = header.split('\n', 1)[0]
                if len(header) <= 4096:
                    try:
                        value = json.loads(header[len(prefix):])
                        if (isinstance(value, dict) and isinstance(value.get('thread_id'), str)
                                and ID.fullmatch(value['thread_id']) and isinstance(value.get('host'), str)
                                and 0 < len(value['host']) <= 100 and not any(ord(c) < 32 for c in value['host'])
                                and value.get('kind') in {'hermes', 'cursor', 'codex', 'gpt', 'claude'}):
                            value = {key: value[key] for key in ['thread_id', 'host', 'kind', 'host_verified'] if key in value}
                            value['host_verified'] = value.get('host_verified') is True
                            row['body'] = prefix + json.dumps(value, separators=(',', ':'), allow_nan=False)
                    except (ValueError, TypeError):
                        pass
            rows.append(row)
        raw = json.dumps(rows, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
        if len(raw) > 2_000_000:
            raise ValueError('tracking_unavailable')
        return rows, digest(raw), len(records) > 200
    finally:
        conn.close()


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
                runtime_kind=kind if kind in {'hermes','cursor','codex','gpt','claude'} else None,
                identity_source_verified=metadata.get('host_verified') is True,
                task_title=str(task.get('title') or '')[:240],
                project_id=task.get('project_id'), project_name=task.get('project_name'),
                project_source=task.get('project_source') or ('hermes:fleet-coordination' if task.get('project_id') else None),
                project_url=task.get('project_url'),
                last_activity_at=task.get('last_activity_at'),
                started_at=task.get('started_at'), completed_at=task.get('completed_at'),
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


def paperclip_operation(current):
    """One source-verified completed operation over Biggy's existing authority port.

    The subordinate app keeps its existing snapshot-only network allowlist. No
    generic canonical reader, credentials or operation controls are exposed.
    """
    from api.chief_agent_operations.paperclip_retained_verification_v2 import checked_result
    from api.chief_agent_operations.journal_bridge import JournalBridge
    from api.chief_agent_operations.source_attestation import sign_journal_call
    from api.chief_agent_operations.exact_task_adapter import digest as object_digest
    request_id='paperclip-binding-t_e87709d4-20261029'
    operation_id='paperclip-binding-once-20261029'
    state,accepted,_=checked_result(request_id,operation_id)
    journal=JournalBridge(request_id,sign_journal_call).get(operation_id)
    if object_digest(journal)!=accepted['journal_sha256']:
        raise ValueError('native_source_changed_during_read')
    starts=[e for e in journal['events'] if e['kind']=='turn_started']
    ends=[e for e in journal['events'] if e['kind']=='terminal']
    if len(starts)!=1 or len(ends)!=1 or ends[0]['payload'].get('status')!='completed':
        raise ValueError('one_completed_native_turn_required')
    mapping=state['plan']['paperclip_mapping']
    def at(event):
        return datetime.fromtimestamp(event['observed_at_ms']/1000,timezone.utc).isoformat()
    return dict(schema='biggy.paperclip.native-result-view.v1',authority='read_only_verified_native_source',
        request_id=request_id,operation_id=operation_id,card_id='t_e87709d4',
        parent_worker_id='01a1876f-b579-71f6-837e-44aafeebe0dc',provider='codex',host='SMEDLEY',
        native_task_id=accepted['native_task_id'],native_run_id=accepted['native_run_id'],
        canonical_state=state['phase'],canonical_revision=state['revision'],
        package_sha256=accepted['package_sha256'],journal_sha256=accepted['journal_sha256'],
        output_sha256=accepted['output_sha256'],verified_output=accepted['verified_output'],
        started_at=at(starts[0]),completed_at=at(ends[0]),last_activity_at=at(ends[0]),
        observed_at=current,terminal='completed',company_id=mapping['company_id'],
        project_id=mapping['project_id'],issue_id=mapping['issue_id'],issue_identifier='BIGGY-1',
        source_reference='/biggy-workspace/api/v1/chief-coordination/'+request_id+'/execution-journal/'+operation_id)


def snapshot(*, lifecycle_reader=workspace_snapshot, tracking_reader=tracking_snapshot, fleet_reader=fleet_observations, clock=now, operation_reader=paperclip_operation):
    current = clock()
    errors, tasks = [], []
    lifecycle = dict(available=False, source='workspace.activity.chief_coordination_v1', source_sha256=None,
                     observed_at=None, truncated=None, authority='read_only_projection')
    try:
        data, sha = lifecycle_reader()
        if data.get('schema') != 'armory.lifecycle-view.v1' or data.get('authority') != 'read_only_projection' or not isinstance(data.get('tasks'), list):
            raise ValueError('invalid_lifecycle')
        lifecycle.update(available=True, source_sha256=sha, observed_at=data.get('observed_at'),
                         truncated=bool(data.get('truncated') or len(data['tasks']) > 50), source=data.get('source', lifecycle['source']))
        for task in data['tasks'][:50]:
            if not isinstance(task, dict) or not isinstance(task.get('task_id'), str):
                raise ValueError('invalid_task')
            tasks.append({k: task.get(k) for k in ('task_id', 'revision', 'state', 'display_state', 'worker_id',
                'heartbeat_at', 'native_task_id', 'native_run_id', 'job_key', 'lease_until', 'progress',
                'execution_observation', 'cancellation_observation', 'native_evidence_refs', 'recovery_history',
                'dependencies', 'evidence_refs', 'uncertain_request_ids', 'timestamp',
                'title', 'started_at', 'completed_at', 'last_activity_at',
                'project_id', 'project_name', 'project_source', 'project_url')})
    except Exception:
        tasks = []
        lifecycle['available'] = False
        errors.append('Authoritative coordination snapshot unavailable or unqualified. No task state inferred.')
    workers = fleet_reader(current)
    tracking = dict(available=False, source_sha256=None, observed_at=None, truncated=None)
    try:
        cards, sha, truncated = tracking_reader()
        workers.extend(tracked_workers(cards, sha, current))
        tracking.update(available=True, source_sha256=sha, observed_at=current, truncated=truncated,
                        inventory=[{k: card.get(k) for k in ('id', 'title', 'status', 'project_id', 'project_name', 'project_source', 'project_url',
                        'started_at', 'completed_at', 'last_activity_at')} for card in cards if isinstance(card, dict)])
    except Exception:
        errors.append('Current worker tracking unavailable; no tracking rows invented.')
    operation=None
    try:
        operation=operation_reader(current)
    except Exception:
        errors.append('Paperclip native result unavailable or unqualified; no execution state inferred.')
    return dict(schema='agent-operations.live.v1', release=RELEASE, observed_at=current,
        paperclip_operation=operation,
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
