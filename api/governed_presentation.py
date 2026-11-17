"""Model-selected delivery presentation (data-only UI directives, no JS/URL grants)."""

from __future__ import annotations

import re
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
    """No local storm source is qualified by the native plan alone.

    Keep this existing seam closed until the shared Core source contract has a
    weather capability and a verified disposition bound to the selected source.
    Ordinary owner prompts continue through the existing Core/native path.
    """
    return None


def governed_delivery_personality_from_planning(
    plan: dict[str, Any] | None,
    *,
    legacy_pa_core: bool = False,
) -> str:
    """Speaker for governed read execution (not GPT planning identity)."""
    if not isinstance(plan, dict):
        return "argus" if legacy_pa_core else "biggy"
    tools = [str(t) for t in (plan.get("allowed_read_tools") or [])]
    intent = plan.get("structured_intent") if isinstance(plan.get("structured_intent"), dict) else {}
    cal_only = "calendar_read" in tools and not plan_is_gulf_storm_tracking(plan)
    if cal_only and (
        str(intent.get("kind") or "") == "calendar_daily_agenda" or tools == ["calendar_read"]
    ):
        return "biggy"
    if "maps_read" in tools or re.search(r"(?:trip|travel|lodging|hotel|entertainment)", str(intent.get("kind") or ""), re.I):
        return "argus"
    if plan_is_gulf_storm_tracking(plan):
        return "argus"
    if str(plan.get("delivery_presentation") or "").strip() == PRESENTATION_GULF_MAP:
        return "argus"
    return "biggy"


def governed_delivery_personality_from_routed(routed: dict[str, Any]) -> str:
    """Resolve performer voice from a governed PA / direct-read payload."""
    explicit = str(
        routed.get("voice_personality")
        or routed.get("dialog_speaker")
        or routed.get("response_actor")
        or routed.get("assistant_identity")
        or ""
    ).strip().lower()
    if explicit in {"argus", "biggy", "smedley"}:
        return explicit
    if str(routed.get("transport") or "") == "gulf_storm_direct_nhc":
        return "argus"
    briefing = routed.get("weather_briefing")
    if isinstance(briefing, dict) and str(briefing.get("briefing_kind") or "") == "gulf_storm_report":
        return "argus"
    if str(routed.get("delivery_presentation") or "").strip() == PRESENTATION_GULF_MAP:
        return "argus"
    return "biggy"


def resolve_performing_personality(routed: dict[str, Any], *, fallback: str = "biggy") -> str:
    """Authoritative performing actor for persist/TTS (explicit routed fields beat caller default)."""
    if not isinstance(routed, dict):
        return fallback
    for key in ("voice_personality", "dialog_speaker", "response_actor", "assistant_identity"):
        val = str(routed.get(key) or "").strip().lower()
        if val in {"argus", "biggy", "smedley"}:
            return val
    derived = governed_delivery_personality_from_routed(routed)
    if derived != "biggy":
        return derived
    if any(
        routed.get(k)
        for k in (
            "delivery_presentation",
            "weather_briefing",
            "radar_view_model",
            "transport",
            "tts_voice_profile",
        )
    ):
        return derived
    return fallback


def attach_presentation_fields(result: dict[str, Any], routed: dict[str, Any]) -> None:
    """Copy governed PA visual contracts onto a fast-voice persist payload."""
    for key in (
        "radar_view_model",
        "map_view_model",
        "recommendation_view_model",
        "recommendation_view_models",
        "trip_plan_view_model",
        "weather_briefing",
        "correlation_id",
        "governed_handoff_request_id",
        "delivery_presentation",
        "native_plan_provenance",
        "owner_request_verbatim",
        "weather_parameters",
        "calendar_evidence",
        "execution_backend",
        "capability_owners",
        "rag_lane_status",
        "read_status",
        "rag_evidence",
        "route_display",
        "olympus_receipt",
        "voice_personality",
        "dialog_speaker",
        "response_actor",
        "assistant_identity",
        "tts_engine",
        "tts_voice_id",
        "tts_voice_profile",
        "argus_response",
        "jarvis_response",
        "spoken_text",
        "spoken_reply",
    ):
        if key in routed and routed[key] is not None:
            result[key] = routed[key]
    if routed.get("correlation_id"):
        result["_correlation_id"] = routed["correlation_id"]
    performer = resolve_performing_personality(routed, fallback=str(result.get("voice_personality") or "biggy"))
    result["voice_personality"] = performer
    result["dialog_speaker"] = performer
    if not result.get("assistant_identity"):
        result["assistant_identity"] = performer


