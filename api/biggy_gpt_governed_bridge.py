"""Native GPT session → governed read-tool envelope (source-bound receipts only)."""

from __future__ import annotations

import hashlib
import copy
import re
from pathlib import Path
from typing import Any

from api.biggy_gpt import (
    begin_governed_handoff,
    consume_governed_handoff,
    get_scoped_gpt_request_row,
)
from api.biggy_gpt_governed_plan import PLAN_SCHEMA_VERSION, validate_governed_read_plan

PENDING_ATTR = "_gpt_governed_handoff_pending"
ENVELOPE_ATTR = "_gpt_pa_plan_envelope"

_HEAVY_EXPLICIT = (
    r"(?i)^(?:/heavy-inference\b|use\s+heavy\s+inference\b(?:\s+for\s+this\s+(?:turn|request))?)"
)


def heavy_inference_tier_requested(
    user_message: str,
    *,
    env_flag: bool = False,
    session_flag: bool = False,
) -> bool:
    """Heavy tier only when the owner explicitly selects it (not incidental mentions)."""
    if env_flag or session_flag:
        return True
    text = str(user_message or "").strip()
    return bool(re.match(_HEAVY_EXPLICIT, text))


def _gpt_planning_from_native_receipt(row: dict[str, Any], plan: dict[str, Any], *, inference_tier: str) -> dict[str, Any]:
    native_receiver = str(row.get("native_thread_id") or "").strip()
    body: dict[str, Any] = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "provenance": str(plan.get("provenance") or "native_gpt_dynamic_tool"),
        "tier": inference_tier,
        "native_receiver": native_receiver,
        "native_turn_id": str(row.get("native_turn_id") or ""),
        "native_response_id": str(row.get("response_id") or ""),
        "handoff_request_id": str(row.get("request_id") or ""),
        "read_objective": plan["read_objective"],
        "structured_intent": plan["structured_intent"],
        "allowed_read_tools": plan["allowed_read_tools"],
    }
    for key in (
        "delivery_presentation",
        "weather_operation",
        "weather_parameters",
        "owner_request_verbatim",
        "calendar_window",
        "clock_parameters",
        "route_parameters",
        "record_read",
        "document_read",
        "notes_action",
        "shared_call",
        "rail_read",
        "task_preview_navigation",
    ):
        if plan.get(key) is not None:
            body[key] = plan[key]
    return body


def envelope_from_native_receipt(row: dict[str, Any], plan: dict[str, Any], *, inference_tier: str = "ordinary") -> dict[str, Any]:
    native_receiver = str(row.get("native_thread_id") or "").strip()
    if not native_receiver:
        raise ValueError("native_receiver_missing")
    return {
        "inference_tier": inference_tier,
        "bound_request_id": str(row.get("request_id") or ""),
        "bound_scope_hash": str(row.get("scope_hash") or ""),
        "gpt_planning": _gpt_planning_from_native_receipt(row, plan, inference_tier=inference_tier),
    }


def provider_unavailable_envelope(
    *,
    handoff_request_id: str,
    gpt_fallback_reason: str | None,
    conversation_scope: str,
) -> dict[str, Any]:
    """No fabricated GPT plan when native GPT never produced a turn."""
    scope_hash = hashlib.sha256(conversation_scope.encode()).hexdigest()
    body: dict[str, Any] = {
        "inference_tier": "ordinary",
        "bound_request_id": handoff_request_id,
        "bound_scope_hash": scope_hash,
        "gpt_primary_unavailable": True,
    }
    if gpt_fallback_reason:
        body["gpt_fallback_reason"] = gpt_fallback_reason
    return body


def record_pending_gpt_handoff(
    session,
    *,
    request_id: str,
    conversation_scope: str,
    user_message: str,
    delivery_state: str,
    gpt_fallback_reason: str | None = None,
    inference_tier: str | None = None,
) -> None:
    if not request_id or not conversation_scope:
        return
    reason = "provider_unavailable" if delivery_state == "provider_unavailable" else "agent_turn"
    from api.workspace_discussion import workspace_context_for_core
    module_context = workspace_context_for_core(session, request_id, conversation_scope)
    setattr(
        session,
        PENDING_ATTR,
        {
            "request_id": request_id,
            "conversation_scope": conversation_scope,
            "user_message": user_message,
            "delivery_state": delivery_state,
            "reason": reason,
            "gpt_fallback_reason": gpt_fallback_reason,
            "inference_tier": inference_tier,
            "module_context": module_context,
        },
    )


