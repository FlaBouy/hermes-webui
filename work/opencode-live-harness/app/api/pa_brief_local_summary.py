"""Pure Brief projection of verified Core-authorized Office Planner evidence.

No source access, model call, mutation, route, approval inference or snapshot
rewrite. The server supplies its existing retained-grant/receipt verifier; this module
cannot authorize a source read. Project links represent task coverage, never
percentage progress or milestone acceptance.
"""
from __future__ import annotations
import hashlib
import json
import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


def instant(value):
    if not isinstance(value, str):
        raise ValueError('source_clock_invalid')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('source_clock_invalid')
    return parsed.astimezone(timezone.utc)


def short_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError('selected_field_invalid')
    return value.strip()


def planner_summary(packet, *, session_id, request_id, operation_id, now,
                    verify_packet, max_age_seconds=3600, display_limit=10):
    """Summarize exact current Core-authorized packet after server verification.

    Clock freshness applies to observation, not due/creation date. Old open tasks
    stay open and are explicitly labeled overdue; they are not fabricated new
    priorities. Notes/waiting contacts/source URLs never cross this projection.
    """
    if (not isinstance(now, datetime) or now.tzinfo is None
            or type(max_age_seconds) is not int or not 0 < max_age_seconds <= 86400
            or type(display_limit) is not int or not 1 <= display_limit <= 100):
        raise ValueError('summary_bounds_invalid')
    if (not isinstance(packet, dict) or packet.get('schema') != 'core.canonical-record-read.v1'
            or packet.get('namespace') != 'office_planner' or packet.get('profile') != 'biggy'
            or any(not isinstance(v, str) or not v for v in (session_id, request_id, operation_id))
            or packet.get('session_id') != session_id or packet.get('request_id') != request_id
            or packet.get('operation_id') != operation_id):
        raise ValueError('summary_scope_invalid')
    rows = packet.get('rows')
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('summary_rows_invalid')
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if packet.get('source_revision') != digest:
        raise ValueError('summary_source_hash_invalid')
    if not callable(verify_packet) or verify_packet(packet) is not True:
        raise ValueError('retained_core_source_unverified')
    observed = instant(packet.get('source_observed_at'))
    age = (now.astimezone(timezone.utc) - observed).total_seconds()
    if not 0 <= age <= max_age_seconds:
        raise ValueError('summary_source_stale_or_future')
    if type(packet.get('complete')) is not bool or not isinstance(packet.get('gaps'), list):
        raise ValueError('summary_coverage_invalid')
    if any(not isinstance(g, str) or len(g) > 120 for g in packet['gaps']):
        raise ValueError('summary_coverage_invalid')
    counts = dict.fromkeys(('open', 'waiting', 'done', 'archived'), 0)
    selected, seen = [], set()
    links = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('summary_row_invalid')
        ident = row.get('id')
        if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', ident) or ident in seen:
            raise ValueError('summary_identity_invalid')
        seen.add(ident)
        native = row.get('version')
        if type(native) is not int or not 1 <= native <= 9007199254740991 or row.get('record_revision') != native:
            raise ValueError('summary_native_revision_invalid')
        if row.get('source_id') != 'office_planner:biggy:' + ident:
            raise ValueError('summary_identity_invalid')
        status = row.get('status')
        priority = row.get('priority')
        if status not in counts or priority not in ('high', 'normal', 'low'):
            raise ValueError('summary_status_invalid')
        title = short_text(row.get('title'), 240)
        zone = ZoneInfo(short_text(row.get('timezone'), 80))
        due = row.get('due')
        if not isinstance(due, str) or (due and date.fromisoformat(due).isoformat() != due):
            raise ValueError('summary_due_invalid')
        created, updated = instant(row.get('created')), instant(row.get('updated'))
        if updated < created or updated > observed:
            raise ValueError('summary_record_clock_invalid')
        counts[status] += 1
        project = row.get('review_project_id')
        if project:
            if not isinstance(project, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', project):
                raise ValueError('summary_project_link_invalid')
            links.setdefault(project, dict.fromkeys(counts, 0))[status] += 1
        if status in ('done', 'archived'):
            continue
        today = now.astimezone(zone).date()
        overdue_days = max(0, (today - date.fromisoformat(due)).days) if due else 0
        text = f'{title} | {status} | {priority} | due {due or "not set"}'
        if overdue_days:
            text += f' | overdue {overdue_days} days; still active in current source'
        text += f' | last changed {updated.isoformat()}'
        selected.append({'kind': 'fact', 'source_id': row['source_id'], 'record_id': ident,
                         'native_revision': native, 'status': status, 'priority': priority,
                         'due': due, 'timezone': str(zone), 'overdue_days': overdue_days,
                         'source_updated_at': updated.isoformat(), 'text': text})
    selected.sort(key=lambda r: (r['status'] != 'open', {'high': 0, 'normal': 1, 'low': 2}[r['priority']],
                                 r['due'] or '9999-12-31', r['record_id']))
    return {'schema': 'brief.current-planner-summary.v1', 'profile': 'biggy',
            'session_id': session_id, 'request_id': request_id, 'operation_id': operation_id,
            'source_observed_at': observed.isoformat(), 'source_revision': digest,
            'complete': packet['complete'] and not packet['gaps'], 'gaps': list(packet['gaps']),
            'task_status_counts': counts, 'rows': selected[:display_limit],
            'display_truncated': len(selected) > display_limit,
            'explicit_project_links': links, 'project_progress': 'unqualified',
            'accepted_milestones': 'unqualified', 'owner_approval_coverage': 'not_an_approval_queue',
            'source_clock_meaning': 'current_source_read_not_task_change'}


def project_summary(project_cache, planner, *, now, verify_registry, max_age_seconds=3600):
    """Explicit project/task linkage with separately qualified saved-registry clock.

    This saved-registry projection is not a Core project capability; runtime
    callers must label that distinction and cannot turn counts into completion.
    """
    if (not isinstance(planner, dict) or planner.get('schema') != 'brief.current-planner-summary.v1'
            or planner.get('profile') != 'biggy' or not isinstance(planner.get('explicit_project_links'), dict)
            or not isinstance(project_cache, dict) or project_cache.get('schema') != 'projects-passive-cache-v1'
            or project_cache.get('observation_kind') != 'source'
            or project_cache.get('collection_success') is not True
            or type(project_cache.get('complete')) is not bool
            or not isinstance(project_cache.get('gaps'), list)
            or not isinstance(now, datetime) or now.tzinfo is None
            or type(max_age_seconds) is not int or not 0 < max_age_seconds <= 86400):
        raise ValueError('project_summary_binding_invalid')
    if not callable(verify_registry) or verify_registry(project_cache) is not True:
        raise ValueError('project_registry_authority_unverified')
    observed = instant(project_cache.get('source_observed_at'))
    if not 0 <= (now.astimezone(timezone.utc)-observed).total_seconds() <= max_age_seconds:
        raise ValueError('project_registry_stale_or_future')
    rows = project_cache.get('rows')
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('project_registry_rows_invalid')
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if project_cache.get('revision') != digest:
        raise ValueError('project_registry_hash_invalid')
    output, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('project_registry_row_invalid')
        ident = row.get('project_id')
        if (not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', ident)
                or ident in seen or row.get('source_id') != 'project:biggy:' + ident):
            raise ValueError('project_registry_identity_invalid')
        seen.add(ident)
        name = short_text(row.get('project_name'), 240)
        counts = planner['explicit_project_links'].get(ident, dict.fromkeys(('open','waiting','done','archived'),0))
        if (not isinstance(counts, dict) or set(counts) != {'open','waiting','done','archived'}
                or any(type(v) is not int or v < 0 for v in counts.values())):
            raise ValueError('project_link_counts_invalid')
        output.append({'kind': 'fact', 'source_id': row['source_id'], 'project_id': ident,
                       'task_status_counts': dict(counts), 'linked_task_count': sum(counts.values()),
                       'text': f'{name}: {counts["open"]} open, {counts["waiting"]} waiting, {counts["done"]} done tasks explicitly linked. '
                               'Project production progress and accepted milestones are not qualified.'})
    unmatched = sorted(set(planner['explicit_project_links'])-seen)
    gaps = list(project_cache['gaps']) + list(planner['gaps'])
    if unmatched:
        gaps.append('planner_project_identity_unmatched')
    return {'schema': 'brief.current-project-task-coverage.v1', 'profile': 'biggy',
            'rows': output, 'complete': False, 'gaps': sorted(set(gaps + ['project_milestones_unqualified'])),
            'source_observed_at': observed.isoformat(), 'planner_observed_at': planner['source_observed_at'],
            'registry_revision': digest, 'planner_source_revision': planner['source_revision'],
            'linked_task_coverage_complete': project_cache['complete'] and planner['complete'] and not unmatched,
            'project_progress': 'unqualified', 'accepted_milestones': 'unqualified',
            'core_project_capability': 'not_qualified', 'worker_lifecycle_used': False}
