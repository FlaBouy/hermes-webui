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
    result = try_argus_pa_core(read_objective, session_id=session_id)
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
    if handoff_rid:
        from api.biggy_gpt_governed_bridge import clear_pa_plan_envelope

        clear_pa_plan_envelope(session, handoff_request_id=handoff_rid)
    return result
