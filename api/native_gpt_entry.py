"""GPT-primary entry boundary for ordinary Biggy composer (typed + PTT).

Natural owner wording (including Ask Argus / storm / map paraphrases) must reach native GPT
planning before keyword Argus hard-bind or Gulf storm regex shortcuts when GPT primary is on.
Explicit deterministic weather UI actions remain on the legacy direct path.
"""

from __future__ import annotations

from typing import Any, Callable


def session_profile_name(session) -> str:
    return str(getattr(session, "profile", None) or "default").strip().lower()


def composer_gpt_primary_active(session) -> bool:
    from api.biggy_gpt import enabled

    return bool(enabled()) and session_profile_name(session) == "biggy"


def composer_is_biggy_profile(session) -> bool:
    return session_profile_name(session) == "biggy"


def composer_requires_biggy_gpt_gate(session, text: str, *, has_attachments: bool = False, body: dict | None = None) -> bool:
    """Ordinary Biggy typed/PTT must hit GPT gate (or honest config failure) before legacy Argus bind."""
    if not composer_is_biggy_profile(session) or has_attachments:
        return False
    from api.governed_quick_ack import chat_body_physical_pedal_transport

    if chat_body_physical_pedal_transport(body) and composer_is_biggy_profile(session):
        return True
    if is_explicit_deterministic_weather_ui_from_body(body):
        return False
    from api.biggy_voice_route import should_use_fast_conversation_route, specialist_requires_governed_route

    profile = session_profile_name(session)
    if specialist_requires_governed_route(text):
        return True
    if should_use_fast_conversation_route(text, profile=profile, has_attachments=has_attachments):
        return False
    return True



def conversation_scope_for(session) -> str:
    return f"{session_profile_name(session)}:{getattr(session, 'session_id', '')}"


ALLOWED_DETERMINISTIC_WEATHER_UI_ACTIONS = frozenset(
    {
        "nowcoast://open",
        "nowcoast://primary",
        "radar://open",
        "radar://primary",
        "myradar://open",
        "myradar://primary",
    }
)


def is_explicit_deterministic_weather_ui_from_body(body: dict | None) -> bool:
    """Validated UI launcher contract only — never natural-language regex."""
    if not isinstance(body, dict):
        return False
    action = str(
        body.get("deterministic_weather_ui_action")
        or body.get("explicit_pa_ui_action")
        or ""
    ).strip()
    return action in ALLOWED_DETERMINISTIC_WEATHER_UI_ACTIONS


def objective_is_validated_ui_weather_action(objective: str) -> bool:
    value = str(objective or "").strip()
    if value in ALLOWED_DETERMINISTIC_WEATHER_UI_ACTIONS:
        return True
    return value.startswith(("nowcoast://", "myradar://", "radar://"))


def is_explicit_deterministic_weather_ui(text: str, *, body: dict | None = None) -> bool:
    return is_explicit_deterministic_weather_ui_from_body(body) or objective_is_validated_ui_weather_action(text)


def should_set_keyword_argus_escalation(session, text: str, *, body: dict | None = None) -> bool:
    """Legacy keyword escalation only for explicit UI actions or non-Biggy profiles."""
    if is_explicit_deterministic_weather_ui_from_body(body):
        return True
    if composer_is_biggy_profile(session):
        return False
    if not composer_gpt_primary_active(session):
        return True
    return False


def should_defer_argus_hard_bind(session, text: str, *, body: dict | None = None) -> bool:
    if is_explicit_deterministic_weather_ui_from_body(body):
        return False
    if composer_is_biggy_profile(session):
        return True
    if not composer_gpt_primary_active(session):
        return False
    return True


def composer_needs_native_gpt_sync_entry(session, text: str, *, body: dict | None = None) -> bool:
    return composer_requires_biggy_gpt_gate(session, text, has_attachments=False, body=body)


def composer_needs_gpt_before_hard_bind(session, text: str, *, has_attachments: bool, body: dict | None = None) -> bool:
    return composer_requires_biggy_gpt_gate(session, text, has_attachments=has_attachments, body=body)