def finalize_handoff_for_governed_run(
    session,
    user_message: str,
    *,
    active_request_id: str | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Start/consume handoff exactly once; attach source-bound PA envelope or blocked result."""
    pending = getattr(session, PENDING_ATTR, None)
    if not isinstance(pending, dict):
        return {"ok": True, "skipped": True}
    rid = str(pending.get("request_id") or active_request_id or "").strip()
    scope = str(pending.get("conversation_scope") or "").strip()
    if active_request_id and rid and active_request_id != rid:
        return {
            "ok": False,
            "status": "governed_handoff_request_mismatch",
            "error": "Governed handoff request_id does not match the active chat turn.",
            "request_id": active_request_id,
        }
    if not rid or not scope:
        return {
            "ok": False,
            "status": "governed_handoff_incomplete",
            "error": "Governed handoff is missing request identity or conversation scope.",
            "request_id": rid or active_request_id,
        }
    reason = pending.get("reason")
    tier = "heavy" if str(pending.get("inference_tier") or "") == "heavy" else "ordinary"
    if tier == "ordinary" and heavy_inference_tier_requested(user_message):
        tier = "heavy"
    try:
        context = pending.get("module_context")
        from api.workspace_discussion import WORKSPACE_TURN_ATTR
        if getattr(session, WORKSPACE_TURN_ATTR, None) is not None and context is None:
            raise ValueError("workspace_core_context_missing")
        if context is not None:
            from api.workspace_discussion import validate_workspace_core_context, workspace_context_for_core
            context = validate_workspace_core_context(context, session, rid, scope)
            current = workspace_context_for_core(session, rid, scope)
            if current != context:
                raise ValueError("workspace_core_context_stale")
        if str(pending.get("user_message") or "") != str(user_message):
            raise ValueError("governed_handoff_objective_mismatch")
        if reason == "agent_turn":
            begin_governed_handoff(rid, conversation_scope=scope, state_dir=state_dir)
            row = get_scoped_gpt_request_row(rid, conversation_scope=scope, state_dir=state_dir)
            plan_raw = row.get("governed_plan")
            if not isinstance(plan_raw, dict):
                return {
                    "ok": False,
                    "status": "native_governed_plan_missing",
                    "error": "Native GPT did not produce a validated governed read plan for this handoff.",
                    "request_id": rid,
                }
            provenance = plan_raw.get("provenance")
            plan = validate_governed_read_plan({k: v for k, v in plan_raw.items() if k != "provenance"})
            if provenance:
                plan["provenance"] = provenance
            if row.get("request_id") != rid or row.get("scope_hash") != hashlib.sha256(scope.encode()).hexdigest():
                raise ValueError("native_receipt_identity_mismatch")
            envelope = envelope_from_native_receipt(row, plan, inference_tier=tier)
            consumed = consume_governed_handoff(rid, conversation_scope=scope, state_dir=state_dir)
            if not consumed:
                return {
                    "ok": False,
                    "status": "governed_handoff_already_started",
                    "error": "This native governed handoff was already consumed for a prior run.",
                    "request_id": rid,
                }
        else:
            envelope = provider_unavailable_envelope(
                handoff_request_id=rid,
                gpt_fallback_reason=pending.get("gpt_fallback_reason"),
                conversation_scope=scope,
            )
        if context is not None:
            envelope["module_context"] = copy.deepcopy(context)
            if isinstance(envelope.get("gpt_planning"), dict):
                envelope["gpt_planning"]["module_context"] = copy.deepcopy(context)
        setattr(session, ENVELOPE_ATTR, envelope)
        try:
            delattr(session, PENDING_ATTR)
        except AttributeError:
            setattr(session, PENDING_ATTR, None)
        return {"ok": True, "envelope": envelope, "request_id": rid}
    except ValueError as exc:
        return {
            "ok": False,
            "status": "governed_handoff_blocked",
            "error": str(exc),
            "request_id": rid,
        }


def enrich_pa_core_payload(
    payload: dict[str, Any],
    session,
    *,
    handoff_request_id: str | None = None,
) -> dict[str, Any]:
    env = getattr(session, ENVELOPE_ATTR, None)
    if not isinstance(env, dict):
        return payload
    bound_rid = str(env.get("bound_request_id") or env.get("gpt_planning", {}).get("handoff_request_id") or "")
    if handoff_request_id and bound_rid and handoff_request_id != bound_rid:
        raise ValueError("governed_envelope_request_mismatch")
    context = env.get("module_context")
    if context is not None:
        from api.workspace_discussion import validate_workspace_core_context
        if not handoff_request_id or not bound_rid:
            raise ValueError("governed_context_request_missing")
        profile = str(getattr(session, "profile", None) or "default").strip().lower()
        scope = f"{profile}:{getattr(session, 'session_id', '')}"
        context = validate_workspace_core_context(context, session, bound_rid, scope)
        if (payload.get("session_id") != context["session_id"]
                or not isinstance(payload.get("authority"), str)
                or not payload["authority"].startswith("owner_")
                or env.get("bound_scope_hash") != context["conversation_scope_hash"]):
            raise ValueError("governed_context_authority_mismatch")
        if env.get("gpt_planning", {}).get("module_context") not in (None, context):
            raise ValueError("governed_context_plan_mismatch")
    out = copy.deepcopy(payload)
    for key, value in env.items():
        if key.startswith("bound_"):
            continue
        out[key] = copy.deepcopy(value)
    return out


def clear_pa_plan_envelope(session, *, handoff_request_id: str) -> None:
    env = getattr(session, ENVELOPE_ATTR, None)
    if not isinstance(env, dict):
        return
    bound = str(env.get("bound_request_id") or env.get("gpt_planning", {}).get("handoff_request_id") or "")
    if bound and bound == handoff_request_id:
        try:
            delattr(session, ENVELOPE_ATTR)
        except AttributeError:
            setattr(session, ENVELOPE_ATTR, None)


def native_output_for_core_disposition(
    session,
    *,
    request_id: str,
    conversation_scope: str,
    expected_input_hash: str,
    native_result: dict[str, Any],
    module_context: dict[str, Any] | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Stage source-bound frontier output for Core disposition; performs no tools or transport.

    Root/updater must adopt the output fields with paired Core validation before wiring.
    expected_input_hash is the input binding captured at admission, never model-supplied.
    This helper does not claim that admission occurred or that Core accepted this output.
    """
    from api.workspace_discussion import WORKSPACE_TURN_ATTR, validate_workspace_core_context

    if bool(getattr(session, "_gpt_heavy_inference_selected", False)):
        raise ValueError("native_core_output_requires_explicit_heavy_path")
    profile = str(getattr(session, "profile", None) or "default").strip().lower()
    sid = str(getattr(session, "session_id", "") or "")
    if not request_id or not sid or conversation_scope != f"{profile}:{sid}":
        raise ValueError("native_core_output_identity_mismatch")
    if not re.fullmatch(r"[0-9a-f]{64}", str(expected_input_hash or "")):
        raise ValueError("native_core_input_binding_missing")
    row = get_scoped_gpt_request_row(request_id, conversation_scope=conversation_scope, state_dir=state_dir)
    scope_hash = hashlib.sha256(conversation_scope.encode()).hexdigest()
    if (row.get("request_id") != request_id or row.get("scope_hash") != scope_hash
            or row.get("input_hash") != expected_input_hash or row.get("state") != "completed"):
        raise ValueError("native_core_receipt_binding_mismatch")
    for field in ("native_thread_id", "native_turn_id", "response_id"):
        if not isinstance(row.get(field), str) or not row[field].strip():
            raise ValueError("native_core_receipt_incomplete")
    if not isinstance(native_result, dict):
        raise ValueError("native_core_result_invalid")
    timing = native_result.get("timing")
    if (not isinstance(timing, dict) or timing.get("request_id") != request_id
            or timing.get("native_thread_id") != row["native_thread_id"]
            or timing.get("native_turn_id") != row["native_turn_id"]
            or timing.get("response_id") != row["response_id"]
            or native_result.get("backend") != "gpt"
            or native_result.get("delivery_state") != "completed"
            or native_result.get("reply") != row.get("reply")):
        raise ValueError("native_core_result_receipt_mismatch")
    if getattr(session, WORKSPACE_TURN_ATTR, None) is not None and module_context is None:
        raise ValueError("native_core_module_binding_missing")
    context = (validate_workspace_core_context(module_context, session, request_id, conversation_scope)
               if module_context is not None else None)
    native_plan = row.get("governed_plan")
    if native_plan is not None and not isinstance(native_plan, dict):
        raise ValueError("native_core_plan_invalid")
    if isinstance(native_plan, dict):
        plan = validate_governed_read_plan({k: v for k, v in native_plan.items() if k != "provenance"}, retained_shared_admission=row.get("core_admission"))
        if native_plan.get("provenance"):
            plan["provenance"] = native_plan["provenance"]
        # Same existing native plan fields; Core chooses the data source/executor.
        output = {"decision_kind": ("task_preview_navigation" if plan.get("task_preview_navigation") else "local_rail_read" if plan.get("rail_read") else ("shared_backend_action" if plan["shared_call"]["access"]=="write" else "shared_backend_read") if plan.get("shared_call") else "notes_action" if plan.get("notes_action") else "governed_read"), "gpt_planning":
                  _gpt_planning_from_native_receipt(row, plan, inference_tier="ordinary")}
    else:
        reply = row.get("reply")
        if (native_result.get("agent_handoff") or not isinstance(reply, str)
                or not reply.strip() or reply.strip() == "AGENT_TURN"):
            raise ValueError("native_core_conversation_output_invalid")
        output = {"decision_kind": "conversation", "conversation_reply": reply}
    output["native_output_receipt"] = {
        "request_id": request_id, "session_id": sid, "conversation_scope_hash": scope_hash,
        "input_hash": expected_input_hash, "native_receiver": row["native_thread_id"],
        "native_turn_id": row["native_turn_id"], "native_response_id": row["response_id"],
        "inference_tier": "ordinary", "reasoning_authority": "native_frontier_gpt",
    }
    if context is not None:
        output["module_context"] = context
        if "gpt_planning" in output:
            output["gpt_planning"]["module_context"] = copy.deepcopy(context)
    return copy.deepcopy(output)
