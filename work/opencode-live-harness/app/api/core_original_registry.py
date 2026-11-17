"""Closed registry request/receipt/context validation; no IO, grant or transport."""

import hashlib
import json
from api import original_v8_registry_contract as wire


def select_from_request(request):
    if type(request) is not dict:
        raise ValueError("registry_request")
    selector = {
        k: v
        for k, v in request.items()
        if k not in ("profile", "session_id", "request_id", "operation_id")
    }
    if wire.canonical(request) != wire.canonical(
        wire.request(
            selector,
            **{
                k: request[k]
                for k in ("profile", "session_id", "request_id", "operation_id")
            },
        )
    ):
        raise ValueError("registry_request")
    return selector


def validate_registry_request(
    request, admitted, *, plan=None, binding=None, operation_id=None
):
    selector = select_from_request(request)
    cap = wire.capability(request["profile"], request["session_id"])
    if wire.canonical(admitted) != wire.canonical([cap]):
        raise ValueError("registry_caps")
    if binding is not None and (
        request["request_id"] != binding["request_id"]
        or request["session_id"] != binding["session_id"]
        or request["operation_id"] != operation_id
        or hashlib.sha256(
            (request["profile"] + ":" + request["session_id"]).encode()
        ).hexdigest()
        != binding["conversation_scope_hash"]
    ):
        raise ValueError("registry_binding")
    if plan is not None and (
        type(plan) is not dict
        or plan.get("allowed_read_tools") != ["records_read"]
        or plan.get("document_read") is not None
        or wire.canonical(plan.get("record_read")) != wire.canonical(selector)
    ):
        raise ValueError("registry_native_plan")
    return cap


def validate_registry_envelope(value, request, admitted):
    from api.core_source_contract import packet_from_core_receipt

    validate_registry_request(request, admitted)
    return wire.validate_packet(packet_from_core_receipt(value), request, admitted)


def is_registry_context(context):
    if type(context) is not dict:
        return False
    snapshot = context.get("snapshot")
    if (
        type(snapshot) is not dict
        or set(snapshot) != {"task_id", "revision", "title", "notes", "provenance"}
        or snapshot["task_id"] != "workspace_general"
        or type(snapshot["revision"]) is not int
        or snapshot["revision"] != 0
        or snapshot["title"] != "Original V8 registry discovery"
        or snapshot["provenance"] != "owner"
    ):
        return False
    try:
        wire.selection(json.loads(snapshot["notes"]))
        return True
    except (ValueError, TypeError):
        return False


REGISTRY_RECORD_READ_SCHEMA = {
    "oneOf": [
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["namespace", "operation", "query", "limit"],
            "properties": {
                "namespace": {"const": wire.NAMESPACE},
                "operation": {"const": "search"},
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "limit": {"const": 8, "type": "integer"},
            },
        },
        {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "namespace",
                "operation",
                "search_request_id",
                "search_revision",
                "candidate_id",
                "candidate_revision",
            ],
            "properties": {
                "namespace": {"const": wire.NAMESPACE},
                "operation": {"const": "detail"},
                "search_request_id": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 128,
                },
                "search_revision": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                "candidate_id": {
                    "type": "string",
                    "pattern": "^registry-[a-f0-9]{64}$",
                },
                "candidate_revision": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
            },
        },
    ]
}
