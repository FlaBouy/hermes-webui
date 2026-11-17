"""Bound metadata reads from the existing Hermes rail sources."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from api.core_source_contract import canonical_hash

_SOURCES = {
    'scheduled_jobs': ('Scheduled jobs', '/api/crons', r'scheduled jobs?|cron(?: jobs?|s)?|tasks rail'),
    'skills': ('Skills', '/api/skills', r'skills(?: rail)?'),
    'spaces': ('Spaces', '/api/workspaces', r'spaces|(?:available|current) workspaces?|workspaces? rail'),
    'profiles': ('Agent profiles', '/api/profiles', r'profiles(?: names?| rail)?|agent profile(?: names?| rail)|profile names?'),
}
_MAX_ROWS = 60
_EFFECT = r'create|run|edit|delete|switch|change|update|pause|resume|install|execute'


def schema():
    return {'type': 'array', 'minItems': 1, 'maxItems': len(_SOURCES), 'uniqueItems': True,
            'items': {'type': 'string', 'enum': list(_SOURCES)}}


def validate_selection(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= len(_SOURCES)
            or any(not isinstance(item, str) or item not in _SOURCES for item in value)
            or len(set(value)) != len(value)):
        raise ValueError('rail_read_selection_invalid')
    return [item for item in _SOURCES if item in value]


def requested_sources(owner_text):
    from api.paperclip_coordination import explicit_action, unquoted

    text = unquoted(owner_text)
    if explicit_action(text):
        return []
    # Mentioning a source in a hypothetical, exclusion or effect clause is
    # insufficient. A separate explicit read clause may coexist with "do not".
    allowed = set()
    for clause in re.split(r'[.!?;\n]+', text):
        clause = re.split(
            r',\s*(?:not|rather than)\b|\b(?:except|without|instead of)\b|'
            rf"(?:,|\band\b|\bthen\b)\s*(?:do not|don't|never|{_EFFECT})\b",
            clause, maxsplit=1, flags=re.I)[0]
        if re.search(r"\b(?:do not|don't|never|hypothetical(?:ly)?|suppose|pretend|if|ignore)\b", clause, re.I):
            continue
        read = re.search(r'\b(?:list|read|show|check|inspect|report|look up|which|what are|what is)\b',
                         clause, re.I)
        if not read or re.search(rf'\b(?:{_EFFECT})\b', clause[:read.end()], re.I):
            continue
        for source, (_, _, pattern) in _SOURCES.items():
            target = clause[read.end():]
            if source == 'profiles' and re.search(r'\bpaperclip\b', target, re.I):
                continue
            if re.search(r'\b(?:' + pattern + r')\b', target, re.I):
                allowed.add(source)
    return [source for source in _SOURCES if source in allowed]


def _scope(session):
    from api.profiles import get_active_hermes_home, get_active_profile_name, get_hermes_home_for_profile

    if session.profile != 'biggy' or get_active_profile_name() != 'biggy':
        raise ValueError('rail_read_profile_mismatch')
    home = get_active_hermes_home().resolve(strict=True)
    if home != get_hermes_home_for_profile('biggy').resolve(strict=True):
        raise ValueError('rail_read_home_mismatch')
    return (session.session_id, session.workspace, getattr(session, '_home_generation', 0), home)


def bind(handler, session, owner_text):
    """Only the existing authenticated ordinary Biggy request may grant this read."""
    from api.models import get_session
    from api.paperclip_attention_notifications import account_scope

    allowed = requested_sources(owner_text)
    principal = account_scope(handler) if allowed and handler is not None else None
    if not principal:
        return None
    scope = _scope(session)

    def assert_scope():
        if (account_scope(handler) != principal or _scope(get_session(scope[0])) != scope
                or _scope(session) != scope):
            raise ValueError('rail_read_scope_changed')

    def finish(primary, binding, admission, native_receipt, selection):
        assert_scope()
        return execute(primary, binding, admission, native_receipt, selection, allowed,
                       workspace=scope[1], home=scope[3], assert_scope=assert_scope)

    return (
        'Current authenticated owner explicitly requests these Hermes rail metadata reads: '
        + ', '.join(allowed)
        + '. Select exactly those source names as the rail_read array; use allowed_read_tools:[], '
        'delivery_presentation:text_only, structured_intent.needs_evidence:true, write_requested:false. '
        'Copy the original user request verbatim. Wait for the local source result. '
        'Do not select Paperclip, Office Planner or a tool catalog as a substitute. '
        'If this resumed tool schema lacks rail_read, emit the full validated plan JSON '
        'on a separate line immediately before AGENT_TURN.',
        finish,
    )


def _text(value, *, maximum=160, blank=False):
    if not isinstance(value, str):
        raise ValueError('rail_read_source_shape')
    value = ' '.join(value.split())
    if not value and not blank:
        raise ValueError('rail_read_source_shape')
    return value[:maximum]


def _metadata(source, *, workspace, home):
    from api import profiles, routes
    from api.workspace import load_workspaces

    current = None
    if source == 'scheduled_jobs':
        rows, _ = routes._cron_jobs_cross_profile('biggy', metadata_only=True)
        items = [{'name': _text(row['name']),
                  'enabled': row.get('enabled', True),
                  'state': _text(row.get('state') or 'unknown', maximum=40)}
                 for row in rows]
        if any(item['enabled'] is not None and type(item['enabled']) is not bool for item in items):
            raise ValueError('rail_read_source_shape')
    elif source == 'skills':
        from hermes_constants import set_hermes_home_override, reset_hermes_home_override

        token = set_hermes_home_override(home)
        try:
            rows = routes._skills_list_from_dir(home / 'skills', metadata_only=True)['skills']
        finally:
            reset_hermes_home_override(token)
        items = [{'name': _text(row['name'], maximum=64),
                  'description': _text(row['description'], maximum=240, blank=True)}
                 for row in rows]
    elif source == 'spaces':
        rows = load_workspaces(read_only=True)
        workspace_path = Path(workspace)
        matching = [row for row in rows if Path(row['path']) == workspace_path]
        if len(matching) > 1:
            raise ValueError('rail_read_workspace_ambiguous')
        current = {'listed': bool(matching), 'name': _text(matching[0]['name']) if matching else None}
        items = [{'name': _text(row['name']), 'current': Path(row['path']) == workspace_path}
                 for row in rows]
    elif source == 'profiles':
        rows = profiles.list_profiles_api(names_only=True)
        if not any(row.get('name') == 'biggy' and row.get('is_active') is True for row in rows):
            raise ValueError('rail_read_profile_inventory_unconfirmed')
        items = [{'name': _text(row['name'])} for row in rows
                 if row.get('visible') is not False or row.get('name') == 'biggy']
    else:
        raise ValueError('rail_read_selection_invalid')
    observed = {'source': _SOURCES[source][1], 'count': len(items),
                'items': items[:_MAX_ROWS], 'truncated': len(items) > _MAX_ROWS}
    if current is not None:
        observed['current'] = current
    return observed


def _literal(text):
    return re.sub(r'([\\`*_{}\[\]()<>#!|~])', r'\\\1', text)


def _answer(observations):
    sections = []
    for source, data in observations.items():
        lines = [f"**{_SOURCES[source][0]}** · `{data['source']}` · {data['count']}"]
        if 'current' in data:
            name = data['current']['name']
            lines.append(f"Current workspace: {_literal(name) if name else 'outside the named Spaces list'}.")
        for item in data['items']:
            label = _literal(item['name'])
            if source == 'scheduled_jobs':
                enabled = {True: 'enabled', False: 'disabled', None: 'enabled state unknown'}[item['enabled']]
                label += f" · {enabled} · {_literal(item['state'])}"
            elif item.get('description'):
                label += ' · ' + _literal(item['description'])
            lines.append('- ' + label)
        if not data['items']:
            lines.append('No rows returned.')
        if data['truncated']:
            lines.append(f"Showing the first {len(data['items'])} entries.")
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)


def execute(primary, binding, admission, native_receipt, selection, allowed, *, workspace, home, assert_scope):
    """Consume the exact admitted native plan once before reading any source."""
    from api.biggy_gpt import _state_dir_path, begin_governed_handoff, consume_governed_handoff, _save

    if validate_selection(selection) != allowed or binding.get('module_context') is not None:
        raise ValueError('rail_read_selection_scope_mismatch')
    request_id = binding['request_id']
    scope = 'biggy:' + binding['session_id']
    root = _state_dir_path(None)
    key = hashlib.sha256((scope + ':' + request_id).encode()).hexdigest()
    area = root / 'rail-reads'
    area.mkdir(mode=0o700, exist_ok=True)
    receipt_path = area / (key + '.json')
    identity = {'schema': 'biggy.native_rail_read.v1', 'request_id': request_id,
                'session_id': binding['session_id'], 'profile': 'biggy',
                'core_operation_id': admission['operation_id'],
                'core_admission_sha256': canonical_hash(admission),
                'native_output_receipt': native_receipt,
                'workspace_scope_sha256': hashlib.sha256(workspace.encode()).hexdigest(),
                'selection': selection}
    if receipt_path.is_file():
        import json
        receipt = json.loads(receipt_path.read_text())
        if any(receipt.get(key) != value for key, value in identity.items()):
            raise ValueError('rail_read_receipt_binding_mismatch')
        if canonical_hash(receipt['observations']) != receipt['observations_sha256']:
            raise ValueError('rail_read_receipt_digest_mismatch')
    else:
        begin_governed_handoff(request_id, conversation_scope=scope, state_dir=root)
        if not consume_governed_handoff(request_id, conversation_scope=scope, state_dir=root):
            raise ValueError('rail_read_original_result_unconfirmed')
        observations = {}
        for source in selection:
            assert_scope()
            observations[source] = _metadata(source, workspace=workspace, home=home)
        receipt = {**identity, 'observed_at': datetime.now(timezone.utc).isoformat(),
                   'status': 'observed', 'observations': observations,
                   'observations_sha256': canonical_hash(observations)}
        _save(receipt_path, receipt)
    assert_scope()
    return {**primary, 'reply': _answer(receipt['observations']), 'agent_handoff': False,
            'execution_backend': 'hermes_native_rail', 'rail_read_receipt': receipt}