def jarvis_hard_bind_blocked(workspace_governed_continue: bool, composer_governed_continue: bool) -> bool:
    return bool(workspace_governed_continue or composer_governed_continue)


def _invoke_composer_gpt_primary_turn(
    session,
    message: str,
    *,
    request_id: str | None,
    system_context: str,
    voice_personality: str,
    request_fast_voice_reply: Callable[..., dict[str, Any]],
    record_pending_gpt_handoff: Callable[..., None],
    body: dict | None = None,
) -> dict[str, Any]:
    from api.governed_quick_ack import resolve_governed_ack_delivery_lane_from_chat_body

    light = request_fast_voice_reply(
        message,
        history=getattr(session, "messages", None),
        personality=voice_personality,
        system_context=system_context,
        conversation_request_id=request_id,
        conversation_scope=conversation_scope_for(session),
        structured_native_governed_plan=True,
        ack_delivery_lane=resolve_governed_ack_delivery_lane_from_chat_body(body),
    )
    if light.get("agent_handoff"):
        timing = light.get("timing") if isinstance(light.get("timing"), dict) else {}
        record_pending_gpt_handoff(
            session,
            request_id=str(timing.get("request_id") or request_id or ""),
            conversation_scope=conversation_scope_for(session),
            user_message=message,
            delivery_state=str(light.get("delivery_state") or "completed"),
            gpt_fallback_reason=timing.get("gpt_fallback_reason"),
        )
        return {"status": "governed_continue", "light": light}
    if light.get("delivery_state") not in (None, "completed"):
        return {"status": "routing_error", "light": light}
    return {"status": "handled_completed", "light": light}


def run_sync_composer_gpt_primary_gate(
    session,
    message: str,
    *,
    body: dict | None = None,
    request_id: str | None = None,
    system_context: str,
    voice_personality: str,
    request_fast_voice_reply: Callable[..., dict[str, Any]],
    record_pending_gpt_handoff: Callable[..., None],
) -> dict[str, Any]:
    if not composer_needs_native_gpt_sync_entry(session, message, body=body):
        return {"status": "not_applicable"}
    return _invoke_composer_gpt_primary_turn(
        session,
        message,
        request_id=request_id,
        system_context=system_context,
        voice_personality=voice_personality,
        request_fast_voice_reply=request_fast_voice_reply,
        record_pending_gpt_handoff=record_pending_gpt_handoff,
        body=body,
    )