def governed_argus_fast_route_needs_server_tts(routed: dict[str, Any], *, personality: str) -> bool:
    """Governed ARGUS completions that may queue Smedley Alistar when pedal/server owns TTS."""
    if str(personality or "").strip().lower() != "argus":
        return False
    spoken = str(routed.get("spoken_text") or routed.get("spoken_reply") or "").strip()
    if not spoken:
        return False
    if str(routed.get("transport") or "") == "gulf_storm_direct_nhc":
        return True
    presentation = str(routed.get("delivery_presentation") or "").strip()
    return bool(routed.get("argus_response") and presentation == PRESENTATION_GULF_MAP)


def session_has_argus_server_tts_for_correlation(
    messages: list[Any],
    correlation_id: str,
    *,
    reply: str | None = None,
) -> bool:
    """True when an earlier assistant row already queued server ARGUS audio for this correlation."""
    corr = str(correlation_id or "").strip()
    if not corr:
        return False
    wanted = str(reply or "").strip()
    for row in reversed(messages):
        if not isinstance(row, dict) or row.get("role") != "assistant":
            continue
        row_corr = str(row.get("_correlation_id") or row.get("correlation_id") or "").strip()
        if row_corr != corr:
            continue
        if wanted and str(row.get("content") or "").strip() != wanted:
            continue
        if row.get("_tts_final_server_queued") or row.get("argus_server_owned"):
            return True
    return False


def fast_route_tts_still_current(
    session: Any,
    *,
    home_generation: int | None,
    correlation_id: str,
    request_id: str | None,
    assistant_content: str,
) -> Any:
    """Callable for queue_argus_smedley_tts: bound turn + correlation + home generation."""

    def _still() -> bool:
        if home_generation is not None and int(getattr(session, "_home_generation", 0) or 0) != int(
            home_generation
        ):
            return False
        messages = getattr(session, "messages", None) or []
        if not messages or not isinstance(messages[-1], dict):
            return False
        last = messages[-1]
        if last.get("role") != "assistant":
            return False
        if str(last.get("content") or "").strip() != str(assistant_content or "").strip():
            return False
        corr = str(correlation_id or "").strip()
        if corr:
            last_corr = str(last.get("_correlation_id") or last.get("correlation_id") or "").strip()
            if last_corr != corr:
                return False
        if request_id:
            timing = last.get("voice_timing") if isinstance(last.get("voice_timing"), dict) else {}
            if str(timing.get("request_id") or "") != str(request_id):
                return False
        return True

    return _still


