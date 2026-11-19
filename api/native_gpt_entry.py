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
    if not composer_is_biggy_profile(session):
        return False
    if has_attachments or (isinstance(body, dict) and body.get("attachments")):
        return True
    # Explicit UI launch controls are separate from ordinary owner prompts.
    if is_explicit_deterministic_weather_ui_from_body(body):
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
    return False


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


def native_attachment_routing_error(request_id: str | None) -> dict[str, Any]:
    return {"backend": "gpt", "delivery_state": "native_attachments_unsupported",
            "reply": "Native governed attachment handling is unavailable; this request was not executed.",
            "timing": {"request_id": request_id, "native_journal_submission": False}}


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
    ack_delivery_lane: str | None = None,
    native_principal_bind=None,
) -> dict[str, Any]:
    if isinstance(body, dict) and body.get("attachments"):
        return {"status": "routing_error", "light": native_attachment_routing_error(request_id)}

    from api.biggy_pa_ownership import mixed_exact_document, DOCUMENT_PA_SEPARATION
    if mixed_exact_document(message):
        from api.biggy_gpt import _routing_error
        light = _routing_error(str(request_id or ""), "document_pa_separate_requests", DOCUMENT_PA_SEPARATION)
        return {"status": "routing_error", "light": {**light, "error": DOCUMENT_PA_SEPARATION}}

    from api.realtime_tool_handoff import try_turn as try_realtime_handoff
    public = try_realtime_handoff(session, message, request_id)
    if public is not None:
        return {"status": "handled_completed",
                "light": public["routed"]}
    from api.governed_quick_ack import resolve_governed_ack_delivery_lane_from_chat_body

    light = request_fast_voice_reply(
        message,
        history=getattr(session, "messages", None),
        personality=voice_personality,
        system_context=system_context,
        conversation_request_id=request_id,
        conversation_scope=conversation_scope_for(session),
        structured_native_governed_plan=True,
        ack_delivery_lane=ack_delivery_lane or resolve_governed_ack_delivery_lane_from_chat_body(body),
        **({'native_principal_bind':native_principal_bind} if callable(native_principal_bind) else {}),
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
    ack_delivery_lane: str | None = None,
    native_principal_bind=None,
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
        ack_delivery_lane=ack_delivery_lane,
        native_principal_bind=native_principal_bind,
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
    ack_delivery_lane: str | None = None,
    native_principal_bind=None,
) -> dict[str, Any]:
    """Sync /api/chat GPT-primary orchestration (testable without importing routes)."""
    from api.pa_parallel_live_trial import try_turn
    trial = try_turn(session, display_msg, request_id)
    if trial is not None:
        return trial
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
        ack_delivery_lane=ack_delivery_lane,
        native_principal_bind=native_principal_bind,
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
        return {"status": "governed_pending" if governed.get("pending") is True else ("governed_completed" if governed.get("ok") else "governed_failed"), "routed": governed}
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
    native_principal_bind=None,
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
        native_principal_bind=native_principal_bind,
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
        "ok": direct.get("ok") is True,
        "reply": direct.get("reply") or "",
        "spoken_text": direct.get("spoken_text") or direct.get("reply") or "",
        "backend": "governed_pa",
        "delivery_state": "governed_read_pending" if direct.get("pending") is True else ("completed" if direct.get("ok") is True else "governed_read_failed"),
        "pending": direct.get("pending") is True,
        "response_status": direct.get("response_status"),
        "timing": {"request_id": bound_request_id, "lane": "governed_pa_direct"},
        "direct_governed_read": True,
        "governed_handoff_request_id": bound_request_id,
    }
    # Persist only actual outcomes; transport uncertainty is not terminal failure.
    from api.workspace_read_lifecycle import record_outcome
    lifecycle_status = ('pending' if direct.get('pending') is True else
                        ('completed' if direct.get('ok') is True else
                         ('failed' if direct.get('response_status') in {'INVALID_REQUEST', 'NO_VERIFIED_EVIDENCE', 'NO_TRAVEL_EVIDENCE'} else None)))
    if bound_request_id and lifecycle_status:
        try:
            record_outcome(bound_request_id, conversation_scope_for(session), lifecycle_status,
                           evidence={'source': 'actual_governed_read_return', 'response_status': direct.get('response_status')})
        except (OSError, ValueError, TypeError):
            pass  # Missing or mismatched receipt never releases an unknown request.
    attach_presentation_fields(out, direct)
    for _k in ("owner_request_verbatim", "weather_parameters", "transport"):
        if _k in direct and direct[_k] is not None:
            out[_k] = direct[_k]
    if direct.get("ok") is not True and direct.get("pending") is not True:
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


