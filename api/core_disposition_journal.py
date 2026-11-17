"""One journal-bound Core disposition attempt; no transport, queue or replay."""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import re
import uuid
from api.native_journal_store import load as load_journal
from datetime import datetime, timezone

from api.biggy_gpt import QUALIFIED_RECEIVER, _save, _state_dir_path
from api.argus_n8n_recovery import DEFAULT_WORKFLOW_ID, TERMINAL_NODE


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _validate_capabilities(left, right):
    keys = {'source_capabilities', 'source_capabilities_hash'}
    if not (keys & left.keys() or keys & right.keys()):
        return
    if (not keys <= left.keys() or not keys <= right.keys()
            or not isinstance(left['source_capabilities'], list)
            or left['source_capabilities'] != right['source_capabilities']
            or left['source_capabilities_hash'] != right['source_capabilities_hash']
            or left['source_capabilities_hash'] != _hash(left['source_capabilities'])):
        raise ValueError('Optional source capabilities do not match admission')


def _validate_native(store, binding, admission, output):
    rid = binding.get('request_id')
    native = store.get('requests', {}).get(rid)
    if store.get('receiver') != QUALIFIED_RECEIVER or not isinstance(native, dict):
        raise ValueError('Disposition native journal missing')
    expected = {'request_id': rid, 'scope_hash': binding.get('conversation_scope_hash'),
                'input_hash': binding.get('input_hash')}
    if native.get('state') != 'completed' or any(not v or native.get(k) != v for k, v in expected.items()):
        raise ValueError('Disposition native identity mismatch')
    persisted = store.get('admissions', {}).get(rid, {})
    if (persisted.get('state') != 'accepted' or persisted.get('grant') != admission
            or native.get('core_admission') != admission or admission.get('phase') != 'admission'
            or admission.get('status') != 'accepted' or admission.get('permitted') is not True
            or admission.get('native_rpc_allowed') is not True):
        raise ValueError('Disposition admission not journal qualified')
    for key in ('request_id', 'session_id', 'conversation_scope_hash', 'input_hash', 'module_context_hash', 'inference_tier'):
        if not binding.get(key) or admission.get(key) != binding[key]:
            raise ValueError('Disposition admission binding mismatch')
    if binding['inference_tier'] != 'ordinary' or _hash(binding.get('module_context')) != binding['module_context_hash']:
        raise ValueError('Disposition context mismatch')
    _validate_capabilities(binding, admission)
    for key in ('operation_id', 'core_execution_id', 'correlation_id'):
        if not isinstance(admission.get(key), str) or not admission[key].strip():
            raise ValueError('Disposition admission receipt incomplete')
    if output.get('module_context') != binding.get('module_context'):
        raise ValueError('Disposition output context mismatch')
    receipt = output.get('native_output_receipt')
    expected_output = {key: binding[key] for key in ('request_id', 'session_id', 'conversation_scope_hash', 'input_hash', 'inference_tier')}
    expected_output.update(native_receiver=native.get('native_thread_id'), native_turn_id=native.get('native_turn_id'),
                           native_response_id=native.get('response_id'), reasoning_authority='native_frontier_gpt')
    if not isinstance(receipt, dict) or receipt != expected_output or not all(expected_output.values()):
        raise ValueError('Disposition native output receipt mismatch')
    if output.get('decision_kind') == 'conversation':
        reply = output.get('conversation_reply')
        if (native.get('governed_plan') is not None or reply != native.get('reply')
                or not isinstance(reply, str) or not reply.strip() or reply.strip() == 'AGENT_TURN'):
            raise ValueError('Disposition conversation does not match journal')
    elif output.get('decision_kind') in {'governed_read','notes_action','shared_backend_read','shared_backend_action'}:
        from api.biggy_gpt_governed_bridge import _gpt_planning_from_native_receipt
        from api.biggy_gpt_governed_plan import validate_governed_read_plan
        plan = native.get('governed_plan')
        if not isinstance(plan, dict):
            raise ValueError('Disposition governed plan missing')
        validated = validate_governed_read_plan({k: v for k, v in plan.items() if k != 'provenance'}, retained_shared_admission=admission)
        if plan.get('provenance'):
            validated['provenance'] = plan['provenance']
        expected_plan = _gpt_planning_from_native_receipt(native, validated, inference_tier='ordinary')
        if plan.get('record_read') is not None:
            expected_plan['record_read'] = copy.deepcopy(plan['record_read'])
        if binding.get('module_context') is not None:
            expected_plan['module_context'] = binding['module_context']
        if output.get('gpt_planning') != expected_plan:
            raise ValueError('Disposition governed plan does not match journal')
    else:
        raise ValueError('Disposition output kind invalid')
    return native


def _validate_decision(decision, binding, admission, output):
    if not isinstance(decision, dict) or decision.get('phase') != 'disposition' or decision.get('permitted') is not True:
        raise ValueError('Disposition result not qualified')
    _validate_capabilities(decision, admission)
    for key in ('request_id', 'session_id', 'conversation_scope_hash', 'input_hash', 'module_context_hash', 'inference_tier'):
        if decision.get(key) != binding[key]:
            raise ValueError('Disposition result identity mismatch')
    if (decision.get('operation_id') != admission['operation_id']
            or decision.get('admission_execution_id') != admission['core_execution_id']
            or decision.get('correlation_id') != admission['correlation_id']
            or not isinstance(decision.get('core_execution_id'), str) or not decision['core_execution_id'].strip()
            or decision['core_execution_id'] == admission['core_execution_id']
            or decision.get('native_output') != output or decision.get('decision_kind') != output['decision_kind']):
        raise ValueError('Disposition result execution/native binding mismatch')
    status = decision.get('status')
    if output['decision_kind'] in {'shared_backend_read','shared_backend_action'}:
        from api.shared_backend_core import validate_disposition
        validate_disposition(decision,binding,admission,output,retained=True)
        return 'action_requested'
    if status=='ACTION_REQUESTED' and output['decision_kind']=='notes_action':
        from api.core_notes_action import validate_disposition
        validate_disposition(decision,binding,admission,output)
        return 'action_requested'
    if status == 'COMPLETED':
        if decision.get('final_answer') is not True:
            raise ValueError('Disposition completion is not a final answer')
        if output['decision_kind'] == 'conversation' and decision.get('conversation_reply') != output['conversation_reply']:
            raise ValueError('Disposition changed native conversation answer')
        return 'completed'
    if status in {'UNSUPPORTED_SOURCE', 'NO_VERIFIED_EVIDENCE', 'FAILED'}:
        return 'failed'
    if status == 'SOURCE_REQUESTED' and output['decision_kind'] == 'governed_read' and decision.get('final_answer') is False:
        _validate_source_requested(decision, binding, admission, output)
        return 'source_requested'
    if status == 'TOOL_PENDING' and output['decision_kind'] == 'governed_read' and decision.get('final_answer') is False:
        return 'accepted'
    raise ValueError('Disposition outcome is not qualified')