def try_queue_governed_argus_server_tts(
    routed: dict[str, Any],
    *,
    personality: str,
    home_generation: int | None,
    session: Any,
    server_tts_eligible: bool,
    correlation_id: str = "",
    request_id: str | None = None,
    assistant_content: str = "",
    prior_messages: list[Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Queue one server-owned Alistar final (pedal/server-speak lanes only)."""
    if not server_tts_eligible:
        return False, {}
    if not governed_argus_fast_route_needs_server_tts(routed, personality=personality):
        return False, {}
    corr = str(
        correlation_id or routed.get("correlation_id") or routed.get("_correlation_id") or ""
    ).strip()
    if corr and session_has_argus_server_tts_for_correlation(
        prior_messages if prior_messages is not None else getattr(session, "messages", []) or [],
        corr,
        reply=assistant_content or str(routed.get("reply") or ""),
    ):
        return False, {"queued": False, "reason": "duplicate_correlation"}
    spoken = str(routed.get("spoken_text") or routed.get("spoken_reply") or "").strip()
    from api.argus_route import argus_voice_id, queue_argus_smedley_tts, timing_path_for

    # Biggy's saved turn must enter the same managed audio authority as its
    # acknowledgement. A missing integration is an explicit delivery failure,
    # never permission to bypass that authority through the legacy queue.
    # Other profiles retain their existing standalone speech behavior.
    if getattr(session, 'profile', None) == 'biggy':
        from api.biggy_realtime import OWNER
        submit = getattr(OWNER, 'native_saved_submit', None)
        if not callable(submit):
            return False, {'queued': False, 'reason': 'managed_native_output_unavailable'}
        tts_final = submit(session=session, request_id=request_id, correlation_id=corr,
            home_generation=home_generation, assistant_content=assistant_content or str(routed.get('reply') or ''),
            spoken_text=spoken, voice_id=argus_voice_id())
        if not isinstance(tts_final, dict):
            return False, {'queued': False, 'reason': 'managed_native_output_invalid'}
        return tts_final.get('queued') is True, tts_final

    ack_gate_id = str(request_id or corr or "").strip() or None
    timing_path = timing_path_for(corr) if corr else None
    tts_final = queue_argus_smedley_tts(
        spoken,
        voice_id=argus_voice_id(),
        correlation_id=corr or None,
        timing_path=timing_path,
        wait_ack_correlation_id=ack_gate_id,
        still_current=fast_route_tts_still_current(
            session,
            home_generation=home_generation,
            correlation_id=corr,
            request_id=request_id,
            assistant_content=assistant_content or str(routed.get("reply") or ""),
        ),
    )
    return bool(tts_final.get("queued")), tts_final if isinstance(tts_final, dict) else {}


def package_direct_governed_read_for_start_run(session, direct: dict[str, Any]) -> dict[str, Any]:
    """Producer payload for _start_run direct_governed_read (preserve GUI contracts)."""
    payload: dict[str, Any] = {
        "_status": 202 if direct.get("pending") is True else (200 if direct.get("ok") is True else 409),
        "pending": direct.get("pending") is True,
        "response_status": direct.get("response_status"),
        "status": "governed_handoff_pending" if direct.get("pending") is True else ("completed" if direct.get("ok") is True else "governed_read_failed"),
        "delivery_state": "governed_read_pending" if direct.get("pending") is True else ("completed" if direct.get("ok") is True else "governed_read_failed"),
        "direct_governed_read": True,
        "session_id": getattr(session, "session_id", ""),
        "request_id": direct.get("governed_handoff_request_id"),
        "reply": "" if direct.get("pending") is True else str(direct.get("reply") or direct.get("spoken_text") or ""),
        "progress": "The governed read returned pending; no verified answer is recorded. Refresh checks existing history only; nothing is resent." if direct.get("pending") is True else "",
        "spoken_text": str(direct.get("spoken_text") or direct.get("reply") or ""),
        "ok": direct.get("ok") is True,
        "correlation_id": direct.get("correlation_id"),
        "transport": direct.get("transport"),
    }
    attach_presentation_fields(payload, direct)
    if direct.get("pending") is True:
        payload["spoken_text"] = ""
        payload["spoken_reply"] = ""
        payload["suppress_speech"] = True
    payload["voice_personality"] = governed_delivery_personality_from_routed(direct)
    payload["dialog_speaker"] = payload["voice_personality"]
    for key in (
        "error",
        "owner_request_verbatim",
        "weather_parameters",
        "governed_handoff_request_id",
        "delivery_presentation",
        "native_plan_provenance",
        "radar_view_model",
        "map_view_model",
        "recommendation_view_model",
        "recommendation_view_models",
        "trip_plan_view_model",
        "weather_briefing",
    ):
        if key in direct and direct[key] is not None:
            payload[key] = direct[key]
    return payload
