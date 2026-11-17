"""Closed catalog validation shared by the existing runtime, journal and final adapter."""
from __future__ import annotations

import copy
import hashlib
from api.core_source_contract import canonical_json, packet_from_core_receipt
from api.tool_armory import (validate_catalog_capability, validate_catalog_packet,
                             validate_selection, _read_selection)


def catalog_capability(admitted, *, profile, session_id):
    if not isinstance(admitted, list):
        raise ValueError('catalog_actual_admitted_capabilities_required')
    matches = [cap for cap in admitted if isinstance(cap, dict) and cap.get('namespace') == 'tool_catalog']
    if len(matches) != 1:
        raise ValueError('catalog_admitted_capability_missing_or_duplicated')
    cap = validate_catalog_capability(matches[0])
    if cap['profile'] != profile or cap['session_id'] != session_id:
        raise ValueError('catalog_admitted_profile_session_mismatch')
    return cap


def validate_catalog_request(request, admitted, *, plan=None, binding=None, operation_id=None):
    if not isinstance(request, dict):
        raise ValueError('catalog_source_request_invalid')
    cap = catalog_capability(admitted, profile=request.get('profile'), session_id=request.get('session_id'))
    _read_selection(request, profile=cap['profile'], session_id=cap['session_id'])
    if binding is not None:
        if (request['request_id'] != binding['request_id'] or request['session_id'] != binding['session_id']
                or request['operation_id'] != operation_id
                or hashlib.sha256((cap['profile'] + ':' + cap['session_id']).encode()).hexdigest()
                    != binding['conversation_scope_hash']):
            raise ValueError('catalog_source_request_identity_mismatch')
    if plan is not None:
        if not isinstance(plan, dict) or plan.get('allowed_read_tools') != ['records_read'] or plan.get('document_read') is not None:
            raise ValueError('catalog_native_plan_requires_only_records_read')
        selection = validate_selection(plan.get('record_read'))
        if selection['operation'] == 'list':
            selection['limit'] = selection.get('limit', 100)
        expected = {**{key: request[key] for key in ('profile', 'session_id', 'request_id', 'operation_id')}, **selection}
        if canonical_json(expected) != canonical_json(request):
            raise ValueError('catalog_source_request_native_selection_mismatch')
    return cap


def validate_catalog_envelope(envelope, request, admitted):
    cap = validate_catalog_request(request, admitted)
    packet = packet_from_core_receipt(envelope)
    validate_catalog_packet(packet, capability=cap, request=request, admitted_core_capabilities=admitted)
    return copy.deepcopy(packet)
