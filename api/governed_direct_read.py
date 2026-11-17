"""Direct governed PA/read execution when native GPT plan is already validated."""

from __future__ import annotations

from typing import Any

from api.biggy_gpt_governed_bridge import ENVELOPE_ATTR, provider_unavailable_envelope


def session_has_native_ordinary_plan(session) -> bool:
    env = getattr(session, ENVELOPE_ATTR, None)
    if not isinstance(env, dict):
        return False
    if env.get("gpt_primary_unavailable"):
        return False
    planning = env.get("gpt_planning")
    if not isinstance(planning, dict):
        return False
    prov = str(planning.get("provenance") or "")
    if prov not in {"native_gpt_json_final", "native_gpt_dynamic_tool"}:
        return False
    if str(env.get("inference_tier") or "ordinary") == "heavy":
        return False
    return bool(planning.get("read_objective"))


def try_direct_governed_read(session, objective: str, *, session_id: str) -> dict[str, Any] | None:
    """Invoke PA Core directly; no legacy local planner when ordinary native plan exists."""
    if not session_has_native_ordinary_plan(session):
        return None
    from api.argus_route import argus_pa_core_enabled, try_argus_pa_core

    if not argus_pa_core_enabled():
        return {
            "handled": True,
            "ok": False,
            "error": "pa_core_disabled",
            "reply": "Governed read routing is unavailable (PA Core disabled).",
            "direct_governed_read": True,
        }
    env = getattr(session, ENVELOPE_ATTR, {})
    handoff_rid = str(env.get("bound_request_id") or env.get("gpt_planning", {}).get("handoff_request_id") or "")
    planning = env.get("gpt_planning") if isinstance(env, dict) else {}
    read_objective = str((planning or {}).get("read_objective") or objective).strip()
    from api.olympus_control import apply_route_delivery, request_ticket
    receiver = request_ticket(session_id)
    home_generation = getattr(session, "_home_generation", 0)
    from api.argus_route import mint_correlation_id
    correlation_id = mint_correlation_id()
    result = try_argus_pa_core(read_objective, session_id=session_id, correlation_id=correlation_id)
    if isinstance(result, dict) and getattr(session, "profile", None) == "biggy":
        result = apply_route_delivery(result, session, objective, planning, receiver, request_id=handoff_rid,
            correlation_id=correlation_id,
            cancelled=lambda: getattr(session, "_home_generation", 0) != home_generation)
    if isinstance(result, dict):
        result = dict(result)
        result["direct_governed_read"] = True
        result["governed_handoff_request_id"] = handoff_rid
        if isinstance(planning, dict):
            for _pk in ("delivery_presentation", "native_plan_provenance", "owner_request_verbatim", "weather_parameters"):
                if _pk == "native_plan_provenance":
                    result[_pk] = planning.get("provenance")
                elif planning.get(_pk) is not None:
                    result[_pk] = planning.get(_pk)
    if handoff_rid and isinstance(result, dict):
        # Both ordinary Workspace and sync/PTT paths pass here. Record actual results,
        # never label a transport timeout or unknown execution as terminal failure.
        from api.workspace_read_lifecycle import record_outcome
        from api.native_gpt_entry import conversation_scope_for
        status = ('pending' if result.get('pending') is True else
                  ('completed' if result.get('ok') is True else
                   ('failed' if result.get('response_status') in {'INVALID_REQUEST', 'NO_VERIFIED_EVIDENCE', 'NO_TRAVEL_EVIDENCE'} else None)))
        if status:
            try:
                record_outcome(handoff_rid, conversation_scope_for(session), status,
                               evidence={'source': 'actual_governed_direct_read_return',
                                         'response_status': result.get('response_status'),
                                         'correlation_id': result.get('correlation_id')})
            except (OSError, ValueError, TypeError):
                pass
    if handoff_rid:
        from api.biggy_gpt_governed_bridge import clear_pa_plan_envelope

        clear_pa_plan_envelope(session, handoff_request_id=handoff_rid)
    return result
