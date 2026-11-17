"""Fixed, lazy Daily Brief Planner recipe over existing Core source readers.

Parent Daily Brief SOURCE_REQUESTED receipt authorizes this recipe. No invented
record final receipt, source selection, route, child-workflow claim or writes.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from api.core_record_sources import RecordSourceBinding, read_records
from api.core_record_runtime import read_workspace_snapshot
from api.pa_daily_brief import SourceSpec
from api.pa_brief_local_summary import instant, planner_summary, short_text

CONTRACT = 'brief-current-v1'


def _workspace_rows(packet, *, now):
    result = []
    for row in packet['rows']:
        native = row['revision']
        if type(native) is not int or row['record_revision'] != native:
            raise ValueError('workspace_revision_invalid')
        title = short_text(row['title'], 240)
        created, updated = instant(row['created_at']), instant(row['updated_at'])
        if updated < created or updated > instant(packet['source_observed_at']):
            raise ValueError('workspace_record_clock_invalid')
        if row['status'] in ('done', 'archived'):
            continue
        if row.get('priority') not in ('high', 'normal', 'low'):
            raise ValueError('workspace_priority_invalid')
        # Provenance is retained by the source hash; private payloads are not
        # exported. No assumption that created_at is the missing capture clock.
        result.append({'kind': 'fact', 'source_id': row['source_id'], 'record_id': row['id'],
                       'native_revision': native, 'namespace': 'workspace_task',
                       'status': row['status'], 'priority': row['priority'],
                       'source_created_at': created.isoformat(), 'source_updated_at': updated.isoformat(),
                       'capture_time': 'unqualified', 'due': '', 'overdue_days': 0,
                       'recently_created': 0 <= (now-created).total_seconds() <= 7*86400,
                       'text': f'{title} | {row["status"]} | {row["priority"]} | Workspace record created {created.isoformat()} '
                               f'| last changed {updated.isoformat()} | native revision {native}; capture time unavailable'})
    return result


def make_planner_spec(*, profile, session_id, request_id, operation_id,
                      profile_home, state_root, office_binding, workspace_binding,
                      workspace_fetcher, verify_parent_grant, clock=lambda: datetime.now(timezone.utc)):
    """Create SourceSpec without reading either source or invoking a callback.

    verify_parent_grant(expected_recipe) must correlate the real retained parent
    daily_brief SOURCE_REQUESTED grant, its recipe contract, operation/profile/SID/
    RID and configured server bindings. It is not a client-supplied permission.
    Callback rechecks happen before each existing reader opens/fetches its source.
    workspace_fetcher must be the configured existing owner proxy; no new HTTP.
    """
    if (profile != 'biggy' or any(not isinstance(v, str) or not v for v in (session_id, request_id, operation_id))
            or not isinstance(profile_home, Path) or not profile_home.is_absolute()
            or profile_home.name != profile or state_root != profile_home/'webui-state'
            or not callable(workspace_fetcher) or not callable(verify_parent_grant) or not callable(clock)):
        raise ValueError('planner_recipe_server_binding_invalid')
    for binding, namespace, database in (
        (office_binding, 'office_planner', state_root/'office-planner/tasks.sqlite'),
        (workspace_binding, 'workspace_task', Path('/var/lib/biggy-workspace/workspace.sqlite3')),
    ):
        if (not isinstance(binding, RecordSourceBinding) or binding.qualified is not True
                or binding.profile != profile or binding.session_id != session_id
                or binding.namespace != namespace or binding.database != database):
            raise ValueError('planner_recipe_source_binding_invalid')
    expected = {'source': 'planner', 'source_contract': CONTRACT, 'profile': profile,
                'session_id': session_id, 'request_id': request_id, 'operation_id': operation_id,
                'namespaces': ['office_planner','workspace_task']}

    def verify_request(request):
        namespace = request.get('namespace')
        exact = {'namespace': namespace, 'profile': profile, 'session_id': session_id,
                 'request_id': request_id, 'operation_id': operation_id, 'limit': 100}
        return (namespace in expected['namespaces'] and request == exact
                and verify_parent_grant(dict(expected)) is True)

    async def reader():
        if verify_parent_grant(dict(expected)) is not True:
            raise ValueError('daily_brief_planner_grant_unverified')
        now = clock()
        if not isinstance(now, datetime) or now.tzinfo is None:
            raise ValueError('planner_recipe_clock_invalid')
        now = now.astimezone(timezone.utc)
        packets, errors = {}, []
        for binding in (office_binding, workspace_binding):
            request = {'namespace': binding.namespace, 'profile': profile, 'session_id': session_id,
                       'request_id': request_id, 'operation_id': operation_id, 'limit': 100}
            try:
                if binding.namespace == 'office_planner':
                    value = read_records(binding, request, verify_disposition=verify_request, clock=lambda:now)
                else:
                    value = read_workspace_snapshot(binding, request, verify_disposition=verify_request,
                                                    fetch_snapshot=workspace_fetcher, clock=lambda:now)
                packets[binding.namespace] = value
            except (ValueError, OSError, RuntimeError, sqlite3.Error):
                errors.append(binding.namespace+'_read_unqualified')
        rows, coverage, revisions = [], {}, {}
        for namespace, packet in packets.items():
            try:
                if namespace == 'office_planner':
                    summary = planner_summary(packet, session_id=session_id, request_id=request_id,
                                              operation_id=operation_id, now=now,
                                              verify_packet=lambda p: p is packet and verify_parent_grant(dict(expected)) is True,
                                              display_limit=100)
                    rows.extend(dict(row, namespace=namespace, recently_created=False) for row in summary['rows'])
                else:
                    rows.extend(_workspace_rows(packet, now=now))
                coverage[namespace] = {'complete':packet['complete'], 'gaps':list(packet['gaps']),
                                       'source_observed_at':packet['source_observed_at']}
                revisions[namespace] = packet['source_revision']
            except (ValueError, KeyError, TypeError):
                errors.append(namespace+'_projection_unqualified')
        # Fresh captured/open work first; old open overdue tasks stay visible,
        # explicitly overdue, rather than being deleted or labeled stale data.
        rows.sort(key=lambda row: (row['status'] != 'open', not row['recently_created'],
                                   {'high':0,'normal':1,'low':2}[row['priority']],
                                   row['due'] or '9999-12-31', row['source_id']))
        complete = (len(coverage) == 2 and not errors
                    and all(c['complete'] is True and not c['gaps'] for c in coverage.values()))
        gaps = sorted(set(errors+[namespace+':'+gap for namespace,c in coverage.items() for gap in c['gaps']]))
        return {'state': 'verified' if coverage else 'unavailable',
                'reason': None if coverage else 'source_refresh_unavailable',
                'observation_kind': 'source', 'observed_at':now,
                'revision':hashlib.sha256(json.dumps(revisions,sort_keys=True).encode()).hexdigest(),
                'coverage':{'complete':complete, 'sources':coverage, 'gaps':gaps,
                            'owner_approval_coverage':'not_an_approval_queue',
                            'authorization':'retained_parent_daily_brief_source_requested',
                            'child_workflow_receipt':'not_claimed'}, 'rows': rows}
    return SourceSpec('planner', 'commitments', reader, max_age_seconds=3600)
