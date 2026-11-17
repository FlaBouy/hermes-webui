"""Data-only capabilities and exact canonical bytes for existing Core source phases."""
from __future__ import annotations

import copy
import hashlib
import json
import re

from api.core_record_sources import RecordSourceBinding
from api.tool_armory import SELECTION_SCHEMA as CATALOG_RECORD_READ_SCHEMA


def canonical_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def canonical_hash(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def describe_record_sources(bindings, *, profile, session_id):
    descriptions = {
        'office_planner': ('Existing profile-local Office Planner records', 'version', ['source','created','updated']),
        'biggy_notes': ('First-party Biggy Notes shared with Planner', 'version', ['source','created','updated']),
        'workspace_task': ('Existing captured Workspace tasks', 'revision', ['provenance','source_key','created_at','updated_at']),
    }
    out=[];seen=set()
    for binding in bindings:
        if (not isinstance(binding, RecordSourceBinding) or binding.qualified is not True
                or binding.profile != profile or binding.session_id != session_id
                or binding.namespace not in descriptions or binding.namespace in seen):
            raise ValueError('source_capability_binding_invalid')
        seen.add(binding.namespace)
        description,revision,provenance=descriptions[binding.namespace]
        out.append({'namespace':binding.namespace,'profile':profile,'session_id':session_id,
                    'qualified':True,'description':description,'operations':(['list','detail','create','update','delete','restore'] if binding.namespace=='biggy_notes' else ['list','detail']),
                    'revision_field':revision,'provenance_fields':provenance,
                    'owner_approval_coverage':'not_an_approval_queue'})
    return sorted(out,key=lambda row:row['namespace'])


RECORD_READ_SCHEMA = {
    'type':'object','additionalProperties':False,
    'properties':{
        'namespace':{'type':'string','enum':['office_planner','workspace_task','biggy_notes']},
        'record_id':{'type':'string','pattern':'^[A-Za-z0-9_-]{1,128}$'},
        'expected_revision':{'type':'integer','minimum':1,'maximum':9007199254740991},
        'limit':{'type':'integer','minimum':1,'maximum':100},
        'status':{'type':'string','minLength':1,'maxLength':40}},
    'required':['namespace']}


TASK_RECORD_READ_SCHEMA = copy.deepcopy(RECORD_READ_SCHEMA)
BRIEF_RECORD_READ_SCHEMA = {'type':'object','additionalProperties':False,
    'properties':{'namespace':{'const':'daily_brief'},
                  'request_id':{'type':'string','format':'uuid'},
                  'refresh_id':{'type':'string','format':'uuid'},
                  'local_date':{'type':'string','format':'date'}},
    'required':['namespace','request_id','refresh_id','local_date']}
TASK_SOURCES_READ_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {'sources': {'type': 'array', 'minItems': 2, 'maxItems': 2,
                               'items': TASK_RECORD_READ_SCHEMA}},
    'required': ['sources']}
from api.original_v8_directory import SELECTION_SCHEMA as REA_RECORD_READ_SCHEMA

from api.core_original_registry import REGISTRY_RECORD_READ_SCHEMA

from api.profile_lesson_source import selection_schema as _lesson_schema
from api.core_retained_source import selection_schema as _retained_schema

RECORD_READ_SCHEMA = {'oneOf': [_lesson_schema(), _retained_schema(), REGISTRY_RECORD_READ_SCHEMA, REA_RECORD_READ_SCHEMA, CATALOG_RECORD_READ_SCHEMA, TASK_RECORD_READ_SCHEMA, BRIEF_RECORD_READ_SCHEMA,
                              TASK_SOURCES_READ_SCHEMA]}

def validate_record_selection(value):
    if isinstance(value,dict) and value.get("namespace")=="profile_lessons":
        from api.profile_lesson_source import selection
        return selection(value)
    if isinstance(value,dict) and value.get('namespace')=='paperclip_retained':
        from api.core_retained_source import selection
        return selection(value)
    if isinstance(value,dict) and value.get("namespace")=="original_armory_registry":
        from api.original_v8_registry_contract import selection
        return selection(value)
    if isinstance(value,dict) and value.get('namespace')=='original_armory':
        from api.original_v8_directory import validate_selection
        return validate_selection(value)
    if isinstance(value, dict) and value.get('namespace') == 'tool_catalog':
        from api.tool_armory import validate_selection
        return validate_selection(value)
    if isinstance(value, dict) and 'sources' in value:
        if (set(value) != {'sources'} or not isinstance(value['sources'], list)
                or len(value['sources']) != 2):
            raise ValueError('task_sources_selection_invalid')
        if any(not isinstance(child, dict) or child.get('namespace') not in {'office_planner', 'workspace_task'}
               or 'sources' in child for child in value['sources']):
            raise ValueError('task_sources_selection_namespaces_invalid')
        sources = [validate_record_selection(child) for child in value['sources']]
        if any('sources' in child for child in sources) or sorted(
                child.get('namespace', '') for child in sources) != list(TASK_SOURCE_NAMES):
            raise ValueError('task_sources_selection_namespaces_invalid')
        return {'sources': sorted(sources, key=lambda child: child['namespace'])}
    if isinstance(value,dict) and value.get('namespace') == 'daily_brief':
        from api.core_brief_source import validate_brief_selection
        return validate_brief_selection(value)
    if (not isinstance(value,dict) or set(value)-set(TASK_RECORD_READ_SCHEMA['properties'])
            or value.get('namespace') not in {'office_planner','workspace_task','biggy_notes'}):
        raise ValueError('record_selection_invalid')
    ident=value.get('record_id');revision=value.get('expected_revision')
    if (ident is not None and (not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',ident)
                              or type(revision) is not int or not 1<=revision<=9007199254740991)) or (ident is None and revision is not None):
        raise ValueError('record_selection_revision_invalid')
    if 'limit' in value and (type(value['limit']) is not int or not 1<=value['limit']<=100):
        raise ValueError('record_selection_limit_invalid')
    if 'status' in value and (not isinstance(value['status'],str) or not value['status'].strip()
                             or len(value['status'])>40 or any(ord(c)<32 for c in value['status'])):
        raise ValueError('record_selection_status_invalid')
    return copy.deepcopy(value)


