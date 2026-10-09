"""Model-selected delivery presentation (data-only UI directives, no JS/URL grants)."""

from __future__ import annotations

from typing import Any

ALLOWED_DELIVERY_PRESENTATIONS = frozenset(
    {
        "text_only",
        "gulf_storm_tracking_map",
        "weather_summary_card",
    }
)

PRESENTATION_GULF_MAP = "gulf_storm_tracking_map"


def validate_delivery_presentation(value: Any) -> str:
    name = str(value or "text_only").strip()
    if name not in ALLOWED_DELIVERY_PRESENTATIONS:
        raise ValueError("delivery_presentation_not_allowlisted")
    return name


def presentation_from_native_plan(native_plan: dict[str, Any]) -> str:
    return validate_delivery_presentation(native_plan.get("delivery_presentation"))




def plan_is_gulf_storm_tracking(plan: dict[str, Any]) -> bool:
    return str(plan.get("weather_operation") or "none").strip() == "gulf_storm_tracking"

def session_native_planning(session) -> dict[str, Any] | None:
    from api.biggy_gpt_governed_bridge import ENVELOPE_ATTR

    env = getattr(session, ENVELOPE_ATTR, None)
    if not isinstance(env, dict):
        return None
    planning = env.get("gpt_planning")
    return planning if isinstance(planning, dict) else None




def storm_map_auto_open(delivery_presentation: str | None, objective: str) -> bool:
    """Map auto-open from model plan when present; legacy explicit-button regex only without a plan."""
    if delivery_presentation is not None and str(delivery_presentation).strip():
        return validate_delivery_presentation(delivery_presentation) == PRESENTATION_GULF_MAP
    from api.biggy_voice_route import is_explicit_radar_or_nowcoast_request

    return is_explicit_radar_or_nowcoast_request(str(objective or ""))


def native_governed_storm_pa_response(
    session_id: str | None,
    objective: str,
    *,
    correlation_id: str,
    request_started: float,
) -> dict[str, Any] | None:
    """Plan-driven Gulf storm delivery for ordinary native GPT weather_read (no objective regex shortcut)."""
    if not session_id:
        return None
    from api.governed_direct_read import session_has_native_ordinary_plan
    from api.models import get_session

    try:
        sess = get_session(session_id)
    except KeyError:
        return None
    if not session_has_native_ordinary_plan(sess):
        return None
    planning = session_native_planning(sess) or {}
    if "weather_read" not in (planning.get("allowed_read_tools") or []):
        return None
    if not plan_is_gulf_storm_tracking(planning):
        return None
    from api.argus_storm_report import build_gulf_storm_pa_response

    pres = str(planning.get("delivery_presentation") or "text_only")
    return build_gulf_storm_pa_response(
        objective,
        correlation_id=correlation_id,
        session_id=session_id,
        request_started=request_started,
        delivery_presentation=pres,
        owner_request_verbatim=str(planning.get("owner_request_verbatim") or "").strip(),
        native_plan_provenance=planning.get("provenance"),
    )

def attach_presentation_fields(result: dict[str, Any], routed: dict[str, Any]) -> None:
    """Copy governed PA visual contracts onto a fast-voice persist payload."""
    for key in (
        "radar_view_model",
        "map_view_model",
        "weather_briefing",
        "correlation_id",
        "governed_handoff_request_id",
        "delivery_presentation",
        "native_plan_provenance",
        "owner_request_verbatim",
        "weather_parameters",
        "calendar_evidence",
        "execution_backend",
    ):
        if key in routed and routed[key] is not None:
            result[key] = routed[key]
    if routed.get("correlation_id"):
        result["_correlation_id"] = routed["correlation_id"]


def package_direct_governed_read_for_start_run(session, direct: dict[str, Any]) -> dict[str, Any]:
    """Producer payload for _start_run direct_governed_read (preserve GUI contracts)."""
    payload: dict[str, Any] = {
        "_status": 200,
        "direct_governed_read": True,
        "session_id": getattr(session, "session_id", ""),
        "reply": str(direct.get("reply") or direct.get("spoken_text") or ""),
        "spoken_text": str(direct.get("spoken_text") or direct.get("reply") or ""),
        "ok": bool(direct.get("ok", True)),
        "correlation_id": direct.get("correlation_id"),
        "transport": direct.get("transport"),
    }
    attach_presentation_fields(payload, direct)
    for key in (
        "error",
        "owner_request_verbatim",
        "weather_parameters",
        "governed_handoff_request_id",
        "delivery_presentation",
        "native_plan_provenance",
        "radar_view_model",
        "map_view_model",
        "weather_briefing",
    ):
        if key in direct and direct[key] is not None:
            payload[key] = direct[key]
    return payload
