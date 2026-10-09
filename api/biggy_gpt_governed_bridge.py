"""Native GPT session → governed read-tool envelope (source-bound receipts only)."""

from __future__ import annotations

import hashlib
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
            consumed = consume_governed_handoff(rid, conversation_scope=scope, state_dir=state_dir)
            if not consumed:
                return {
                    "ok": False,
                    "status": "governed_handoff_already_started",
                    "error": "This native governed handoff was already consumed for a prior run.",
                    "request_id": rid,
                }
            envelope = envelope_from_native_receipt(row, plan, inference_tier=tier)
        else:
            envelope = provider_unavailable_envelope(
                handoff_request_id=rid,
                gpt_fallback_reason=pending.get("gpt_fallback_reason"),
                conversation_scope=scope,
            )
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
    out = dict(payload)
    for key, value in env.items():
        if key.startswith("bound_"):
            continue
        out[key] = value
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