def source_packet_envelope(packet):
    """Exact Python bytes carry source provenance into Core; never reformat the hash."""
    raw=canonical_json(packet)
    rows_raw=canonical_json(packet['rows'])
    if hashlib.sha256(rows_raw.encode()).hexdigest()!=packet['source_revision']:
        raise ValueError('source_revision_mismatch')
    return {'source_packet':copy.deepcopy(packet),'source_packet_canonical_json':raw,
            'source_rows_canonical_json':rows_raw,'source_packet_hash':hashlib.sha256(raw.encode()).hexdigest()}


def packet_from_core_receipt(receipt):
    """Restore original numeric lexical form from hash-bound canonical Python bytes."""
    raw=receipt.get('source_packet_canonical_json')
    if not isinstance(raw,str) or hashlib.sha256(raw.encode()).hexdigest()!=receipt.get('source_packet_hash'):
        raise ValueError('source_packet_canonical_hash_mismatch')
    parsed=json.loads(raw)
    if not isinstance(parsed,dict) or canonical_json(parsed)!=raw:
        raise ValueError('source_packet_canonical_form_invalid')

    def equal(left,right):
        if type(left) in {int,float} and type(right) in {int,float}:
            return left==right
        if type(left) is not type(right):
            return False
        if isinstance(left,dict):
            return left.keys()==right.keys() and all(equal(left[k],right[k]) for k in left)
        if isinstance(left,list):
            return len(left)==len(right) and all(equal(a,b) for a,b in zip(left,right,strict=True))
        return left==right

    if not equal(parsed,receipt.get('source_packet')):
        raise ValueError('source_packet_receipt_value_mismatch')
    rows_raw=canonical_json(parsed['rows'])
    if hashlib.sha256(rows_raw.encode()).hexdigest()!=parsed['source_revision']:
        raise ValueError('source_revision_mismatch')
    if receipt.get('source_rows_canonical_json') is not None and receipt['source_rows_canonical_json']!=rows_raw:
        raise ValueError('source_rows_canonical_mismatch')
    return parsed


# A closed collection of the two existing capabilities; never a new grant/provider.
TASK_SOURCE_NAMES = ('office_planner', 'workspace_task')
TASK_SOURCE_FAILURES = frozenset({'source_unavailable', 'source_unqualified', 'source_read_failed'})
TASK_SOURCES_PACKET_MAX_BYTES = 2 * 1024 * 1024
_TASK_SELECTOR_KEYS = {'namespace', 'record_id', 'expected_revision', 'limit', 'status'}


def normalized_task_sources(selection):
    selected = validate_record_selection(selection)
    if set(selected) != {'sources'}:
        raise ValueError('task_sources_selection_invalid')
    return [{'namespace': child['namespace'], 'record_id': child.get('record_id'),
             'expected_revision': child.get('expected_revision'), 'limit': child.get('limit', 50),
             'status': child.get('status')} for child in selected['sources']]


def task_sources_child_requests(request):
    validate_task_sources_request(request)
    identity = {key: request[key] for key in
                ('request_id', 'session_id', 'profile', 'operation_id')}
    return [{**identity, **copy.deepcopy(child)} for child in request['sources']]