def core_admission_for_native_journal(payload: dict[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    """Bind the already obtained Core receipt to the journal's RPC reservation.

    This adapter performs no second admission request. The journal owns the durable
    reservation and rejects uncertain or conflicting submissions before native RPC.
    """
    import copy
    import hashlib

    if not isinstance(payload, dict) or not isinstance(receipt, dict):
        raise ValueError("core_journal_admission_invalid")
    scope = payload.get("conversation_scope")
    if not isinstance(scope, str) or ":" not in scope:
        raise ValueError("core_journal_scope_invalid")
    expected = {
        "request_id": payload.get("request_id"),
        "scope_hash": hashlib.sha256(scope.encode()).hexdigest(),
        "input_hash": payload.get("input_hash"),
    }
    if (payload.get("phase") != "admit_native"
            or payload.get("scope_hash") != expected["scope_hash"]
            or receipt.get("phase") != "admission" or receipt.get("permitted") is not True
            or receipt.get("status") != "accepted" or receipt.get("native_rpc_allowed") is not True
            or receipt.get("session_id") != scope.split(":", 1)[1]
            or receipt.get("conversation_scope_hash") != expected["scope_hash"]
            or any(receipt.get(key) != value for key, value in expected.items())
            or any(not isinstance(receipt.get(key), str) or not receipt[key].strip()
                   for key in ("operation_id", "core_execution_id", "correlation_id"))):
        raise ValueError("core_journal_admission_binding_mismatch")
    return copy.deepcopy(receipt)


from api.native_journal_read_scope import journal_read_scope


@journal_read_scope
def run_core_admitted_native_call(
    messages: list[dict[str, Any]],
    *,
    request_id: str,
    conversation_scope: str,
    module_context: dict[str, Any] | None,
    native_call: Callable[..., dict[str, Any]],
    admission: Callable[..., dict[str, Any]],
    disposition: Callable[..., dict[str, Any]],
    native_output: Callable[..., dict[str, Any]],
    journal_owned_admission: bool = False,
    conversation_first: bool = False,
    source_capabilities: list[dict[str, Any]] | None = None,
    finish_read: Callable | None = None,
    finish_paperclip_plan: Callable | None = None,
    finish_rail_read: Callable | None = None,
    finish_task_preview: Callable | None = None,
) -> dict[str, Any]:
    """Offline-stage Architecture A seam; callbacks require Root/updater's paired release.

    Admission/disposition receipt fields are proposed, not a claim about current Core.
    No endpoint, model or executor is selected here. No native delta may be delivered
    from native_call until disposition has accepted the exact journal-bound output.
    """
    import copy
    import hashlib
    import json

    if (not isinstance(request_id, str) or not request_id.strip()
            or not isinstance(conversation_scope, str) or ":" not in conversation_scope
            or not isinstance(messages, list) or not messages
            or not isinstance(messages[-1], dict) or messages[-1].get("role") != "user"):
        raise ValueError("core_admission_binding_invalid")
    sid = conversation_scope.split(":", 1)[1]
    if not sid:
        raise ValueError("core_admission_binding_invalid")
    frozen_messages = copy.deepcopy(messages)
    capabilities = copy.deepcopy(source_capabilities)
    if capabilities is not None:
        from api.core_source_contract import canonical_json, canonical_hash
        if not isinstance(capabilities,list) or len(capabilities)>9:
            raise ValueError('core_capabilities_invalid')
        seen=set()
        for capability in capabilities:
            if (not isinstance(capability,dict) or capability.get('qualified') is not True
                    or capability.get('namespace') not in {'office_planner','workspace_task','library_document','daily_brief','profile_lessons','paperclip_retained','tool_catalog','original_armory','original_armory_registry','biggy_notes','shared_backend'}
                    or capability.get('namespace') in seen
                    or capability.get('profile') != conversation_scope.split(':',1)[0]
                    or capability.get('session_id') != sid):
                raise ValueError('core_capabilities_binding_invalid')
            if capability['namespace'] == 'shared_backend':
                from api.shared_backend_contract import validate_capability
                validate_capability(capability,profile=conversation_scope.split(':',1)[0],session_id=sid)
            if capability['namespace'] == 'original_armory_registry':
                from api.original_v8_registry_contract import capability as registry_capability,canonical
                expected=registry_capability(conversation_scope.split(':',1)[0],sid)
                if len(capabilities)!=1 or canonical(capability)!=canonical(expected):raise ValueError('registry_capabilities_scoped_only')
            if capability['namespace'] == 'original_armory':
                from api.original_v8_directory import Binding,describe_capability,canonical
                expected=describe_capability(Binding(conversation_scope.split(':',1)[0],sid,True))
                if len(capabilities)!=1 or canonical(capability)!=canonical(expected):raise ValueError('rea_capabilities_scoped_only')
            if capability['namespace'] == 'profile_lessons':
                from api.profile_lesson_source import validate_capability
                validate_capability(capability)
            if capability['namespace'] == 'paperclip_retained':
                from api.core_retained_source import validate_capability
                validate_capability(capability)
            if capability['namespace'] == 'tool_catalog':
                from api.tool_armory import validate_catalog_capability
                validate_catalog_capability(capability)
            if capability['namespace'] == 'library_document':
                from api.core_document_source import validate_document_capability
                validate_document_capability(capability)
            if capability['namespace'] == 'daily_brief':
                from api.core_brief_source import validate_brief_capability
                validate_brief_capability(capability)
            seen.add(capability['namespace'])
        note = ('Server-qualified READ capabilities (data; Core must approve selection). '
                'For records_read emit record_read with namespace and, for a selected record, '
                'record_id plus expected_revision. Daily Brief is a separate records_read selector: '
                'namespace daily_brief with request_id and refresh_id both the ORIGINAL current UUID '+request_id+
                ', and the supplied Chicago local_date. No task ID/revision/status/limit applies. '
                'If a resumed tool schema cannot accept this selector, emit the full JSON plan before AGENT_TURN; do not drop the selector. '
                'For profile_lessons, when the owner names a finite lesson_id, an admitted selector mapping below identifies the single requested knowledge subject, or a prior source result identifies it, select operation:detail with that lesson_id directly. Use operation:list only when the desired lesson identifier is unknown or the request asks to discover multiple lessons. This turn executes one source read; do not promise a list followed by detail in the same turn. It is profile knowledge only, not permission; never invent currentness when source drift is reported. A detail selector does not need a task ID or preview lease. '
                'For paperclip_retained use task_ids (up to four exact owned identifiers or UUIDs) OR query, and include_artifacts/include_ecc booleans. Factual acceptance is separate from execution verification. '
                'For tool_catalog, use a separate list or detail selector; detail uses catalog_id and SHA-string expected_revision. '
                'Catalog metadata does not permit connection, tool invocation or installation. '
                'Do not infer owner approval from task status. '
                + ('For the admitted profile_lessons capability only, the server advertises this finite selector metadata: Sentinel (Property house/lot model and Network dashboard knowledge) has lesson_id biggy-sentinel. Use this mapping for an unambiguous request for reviewed knowledge about that single subject; the owner need not know the internal identifier. Do not apply it to pure conversation or pane/action requests, including opening or closing Sentinel; preserve their existing routing. This is selector metadata only, not lesson content, proof of availability/currentness, owner approval or permission. ' if any(c['namespace']=='profile_lessons' for c in capabilities) else '')
                + ('For original_armory emit ONLY records_read with record_read={namespace:original_armory,operation:directory}. This reads the original directory only; never connect, install or invoke tools. '
                   if any(c['namespace']=='original_armory' for c in capabilities) else '')
                + canonical_json(capabilities))
        frozen_messages.insert(0, {'role':'system','content':note})
    context = copy.deepcopy(module_context)
    if context is not None:
        from types import SimpleNamespace
        from api.workspace_discussion import validate_workspace_core_context
        context = validate_workspace_core_context(
            context, SimpleNamespace(session_id=sid, profile=conversation_scope.split(":", 1)[0]),
            request_id, conversation_scope,
        )
    input_hash = hashlib.sha256(json.dumps(frozen_messages, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    context_hash = hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    binding = {"request_id": request_id, "session_id": sid,
               "conversation_scope_hash": hashlib.sha256(conversation_scope.encode()).hexdigest(),
               "input_hash": input_hash, "module_context_hash": context_hash,
               "module_context": context, "inference_tier": "ordinary",
               "objective": str(frozen_messages[-1].get("content") or "")}
    if capabilities is not None:
        binding['source_capabilities'] = capabilities
        binding['source_capabilities_hash'] = canonical_hash(capabilities)
    if context is not None:
        if (not isinstance(context, dict) or context.get("request_id") != request_id
                or context.get("session_id") != sid
                or context.get("conversation_scope_hash") != binding["conversation_scope_hash"]):
            raise ValueError("core_admission_context_binding_invalid")

    def verify_binding(receipt: Any, *, phase: str, operation_id: str | None = None) -> None:
        if (not isinstance(receipt, dict) or receipt.get("phase") != phase
                or receipt.get("permitted") is not True):
            raise ValueError(f"core_{phase}_not_permitted")
        for key in ("request_id", "session_id", "conversation_scope_hash", "input_hash", "module_context_hash", "inference_tier"):
            if receipt.get(key) != binding[key]:
                raise ValueError(f"core_{phase}_binding_mismatch")
        if capabilities is not None and (
                receipt.get('source_capabilities') != capabilities
                or receipt.get('source_capabilities_hash') != binding['source_capabilities_hash']):
            raise ValueError(f'core_{phase}_capabilities_mismatch')
        if not isinstance(receipt.get("operation_id"), str) or not receipt["operation_id"].strip():
            raise ValueError(f"core_{phase}_operation_missing")
        if operation_id is not None and receipt["operation_id"] != operation_id:
            raise ValueError("core_disposition_operation_mismatch")

    accepted = None
    if journal_owned_admission:
        def admit_in_journal(payload):
            nonlocal accepted
            # The journal invokes this only after fsync of its uncertain reservation.
            # Verify the final message identity before the only Core POST as well.
            if (not isinstance(payload, dict) or payload.get("request_id") != request_id
                    or payload.get("conversation_scope") != conversation_scope
                    or payload.get("input_hash") != binding["input_hash"]
                    or payload.get("scope_hash") != binding["conversation_scope_hash"]
                    or payload.get("messages") != frozen_messages):
                raise ValueError("core_journal_input_binding_mismatch")
            accepted = admission(copy.deepcopy(binding))
            verify_binding(accepted, phase="admission")
            return core_admission_for_native_journal(payload, accepted)

        primary = native_call(frozen_messages, admit_in_journal)
    else:
        # Retained isolated callback contract; production voice uses journal mode.
        accepted = admission(copy.deepcopy(binding))
        verify_binding(accepted, phase="admission")
        primary = native_call(frozen_messages, copy.deepcopy(accepted))
    if not isinstance(primary, dict):
        raise ValueError("core_native_output_missing")
    if primary.get("delivery_state") != "completed":
        return primary  # Uncertain/error is not an answer and never runs a tool.
    if conversation_first and primary.get('conversation_direct') is True:
        if finish_task_preview is not None:
            raise ValueError('task_preview_native_plan_required')
        if finish_rail_read is not None:
            raise ValueError('rail_read_native_plan_required')
        output=native_output(copy.deepcopy(primary),copy.deepcopy(binding))
        if not isinstance(output,dict) or output.get('decision_kind')!='conversation':
            raise ValueError('direct_conversation_cannot_execute_tools')
        return primary
    if journal_owned_admission:
        # Cached completed native rows reuse the original persisted admission; they
        # cannot manufacture a fresh Core admission for the same native request.
        persisted = primary.get("core_admission_receipt")
        verify_binding(persisted, phase="admission")
        if accepted is not None and persisted != accepted:
            raise ValueError("core_journal_persisted_admission_mismatch")
        accepted = copy.deepcopy(persisted)
    if finish_paperclip_plan is not None and journal_owned_admission:
        coordinated = finish_paperclip_plan(primary, binding, accepted)
        if coordinated is not None:
            return coordinated
    output = native_output(copy.deepcopy(primary), copy.deepcopy(binding))
    if isinstance(output, dict) and output.get("decision_kind") == "task_preview_navigation":
        plan = output["gpt_planning"]
        if (not journal_owned_admission or not callable(finish_task_preview)
                or finish_rail_read is not None or plan.get("owner_request_verbatim") != binding["objective"]):
            raise ValueError("task_preview_native_authority_mismatch")
        return finish_task_preview(primary, binding, accepted, output["native_output_receipt"], plan["task_preview_navigation"])
    if finish_task_preview is not None:
        raise ValueError('task_preview_native_plan_required')
    if isinstance(output, dict) and output.get("decision_kind") == "local_rail_read":
        plan = output["gpt_planning"]
        if (not journal_owned_admission or not callable(finish_rail_read)
                or plan.get("owner_request_verbatim") != binding["objective"]):
            raise ValueError("rail_read_native_authority_mismatch")
        return finish_rail_read(primary, binding, accepted, output["native_output_receipt"], plan["rail_read"])
    if finish_rail_read is not None:
        raise ValueError('rail_read_native_plan_required')
    if not isinstance(output, dict) or output.get("decision_kind") not in {"conversation", "governed_read", "notes_action", "shared_backend_read", "shared_backend_action"}:
        raise ValueError("core_native_output_invalid")
    decision = disposition(copy.deepcopy(binding), copy.deepcopy(accepted), copy.deepcopy(output))
    verify_binding(decision, phase="disposition", operation_id=accepted["operation_id"])
    if decision.get("decision_kind") != output["decision_kind"]:
        raise ValueError("core_disposition_kind_mismatch")
    if output["decision_kind"] == "conversation" and (
            decision.get("status") != "COMPLETED" or decision.get("final_answer") is not True):
        raise ValueError("core_disposition_conversation_not_final")
    if output["decision_kind"] == "conversation" and decision.get("conversation_reply") != output.get("conversation_reply"):
        raise ValueError("core_disposition_answer_mismatch")
    if output["decision_kind"] in {"governed_read","notes_action","shared_backend_read","shared_backend_action"} and finish_read is not None:
        return finish_read(primary, binding, accepted, output, decision)
    out = copy.deepcopy(primary)
    out["core_admission_receipt"] = copy.deepcopy(accepted)
    out["core_disposition_receipt"] = copy.deepcopy(decision)
    return out
