"""Pure supplied authoritative saved-state projection; no workers-as-progress."""
import hashlib
import json
from .pa_mail_announcements import instant, text


def project_coverage(projects, tasks, *, profile, observed_at, qualified):
    if qualified is not True or profile != 'biggy':
        raise ValueError('qualified Biggy saved-state binding required')
    if not isinstance(projects, list) or not isinstance(tasks, list) or len(projects) > 100 or len(tasks) > 200:
        raise ValueError('bounded supplied saved state required')
    observed = instant(observed_at).isoformat()
    rows, seen, gaps = [], set(), set()
    for project in projects:
        if not isinstance(project, dict):
            raise ValueError('project object required')
        if not project.get('profile'):
            gaps.add('project_profile_unqualified')
            continue
        if project['profile'] != profile:
            continue
        ident, name = text(project['project_id'], 128), text(project['name'])
        if ident in seen:
            raise ValueError('duplicate project identity')
        seen.add(ident)
        linked = [t for t in tasks if isinstance(t, dict) and t.get('review_project_id') == ident]
        counts = {status: 0 for status in ('open', 'waiting', 'done', 'archived')}
        task_ids = set()
        active_titles = []
        for task in linked:
            tid = text(task['id'], 128)
            if tid in task_ids or task.get('status') not in counts:
                raise ValueError('invalid or duplicate linked task')
            task_ids.add(tid)
            counts[task['status']] += 1
            title = task.get('title')
            if (task['status'] in ('open', 'waiting') and isinstance(title, str)
                    and title.strip() and len(title) <= 240 and not any(ord(c) < 32 for c in title)):
                active_titles.append(title.strip() + ' (' + task['status'] + ')')
        coverage = {'linked_task_count': len(linked), 'task_status_counts': counts,
                    'project_progress': 'unqualified', 'accepted_milestones': 'unqualified'}
        detail = (' Active linked work: ' + '; '.join(active_titles[:3]) + '.' if active_titles else '')
        status_detail = ', '.join(f'{counts[status]} {status}' for status in ('open', 'waiting', 'done'))
        rows.append({'kind': 'fact', 'source_id': 'project:' + profile + ':' + ident,
                     'text': f"Saved project: {name}. {len(linked)} explicitly linked Planner tasks ({status_detail}).{detail} Project progress and accepted milestones unqualified.",
                     'coverage': coverage})
    known = seen
    orphan_count = sum(isinstance(t, dict) and bool(t.get('review_project_id')) and t['review_project_id'] not in known for t in tasks)
    if orphan_count:
        gaps.add('planner_project_identity_unmatched')
    rows.sort(key=lambda r: r['source_id'])
    return {'schema': 'project-coverage-v1', 'observation_kind': 'source',
            'source_observed_at': observed, 'observation_scope': 'saved_state_read_not_project_change',
            'collection_success': True, 'complete': not gaps, 'gaps': sorted(gaps), 'rows': rows,
            'coverage': {'project_progress_complete': False, 'accepted_milestones_complete': False,
                         'worker_lifecycle_used': False, 'unlinked_task_count': sum(isinstance(t, dict) and not t.get('review_project_id') for t in tasks)},
            'revision': hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}
