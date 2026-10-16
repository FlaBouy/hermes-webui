"""Typed Core source for already-known inventory metadata; never executes tools.

No automatic registration, config/credential read, discovery, import of tools,
HTTP, process start, or model call. The existing Core owner must register this
contract and supply a profile-bound passive inventory callback. Untrusted source
strings are data. A retained Core disposition must verify before that callback.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

NAMESPACE = 'tool_catalog'
SCOPE = 'already_known_runtime_only'
MAX_AGE_SECONDS = 60
SECTIONS = ('mcp_servers', 'mcp_tools', 'apps', 'core_sources')
CORE_OPERATIONS = {'office_planner': ['list', 'detail'], 'workspace_task': ['list', 'detail'],
                   'daily_brief': ['current_refresh'], 'library_document': ['search', 'detail']}
CORE_LABELS = {'office_planner': 'Office Planner', 'workspace_task': 'Workspace tasks',
               'daily_brief': 'Daily Brief sources', 'library_document': 'Library documents'}
ID_RE = r'(?:mcp-server|mcp-tool|app|core-source)-[a-f0-9]{64}'
SHA_RE = r'[a-f0-9]{64}'
SELECTION_SCHEMA = {
    'oneOf': [
        {'type': 'object', 'additionalProperties': False,
         'properties': {'namespace': {'const': NAMESPACE}, 'operation': {'const': 'list'},
                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}},
         'required': ['namespace', 'operation']},
        {'type': 'object', 'additionalProperties': False,
         'properties': {'namespace': {'const': NAMESPACE}, 'operation': {'const': 'detail'},
                        'catalog_id': {'type': 'string', 'pattern': '^' + ID_RE + '$'},
                        'expected_revision': {'type': 'string', 'pattern': '^' + SHA_RE + '$'}},
         'required': ['namespace', 'operation', 'catalog_id', 'expected_revision']},
    ]}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(condition, code):
    if not condition:
        raise ValueError('tool_catalog_' + code)


def text(value, limit=160):
    require(isinstance(value, str) and 0 < len(value) <= limit
            and value == value.strip() and all(ord(c) >= 32 and ord(c) != 127 for c in value), 'text_invalid')
    return value


def validate_selection(value):
    require(isinstance(value, dict) and value.get('namespace') == NAMESPACE, 'selection_invalid')
    operation = value.get('operation')
    if operation == 'list':
        require(not set(value) - {'namespace', 'operation', 'limit'}, 'selection_invalid')
        limit = value.get('limit', 100)
        require(type(limit) is int and 1 <= limit <= 100, 'limit_invalid')
    elif operation == 'detail':
        require(set(value) == {'namespace', 'operation', 'catalog_id', 'expected_revision'}, 'selection_invalid')
        require(isinstance(value['catalog_id'], str) and re.fullmatch(ID_RE, value['catalog_id']), 'identity_invalid')
        require(isinstance(value['expected_revision'], str) and re.fullmatch(SHA_RE, value['expected_revision']), 'revision_invalid')
    else:
        raise ValueError('tool_catalog_operation_invalid')
    return copy.deepcopy(value)


@dataclass(frozen=True)
class CatalogBinding:
    profile: str
    session_id: str
    qualified: bool = False


def describe_capability(binding):
    require(isinstance(binding, CatalogBinding) and binding.qualified is True
            and isinstance(binding.profile, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', binding.profile)
            and isinstance(binding.session_id, str) and 0 < len(binding.session_id) <= 128, 'binding_unqualified')
    return {'namespace': NAMESPACE, 'profile': binding.profile, 'session_id': binding.session_id,
            'qualified': True, 'description': 'Read-only metadata from already-known app and MCP inventory',
            'operations': ['list', 'detail'], 'revision_field': 'record_revision',
            'provenance_fields': ['catalog_kind', 'inventory_scope', 'source_observed_at'],
            'catalog_kinds': ['mcp_server', 'mcp_tool', 'app', 'core_source'], 'max_age_seconds': MAX_AGE_SECONDS,
            'execution_supported': False, 'owner_approval_coverage': 'not_an_approval_queue'}


def trusted_core_projection(admitted_core_capabilities, *, profile, session_id):
    """Project an already-admitted server set, never catalog-payload assertions."""
    if admitted_core_capabilities is None:
        return []
    require(isinstance(admitted_core_capabilities, list) and len(admitted_core_capabilities) <= 5,
            'admitted_capabilities_invalid')
    rows, seen = [], set()
    for cap in admitted_core_capabilities:
        require(isinstance(cap, dict) and cap.get('qualified') is True
                and cap.get('profile') == profile and cap.get('session_id') == session_id,
                'admitted_capability_binding_invalid')
        namespace = cap.get('namespace')
        require(isinstance(namespace, str) and namespace in {*CORE_OPERATIONS, NAMESPACE}
                and namespace not in seen, 'admitted_namespace_invalid')
        seen.add(namespace)
        if namespace == NAMESPACE:
            continue
        require(cap.get('operations') == CORE_OPERATIONS[namespace], 'admitted_operations_invalid')
        rows.append({'namespace': namespace, 'profile': profile, 'session_id': session_id,
                     'qualified': True, 'operations': copy.deepcopy(cap['operations'])})
    return sorted(rows, key=lambda row: row['namespace'])


def _core_section(projection):
    return {'state': 'available' if projection else 'unavailable',
            'items': [{'namespace': cap['namespace'], 'name': CORE_LABELS[cap['namespace']],
                       'operations': copy.deepcopy(cap['operations'])} for cap in projection]}


def _read_selection(request, *, profile, session_id):
    require(isinstance(request, dict), 'request_invalid')
    identity = {'request_id', 'operation_id', 'namespace', 'profile', 'session_id', 'operation'}
    expected = identity | ({'limit'} if request.get('operation') == 'list' else {'catalog_id', 'expected_revision'})
    require(set(request) == expected, 'request_invalid')
    require(request.get('profile') == profile and request.get('session_id') == session_id, 'request_binding_invalid')
    for key in ('request_id', 'operation_id'):
        require(isinstance(request.get(key), str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request[key]), 'request_identity_invalid')
    return validate_selection({k: v for k, v in request.items()
                               if k not in {'profile', 'session_id', 'request_id', 'operation_id'}})


def _flag(row, key):
    value = row.get(key)
    require(type(value) is bool, 'inventory_flag_invalid')
    return value


def _parameter_rows(value):
    require(isinstance(value, list) and len(value) <= 64, 'parameter_shape_invalid')
    out = []
    seen = set()
    types = {'string', 'number', 'integer', 'object', 'array', 'boolean', 'null', 'unknown', 'union'}
    for row in value:
        require(isinstance(row, dict), 'parameter_shape_invalid')
        name = text(row.get('name'), 128)
        require(name not in seen, 'parameter_identity_duplicate')
        seen.add(name)
        kind = row.get('type')
        # Defaults, examples, values and descriptions never cross this boundary.
        out.append({'name': name, 'type': kind if kind in types else 'unknown', 'required': _flag(row, 'required')})
    return sorted(out, key=lambda row: row['name'])


def _public_item(section, raw, *, stale):
    require(isinstance(raw, dict), 'inventory_item_invalid')
    name = text(raw.get('name'))
    if section == 'core_sources':
        namespace = text(raw.get('namespace'), 64)
        require(namespace in {'office_planner', 'workspace_task', 'daily_brief', 'library_document'}, 'core_namespace_invalid')
        operations = raw.get('operations')
        require(operations == CORE_OPERATIONS[namespace] and name == CORE_LABELS[namespace], 'core_operations_invalid')
        kind, prefix, identity = 'core_source', 'core-source', [namespace]
        availability = 'declared'
        detail = {'namespace': namespace, 'enabled': True, 'operations': copy.deepcopy(operations),
                  'capability_coverage': ['declared_core_source_operations']}
    elif section == 'apps':
        native_id = text(raw.get('id'))
        enabled = _flag(raw, 'enabled')
        status = raw.get('status')
        require(status in {'enabled', 'disabled', 'invalid', 'unknown'}, 'app_status_invalid')
        kind, prefix, identity = 'app', 'app', [native_id]
        availability = 'installed' if enabled and status == 'enabled' else ('disabled' if not enabled else 'unknown')
        detail = {'installed_id': native_id, 'enabled': enabled, 'known_status': status,
                  'capability_coverage': ['installed_extension_metadata']}
    else:
        enabled, active = _flag(raw, 'enabled'), _flag(raw, 'active')
        status = raw.get('status')
        require(status in {'active', 'configured', 'disabled', 'invalid_config', 'unknown'}, 'mcp_status_invalid')
        require(not active or (enabled and status == 'active'), 'mcp_status_inconsistent')
        require(enabled or status in {'disabled', 'invalid_config'}, 'mcp_status_inconsistent')
        availability = ('disabled' if not enabled else 'last_known_active' if active else
                        'invalid' if status == 'invalid_config' else 'configured' if status == 'configured' else 'unknown')
        detail = {'enabled': enabled, 'last_known_active': active, 'known_status': status}
        if section == 'mcp_servers':
            kind, prefix, identity = 'mcp_server', 'mcp-server', [name]
            transport = raw.get('transport')
            require(transport in {'http', 'stdio', 'invalid'}, 'transport_invalid')
            detail.update(transport=transport, capability_coverage=['configured_server_metadata'])
        else:
            kind, prefix = 'mcp_tool', 'mcp-tool'
            server = text(raw.get('server'))
            identity = [server, name]
            detail.update(server_id='mcp-server-' + digest([server]),
                          parameters=_parameter_rows(raw.get('schema_summary', [])),
                          capability_coverage=['already_known_tool_parameter_types'])
    ident = prefix + '-' + digest(identity)
    row = {'id': ident, 'name': name, 'catalog_kind': kind,
           'availability': 'stale' if stale else availability,
           'execution_supported': False, **detail}
    # No URL, headers, environment, command, args, credentials or arbitrary extras.
    row['record_revision'] = digest(row)
    return row


def snapshot_from_existing_metadata(*, profile, session_id, observed_at, servers_payload=None,
                                    tools_payload=None, extensions_payload=None, core_capabilities=None):
    """Project existing server-produced payloads only; never obtain them here.

    Missing payload is unavailable, not a successful empty list. Source caller
    owns profile binding and capture clock. Gallery registry is not installed
    app inventory. No config/URL/command/env/default/value/description is retained.
    """
    sections = {}
    if servers_payload is None:
        sections['mcp_servers'] = {'state': 'unavailable', 'items': []}
    else:
        require(isinstance(servers_payload, dict) and isinstance(servers_payload.get('servers'), list), 'servers_payload_invalid')
        sections['mcp_servers'] = {'state': 'available', 'items': [
            {k: row.get(k) for k in ('name', 'transport', 'enabled', 'active', 'status')}
            for row in servers_payload['servers'] if isinstance(row, dict)]}
        require(len(sections['mcp_servers']['items']) == len(servers_payload['servers']), 'servers_payload_invalid')
    if tools_payload is None:
        sections['mcp_tools'] = {'state': 'unavailable', 'items': []}
    else:
        require(isinstance(tools_payload, dict) and isinstance(tools_payload.get('tools'), list)
                and tools_payload.get('inventory_scope') == SCOPE, 'tools_payload_invalid')
        sections['mcp_tools'] = {'state': 'partial' if tools_payload.get('unavailable_servers') else 'available', 'items': [
            {k: row.get(k, [] if k == 'schema_summary' else None) for k in
             ('name', 'server', 'enabled', 'active', 'status', 'schema_summary')}
            for row in tools_payload['tools'] if isinstance(row, dict)]}
        require(len(sections['mcp_tools']['items']) == len(tools_payload['tools']), 'tools_payload_invalid')
        for row in sections['mcp_tools']['items']:
            row['schema_summary'] = _parameter_rows(row['schema_summary'])
    if extensions_payload is None:
        sections['apps'] = {'state': 'unavailable', 'items': []}
    else:
        require(isinstance(extensions_payload, dict) and isinstance(extensions_payload.get('extensions'), list), 'apps_payload_invalid')
        items = []
        for row in extensions_payload['extensions']:
            require(isinstance(row, dict) and row.get('status') in {'enabled', 'disabled', 'invalid', 'unknown'}, 'apps_payload_invalid')
            items.append({'id': row.get('id'), 'name': row.get('name'), 'status': row['status'], 'enabled': row['status'] == 'enabled'})
        sections['apps'] = {'state': 'available', 'items': items}
    if core_capabilities is None:
        sections['core_sources'] = {'state': 'unavailable', 'items': []}
    else:
        projection = trusted_core_projection(core_capabilities, profile=profile, session_id=session_id)
        sections['core_sources'] = _core_section(projection)
    return {'profile': profile, 'session_id': session_id, 'observed_at': observed_at, 'inventory_scope': SCOPE, 'sections': sections}


class ToolArmorySource:
    """A passive typed source, not a registry, router, connection or executor."""
    def __init__(self, binding, *, inventory_provider: Callable, admitted_core_capabilities, clock=None):
        self.binding = binding
        self.capability = describe_capability(binding)
        require(callable(inventory_provider), 'provider_missing')
        self._provider = inventory_provider
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._admitted_projection = trusted_core_projection(admitted_core_capabilities,
            profile=binding.profile, session_id=binding.session_id)

    def read(self, request, *, verify_disposition):
        selection = _read_selection(request, profile=self.binding.profile, session_id=self.binding.session_id)
        require(callable(verify_disposition) and verify_disposition(copy.deepcopy(request)) is True,
                'retained_disposition_unverified')
        # This is deliberately the first provider access; constructor/selection do no I/O.
        try:
            snapshot = self._provider()
        except Exception:
            raise ValueError('tool_catalog_inventory_unavailable') from None
        require(isinstance(snapshot, dict) and snapshot.get('profile') == self.binding.profile
                and snapshot.get('session_id') == self.binding.session_id
                and snapshot.get('inventory_scope') == SCOPE, 'snapshot_binding_invalid')
        observed = snapshot.get('observed_at')
        try:
            observed = datetime.fromisoformat(observed.replace('Z', '+00:00'))
        except (AttributeError, TypeError, ValueError):
            raise ValueError('tool_catalog_clock_unqualified') from None
        now = self._clock()
        require(isinstance(now, datetime) and now.utcoffset() is not None and observed.utcoffset() is not None,
                'clock_unqualified')
        age = (now - observed).total_seconds()
        require(age >= -5, 'clock_future')
        stale = age > MAX_AGE_SECONDS
        sections = snapshot.get('sections')
        require(isinstance(sections, dict) and set(sections) == set(SECTIONS), 'sections_invalid')
        require(sections['core_sources'] == _core_section(self._admitted_projection), 'snapshot_core_coverage_unadmitted')
        rows, gaps, coverage = [], [], []
        for section in SECTIONS:
            data = sections[section]
            require(isinstance(data, dict) and data.get('state') in {'available', 'partial', 'unavailable'}
                    and isinstance(data.get('items'), list) and len(data['items']) <= 1000, 'section_invalid')
            state = data['state']
            require(state != 'unavailable' or not data['items'], 'unavailable_items_invalid')
            coverage.append({'section': section, 'state': state, 'item_count': len(data['items'])})
            if state != 'available':
                gaps.append(section + ':' + state)
            rows.extend(_public_item(section, row, stale=stale) for row in data['items'])
        require(len({row['id'] for row in rows}) == len(rows), 'identity_duplicate')
        rows.sort(key=lambda row: row['id'])
        if stale:
            gaps.append('inventory_stale')
        if selection['operation'] == 'detail':
            found = [row for row in rows if row['id'] == selection['catalog_id']]
            require(bool(found), 'item_not_found')
            require(found[0]['record_revision'] == selection['expected_revision'], 'revision_conflict')
            rows = found
        else:
            limit = selection.get('limit', 100)
            if len(rows) > limit:
                gaps.append('row_limit')
            rows = rows[:limit]
        state = ('unavailable' if all(c['state'] == 'unavailable' for c in coverage) else
                 'stale' if stale else 'partial' if gaps else 'available')
        packet = {'schema': 'core.tool-catalog-read.v1', 'namespace': NAMESPACE,
                'profile': self.binding.profile, 'session_id': self.binding.session_id,
                'request_id': request['request_id'], 'operation_id': request['operation_id'],
                'source_observed_at': observed.astimezone(timezone.utc).isoformat(),
                'source_revision': digest(rows), 'complete': not gaps, 'rows': rows, 'gaps': gaps,
                'availability': state, 'coverage': coverage, 'inventory_scope': SCOPE,
                'freshness': {'state': 'stale' if stale else 'current', 'max_age_seconds': MAX_AGE_SECONDS},
                'execution_supported': False, 'owner_approval_coverage': 'not_an_approval_queue',
                'core_capabilities_hash': digest(self._admitted_projection)}
        require(len(canonical(packet).encode('utf-8')) <= 2 * 1024 * 1024, 'packet_size_exceeded')
        return packet


def validate_catalog_capability(capability):
    require(isinstance(capability, dict), 'capability_invalid')
    require(capability.get('qualified') is True and capability.get('execution_supported') is False
            and type(capability.get('max_age_seconds')) is int, 'capability_invalid')
    expected = describe_capability(CatalogBinding(capability.get('profile'), capability.get('session_id'), True))
    require(capability == expected, 'capability_invalid')
    return copy.deepcopy(capability)


def validate_catalog_packet(packet, *, capability, request, admitted_core_capabilities):
    """Pure validation seam for the existing Core owner; not a new dispatcher."""
    cap = validate_catalog_capability(capability)
    require(len(canonical(packet).encode('utf-8')) <= 2 * 1024 * 1024, 'packet_size_exceeded')
    selection = _read_selection(request, profile=cap['profile'], session_id=cap['session_id'])
    projection = trusted_core_projection(admitted_core_capabilities, profile=cap['profile'], session_id=cap['session_id'])
    keys = {'schema', 'namespace', 'profile', 'session_id', 'request_id', 'operation_id',
            'source_observed_at', 'source_revision', 'complete', 'rows', 'gaps', 'availability',
            'coverage', 'inventory_scope', 'freshness', 'execution_supported', 'owner_approval_coverage', 'core_capabilities_hash'}
    require(isinstance(packet, dict) and set(packet) == keys
            and packet['schema'] == 'core.tool-catalog-read.v1', 'packet_shape_invalid')
    require(packet['core_capabilities_hash'] == digest(projection), 'packet_admitted_capabilities_hash_invalid')
    for key in ('namespace', 'profile', 'session_id'):
        require(packet[key] == cap[key] == request.get(key), 'packet_binding_invalid')
    for key in ('request_id', 'operation_id'):
        require(packet[key] == request.get(key), 'packet_binding_invalid')
    require(packet['inventory_scope'] == SCOPE and packet['execution_supported'] is False
            and packet['owner_approval_coverage'] == 'not_an_approval_queue', 'packet_scope_invalid')
    rows = packet['rows']
    require(isinstance(rows, list) and len(rows) <= 100 and digest(rows) == packet['source_revision'], 'packet_revision_invalid')
    seen = set()
    base = {'id', 'name', 'catalog_kind', 'availability', 'execution_supported', 'record_revision', 'enabled', 'capability_coverage'}
    extras = {'app': {'installed_id', 'known_status'},
              'mcp_server': {'last_known_active', 'known_status', 'transport'},
              'mcp_tool': {'last_known_active', 'known_status', 'server_id', 'parameters'},
              'core_source': {'namespace', 'operations'}}
    for row in rows:
        require(isinstance(row, dict) and row.get('catalog_kind') in extras
                and set(row) == base | extras[row['catalog_kind']], 'packet_item_shape_invalid')
        require(isinstance(row['id'], str) and re.fullmatch(ID_RE, row['id']) and row['id'] not in seen,
                'packet_identity_invalid')
        require(row['id'].startswith({'app': 'app-', 'core_source': 'core-source-', 'mcp_server': 'mcp-server-',
                                     'mcp_tool': 'mcp-tool-'}[row['catalog_kind']]), 'packet_identity_kind_invalid')
        seen.add(row['id'])
        require(row['execution_supported'] is False and type(row['enabled']) is bool, 'packet_execution_invalid')
        require(row['availability'] in {'installed', 'declared', 'disabled', 'unknown', 'last_known_active', 'invalid', 'configured', 'stale'},
                'packet_availability_invalid')
        expected_coverage = {'app': ['installed_extension_metadata'], 'mcp_server': ['configured_server_metadata'],
                             'mcp_tool': ['already_known_tool_parameter_types'], 'core_source': ['declared_core_source_operations']}
        require(row['capability_coverage'] == expected_coverage[row['catalog_kind']], 'packet_coverage_invalid')
        if row['catalog_kind'] == 'app':
            text(row['installed_id'])
            require(row['known_status'] in {'enabled', 'disabled', 'invalid', 'unknown'}, 'packet_app_invalid')
        if row['catalog_kind'] in {'mcp_server', 'mcp_tool'}:
            require(type(row['last_known_active']) is bool
                    and row['known_status'] in {'active', 'configured', 'disabled', 'invalid_config', 'unknown'},
                    'packet_mcp_invalid')
        if row['catalog_kind'] == 'mcp_server':
            require(row['transport'] in {'http', 'stdio', 'invalid'}, 'packet_transport_invalid')
        if row['catalog_kind'] == 'mcp_tool':
            require(isinstance(row['server_id'], str) and re.fullmatch(r'mcp-server-[a-f0-9]{64}', row['server_id'])
                    and _parameter_rows(row['parameters']) == row['parameters'], 'packet_parameters_invalid')
        if row['catalog_kind'] == 'core_source':
            require(_public_item('core_sources', row, stale=row['availability'] == 'stale') == row,
                    'packet_core_source_invalid')
        text(row['name'])
        require(row['record_revision'] == digest({k: v for k, v in row.items() if k != 'record_revision'}),
                'packet_item_revision_invalid')
    require(isinstance(packet['gaps'], list) and len(packet['gaps']) <= 6
            and all(gap in {*(s + ':' + v for s in SECTIONS for v in ('partial', 'unavailable')),
                           'row_limit', 'inventory_stale'} for gap in packet['gaps'])
            and type(packet['complete']) is bool and packet['complete'] == (not packet['gaps']), 'packet_completeness_invalid')
    require(isinstance(packet['freshness'], dict)
            and type(packet['freshness'].get('max_age_seconds')) is int
            and packet['availability'] in {'available', 'partial', 'unavailable', 'stale'}
            and packet['freshness'] in ({'state': 'current', 'max_age_seconds': MAX_AGE_SECONDS},
                                       {'state': 'stale', 'max_age_seconds': MAX_AGE_SECONDS}), 'packet_availability_invalid')
    require(isinstance(packet['coverage'], list) and len(packet['coverage']) == len(SECTIONS)
            and [c.get('section') for c in packet['coverage'] if isinstance(c, dict)] == list(SECTIONS), 'packet_coverage_invalid')
    for coverage in packet['coverage']:
        require(set(coverage) == {'section', 'state', 'item_count'}
                and coverage['state'] in {'available', 'partial', 'unavailable'}
                and type(coverage['item_count']) is int and 0 <= coverage['item_count'] <= 1000,
                'packet_coverage_invalid')
        require(coverage['state'] != 'unavailable' or coverage['item_count'] == 0, 'packet_coverage_invalid')
    stale = packet['freshness']['state'] == 'stale'
    require(not stale or all(row['availability'] == 'stale' for row in rows), 'packet_freshness_invalid')
    core_coverage = next(c for c in packet['coverage'] if c['section'] == 'core_sources')
    require(core_coverage == {'section': 'core_sources', 'state': 'available' if projection else 'unavailable',
                              'item_count': len(projection)}, 'packet_core_coverage_unadmitted')
    expected_core = sorted((_public_item('core_sources', row, stale=stale)
                            for row in _core_section(projection)['items']), key=lambda row: row['id'])
    actual_core = [row for row in rows if row['catalog_kind'] == 'core_source']
    require([row['id'] for row in rows] == sorted(row['id'] for row in rows), 'packet_order_invalid')
    counts = {c['section']: c['item_count'] for c in packet['coverage']}
    if selection['operation'] == 'list':
        limit, total = selection['limit'], sum(counts.values())
        require(len(rows) == min(limit, total) and ('row_limit' in packet['gaps']) == (total > limit),
                'packet_limit_coverage_invalid')
        remaining = limit
        for section, kind in [('apps', 'app'), ('core_sources', 'core_source'),
                              ('mcp_servers', 'mcp_server'), ('mcp_tools', 'mcp_tool')]:
            expected_count = min(remaining, counts[section])
            require(sum(row['catalog_kind'] == kind for row in rows) == expected_count,
                    'packet_kind_coverage_invalid')
            remaining -= expected_count
        expected_core = expected_core[:max(0, limit - counts['apps'])]
    else:
        if selection['catalog_id'].startswith('core-source-'):
            expected_core = [row for row in expected_core if row['id'] == selection['catalog_id']]
            require(len(expected_core) == 1, 'packet_core_selection_unadmitted')
        else:
            expected_core = []
        if len(rows) == 1:
            section = {'app': 'apps', 'core_source': 'core_sources', 'mcp_server': 'mcp_servers', 'mcp_tool': 'mcp_tools'}[rows[0]['catalog_kind']]
            require(counts[section] >= 1, 'packet_detail_coverage_invalid')
    require(actual_core == expected_core, 'packet_core_rows_unadmitted')
    require(stale == ('inventory_stale' in packet['gaps']), 'packet_freshness_invalid')
    expected_gaps = [c['section'] + ':' + c['state'] for c in packet['coverage'] if c['state'] != 'available']
    if stale:
        expected_gaps.append('inventory_stale')
    if 'row_limit' in packet['gaps']:
        expected_gaps.append('row_limit')
    require(packet['gaps'] == expected_gaps, 'packet_coverage_invalid')
    expected_state = ('unavailable' if all(c['state'] == 'unavailable' for c in packet['coverage']) else
                      'stale' if stale else 'partial' if expected_gaps else 'available')
    require(packet['availability'] == expected_state, 'packet_availability_invalid')
    try:
        require(isinstance(packet['source_observed_at'], str) and re.fullmatch(
            r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})',
            packet['source_observed_at']), 'packet_clock_invalid')
        stamp = datetime.fromisoformat(packet['source_observed_at'])
        require(stamp.utcoffset() is not None, 'packet_clock_invalid')
    except (TypeError, ValueError):
        raise ValueError('tool_catalog_packet_clock_invalid') from None
    if request.get('operation') == 'detail':
        require(len(rows) == 1 and rows[0]['id'] == request.get('catalog_id')
                and rows[0]['record_revision'] == request.get('expected_revision'), 'packet_detail_invalid')
    return copy.deepcopy(packet)