def validate_task_sources_request(request, caps=None, plan=None, binding=None, operation_id=None):
    keys = {'request_id', 'session_id', 'profile', 'namespace', 'operation_id',
            'source_capabilities_hash', 'sources'}
    if (not isinstance(request, dict) or set(request) != keys
            or request['namespace'] != 'task_sources'
            or not isinstance(request['profile'], str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', request['profile'])
            or any(not isinstance(request[k], str) or not request[k].strip()
                   for k in ('request_id', 'session_id', 'operation_id'))
            or not isinstance(request['source_capabilities_hash'], str)
            or not re.fullmatch(r'[a-f0-9]{64}', request['source_capabilities_hash'])
            or not isinstance(request['sources'], list) or len(request['sources']) != 2):
        raise ValueError('task_sources_request_invalid')
    native = []
    for child in request['sources']:
        if not isinstance(child, dict) or set(child) != _TASK_SELECTOR_KEYS:
            raise ValueError('task_sources_selector_shape_invalid')
        native.append({key: value for key, value in child.items() if value is not None})
    if request['sources'] != normalized_task_sources({'sources': native}):
        raise ValueError('task_sources_selector_order_or_defaults_invalid')
    if caps is not None:
        if not isinstance(caps, list) or canonical_hash(caps) != request['source_capabilities_hash']:
            raise ValueError('task_sources_capabilities_hash_mismatch')
        for namespace, revision in zip(TASK_SOURCE_NAMES, ('version', 'revision'), strict=True):
            matches = [c for c in caps if isinstance(c, dict) and c.get('namespace') == namespace]
            provenance = (['source', 'created', 'updated'] if namespace == 'office_planner'
                          else ['provenance', 'source_key', 'created_at', 'updated_at'])
            if (len(matches) != 1 or set(matches[0]) != {'namespace', 'profile', 'session_id',
                    'qualified', 'description', 'operations', 'revision_field', 'provenance_fields',
                    'owner_approval_coverage'} or matches[0]['qualified'] is not True
                    or matches[0]['profile'] != request['profile']
                    or matches[0]['session_id'] != request['session_id']
                    or matches[0]['operations'] != ['list', 'detail']
                    or matches[0]['revision_field'] != revision
                    or matches[0]['provenance_fields'] != provenance
                    or not isinstance(matches[0]['description'], str) or not matches[0]['description'].strip()
                    or matches[0]['owner_approval_coverage'] != 'not_an_approval_queue'):
                raise ValueError('task_sources_capability_unqualified')
    if binding is not None:
        if (request['request_id'] != binding['request_id']
                or request['session_id'] != binding['session_id']
                or hashlib.sha256((request['profile'] + ':' + request['session_id']).encode()).hexdigest()
                    != binding['conversation_scope_hash']
                or request['operation_id'] != operation_id):
            raise ValueError('task_sources_request_binding_mismatch')
    if plan is not None:
        if (not isinstance(plan, dict) or plan.get('allowed_read_tools') != ['records_read']
                or plan.get('document_read') is not None
                or normalized_task_sources(plan.get('record_read')) != request['sources']):
            raise ValueError('task_sources_native_selection_mismatch')
    return request


def _task_source_clock(value):
    from datetime import datetime
    try:
        observed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError('timezone missing')
        return observed
    except (ValueError, TypeError, AttributeError):
        raise ValueError('task_sources_clock_invalid') from None


def validate_task_sources_packet(packet, request, *, validate_child):
    validate_task_sources_request(request)
    keys = {'schema', 'namespace', 'profile', 'session_id', 'request_id', 'operation_id',
            'source_capabilities_hash', 'source_observed_at', 'complete', 'rows', 'gaps',
            'owner_approval_coverage', 'source_revision'}
    if (not isinstance(packet, dict) or set(packet) != keys
            or packet['schema'] != 'core.task-sources-read.v1'
            or any(packet[k] != request[k] for k in ('namespace', 'profile', 'session_id',
                       'request_id', 'operation_id', 'source_capabilities_hash'))
            or not isinstance(packet['rows'], list) or len(packet['rows']) != 2
            or type(packet['complete']) is not bool
            or packet['owner_approval_coverage'] != 'not_an_approval_queue'):
        raise ValueError('task_sources_packet_binding_invalid')
    raw = canonical_json(packet)
    if len(raw.encode()) > TASK_SOURCES_PACKET_MAX_BYTES:
        raise ValueError('compound_packet_too_large')
    observed = _task_source_clock(packet['source_observed_at'])
    gaps = set()
    for entry, child_request in zip(packet['rows'], task_sources_child_requests(request), strict=True):
        namespace = child_request['namespace']
        if (not isinstance(entry, dict) or set(entry) != {'namespace', 'source_request', 'source_evidence', 'failure'}
                or entry['namespace'] != namespace
                or canonical_json(entry['source_request']) != canonical_json(child_request)):
            raise ValueError('task_sources_child_request_mismatch')
        evidence, failure = entry['source_evidence'], entry['failure']
        if failure is not None:
            if not isinstance(failure, str) or failure not in TASK_SOURCE_FAILURES or evidence is not None:
                raise ValueError('task_sources_child_failure_invalid')
            gaps.add(namespace + ':' + failure)
            continue
        if (not isinstance(evidence, dict) or set(evidence) != {'source_packet',
                'source_packet_canonical_json', 'source_rows_canonical_json', 'source_packet_hash'}):
            raise ValueError('task_sources_child_evidence_invalid')
        child = packet_from_core_receipt(evidence)
        validate_child(evidence, child_request)
        if _task_source_clock(child['source_observed_at']) > observed:
            raise ValueError('task_sources_collection_clock_precedes_child')
        gaps.update(namespace + ':' + gap for gap in child['gaps'])
    if (packet['gaps'] != sorted(gaps) or packet['complete'] != (not gaps)
            or packet['source_revision'] != canonical_hash(packet['rows'])):
        raise ValueError('task_sources_coverage_or_revision_invalid')
    return packet
