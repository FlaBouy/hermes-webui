"""REA-only existing source-phase validation; no grants, IO, models or execution."""

from __future__ import annotations
import hashlib
import json
from api.original_v8_directory import (
    SELECTION,
    validate_request,
    validate_selection,
    validate_packet,
)
from api.core_source_contract import packet_from_core_receipt


def validate_original_request(
    request, admitted, *, plan=None, binding=None, operation_id=None
):
    cap = validate_request(request, admitted)
    if binding is not None and (
        request["request_id"] != binding["request_id"]
        or request["session_id"] != binding["session_id"]
        or request["operation_id"] != operation_id
        or hashlib.sha256(
            (request["profile"] + ":" + request["session_id"]).encode()
        ).hexdigest()
        != binding["conversation_scope_hash"]
    ):
        raise ValueError("rea_request_identity_mismatch")
    if plan is not None:
        if (
            not isinstance(plan, dict)
            or plan.get("allowed_read_tools") != ["records_read"]
            or plan.get("document_read") is not None
            or validate_selection(plan.get("record_read")) != SELECTION
        ):
            raise ValueError("rea_native_plan_invalid")
    return cap


def validate_original_envelope(value, request, admitted):
    validate_original_request(request, admitted)
    packet = packet_from_core_receipt(value)
    return validate_packet(packet, request, admitted)


def is_original_context(context):
    """Selector intent only. Server registration+Core independently grant reads."""
    if not isinstance(context, dict):
        return False
    s = context.get("snapshot")
    if (
        not isinstance(s, dict)
        or set(s) != {"task_id", "revision", "title", "notes", "provenance"}
        or s["task_id"] != "workspace_general"
        or type(s["revision"]) is not int
        or s["revision"] != 0
        or s["title"] != "Original V8 Tool Armory"
        or s["provenance"] != "owner"
    ):
        return False
    try:
        return validate_selection(json.loads(s["notes"])) == SELECTION
    except (ValueError, TypeError):
        return False
