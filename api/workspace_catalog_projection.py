"""Bounded task-list evidence with lossless selected fields and explicit paging."""
import copy
import json
import re

FIELDS = ('id', 'title', 'status', 'revision')


def project_catalog(result):
    if not isinstance(result, dict):
        raise ValueError('workspace_catalog_shape')
    binding = result.get('binding')
    page = result.get('pagination')
    if (not isinstance(binding, str) or not re.fullmatch('workspace:[a-f0-9]{32}', binding)
            or not isinstance(page, dict) or not isinstance(result.get('tasks'), list)
            or not isinstance(result.get('projects'), list)):
        raise ValueError('workspace_catalog_shape')
    offset, limit = page.get('offset'), page.get('limit')
    if (type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200
            or any(type(page.get(k)) is not int or page[k] < 0 for k in ('task_total', 'project_total'))):
        raise ValueError('workspace_catalog_pagination')
    next_offset = page.get('next_offset')
    if next_offset is not None and (type(next_offset) is not int or next_offset <= offset):
        raise ValueError('workspace_catalog_pagination')
    for key, total_key in [('tasks', 'task_total'), ('projects', 'project_total')]:
        if len(result[key]) != min(limit, max(0, page[total_key] - offset)):
            raise ValueError('workspace_catalog_page_incomplete')
    expected_next = offset + limit if max(page['task_total'], page['project_total']) > offset + limit else None
    if next_offset != expected_next:
        raise ValueError('workspace_catalog_pagination_gap')
    out = {'projection_scope': 'workspace_task_and_project_identity_title_status_revision', 'all_fields_included': False, 'binding': binding, 'authority': 'workspace', 'tasks': [], 'projects': [],
           'selected_fields': {'tasks': list(FIELDS), 'projects': ['id', 'name', 'status', 'revision']},
           'pagination': copy.deepcopy(page), 'source_complete': offset == 0 and next_offset is None,
           'office': {'included': False, 'reason': 'separate Office namespace; use its source read'}}
    # Apply one shared prefix length to both source arrays so the existing offset
    # contract resumes exactly at the first unrepresented row in either array.
    kept = 0
    seen = set()
    for index in range(max(len(result['tasks']), len(result['projects']))):
        additions = []
        for key, namespace, label in [('tasks', 'workspace_task', 'title'), ('projects', 'workspace_project', 'name')]:
            if index >= len(result[key]):
                continue
            item = result[key][index]
            row, ref = item.get('record'), item.get('ref')
            if not isinstance(row, dict) or not isinstance(ref, dict):
                raise ValueError('workspace_catalog_row')
            ident, revision = row.get('id'), row.get('revision')
            if (not isinstance(ident, str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}', ident)
                    or (namespace, ident) in seen or type(revision) is not int or not 1 <= revision <= 9007199254740991
                    or not isinstance(row.get(label), str) or not row[label] or len(row[label]) > 240
                    or row.get('status') not in {'open','waiting','done','archived','active','paused'}
                    or ref != {'namespace': namespace, 'account_id': binding, 'id': ident, 'observed_revision': 'revision:' + str(revision)}):
                raise ValueError('workspace_catalog_row')
            seen.add((namespace, ident))
            compact = {k: row[k] for k in ('id', label, 'status', 'revision')}
            out[key].append(compact); additions.append(key)
        if len(json.dumps(out, ensure_ascii=False).encode()) > 11000:
            for key in additions:
                out[key].pop()
            out['pagination']['next_offset'] = offset + kept
            out['source_complete'] = False
            out['projection_page_limited'] = True
            break
        kept += 1
    if out.get('projection_page_limited') and not kept:
        raise ValueError('workspace_catalog_row_exceeds_page')
    out['next_call'] = ({'tool': 'pa_workspace_catalog', 'access': 'read',
                         'arguments': {'limit': limit, 'offset': out['pagination']['next_offset']}}
                        if out['pagination']['next_offset'] is not None else None)
    return out


def catalog_reply(projected, objective):
    data = projected.get('result') if isinstance(projected, dict) else None
    if not isinstance(data, dict) or 'selected_fields' not in data:
        return None
    # Presentation filtering only; never changes the admitted source request.
    open_only = bool(re.fullmatch(r'\s*(?:list|show)(?: me)?(?: my| the)? open workspace tasks[.!?]?\s*', str(objective), re.I))
    rows = [r for r in data['tasks'] if not open_only or r['status'] == 'open']
    label = 'open Workspace tasks' if open_only else 'Workspace tasks'
    text = ('Your ' if data['source_complete'] else 'This page of ') + label + ':\n'
    text += '\n'.join('- ' + r['title'].replace('\n', ' ') + ('' if open_only else ' (' + r['status'] + ')') for r in rows) or 'None on this page.'
    if not data['source_complete']:
        text += '\nThis is a partial source view.'
        if data['next_call']:
            text += ' More rows are available at offset ' + str(data['next_call']['arguments']['offset']) + '.'
    return text