def execute_sync_composer_gpt_primary_turn(
    session,
    display_msg: str,
    body: dict | None,
    *,
    request_id: str | None,
    system_context: str,
    voice_personality: str,
    request_fast_voice_reply: Callable[..., dict[str, Any]],
    record_pending_gpt_handoff: Callable[..., None],
    complete_sync_governed_handoff_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Sync /api/chat GPT-primary orchestration (testable without importing routes)."""
    complete = complete_sync_governed_handoff_fn or complete_sync_governed_handoff
    gate = run_sync_composer_gpt_primary_gate(
        session,
        display_msg,
        body=body,
        request_id=request_id,
        system_context=system_context,
        voice_personality=voice_personality,
        request_fast_voice_reply=request_fast_voice_reply,
        record_pending_gpt_handoff=record_pending_gpt_handoff,
    )
    if gate.get("status") == "not_applicable":
        return {"status": "not_applicable"}
    if gate.get("status") == "handled_completed":
        return {"status": "completed", "routed": gate["light"]}
    if gate.get("status") == "routing_error":
        return {"status": "routing_error", "routed": gate.get("light") or {}}
    if gate.get("status") == "governed_continue":
        governed = complete(session, display_msg, request_id=request_id)
        if governed.get("delivery_state") == "provider_unavailable":
            from api.biggy_gpt import _routing_error

            rid = str(request_id or getattr(session, "last_request_id", "") or "")
            return {
                "status": "routing_error",
                "routed": _routing_error(
                    rid,
                    "gpt_governed_handoff_unavailable",
                    "Native GPT handoff is unavailable; governed reads were not executed on a local substitute model.",
                ),
            }
        return {"status": "governed_completed" if governed.get("ok") else "governed_failed", "routed": governed}
    return {"status": "not_applicable"}


def run_composer_gpt_primary_gate(
    session,
    message: str,
    *,
    body: dict | None = None,
    request_id: str | None = None,
    system_context: str,
    voice_personality: str,
    request_fast_voice_reply: Callable[..., dict[str, Any]],
    record_pending_gpt_handoff: Callable[..., None],
) -> dict[str, Any]:
    """Invoke native GPT before Argus hard-bind for governed composer turns.

    Returns:
      handled_completed + light  -> persist via fast voice route
      governed_continue True     -> skip jarvis hard-bind; fall through to _start_run
      not_applicable               -> caller continues legacy routing
    """
    if not composer_needs_gpt_before_hard_bind(session, message, has_attachments=False, body=body):
        return {"status": "not_applicable"}
    return _invoke_composer_gpt_primary_turn(
        session,
        message,
        request_id=request_id,
        system_context=system_context,
        voice_personality=voice_personality,
        request_fast_voice_reply=request_fast_voice_reply,
        record_pending_gpt_handoff=record_pending_gpt_handoff,
        body=body,
    )


def complete_sync_governed_handoff(
    session,
    user_message: str,
    *,
    request_id: str | None,
) -> dict[str, Any]:
    """PTT/sync path: finalize native plan and run direct governed read."""
    from api.biggy_gpt_governed_bridge import finalize_handoff_for_governed_run
    from api.governed_direct_read import try_direct_governed_read
    from api.governed_presentation import attach_presentation_fields

    fin = finalize_handoff_for_governed_run(
        session,
        user_message,
        active_request_id=str(request_id or getattr(session, "last_request_id", "") or "") or None,
    )
    bound_request_id = str(
        (fin.get("request_id") if isinstance(fin, dict) else None)
        or request_id
        or getattr(session, "last_request_id", "")
        or ""
    ).strip() or None
    if isinstance(fin, dict) and not fin.get("ok", True):
        reason = str(fin.get("status") or fin.get("error") or "governed_handoff_blocked")
        if reason == "provider_unavailable":
            return {
                "ok": False,
                "error": "gpt_primary_unavailable",
                "status": "provider_unavailable",
                "delivery_state": "provider_unavailable",
            }
        return {"ok": False, "error": fin.get("error"), "status": fin.get("status")}
    envelope = fin.get("envelope") if isinstance(fin, dict) else None
    if isinstance(envelope, dict) and envelope.get("gpt_primary_unavailable"):
        return {
            "ok": False,
            "error": "gpt_primary_unavailable",
            "status": "provider_unavailable",
            "delivery_state": "provider_unavailable",
            "governed_handoff_request_id": fin.get("request_id"),
            "bound_scope_hash": envelope.get("bound_scope_hash"),
        }
    direct = try_direct_governed_read(session, user_message, session_id=session.session_id)
    if not isinstance(direct, dict):
        return {"ok": False, "error": "governed_read_missing"}
    out = {
        "ok": bool(direct.get("ok", True)),
        "reply": direct.get("reply") or "",
        "spoken_text": direct.get("spoken_text") or direct.get("reply") or "",
        "backend": "governed_pa",
        "delivery_state": "completed" if direct.get("ok", True) else "governed_read_failed",
        "timing": {"request_id": bound_request_id, "lane": "governed_pa_direct"},
        "direct_governed_read": True,
        "governed_handoff_request_id": bound_request_id,
    }
    attach_presentation_fields(out, direct)
    for _k in ("owner_request_verbatim", "weather_parameters", "transport"):
        if _k in direct and direct[_k] is not None:
            out[_k] = direct[_k]
    if not direct.get("ok", True):
        out["error"] = direct.get("error") or "governed_read_failed"
    from api.governed_quick_ack import governed_ack_http_fields

    out.update(
        governed_ack_http_fields(
            bound_request_id,
            conversation_scope=conversation_scope_for(session),
            ack_receipt=out.get("governed_quick_ack_receipt")
            if isinstance(out.get("governed_quick_ack_receipt"), dict)
            else None,
        )
    )
    return out