def _view(row, cached=True):
    return {'state': row['state'], 'cached': cached,
            'receipt': copy.deepcopy(row.get('receipt')),
            'phase': row.get('phase', 'disposition'),
            'disposition_execution_id': row.get('disposition_execution_id'),
            'replay_allowed': False}


def _phase_row(native, phase):
    return native.get('core_disposition') if phase == 'disposition' else native.get('core_phases', {}).get(phase)


def _set_phase_row(native, phase, row):
    if phase == 'disposition':
        native['core_disposition'] = row
    else:
        native.setdefault('core_phases', {})[phase] = row


def _validate_source_requested(decision, binding, admission, output):
    request = decision.get('source_request')
    caps = decision.get('source_capabilities')
    if isinstance(request,dict) and request.get('namespace')=='original_armory_registry':
        if (not isinstance(caps,list) or decision.get('source_capabilities_hash')!=_hash(caps)
            or admission.get('source_capabilities')!=caps or admission.get('source_capabilities_hash')!=decision['source_capabilities_hash']
            or decision.get('owner_approval_coverage')!='not_an_approval_queue' or not isinstance(output.get('gpt_planning'),dict)):
            raise ValueError('REA request admission/capability mismatch')
        from api.core_original_registry import validate_registry_request
        validate_registry_request(request,caps,plan=output['gpt_planning'],binding=binding,operation_id=admission['operation_id'])
        return
    if isinstance(request,dict) and request.get('namespace')=='original_armory':
        if (not isinstance(caps,list) or decision.get('source_capabilities_hash')!=_hash(caps)
            or admission.get('source_capabilities')!=caps or admission.get('source_capabilities_hash')!=decision['source_capabilities_hash']
            or decision.get('owner_approval_coverage')!='not_an_approval_queue' or not isinstance(output.get('gpt_planning'),dict)):
            raise ValueError('REA request admission/capability mismatch')
        from api.core_original_armory import validate_original_request
        validate_original_request(request,caps,plan=output['gpt_planning'],binding=binding,operation_id=admission['operation_id'])
        return
    if isinstance(request, dict) and request.get('namespace') == 'profile_lessons':
        if (not isinstance(caps, list) or decision.get('source_capabilities_hash') != _hash(caps)
                or admission.get('source_capabilities') != caps
                or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']
                or decision.get('owner_approval_coverage') != 'not_an_approval_queue'
                or not isinstance(output.get('gpt_planning'), dict)):
            raise ValueError('Retained request admission/capability mismatch')
        from api.profile_lesson_source import validate_request
        validate_request(request, caps, plan=output['gpt_planning'], binding=binding,
                                 operation_id=admission['operation_id'])
        return
    if isinstance(request, dict) and request.get('namespace') == 'paperclip_retained':
        if (not isinstance(caps, list) or decision.get('source_capabilities_hash') != _hash(caps)
                or admission.get('source_capabilities') != caps
                or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']
                or decision.get('owner_approval_coverage') != 'not_an_approval_queue'
                or not isinstance(output.get('gpt_planning'), dict)):
            raise ValueError('Retained request admission/capability mismatch')
        from api.core_retained_source import validate_request
        validate_request(request, caps, plan=output['gpt_planning'], binding=binding,
                                 operation_id=admission['operation_id'])
        return
    if isinstance(request, dict) and request.get('namespace') == 'tool_catalog':
        if (not isinstance(caps, list) or decision.get('source_capabilities_hash') != _hash(caps)
                or admission.get('source_capabilities') != caps
                or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']
                or decision.get('owner_approval_coverage') != 'not_an_approval_queue'
                or not isinstance(output.get('gpt_planning'), dict)):
            raise ValueError('Catalog request admission/capability mismatch')
        from api.core_tool_catalog import validate_catalog_request
        validate_catalog_request(request, caps, plan=output['gpt_planning'], binding=binding,
                                 operation_id=admission['operation_id'])
        return
    if isinstance(request, dict) and request.get('namespace') == 'task_sources':
        if (not isinstance(caps, list) or decision.get('source_capabilities_hash') != _hash(caps)
                or admission.get('source_capabilities') != caps
                or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']
                or decision.get('owner_approval_coverage') != 'not_an_approval_queue'):
            raise ValueError('Task Sources request capability hash mismatch')
        if not isinstance(output.get('gpt_planning'), dict):
            raise ValueError('Task Sources native selection missing')
        from api.core_source_contract import validate_task_sources_request
        validate_task_sources_request(request, caps, output.get('gpt_planning'), binding, admission['operation_id'])
        return
    if isinstance(request,dict) and request.get('namespace') == 'daily_brief':
        if (not isinstance(caps,list) or decision.get('source_capabilities_hash') != _hash(caps)
                or admission.get('source_capabilities') != caps
                or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']):
            raise ValueError('Brief request capability hash mismatch')
        from api.core_brief_source import validate_brief_source_request
        validate_brief_source_request(request,caps,output.get('gpt_planning'),binding,admission['operation_id'])
        return
    if isinstance(request, dict) and request.get('namespace') == 'library_document':
        if (not isinstance(caps,list) or decision.get('source_capabilities_hash') != _hash(caps)
                or admission.get('source_capabilities') != caps
                or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']):
            raise ValueError('Document request capability hash mismatch')
        from api.core_document_source import validate_document_source_request
        validate_document_source_request(request, caps, output.get('gpt_planning'), binding, admission['operation_id'])
        return
    if (not isinstance(caps, list) or decision.get('source_capabilities_hash') != _hash(caps)
            or admission.get('source_capabilities') != caps
            or admission.get('source_capabilities_hash') != decision['source_capabilities_hash']
            or not isinstance(request, dict)
            or set(request) != {'request_id', 'session_id', 'profile', 'namespace', 'operation_id', 'record_id', 'expected_revision', 'limit', 'status'}):
        raise ValueError('Source request capability/shape mismatch')
    selection = output.get('gpt_planning', {}).get('record_read')
    if not isinstance(selection, dict) or output['gpt_planning'].get('allowed_read_tools') != ['records_read']:
        raise ValueError('Source request has no exact native record selection')
    matching = [c for c in caps if isinstance(c, dict) and c.get('namespace') == request['namespace']]
    if (len(matching) != 1 or matching[0].get('qualified') is not True
            or matching[0].get('session_id') != binding['session_id']
            or matching[0].get('profile') != request['profile']
            or matching[0].get('operations') != (['list','detail','create','update','delete','restore'] if request['namespace']=='biggy_notes' else ['list','detail'])
            or matching[0].get('owner_approval_coverage') != 'not_an_approval_queue'
            or request['namespace'] not in {'office_planner', 'workspace_task','biggy_notes'}):
        raise ValueError('Source request namespace/profile unqualified')
    if (request['request_id'] != binding['request_id'] or request['session_id'] != binding['session_id']
            or request['operation_id'] != admission['operation_id']
            or decision.get('owner_approval_coverage') != 'not_an_approval_queue'
            or any(request[k] != selection.get(k, default) for k, default in
                   [('namespace', None), ('record_id', None), ('expected_revision', None), ('limit', 50), ('status', None)])):
        raise ValueError('Source request selection identity mismatch')
    rid, rev, limit, status = (request[k] for k in ('record_id', 'expected_revision', 'limit', 'status'))
    if (type(limit) is not int or not 1 <= limit <= 100
            or (rid is None and rev is not None)
            or (rid is not None and (not isinstance(rid, str) or not re.fullmatch(r'[-A-Za-z0-9_]{1,128}', rid)
                                    or type(rev) is not int or rev < 1))
            or (status is not None and (not isinstance(status, str) or not status.strip() or len(status) > 40
                                       or any(ord(c) < 32 for c in status)))):
        raise ValueError('Source request bounds invalid')


def _validate_packet(payload, request, *, admitted_capabilities=None):
    packet = payload.get('source_packet')
    if request.get('namespace')=='original_armory_registry':
        from api.core_original_registry import validate_registry_envelope
        return validate_registry_envelope(payload,request,admitted_capabilities)
    if request.get('namespace')=='original_armory':
        from api.core_original_armory import validate_original_envelope
        return validate_original_envelope(payload,request,admitted_capabilities)
    if request.get('namespace') == 'profile_lessons':
        from api.profile_lesson_source import validate_envelope
        return validate_envelope(payload, request, admitted_capabilities)
    if request.get('namespace') == 'paperclip_retained':
        from api.core_retained_source import validate_envelope
        return validate_envelope(payload, request, admitted_capabilities)
    if request.get('namespace') == 'tool_catalog':
        from api.core_tool_catalog import validate_catalog_envelope
        return validate_catalog_envelope(payload, request, admitted_capabilities)
    if request.get('namespace') == 'task_sources':
        from api.core_source_contract import packet_from_core_receipt, validate_task_sources_packet
        packet = packet_from_core_receipt(payload)
        return validate_task_sources_packet(packet, request, validate_child=_validate_packet)
    if request.get('namespace') == 'daily_brief':
        from api.core_brief_source import validate_brief_packet
        validate_brief_packet(packet,request)
        if (payload.get('source_packet_canonical_json') != json.dumps(packet,sort_keys=True,ensure_ascii=False)
                or payload.get('source_packet_hash') != _hash(packet)
                or payload.get('source_rows_canonical_json') != json.dumps(packet['rows'],sort_keys=True,ensure_ascii=False)):
            raise ValueError('Brief canonical packet hash mismatch')
        return packet
    if request.get('namespace') == 'library_document':
        from api.core_document_source import validate_document_packet
        validate_document_packet(packet, request)
        if (payload.get('source_packet_canonical_json') != json.dumps(packet, sort_keys=True, ensure_ascii=False)
                or payload.get('source_packet_hash') != _hash(packet)
                or payload.get('source_rows_canonical_json') != json.dumps(packet['rows'],sort_keys=True,ensure_ascii=False)):
            raise ValueError('Document canonical packet hash mismatch')
        return packet
    required = {'schema', 'namespace', 'profile', 'session_id', 'request_id', 'operation_id',
                'source_observed_at', 'complete', 'rows', 'gaps', 'owner_approval_coverage', 'source_revision'}
    if (not isinstance(packet, dict) or set(packet) != required or packet['schema'] != 'core.canonical-record-read.v1'
            or any(packet[k] != request[k] for k in ('namespace', 'profile', 'session_id', 'request_id', 'operation_id'))
            or payload.get('source_packet_canonical_json') != json.dumps(packet, sort_keys=True, ensure_ascii=False)
            or payload.get('source_packet_hash') != _hash(packet)
            or payload.get('source_rows_canonical_json') != json.dumps(packet['rows'], sort_keys=True, ensure_ascii=False)
            or packet.get('source_revision') != _hash(packet['rows'])):
        raise ValueError('Source packet/hash binding mismatch')
    rows, gaps, complete = packet['rows'], packet['gaps'], packet['complete']
    if (not isinstance(rows, list) or len(rows) > request['limit'] or not isinstance(gaps, list)
            or any(g != 'row_limit' for g in gaps) or type(complete) is not bool or complete != (not gaps)
            or packet['owner_approval_coverage'] != 'not_an_approval_queue'):
        raise ValueError('Source packet coverage invalid')
    try:
        observed = datetime.fromisoformat(packet['source_observed_at'].replace('Z', '+00:00'))
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError('Source packet observation timezone missing')
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Source packet observation timestamp invalid') from None
    identifiers = set()
    revision = 'version' if request['namespace'] in {'office_planner','biggy_notes'} else 'revision'
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or not re.fullmatch(r'[-A-Za-z0-9_]{1,128}', row['id']) or row['id'] in identifiers
                or row.get('source_id') != f"{request['namespace']}:{request['profile']}:{row['id']}"
                or type(row.get('record_revision')) is not int or row['record_revision'] < 1
                or type(row.get(revision)) is not int or row.get(revision) != row['record_revision'] or row.get('owner_approval_state') != 'unqualified'
                or (request['record_id'] is not None and (row['id'] != request['record_id'] or row['record_revision'] != request['expected_revision']))
                or (request['status'] is not None and row.get('status') != request['status'])):
            raise ValueError('Source packet row identity/revision mismatch')
        identifiers.add(row['id'])
    if request['record_id'] is not None and len(rows) > 1:
        raise ValueError('Source detail packet contains multiple records')
    return packet


def source_interpretation_request_id(scope_hash, parent_request_id, operation_id, source_packet_hash):
    """Same URL-namespace UUID5 as Core childInterpretationId; no child dispatch."""
    if (not re.fullmatch(r'[0-9a-f]{64}', str(scope_hash))
            or not re.fullmatch(r'[0-9a-f]{64}', str(source_packet_hash))
            or not all(isinstance(v, str) and v.strip() for v in (parent_request_id, operation_id))):
        raise ValueError('Source interpretation identity invalid')
    return str(uuid.uuid5(uuid.NAMESPACE_URL,
                         f'biggy-core-source:{scope_hash}:{parent_request_id}:{operation_id}:{source_packet_hash}'))


def _validate_child(store, binding, admission, payload, source_result):
    output = payload.get('native_output')
    if not isinstance(output, dict) or set(output) != {'decision_kind', 'conversation_reply', 'interpretation_receipt'}:
        raise ValueError('Source interpretation output invalid')
    receipt = output['interpretation_receipt']
    expected = {'parent_request_id': binding['request_id'], 'operation_id': admission['operation_id'],
                'source_packet_hash': payload['source_packet_hash'],
                'source_result_execution_id': source_result['core_execution_id'],
                'session_id': binding['session_id'], 'conversation_scope_hash': binding['conversation_scope_hash'],
                'inference_tier': 'ordinary', 'reasoning_authority': 'native_frontier_gpt'}
    child_id = source_interpretation_request_id(binding['conversation_scope_hash'], binding['request_id'],
                                               admission['operation_id'], payload['source_packet_hash'])
    expected['request_id'] = child_id
    child = store.get('requests', {}).get(child_id)
    grant = store.get('admissions', {}).get(child_id, {}).get('grant')
    if (not isinstance(receipt, dict) or set(receipt) != set(expected) | {'input_hash', 'native_receiver', 'native_turn_id', 'native_response_id'}
            or any(receipt.get(k) != v for k, v in expected.items()) or not isinstance(child, dict)
            or child_id == binding['request_id'] or not isinstance(grant, dict)):
        raise ValueError('Source interpretation child identity mismatch')
    regular = {'decision_kind': 'conversation', 'conversation_reply': output['conversation_reply'],
               'native_output_receipt': {k: receipt[k] for k in ('request_id', 'session_id', 'conversation_scope_hash', 'input_hash',
                                                                'native_receiver', 'native_turn_id', 'native_response_id',
                                                                'inference_tier', 'reasoning_authority')}}
    if grant.get('module_context') is not None:
        regular['module_context'] = grant['module_context']
    if payload.get('interpretation_admission_receipt') != grant:
        raise ValueError('Source interpretation admission differs from child journal')
    _validate_native(store, grant, grant, regular)
    if output['decision_kind'] != 'source_answer' or grant['conversation_scope_hash'] != binding['conversation_scope_hash']:
        raise ValueError('Source interpretation scope/kind mismatch')


def _validate_source_phase_inputs(store, native, binding, admission, output, phase, payload):
    if phase=='action_result':
        from api.shared_backend_core import validate_result_inputs
        if output.get('decision_kind')=='notes_action':
            from api.core_notes_action import validate_result_inputs
        validate_result_inputs(native,binding,admission,output,payload)
        return
    disposition = native.get('core_disposition')
    if not isinstance(disposition, dict) or disposition.get('state') != 'source_requested':
        raise ValueError('Core source phase requires retained SOURCE_REQUESTED')
    source = disposition.get('receipt')
    if _validate_decision(source, binding, admission, output) != 'source_requested':
        raise ValueError('Core source disposition not qualified')
    _validate_packet(payload, source['source_request'], admitted_capabilities=admission.get('source_capabilities'))
    if source['source_request']['namespace'] == 'daily_brief':
        fetch=native.get('brief_source_read',{})
        if (fetch.get('state')!='completed' or fetch.get('request')!=source['source_request']
                or fetch.get('packet')!=payload.get('source_packet')
                or fetch.get('packet_hash')!=payload.get('source_packet_hash')):
            raise ValueError('Brief source phase has no exact completed read receipt')
    if source['source_request']['namespace'] == 'library_document':
        fetch=native.get('document_source_read',{})
        if (fetch.get('state')!='completed' or fetch.get('request')!=source['source_request']
                or fetch.get('packet')!=payload.get('source_packet')
                or fetch.get('packet_hash')!=payload.get('source_packet_hash')):
            raise ValueError('Document source phase has no exact completed read receipt')
        if source['source_request']['document_read']['operation']=='detail':
            selected=next(c for c in source['source_capabilities'] if c['namespace']=='library_document')['selected_document']
            if (selected['document_revision'] is None and selected['content_sha256'] is None
                    and 'prior_revision_unqualified' not in payload['source_packet']['gaps']):
                raise ValueError('Document packet omitted unqualified prior revision gap')
            for row in payload['source_packet']['rows']:
                if (row['document_revision']!=selected['document_revision']
                        or row['provenance']['title']!=selected['provenance']['title']
                        or selected['content_sha256'] is not None and row['content_sha256']!=selected['content_sha256']):
                    raise ValueError('Document source packet changed admitted revision')
    if (source['source_request']['namespace'] in {'task_sources', 'profile_lessons', 'paperclip_retained', 'tool_catalog', 'original_armory', 'original_armory_registry'}
            or (source['source_request']['namespace'] in {'office_planner', 'workspace_task','biggy_notes'} and 'record_source_read' in native)):
        # Existing retained source-result receipts remain readable. Newly reserved
        # captures must match their exact completed read before any Core return.
        fetch = native.get('record_source_read', {})
        if (fetch.get('state') != 'completed' or fetch.get('request') != source['source_request']
                or fetch.get('packet') != payload.get('source_packet')
                or fetch.get('packet_hash') != payload.get('source_packet_hash')):
            raise ValueError('Record source phase has no exact completed read receipt')
    allowed = {'source_packet', 'source_packet_hash', 'source_packet_canonical_json', 'source_rows_canonical_json'}
    if phase == 'final_disposition':
        allowed.update({'native_output', 'interpretation_admission_receipt'})
        evidence = native.get('core_phases', {}).get('source_result')
        if not isinstance(evidence, dict) or evidence.get('state') != 'evidence_ready':
            raise ValueError('Final disposition requires retained EVIDENCE_READY')
        retained_payload = evidence.get('phase_payload')
        if not isinstance(retained_payload, dict) or any(payload.get(k) != retained_payload.get(k) for k in allowed - {'native_output', 'interpretation_admission_receipt'}):
            raise ValueError('Final disposition packet changed')
        _validate_phase_decision(store, native, evidence.get('receipt'), binding, admission, output, 'source_result', retained_payload)
        _validate_child(store, binding, admission, payload, evidence['receipt'])
    if set(payload) != allowed:
        raise ValueError('Core source phase payload members invalid')


def _validate_phase_decision(store, native, decision, binding, admission, output, phase, payload):
    if phase=='action_result':
        from api.shared_backend_core import validate_result
        if output.get('decision_kind')=='notes_action':
            from api.core_notes_action import validate_result
        return validate_result(decision,native,binding,admission,output,payload)
    if phase == 'disposition':
        return _validate_decision(decision, binding, admission, output)
    _validate_source_phase_inputs(store, native, binding, admission, output, phase, payload)
    source = native['core_disposition']['receipt']
    if not isinstance(decision, dict) or decision.get('phase') != phase or decision.get('permitted') is not True:
        raise ValueError('Core phase result not qualified')
    expected = {k: binding[k] for k in ('request_id', 'session_id', 'conversation_scope_hash', 'input_hash', 'module_context_hash', 'inference_tier')}
    expected.update(operation_id=admission['operation_id'], admission_execution_id=admission['core_execution_id'],
                    correlation_id=admission['correlation_id'], source_disposition_execution_id=source['core_execution_id'],
                    source_capabilities_hash=source['source_capabilities_hash'], source_packet_hash=payload['source_packet_hash'])
    if (any(decision.get(k) != v for k, v in expected.items())
            or not isinstance(decision.get('core_execution_id'), str) or not decision['core_execution_id'].strip()
            or decision['core_execution_id'] in {admission['core_execution_id'], source['core_execution_id']}
            or decision.get('source_capabilities') != source['source_capabilities']):
        raise ValueError('Core phase operation/execution binding mismatch')
    packet = payload['source_packet']
    if (decision.get('source_complete') is not packet['complete'] or decision.get('source_revision') != packet['source_revision']
            or decision.get('source_gaps') != packet['gaps'] or type(decision.get('source_row_count')) is not int
            or decision.get('source_row_count') != len(packet['rows'])
            or decision.get('source_observed_at') != packet['source_observed_at']
            or any(decision.get(k) != packet[k] for k in ('namespace', 'profile'))
            or decision.get('owner_approval_coverage') != 'not_an_approval_queue'):
        raise ValueError('Core phase evidence coverage mismatch')
    if phase == 'source_result':
        if decision.get('status') != 'EVIDENCE_READY' or decision.get('final_answer') is not False or decision.get('source_packet_canonical_json') != payload['source_packet_canonical_json']:
            raise ValueError('Core source result canonical packet changed')
        from api.core_source_contract import packet_from_core_receipt
        restored = packet_from_core_receipt(decision)
        if restored != packet or _hash(restored) != payload['source_packet_hash']:
            raise ValueError('Core source result is not EVIDENCE_READY')
        return 'evidence_ready'
    evidence = native['core_phases']['source_result']['receipt']
    interpreted = payload['native_output']
    if (decision['core_execution_id'] == evidence['core_execution_id']
            or decision.get('source_result_execution_id') != evidence['core_execution_id']
            or decision.get('interpretation_receipt') != interpreted['interpretation_receipt']
            or decision.get('conversation_reply') != interpreted['conversation_reply']
            or decision.get('decision_kind') != 'source_answer'
            or decision.get('interpretation_admission_execution_id') != payload['interpretation_admission_receipt']['core_execution_id']
            or decision.get('interpretation_operation_id') != payload['interpretation_admission_receipt']['operation_id']):
        raise ValueError('Core final child/result binding mismatch')
    if packet['complete'] and decision.get('status') == 'COMPLETED' and decision.get('final_answer') is True:
        return 'completed'
    if not packet['complete'] and decision.get('status') == 'PARTIAL_EVIDENCE' and decision.get('final_answer') is False:
        return 'partial_evidence'
    raise ValueError('Core final answer misstates source coverage')


def get_scoped_source_request(request, *, conversation_scope, state_dir=None, read_reservation=None):
    """Read-only exact SOURCE_REQUESTED verifier, suitable before read_records file open.

    Returns the retained receipt or raises ValueError. Does not POST, reconcile,
    open a record source, select a namespace, or mutate native/phase rows.
    """
    if not isinstance(request, dict) or not isinstance(conversation_scope, str) or ':' not in conversation_scope:
        raise ValueError('Source verifier input invalid')
    root = _state_dir_path(state_dir)
    with (root / 'conversation.lock').open('r') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        from api.native_journal_read_scope import read_scoped_journal
        store = read_scoped_journal(root / 'conversation.json', conversation_scope)
        native = store.get('requests', {}).get(request.get('request_id'), {})
        row = native.get('core_disposition', {})
        decision = row.get('receipt')
        binding = row.get('binding')
        admission = native.get('core_admission')
        if (row.get('state') != 'source_requested' or not isinstance(binding, dict) or not isinstance(decision, dict)
                or binding.get('conversation_scope_hash') != hashlib.sha256(conversation_scope.encode()).hexdigest()
                or binding.get('session_id') != conversation_scope.split(':', 1)[1]
                or decision.get('source_request') != request):
            raise ValueError('Source request has no exact retained disposition')
        output = decision.get('native_output')
        _validate_native(store, binding, admission, output)
        if _validate_decision(decision, binding, admission, output) != 'source_requested':
            raise ValueError('Source request disposition invalid')
        if row.get('identity_hash') != _hash({'binding': binding, 'admission': admission, 'native_output': output}):
            raise ValueError('Source request immutable disposition changed')
        if read_reservation is not None:
            slot = native.get('record_source_read', {})
            expected_identity = _hash({'binding': binding, 'admission': admission,
                                       'output': output, 'request': request})
            if (request.get('namespace') not in {'profile_lessons','paperclip_retained','tool_catalog','original_armory', 'original_armory_registry'}
                    or not isinstance(read_reservation, dict)
                    or set(read_reservation) != {'attempt_id', 'identity_hash'}
                    or slot.get('state') != 'submitting' or slot.get('request') != request
                    or slot.get('identity_hash') != expected_identity
                    or slot.get('identity_hash') != read_reservation['identity_hash']
                    or slot.get('attempt_id') != read_reservation['attempt_id']
                    or not isinstance(slot.get('attempt_id'), str) or not slot['attempt_id']):
                raise ValueError('Catalog source read has no owned retained reservation')
        return copy.deepcopy(decision)


def get_scoped_core_phase(request_id, *, conversation_scope, phase, state_dir=None):
    """Read-only retained phase/payload lookup; no transport or native history mutation."""
    if phase not in {'disposition', 'source_result', 'final_disposition','action_result'} or not isinstance(conversation_scope, str):
        raise ValueError('Core phase lookup invalid')
    root = _state_dir_path(state_dir)
    with (root / 'conversation.lock').open('r') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        from api.native_journal_read_scope import read_scoped_journal
        store = read_scoped_journal(root / 'conversation.json', conversation_scope)
        native = store.get('requests', {}).get(request_id, {})
        if native.get('scope_hash') != hashlib.sha256(conversation_scope.encode()).hexdigest():
            raise ValueError('Core phase lookup scope mismatch')
        row = _phase_row(native, phase)
        if row is None:
            return None
        binding, admission = row.get('binding'), native.get('core_admission')
        source = native.get('core_disposition', {}).get('receipt', {})
        output = row.get('parent_native_output') or source.get('native_output')
        if not isinstance(binding, dict) or not isinstance(output, dict):
            raise ValueError('Core phase lookup lacks immutable input')
        _validate_native(store, binding, admission, output)
        payload = row.get('phase_payload', {})
        identity = {'binding': binding, 'admission': admission, 'native_output': output}
        if phase != 'disposition':
            identity.update(phase=phase, phase_payload=payload)
            _validate_source_phase_inputs(store, native, binding, admission, output, phase, payload)
        if row.get('identity_hash') != _hash(identity):
            raise ValueError('Core phase immutable input changed')
        if row.get('receipt') is not None:
            if _validate_phase_decision(store, native, row['receipt'], binding, admission, output, phase, payload) != row['state']:
                raise ValueError('Core phase cached outcome changed')
        elif row.get('state') not in {'submitting', 'uncertain'}:
            raise ValueError('Core phase cached state invalid')
        result = _view(row)
        if result['state'] == 'submitting':
            result['state'] = 'uncertain'
        result['phase_payload'] = copy.deepcopy(payload)
        return result


def resolve_core_phase(binding, admission, native_output, *, phase="disposition", phase_payload=None,
                       submit, reconcile=None, state_dir=None, workflow_id=DEFAULT_WORKFLOW_ID):
    """Reserve before injected POST, or reuse receipt; optional exact GET-only recovery.

    submit(binding, admission, output) is the existing authenticated Core callback.
    reconcile(query) must return an authenticated GET execution-proof envelope.
    Neither callback is implemented here. Missing/uncertain delivery never resends.
    This owns receipt persistence only; caller owns current-stream paint guards.
    """
    binding, admission, output = copy.deepcopy((binding, admission, native_output))
    if not all(isinstance(v, dict) for v in (binding, admission, output)) or not callable(submit):
        raise ValueError('Disposition inputs invalid')
    if phase not in {'disposition', 'source_result', 'final_disposition','action_result'}:
        raise ValueError('Core phase invalid')
    payload = copy.deepcopy({} if phase_payload is None else phase_payload)
    if not isinstance(payload, dict) or (phase == 'disposition' and payload):
        raise ValueError('Core phase payload invalid')
    root = _state_dir_path(state_dir)
    path = root / 'conversation.json'
    rid = binding.get('request_id')
    identity = _hash({'binding': binding, 'admission': admission, 'native_output': output}) if phase == 'disposition' else _hash({'binding': binding, 'admission': admission, 'native_output': output, 'phase': phase, 'phase_payload': payload})

    def transaction(change):
        with (root / 'conversation.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            store = load_journal(path)
            native = _validate_native(store, binding, admission, output)
            if phase != 'disposition':
                _validate_source_phase_inputs(store, native, binding, admission, output, phase, payload)
            result, modified = change(native, store)
            if modified:
                _save(path, store)
            return copy.deepcopy(result)

    def reserve(native, store):
        prior = _phase_row(native, phase)
        if prior is not None:
            if not isinstance(prior, dict) or prior.get('identity_hash') != identity:
                raise ValueError('Disposition immutable input conflict')
            if prior.get('state') not in {'submitting', 'uncertain', 'accepted', 'completed', 'failed', 'source_requested', 'evidence_ready', 'partial_evidence','action_requested'}:
                raise ValueError('Disposition journal state invalid')
            if prior['state'] in {'accepted', 'completed', 'failed', 'source_requested', 'evidence_ready', 'partial_evidence','action_requested'}:
                verified = _validate_phase_decision(store, native, prior.get('receipt'), binding, admission, output, phase, payload)
                if verified != prior['state'] or prior.get('disposition_execution_id') != prior['receipt']['core_execution_id']:
                    raise ValueError('Disposition cached receipt invalid')
            return (prior, False), False
        row = {'identity_hash': identity, 'attempt_id': str(uuid.uuid4()), 'state': 'submitting',
               'admission_operation_id': admission['operation_id'],
               'admission_execution_id': admission['core_execution_id'],
               'correlation_id': admission['correlation_id'], 'reserved_at': _now(), 'phase': phase, 'binding': copy.deepcopy(binding),
               'phase_payload': copy.deepcopy(payload), 'parent_native_output': copy.deepcopy(output)}
        _set_phase_row(native, phase, row)
        return (row, True), True

    row, first = transaction(reserve)
    if row['state'] in {'completed', 'failed', 'source_requested', 'evidence_ready', 'partial_evidence','action_requested'}:
        return _view(row)

    def commit(decision=None):
        def apply(native, store):
            result_state = _validate_phase_decision(store, native, decision, binding, admission, output, phase, payload) if decision is not None else 'uncertain'
            current = _phase_row(native, phase)
            if current.get('identity_hash') != identity or current.get('attempt_id') != row['attempt_id']:
                raise ValueError('Disposition reservation changed')
            if current['state'] in {'completed', 'failed', 'source_requested', 'evidence_ready', 'partial_evidence','action_requested'}:
                if result_state in {'completed', 'failed', 'source_requested', 'evidence_ready', 'partial_evidence','action_requested'} and current.get('receipt') != decision:
                    raise ValueError('Disposition terminal receipt immutable')
                return current, False
            if decision is None and current['state'] == 'accepted':
                return current, False
            execution = current.get('disposition_execution_id')
            if decision is not None and execution and decision['core_execution_id'] != execution:
                raise ValueError('Disposition execution changed')
            current.update(state=result_state, observed_at=_now())
            if decision is not None:
                current.update(receipt=copy.deepcopy(decision), disposition_execution_id=decision['core_execution_id'])
            return current, True

        return transaction(apply)

    if first:
        try:
            decision = (submit(copy.deepcopy(binding), copy.deepcopy(admission), copy.deepcopy(output)) if phase == 'disposition'
                        else submit(copy.deepcopy(binding), copy.deepcopy(admission), copy.deepcopy(output), copy.deepcopy(payload)))
            transaction(lambda native, store: (_validate_phase_decision(store, native, decision, binding, admission, output, phase, payload), False))
        except Exception:
            # Diagnostic only: the outcome stays 'uncertain' exactly as before, but the cause is no longer silent.
            import logging;logging.getLogger(__name__).exception('core phase %s submit or validation failed request_id=%s', phase, rid)
            return _view(commit(), cached=False)
        return _view(commit(decision), cached=False)

    if reconcile is not None:
        query = {'request_id': rid, 'session_id': binding['session_id'],
                 'conversation_scope_hash': binding['conversation_scope_hash'], 'input_hash': binding['input_hash'],
                 'native_output_receipt': output['native_output_receipt'], 'native_output_hash': _hash(output),
                 'admission_operation_id': admission['operation_id'], 'admission_execution_id': admission['core_execution_id'],
                 'correlation_id': admission['correlation_id'], 'expected_execution_id': row.get('disposition_execution_id'),
                 'workflow_id': workflow_id, 'terminal_node': TERMINAL_NODE, 'phase': phase, 'phase_payload_hash': _hash(payload)}
        try:
            proof = reconcile(copy.deepcopy(query))
            if (not isinstance(proof, dict) or proof.get('method') != 'GET' or proof.get('authenticated') is not True
                    or proof.get('workflow_id') != workflow_id or proof.get('terminal_node') != TERMINAL_NODE
                    or proof.get('finished') is not True or proof.get('execution_status') != 'success'):
                raise ValueError('Disposition recovery lacks exact GET terminal proof')
            decision = proof.get('receipt')
            terminal_state = transaction(lambda native, store: (_validate_phase_decision(store, native, decision, binding, admission, output, phase, payload), False))
            if terminal_state not in {'completed', 'failed', 'source_requested', 'evidence_ready', 'partial_evidence','action_requested'} or proof.get('execution_id') != decision['core_execution_id']:
                raise ValueError('Disposition recovery is not terminal')
            if query['expected_execution_id'] and proof['execution_id'] != query['expected_execution_id']:
                raise ValueError('Disposition recovery execution mismatch')
        except Exception:
            return _view(row)
        return _view(commit(decision))
    result = _view(row)
    if result['state'] == 'submitting':
        result['state'] = 'uncertain'  # Persisted pre-POST reservation after interruption is not permission to resend.
    return result


def resolve_core_disposition(binding, admission, native_output, *, submit, reconcile=None,
                             state_dir=None, workflow_id=DEFAULT_WORKFLOW_ID):
    """Compatibility wrapper; initial disposition remains its original journal slot."""
    return resolve_core_phase(binding, admission, native_output, phase='disposition', submit=submit,
                              reconcile=reconcile, state_dir=state_dir, workflow_id=workflow_id)


class DocumentSourceUncertain(RuntimeError):
    """An already reserved document read is never silently repeated."""


def resolve_document_source_read(binding, admission, output, request, *, read, state_dir=None):
    return _resolve_reserved_source_read(binding,admission,output,request,read=read,state_dir=state_dir,namespace='library_document')

def resolve_brief_source_read(binding, admission, output, request, *, read, state_dir=None):
    return _resolve_reserved_source_read(binding,admission,output,request,read=read,state_dir=state_dir,namespace='daily_brief')


def resolve_record_source_read(binding, admission, output, request, *, read, state_dir=None):
    if not isinstance(request, dict) or request.get('namespace') not in {'office_planner', 'workspace_task', 'task_sources', 'profile_lessons', 'paperclip_retained', 'tool_catalog', 'original_armory', 'original_armory_registry','biggy_notes'}:
        raise ValueError('Record source namespace invalid')
    return _resolve_reserved_source_read(binding, admission, output, request, read=read,
                                         state_dir=state_dir, namespace=request['namespace'])


def _resolve_reserved_source_read(binding, admission, output, request, *, read, state_dir=None, namespace):
    """Use the same native journal to reserve a document read before source I/O."""
    if namespace == 'daily_brief':
        from api.core_brief_source import validate_brief_packet as validate_document_packet
    elif namespace == 'library_document':
        from api.core_document_source import validate_document_packet
    else:
        def validate_document_packet(packet, selected):
            from api.core_source_contract import source_packet_envelope
            _validate_packet(source_packet_envelope(packet), selected, admitted_capabilities=admission.get('source_capabilities'))
    read_key = ('brief_source_read' if namespace == 'daily_brief' else
                'document_source_read' if namespace == 'library_document' else 'record_source_read')
    from api.core_source_contract import source_packet_envelope
    binding,admission,output,request=copy.deepcopy((binding,admission,output,request))
    if not callable(read) or request.get('namespace') != namespace:
        raise ValueError('Source read reservation invalid')
    root=_state_dir_path(state_dir);path=root/'conversation.json'
    identity=_hash({'binding':binding,'admission':admission,'output':output,'request':request})
    rid=binding['request_id']
    def transaction(change):
        with (root/'conversation.lock').open('a+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            store=load_journal(path)
            native=_validate_native(store,binding,admission,output)
            disposition=native.get('core_disposition',{})
            decision=disposition.get('receipt')
            if (disposition.get('state')!='source_requested'
                    or not isinstance(decision,dict) or decision.get('source_request')!=request
                    or _validate_decision(decision,binding,admission,output)!='source_requested'):
                raise ValueError('Document read has no exact retained source request')
            result,changed=change(native)
            if changed:_save(path,store)
            return copy.deepcopy(result)
    def reserve(native):
        prior=native.get(read_key)
        if prior is not None:
            if not isinstance(prior,dict) or prior.get('identity_hash')!=identity:
                raise ValueError('Document read immutable input conflict')
            if prior.get('state')=='completed':
                packet=prior.get('packet')
                validate_document_packet(packet,request)
                if prior.get('packet_hash')!=_hash(packet):
                    raise ValueError('Document read cached packet changed')
                return (prior,False),False
            if prior.get('state') not in {'submitting','uncertain'}:
                raise ValueError('Document read journal state invalid')
            return (prior,False),False
        row={'identity_hash':identity,'attempt_id':str(uuid.uuid4()),'state':'submitting',
             'reserved_at':_now(),'request':request}
        native[read_key]=row
        return (row,True),True
    reserved,owned=transaction(reserve)
    if not owned:
        if reserved['state']=='completed':return copy.deepcopy(reserved['packet'])
        raise DocumentSourceUncertain('Document source read outcome unknown; no second retrieval')
    try:
        packet=(read({'attempt_id': reserved['attempt_id'], 'identity_hash': reserved['identity_hash']})
                if namespace in {'profile_lessons','paperclip_retained','tool_catalog','original_armory', 'original_armory_registry'} else read())
        validate_document_packet(packet,request)
        source_packet_envelope(packet)
    except Exception as exc:
        prerequisite_refused = False
        if namespace == 'original_armory':
            from api.original_v8_directory import OriginalRuntimePrerequisiteRefused
            prerequisite_refused = type(exc) is OriginalRuntimePrerequisiteRefused
        def uncertain(native):
            row=native.get(read_key,{})
            if row.get('identity_hash')!=identity or row.get('attempt_id')!=reserved['attempt_id']:
                raise ValueError('Document read completion ownership changed')
            row.update(state='uncertain',finished_at=_now())
            if prerequisite_refused:
                row['safe_refusal'] = {'code':'ORIGINAL_ARMORY_RUNTIME_UNQUALIFIED',
                    'stage':'before_vendor_import','automatic_retry':False}
            return None,True
        transaction(uncertain)
        raise
    def finish(native):
        row=native.get(read_key,{})
        if (row.get('identity_hash')!=identity or row.get('attempt_id')!=reserved['attempt_id']
                or row.get('state')!='submitting'):
            raise ValueError('Document read completion ownership changed')
        row.update(state='completed',packet=copy.deepcopy(packet),packet_hash=_hash(packet),finished_at=_now())
        return packet,True
    return transaction(finish)
