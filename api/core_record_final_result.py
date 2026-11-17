"""Verify and present a Core-approved canonical-record child interpretation; no I/O."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from datetime import datetime

from api.governed_presentation import attach_presentation_fields

_KEYS = (
    "request_id",
    "session_id",
    "conversation_scope_hash",
    "input_hash",
    "module_context_hash",
    "inference_tier",
)
_NAMESPACES = {"office_planner": "version", "workspace_task": "revision", "biggy_notes":"version"}


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _hash(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _require(condition, reason):
    if not condition:
        raise ValueError("core_record_final_" + reason)


def _hash_scope(profile, sid):
    return hashlib.sha256((profile + ':' + sid).encode()).hexdigest()


def _capabilities(receipt, binding):
    caps = receipt.get("source_capabilities")
    digest = receipt.get("source_capabilities_hash")
    _require(
        isinstance(caps, list) and _text(digest) and _hash(caps) == digest,
        "capabilities_hash",
    )
    seen = set()
    for cap in caps:
        if isinstance(cap,dict) and cap.get('namespace')=='shared_backend':
            # Qualified retained descriptor; never an admission or dispatch path.
            from api.shared_backend_contract import validate_retained_capability
            validate_retained_capability(cap,profile='biggy',session_id=binding['session_id'])
            _require(cap['namespace'] not in seen
                and _hash_scope(cap['profile'],cap['session_id'])==binding['conversation_scope_hash'],
                'shared_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap,dict) and cap.get('namespace')=='original_armory_registry':
            from api.original_v8_registry_contract import capability,canonical
            expected=capability('biggy',binding['session_id'])
            _require(len(caps)==1 and canonical(cap)==canonical(expected)
                and _hash_scope(cap['profile'],cap['session_id'])==binding['conversation_scope_hash'],'rea_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap,dict) and cap.get('namespace')=='original_armory':
            from api.original_v8_directory import Binding,describe_capability,canonical
            expected=describe_capability(Binding('biggy',binding['session_id'],True))
            _require(len(caps)==1 and canonical(cap)==canonical(expected)
                and _hash_scope(cap['profile'],cap['session_id'])==binding['conversation_scope_hash'],'rea_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap, dict) and cap.get('namespace') == 'profile_lessons':
            from api.profile_lesson_source import validate_capability
            validate_capability(cap)
            _require(cap['namespace'] not in seen and cap['session_id'] == binding['session_id']
                and _hash_scope(cap['profile'], cap['session_id']) == binding['conversation_scope_hash'], 'catalog_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap, dict) and cap.get('namespace') == 'paperclip_retained':
            from api.core_retained_source import validate_capability
            validate_capability(cap)
            _require(cap['namespace'] not in seen and cap['session_id'] == binding['session_id']
                and _hash_scope(cap['profile'], cap['session_id']) == binding['conversation_scope_hash'], 'catalog_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap, dict) and cap.get('namespace') == 'tool_catalog':
            from api.tool_armory import validate_catalog_capability
            validate_catalog_capability(cap)
            _require(cap['namespace'] not in seen and cap['session_id'] == binding['session_id']
                and _hash_scope(cap['profile'], cap['session_id']) == binding['conversation_scope_hash'], 'catalog_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap,dict) and cap.get('namespace') == 'daily_brief':
            from api.core_brief_source import validate_brief_capability
            validate_brief_capability(cap)
            _require(cap['namespace'] not in seen and cap['session_id']==binding['session_id']
                and _hash_scope(cap['profile'],cap['session_id'])==binding['conversation_scope_hash'],'brief_capability_binding')
            seen.add(cap['namespace'])
            continue
        if isinstance(cap, dict) and cap.get('namespace') == 'library_document':
            from api.core_document_source import validate_document_capability
            validate_document_capability(cap)
            _require(cap['namespace'] not in seen and cap['session_id'] == binding['session_id']
                     and _hash_scope(cap['profile'], cap['session_id']) == binding['conversation_scope_hash'],
                     'document_capability_binding')
            seen.add(cap['namespace'])
            continue
        expected_keys = {
            "namespace",
            "profile",
            "session_id",
            "qualified",
            "description",
            "operations",
            "revision_field",
            "provenance_fields",
            "owner_approval_coverage",
        }
        _require(
            isinstance(cap, dict)
            and set(cap) == expected_keys
            and _text(cap.get("description")),
            "capability_shape",
        )
        namespace = cap.get("namespace")
        _require(
            namespace in _NAMESPACES
            and namespace not in seen
            and cap.get("session_id") == binding["session_id"]
            and cap.get("qualified") is True
            and isinstance(cap.get("profile"), str)
            and re.fullmatch(r"[-A-Za-z0-9_]{1,64}", cap["profile"])
            and cap.get("operations") == (["list","detail","create","update","delete","restore"] if namespace=="biggy_notes" else ["list", "detail"])
            and cap.get("revision_field") == _NAMESPACES[namespace]
            and cap.get("owner_approval_coverage") == "not_an_approval_queue",
            "capability_binding",
        )
        expected_provenance = (
            ["source", "created", "updated"]
            if namespace in {"office_planner","biggy_notes"}
            else ["provenance", "source_key", "created_at", "updated_at"]
        )
        _require(
            cap.get("provenance_fields") == expected_provenance, "capability_provenance"
        )
        seen.add(namespace)
    _require([c["namespace"] for c in caps] == sorted(seen), "capability_order")
    return caps, digest


def _parent_chain(binding, admission, disposition, evidence):
    _require(
        all(isinstance(v, dict) for v in (binding, admission, disposition, evidence)),
        "parent_shape",
    )
    for key in _KEYS:
        value = binding.get(key)
        _require(
            _text(value)
            and all(r.get(key) == value for r in (admission, disposition, evidence)),
            "parent_binding",
        )
    for key in ("conversation_scope_hash", "input_hash", "module_context_hash"):
        _require(bool(re.fullmatch(r"[0-9a-f]{64}", binding[key])), "parent_hash")
    _require(
        binding["inference_tier"] == "ordinary"
        and _hash(binding.get("module_context")) == binding["module_context_hash"],
        "parent_context",
    )
    _require(
        admission.get("phase") == "admission"
        and admission.get("permitted") is True
        and admission.get("status") == "accepted"
        and admission.get("native_rpc_allowed") is True
        and admission.get("scope_hash") == binding["conversation_scope_hash"]
        and _text(admission.get("core_execution_id"))
        and admission.get("operation_id")
        == "core-admission-" + admission["core_execution_id"]
        and admission.get("module_context") == binding.get("module_context"),
        "parent_admission",
    )
    _require(
        disposition.get("phase") == "disposition"
        and disposition.get("status") == "SOURCE_REQUESTED"
        and disposition.get("permitted") is True
        and disposition.get("final_answer") is False
        and disposition.get("decision_kind") == "governed_read"
        and evidence.get("phase") == "source_result"
        and evidence.get("status") == "EVIDENCE_READY"
        and evidence.get("permitted") is True
        and evidence.get("final_answer") is False,
        "source_phases",
    )
    for receipt in (disposition, evidence):
        _require(
            receipt.get("operation_id") == admission["operation_id"]
            and receipt.get("correlation_id") == admission.get("correlation_id")
            and _text(receipt.get("core_execution_id"))
            and receipt.get("admission_execution_id") == admission["core_execution_id"]
            and receipt.get("producer_kind") == "delegated_native_gpt"
            and receipt.get("named_agent_node_executed") is False,
            "parent_operation",
        )
    _require(
        evidence.get("source_disposition_execution_id")
        == disposition["core_execution_id"],
        "source_execution",
    )
    caps, digest = _capabilities(admission, binding)
    for receipt in (disposition, evidence):
        _require(
            receipt.get("source_capabilities") == caps
            and receipt.get("source_capabilities_hash") == digest,
            "capabilities_binding",
        )
    if "source_capabilities_hash" in binding:
        _require(binding["source_capabilities_hash"] == digest, "capabilities_binding")
    return caps, digest


def _approved_packet(evidence, disposition, binding, caps):
    from api.core_source_contract import packet_from_core_receipt

    packet = packet_from_core_receipt(evidence)
    if isinstance(packet,dict) and packet.get('namespace')=='original_armory_registry':
        from api.core_original_registry import validate_registry_request,validate_registry_envelope
        request=disposition.get('source_request')
        _require(isinstance(disposition.get('full_native_plan'),dict),'rea_native_plan')
        validate_registry_request(request,caps,plan=disposition['full_native_plan'],binding=binding,operation_id=disposition['operation_id'])
        validate_registry_envelope(evidence,request,caps)
        for key,value in {'namespace':packet['namespace'],'profile':packet['profile'],
            'source_revision':packet['source_revision'],'source_observed_at':packet['source_observed_at'],
            'source_complete':packet['complete'],'source_gaps':packet['gaps'],'source_row_count':len(packet['rows'])}.items():
            _require(evidence.get(key)==value,'rea_source_summary')
        _require(evidence.get('owner_approval_coverage')=='not_an_approval_queue','rea_approval_coverage')
        return packet
    if isinstance(packet,dict) and packet.get('namespace')=='original_armory':
        from api.core_original_armory import validate_original_request,validate_original_envelope
        request=disposition.get('source_request')
        _require(isinstance(disposition.get('full_native_plan'),dict),'rea_native_plan')
        validate_original_request(request,caps,plan=disposition['full_native_plan'],binding=binding,operation_id=disposition['operation_id'])
        validate_original_envelope(evidence,request,caps)
        for key,value in {'namespace':packet['namespace'],'profile':packet['profile'],
            'source_revision':packet['source_revision'],'source_observed_at':packet['source_observed_at'],
            'source_complete':packet['complete'],'source_gaps':packet['gaps'],'source_row_count':len(packet['rows'])}.items():
            _require(evidence.get(key)==value,'rea_source_summary')
        _require(evidence.get('owner_approval_coverage')=='not_an_approval_queue','rea_approval_coverage')
        return packet
    if isinstance(packet, dict) and packet.get('namespace') == 'profile_lessons':
        from api.profile_lesson_source import validate_request, validate_envelope
        request = disposition.get('source_request')
        _require(isinstance(disposition.get('full_native_plan'), dict), 'catalog_native_plan')
        validate_request(request, caps, plan=disposition['full_native_plan'], binding=binding,
                                 operation_id=disposition['operation_id'])
        validate_envelope(evidence, request, caps)
        for key, value in {'namespace': packet['namespace'], 'profile': packet['profile'],
                'source_revision': packet['source_revision'], 'source_observed_at': packet['source_observed_at'],
                'source_complete': packet['complete'], 'source_gaps': packet['gaps'],
                'source_row_count': len(packet['rows'])}.items():
            _require(evidence.get(key) == value, 'catalog_source_summary')
        _require(evidence.get('owner_approval_coverage') == 'not_an_approval_queue', 'catalog_approval_coverage')
        return packet
    if isinstance(packet, dict) and packet.get('namespace') == 'paperclip_retained':
        from api.core_retained_source import validate_request, validate_envelope
        request = disposition.get('source_request')
        _require(isinstance(disposition.get('full_native_plan'), dict), 'catalog_native_plan')
        validate_request(request, caps, plan=disposition['full_native_plan'], binding=binding,
                                 operation_id=disposition['operation_id'])
        validate_envelope(evidence, request, caps)
        for key, value in {'namespace': packet['namespace'], 'profile': packet['profile'],
                'source_revision': packet['source_revision'], 'source_observed_at': packet['source_observed_at'],
                'source_complete': packet['complete'], 'source_gaps': packet['gaps'],
                'source_row_count': len(packet['rows'])}.items():
            _require(evidence.get(key) == value, 'catalog_source_summary')
        _require(evidence.get('owner_approval_coverage') == 'not_an_approval_queue', 'catalog_approval_coverage')
        return packet
    if isinstance(packet, dict) and packet.get('namespace') == 'tool_catalog':
        from api.core_tool_catalog import validate_catalog_request, validate_catalog_envelope
        request = disposition.get('source_request')
        _require(isinstance(disposition.get('full_native_plan'), dict), 'catalog_native_plan')
        validate_catalog_request(request, caps, plan=disposition['full_native_plan'], binding=binding,
                                 operation_id=disposition['operation_id'])
        validate_catalog_envelope(evidence, request, caps)
        for key, value in {'namespace': packet['namespace'], 'profile': packet['profile'],
                'source_revision': packet['source_revision'], 'source_observed_at': packet['source_observed_at'],
                'source_complete': packet['complete'], 'source_gaps': packet['gaps'],
                'source_row_count': len(packet['rows'])}.items():
            _require(evidence.get(key) == value, 'catalog_source_summary')
        _require(evidence.get('owner_approval_coverage') == 'not_an_approval_queue', 'catalog_approval_coverage')
        return packet
    if isinstance(packet, dict) and packet.get('namespace') == 'task_sources':
        from api.core_source_contract import validate_task_sources_request, validate_task_sources_packet
        request = disposition.get('source_request')
        _require(isinstance(disposition.get('full_native_plan'), dict), 'task_sources_native_selection')
        validate_task_sources_request(request, caps, disposition.get('full_native_plan'),
                                      binding, disposition['operation_id'])
        def validate_child(envelope, child_request):
            child = envelope['source_packet']
            child_summary = {**envelope, 'namespace': child['namespace'], 'profile': child['profile'],
                'source_revision': child['source_revision'], 'source_observed_at': child['source_observed_at'],
                'source_complete': child['complete'], 'source_gaps': child['gaps'],
                'source_row_count': len(child['rows'])}
            _approved_packet(child_summary, {**disposition, 'source_request': child_request}, binding, caps)
        validate_task_sources_packet(packet, request, validate_child=validate_child)
        for key, value in {'namespace': packet['namespace'], 'profile': packet['profile'],
                'source_revision': packet['source_revision'], 'source_observed_at': packet['source_observed_at'],
                'source_complete': packet['complete'], 'source_gaps': packet['gaps'],
                'source_row_count': len(packet['rows'])}.items():
            _require(evidence.get(key) == value, 'task_sources_source_summary')
        _require(evidence.get('owner_approval_coverage') == 'not_an_approval_queue', 'task_sources_approval_coverage')
        return packet
    if isinstance(packet,dict) and packet.get('namespace') == 'daily_brief':
        from api.core_brief_source import validate_brief_source_request, validate_brief_packet
        request=disposition.get('source_request')
        validate_brief_source_request(request,caps,disposition.get('full_native_plan'),binding,disposition['operation_id'])
        validate_brief_packet(packet,request)
        for key,value in {'namespace':packet['namespace'],'profile':packet['profile'],
                'source_revision':packet['source_revision'],'source_observed_at':packet['source_observed_at'],
                'source_complete':packet['complete'],'source_gaps':packet['gaps'],'source_row_count':len(packet['rows'])}.items():
            _require(evidence.get(key)==value,'brief_source_summary')
        _require(evidence.get('owner_approval_coverage')=='not_an_approval_queue','brief_approval_coverage')
        return packet
    if isinstance(packet, dict) and packet.get('namespace') == 'library_document':
        from api.core_document_source import validate_document_packet, validate_document_source_request
        request = disposition.get('source_request')
        validate_document_source_request(request, caps, disposition.get('full_native_plan'),
                                         binding, disposition['operation_id'])
        validate_document_packet(packet, request)
        if request['document_read']['operation'] == 'detail':
            selected=next(c for c in caps if c['namespace']=='library_document')['selected_document']
            _require(selected['document_revision'] is not None or selected['content_sha256'] is not None
                     or 'prior_revision_unqualified' in packet['gaps'], 'document_prior_revision_gap')
            for row in packet['rows']:
                _require(row['document_revision']==selected['document_revision']
                    and row['provenance']['title']==selected['provenance']['title']
                    and (selected['content_sha256'] is None or row['content_sha256']==selected['content_sha256']),
                    'document_selected_revision')
        for key, value in {'namespace':packet['namespace'],'profile':packet['profile'],
                'source_revision':packet['source_revision'],'source_observed_at':packet['source_observed_at'],
                'source_complete':packet['complete'],'source_gaps':packet['gaps'],
                'source_row_count':len(packet['rows'])}.items():
            _require(evidence.get(key) == value, 'document_source_summary')
        _require(evidence.get('owner_approval_coverage') == 'not_an_approval_queue', 'document_approval_coverage')
        return packet
    keys = {
        "schema",
        "namespace",
        "profile",
        "session_id",
        "request_id",
        "operation_id",
        "source_observed_at",
        "complete",
        "rows",
        "gaps",
        "owner_approval_coverage",
        "source_revision",
    }
    _require(
        isinstance(packet, dict)
        and set(packet) == keys
        and packet.get("schema") == "core.canonical-record-read.v1",
        "packet_shape",
    )
    raw, rows_raw = (
        evidence.get("source_packet_canonical_json"),
        evidence.get("source_rows_canonical_json"),
    )
    _require(
        isinstance(raw, str)
        and isinstance(rows_raw, str)
        and raw == _canonical(packet)
        and rows_raw == _canonical(packet["rows"])
        and hashlib.sha256(raw.encode()).hexdigest()
        == evidence.get("source_packet_hash")
        and hashlib.sha256(rows_raw.encode()).hexdigest() == packet["source_revision"],
        "packet_hash",
    )
    req = disposition.get("source_request")
    _require(isinstance(req, dict), "source_request")
    _require(
        isinstance(packet["namespace"], str)
        and packet["namespace"] in _NAMESPACES
        and isinstance(packet["profile"], str)
        and bool(re.fullmatch(r"[-A-Za-z0-9_]{1,64}", packet["profile"])),
        "packet_profile",
    )
    for key in ("namespace", "profile", "session_id", "request_id", "operation_id"):
        _require(packet.get(key) == req.get(key), "packet_binding")
    _require(
        packet["request_id"] == binding["request_id"]
        and packet["session_id"] == binding["session_id"]
        and packet["operation_id"] == disposition["operation_id"]
        and hashlib.sha256(
            (packet["profile"] + ":" + binding["session_id"]).encode()
        ).hexdigest()
        == binding["conversation_scope_hash"]
        and any(
            c["namespace"] == packet["namespace"] and c["profile"] == packet["profile"]
            for c in caps
        ),
        "packet_profile",
    )
    _require(
        type(packet["complete"]) is bool
        and isinstance(packet["gaps"], list)
        and all(g == "row_limit" for g in packet["gaps"])
        and packet["complete"] == (not packet["gaps"])
        and packet["owner_approval_coverage"] == "not_an_approval_queue",
        "packet_coverage",
    )
    _require(_text(packet["source_observed_at"]), "packet_clock")
    try:
        observed = datetime.fromisoformat(
            packet["source_observed_at"].replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise ValueError("core_record_final_packet_clock") from exc
    _require(observed.tzinfo is not None, "packet_clock")
    _require(
        isinstance(packet["rows"], list)
        and type(req.get("limit")) is int
        and 1 <= req["limit"] <= 100
        and len(packet["rows"]) <= req["limit"],
        "packet_limit",
    )
    seen = set()
    for row in packet["rows"]:
        allowed = (
            {
                "id",
                "title",
                "status",
                "priority",
                "notes",
                "source",
                "waiting_on",
                "project",
                "review_project_id",
                "due",
                "timezone",
                "created",
                "updated",
                "version",
            }
            if packet["namespace"] in {"office_planner","biggy_notes"}
            else {
                "id",
                "project_id",
                "title",
                "status",
                "priority",
                "notes",
                "revision",
                "created_at",
                "updated_at",
                "provenance",
                "source_key",
            }
        )
        if packet["namespace"]=="biggy_notes":
            allowed={"id","title","body","folder_id","links","created","updated","deleted_at","version","status","source"}
        allowed |= {"source_id", "record_revision", "owner_approval_state"}
        _require(isinstance(row, dict) and set(row) == allowed, "row_shape")
        ident = row.get("id")
        _require(
            isinstance(ident, str)
            and re.fullmatch(r"[-A-Za-z0-9_]{1,128}", ident)
            and ident not in seen
            and isinstance(row.get("title"), str)
            and isinstance(row.get("status"), str)
            and type(row.get("record_revision")) is int
            and 1 <= row["record_revision"] <= 9007199254740991
            and type(row.get(_NAMESPACES[packet["namespace"]])) is int
            and row["record_revision"] == row[_NAMESPACES[packet["namespace"]]]
            and row.get("source_id")
            == packet["namespace"] + ":" + packet["profile"] + ":" + ident
            and row.get("owner_approval_state") == "unqualified",
            "row_binding",
        )
        _require(len(_canonical(row).encode()) <= (600000 if packet["namespace"]=="biggy_notes" else 32768), "row_limit")
        if req.get("record_id") is not None:
            _require(
                ident == req["record_id"]
                and row["record_revision"] == req.get("expected_revision"),
                "row_revision",
            )
        if req.get("status") is not None:
            _require(row["status"] == req["status"], "row_status")
        seen.add(ident)
    _require(req.get("record_id") is None or len(packet["rows"]) <= 1, "detail_count")
    for key, value in (
        ("namespace", packet["namespace"]),
        ("profile", packet["profile"]),
        ("source_revision", packet["source_revision"]),
        ("source_observed_at", packet["source_observed_at"]),
        ("source_complete", packet["complete"]),
        ("source_gaps", packet["gaps"]),
        ("source_row_count", len(packet["rows"])),
    ):
        _require(evidence.get(key) == value, "source_summary")
    return packet


def _parent_native(primary, disposition, binding):
    output = disposition.get("native_output")
    _require(
        isinstance(primary, dict)
        and isinstance(output, dict)
        and output.get("decision_kind") == "governed_read"
        and output.get("gpt_planning") == disposition.get("full_native_plan")
        and output.get("module_context") == binding.get("module_context"),
        "parent_native_plan",
    )
    receipt = output.get("native_output_receipt")
    timing = primary.get("timing")
    _require(
        isinstance(receipt, dict)
        and isinstance(timing, dict)
        and primary.get("backend") == "gpt"
        and primary.get("delivery_state") == "completed"
        and timing.get("request_id") == binding["request_id"],
        "parent_native",
    )
    for key in (
        "request_id",
        "session_id",
        "conversation_scope_hash",
        "input_hash",
        "inference_tier",
    ):
        _require(receipt.get(key) == binding[key], "parent_native_binding")
    _require(
        receipt.get("reasoning_authority") == "native_frontier_gpt",
        "parent_native_authority",
    )
    for native_key, receipt_key in (
        ("native_thread_id", "native_receiver"),
        ("native_turn_id", "native_turn_id"),
        ("response_id", "native_response_id"),
    ):
        _require(
            _text(receipt.get(receipt_key))
            and timing.get(native_key) == receipt[receipt_key],
            "parent_native_identity",
        )
    return copy.deepcopy(receipt)


def _record_citations(result, packet):
    if packet.get('namespace')=='original_armory_registry':
        return []
    if packet.get('namespace')=='original_armory':
        return []
    if packet.get('namespace') in {'profile_lessons','tool_catalog','paperclip_retained'}:
        # Catalog IDs/SHA revisions remain in retained evidence; never fabricate task citations.
        return []
    if packet.get('namespace') == 'daily_brief':
        from api.core_brief_source import brief_citations
        return brief_citations(packet,result.get('citations'))
    if packet.get('namespace') == 'library_document':
        from api.core_document_source import document_citations
        return document_citations(packet, result.get('citations'))
    if packet.get('namespace') == 'task_sources':
        references = [reference for entry in packet['rows'] if entry['source_evidence'] is not None
                      for reference in _record_citations({}, entry['source_evidence']['source_packet'])]
    else:
        references = [
            {
                "kind": "record",
                "source_id": row["source_id"],
                "namespace": packet["namespace"],
                "profile": packet["profile"],
                "record_id": row["id"],
                "record_revision": row["record_revision"],
                "source_observed_at": packet["source_observed_at"],
            }
            for row in packet["rows"]
        ]
    provided = result.get("citations")
    if provided is None:
        return references  # Packet provenance, not invented URLs or per-claim model citations.
    _require(isinstance(provided, list), "record_citations")
    required = {"source_id", "record_revision", "source_observed_at"}
    allowed = required | {"kind", "namespace", "profile", "record_id"}
    normalized = []
    seen = set()
    for citation in provided:
        _require(
            isinstance(citation, dict)
            and required <= set(citation) <= allowed
            and type(citation.get("record_revision")) is int,
            "record_citation_binding",
        )
        matches = [
            reference
            for reference in references
            if all(reference.get(k) == v for k, v in citation.items())
        ]
        _require(
            len(matches) == 1 and matches[0]["source_id"] not in seen,
            "record_citation_binding",
        )
        normalized.append(copy.deepcopy(matches[0]))
        seen.add(matches[0]["source_id"])
    _require(not references or bool(provided), "record_citations_missing")
    return normalized


def adapt_core_record_final_result(
    native_primary,
    core_result,
    *,
    binding,
    admission_receipt,
    source_disposition_receipt,
    source_result_receipt,
    native_output,
    interpretation_admission_receipt=None,
):
    """Accept only exact final_disposition + actual child grant over an approved packet."""
    _require(isinstance(core_result, dict), "result_shape")
    if isinstance(native_output, dict) and "native_output" in native_output:
        wrapper = native_output
        _require(
            set(wrapper) == {"native_output", "interpretation_admission_receipt"},
            "child_output_wrapper",
        )
        _require(
            interpretation_admission_receipt is None
            or interpretation_admission_receipt
            == wrapper.get("interpretation_admission_receipt"),
            "child_grant_wrapper",
        )
        interpretation_admission_receipt = wrapper.get(
            "interpretation_admission_receipt"
        )
        native_output = wrapper.get("native_output")
    a, d, e, r = (
        admission_receipt,
        source_disposition_receipt,
        source_result_receipt,
        core_result,
    )
    if e is None and r.get("phase") == "source_result":
        e = r
    caps, cap_hash = _parent_chain(binding, a, d, e)
    packet = _approved_packet(e, d, binding, caps)
    parent_native = _parent_native(native_primary, d, binding)
    for key in _KEYS:
        _require(r.get(key) == binding[key], "final_parent_binding")
    _require(
        r.get("permitted") is True
        and r.get("producer_kind") == "delegated_native_gpt"
        and r.get("named_agent_node_executed") is False
        and r.get("operation_id") == a["operation_id"]
        and r.get("correlation_id") == a["correlation_id"]
        and r.get("admission_execution_id") == a["core_execution_id"]
        and r.get("source_disposition_execution_id") == d["core_execution_id"]
        and r.get("source_packet_hash") == e["source_packet_hash"]
        and r.get("source_capabilities_hash") == cap_hash
        and r.get("source_capabilities") == caps
        and _text(r.get("core_execution_id")),
        "final_operation",
    )
    for key in (
        "namespace",
        "profile",
        "source_revision",
        "source_observed_at",
        "source_complete",
        "source_gaps",
        "source_row_count",
    ):
        _require(r.get(key) == e.get(key), "final_source_summary")
    completed = False
    child_receipt = None
    child_grant = None
    text = ""
    if r.get("phase") == "source_result":
        _require(
            r == e
            and r.get("status") == "EVIDENCE_READY"
            and r.get("final_answer") is False,
            "not_final_evidence",
        )
    else:
        _require(
            r.get("phase") == "final_disposition"
            and r.get("decision_kind") == "source_answer"
            and r.get("status")
            == ("COMPLETED" if packet["complete"] else "PARTIAL_EVIDENCE")
            and r.get("final_answer") is packet["complete"]
            and r.get("answer_scope") == ("qualified_profile_lesson_knowledge_only" if packet["namespace"]=="profile_lessons" else "qualified_paperclip_retained_evidence_only" if packet["namespace"]=="paperclip_retained" else "qualified_original_armory_registry_discovery_only" if packet["namespace"]=="original_armory_registry" else "qualified_original_armory_directory_only" if packet["namespace"]=="original_armory" else "qualified_tool_catalog_metadata_only"
                if packet['namespace'] == 'tool_catalog' else ("qualified_library_documents_only"
                if packet['namespace'] == 'library_document' else ("qualified_daily_brief_sources_only"
                if packet['namespace'] == 'daily_brief' else ("canonical_task_sources_only"
                if packet['namespace'] == 'task_sources' else "canonical_task_records_only")))),
            "final_phase",
        )
        _require(
            isinstance(native_output, dict)
            and set(native_output)
            == {"decision_kind", "conversation_reply", "interpretation_receipt"}
            and native_output.get("decision_kind") == "source_answer",
            "child_output",
        )
        child_receipt = native_output.get("interpretation_receipt")
        fields = {
            "parent_request_id",
            "operation_id",
            "source_packet_hash",
            "source_result_execution_id",
            "request_id",
            "session_id",
            "conversation_scope_hash",
            "input_hash",
            "native_receiver",
            "native_turn_id",
            "native_response_id",
            "inference_tier",
            "reasoning_authority",
        }
        _require(
            isinstance(child_receipt, dict)
            and set(child_receipt) == fields
            and r.get("interpretation_receipt") == child_receipt,
            "child_receipt",
        )
        expected_child = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                "biggy-core-source:"
                + binding["conversation_scope_hash"]
                + ":"
                + binding["request_id"]
                + ":"
                + a["operation_id"]
                + ":"
                + e["source_packet_hash"],
            )
        )
        for key, value in (
            ("parent_request_id", binding["request_id"]),
            ("operation_id", a["operation_id"]),
            ("source_packet_hash", e["source_packet_hash"]),
            ("source_result_execution_id", e["core_execution_id"]),
            ("request_id", expected_child),
            ("session_id", binding["session_id"]),
            ("conversation_scope_hash", binding["conversation_scope_hash"]),
            ("inference_tier", "ordinary"),
            ("reasoning_authority", "native_frontier_gpt"),
        ):
            _require(child_receipt.get(key) == value, "child_binding")
        _require(
            isinstance(child_receipt.get("input_hash"), str)
            and re.fullmatch(r"[0-9a-f]{64}", child_receipt["input_hash"])
            and all(
                _text(child_receipt.get(k))
                for k in ("native_receiver", "native_turn_id", "native_response_id")
            )
            and r.get("source_result_execution_id") == e["core_execution_id"],
            "child_native_identity",
        )
        child_grant = interpretation_admission_receipt
        _require(
            isinstance(child_grant, dict)
            and child_grant.get("phase") == "admission"
            and child_grant.get("permitted") is True
            and child_grant.get("status") == "accepted"
            and child_grant.get("native_rpc_allowed") is True
            and _text(child_grant.get("core_execution_id"))
            and child_grant.get("operation_id")
            == "core-admission-" + child_grant["core_execution_id"]
            and child_grant.get("request_id") == expected_child
            and child_grant.get("session_id") == binding["session_id"]
            and child_grant.get("conversation_scope_hash")
            == binding["conversation_scope_hash"]
            and child_grant.get("scope_hash") == binding["conversation_scope_hash"]
            and child_grant.get("input_hash") == child_receipt["input_hash"]
            and child_grant.get("inference_tier") == "ordinary"
            and child_grant.get("module_context") is None
            and child_grant.get("module_context_hash") == _hash(None)
            and r.get("interpretation_admission_execution_id")
            == child_grant["core_execution_id"]
            and r.get("interpretation_operation_id") == child_grant["operation_id"],
            "child_admission",
        )
        if (
            "source_capabilities" in child_grant
            or "source_capabilities_hash" in child_grant
        ):
            _capabilities(child_grant, binding)
        text = native_output.get("conversation_reply")
        _require(
            _text(text)
            and text.strip() != "AGENT_TURN"
            and r.get("conversation_reply") == text,
            "source_answer",
        )
        completed = packet["complete"]
    out = {
        "handled": True,
        "ok": completed,
        "pending": False,
        "terminal": True,
        "final_answer": completed,
        "status": "COMPLETED" if completed else "NO_VERIFIED_EVIDENCE",
        "response_status": "COMPLETED" if completed else "NO_VERIFIED_EVIDENCE",
        "source_status": r["status"],
        "backend": "governed_pa",
        "execution_backend": "governed_pa",
        "delivery_state": "completed" if completed else "governed_read_failed",
        "reply": text if completed else "",
        "spoken_text": text if completed else "",
        "spoken_reply": text if completed else "",
        "agent_handoff": False,
        "suppress_speech": not completed,
        "question_retained": not completed,
        "request_id": binding["request_id"],
        "session_id": binding["session_id"],
        "operation_id": a["operation_id"],
        "correlation_id": a["correlation_id"],
        "governed_handoff_request_id": binding["request_id"],
        "core_admission_receipt": copy.deepcopy(a),
        "core_source_disposition_receipt": copy.deepcopy(d),
        "core_source_result_receipt": copy.deepcopy(e),
        "core_disposition_receipt": copy.deepcopy(r),
        "native_planning_receipt": {
            **parent_native,
            "journal_reply": native_primary.get("reply"),
            "history_acknowledgement_performed": False,
        },
        "interpretation_receipt": copy.deepcopy(child_receipt),
        "interpretation_admission_receipt": copy.deepcopy(child_grant),
        "source_packet_hash": e["source_packet_hash"],
        "source_complete": packet["complete"],
        "source_gaps": copy.deepcopy(packet["gaps"]),
        "owner_approval_coverage": "not_an_approval_queue",
        "timing": {
            **copy.deepcopy(native_primary["timing"]),
            "lane": ("governed_pa_core_document_final" if packet['namespace'] == 'library_document'
                     else "governed_pa_core_record_final"),
            "operation_id": a["operation_id"],
            "correlation_id": a["correlation_id"],
        },
        "citations": _record_citations(r, packet) if completed else [],
        "error": None if completed else "NO_VERIFIED_EVIDENCE",
    }
    if packet['namespace'] == 'library_document':
        out['capability_owners']={'rag':'argus'}
    if completed and packet['namespace'] == 'library_document' and len(packet['rows']) == 1:
        row=packet['rows'][0]
        provenance=row['provenance']
        out['active_document']={'source':row['source'],'title':provenance['title'],
            'url':provenance['url'],'document_kind':'manual',
            'content_sha256':row['content_sha256']}
        if row['document_revision'] is not None:
            out['active_document']['revision']=row['document_revision']
    if packet['namespace'] in {'profile_lessons','paperclip_retained','daily_brief', 'tool_catalog', 'original_armory', 'original_armory_registry'}:
        out['source_packet']=copy.deepcopy(packet)
        out['source_packet_canonical_json']=_canonical(packet)
        out['source_revision']=packet['source_revision']
    if packet['namespace'] == 'tool_catalog':
        out["evidence"] = copy.deepcopy(packet)
    if completed:
        out["evidence"] = copy.deepcopy(packet)
        out["source_packet"] = copy.deepcopy(packet)
        attach_presentation_fields(out, copy.deepcopy(r))
        out.update(reply=text, spoken_text=text, spoken_reply=text)
    else:
        out["core_terminal_reason"] = (
            "source_interpretation_not_final"
            if r["phase"] == "source_result"
            else "partial_source_coverage"
        )
    return out
