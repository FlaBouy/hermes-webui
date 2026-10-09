"""Ask-Jarvis hard-bind trigger detection and chat-bubble attribution.

Regression coverage for two 2026-08-18 reports:
  - "I need Argus to get me a map routing to Tallahassee, Florida" fell
    through to ordinary chat instead of hard-binding to Jarvis (missing verb
    form in the embedded trigger regex).
  - A completed Ask-Jarvis turn rendered in the chat bubble with no visible
    attribution, so it read as if the host assistant (Smedley/Biggy) had
    answered when Jarvis actually did.
"""

from __future__ import annotations

import json

from api.argus_route import argus_voice_id, is_argus_command


def _verified_route_plan(*, origin, destination):
    label = "Neyland Stadium, Knoxville, Tennessee" if "game" in destination.lower() else destination
    return {
        "ok": True,
        "source": "deterministic test planner",
        "map_view_model": {
            "schema": "argus.map_view_model.v1",
            "emitted_by": "A.R.G.U.S. PA Tool",
            "available": True,
            "origin": {"label": origin},
            "destination": {"label": label},
            "route": {"distance_m": 1, "duration_min": 1, "geometry": {"coordinates": []}},
        },
        "recommendation_view_models": [],
    }


def test_argus_voice_is_alistar():
    assert argus_voice_id() == "rvugSNzdY0NcpG2PKe4B"


def test_stt_wake_homophone_is_repaired_only_at_leading_address():
    from api.routes import _normalize_biggy_wake_name

    assert _normalize_biggy_wake_name("Hey Piggy, ask Argus for a map") == (
        "Hey Biggy, ask Argus for a map"
    )
    assert _normalize_biggy_wake_name("Hey Biggie, good morning") == "Hey Biggy, good morning"
    assert _normalize_biggy_wake_name(
        "a biggie about getting Argus to get me a map routed to Jordan Harris Stadium."
    ) == (
        "Hey Biggy about getting Argus to get me a map routed to Jordan-Hare Stadium."
    )
    assert _normalize_biggy_wake_name(
        "Hey Biggy, ask Argus to map me a route to Jordan-Hair Stadium."
    ) == "Hey Biggy, ask Argus to map me a route to Jordan-Hare Stadium."
    assert _normalize_biggy_wake_name("Open my piggy bank note") == "Open my piggy bank note"
    assert _normalize_biggy_wake_name(
        "Hey Biggie, have Vargas pull a map to Jordan-Hare Stadium."
    ) == "Hey Biggy, have Argus pull a map to Jordan-Hare Stadium."
    assert _normalize_biggy_wake_name("Call Mr. Vargas") == "Call Mr. Vargas"


def _jarvis_session_for_followup_tests():
    from types import SimpleNamespace

    return SimpleNamespace(
        messages=[
            {"role": "user", "content": "Ask Argus for the PM20-520 manual."},
            {
                "role": "assistant",
                "content": "**Jarvis:** I could not verify that page yet.",
                "assistant_identity": "jarvis",
                "ask_jarvis_hard_bind": True,
                "ask_jarvis_pending": False,
            },
        ]
    )


def _argus_travel_session_for_followup_tests():
    from types import SimpleNamespace

    return SimpleNamespace(
        messages=[
            {
                "role": "assistant",
                "content": "A.R.G.U.S. mapped the route.",
                "assistant_identity": "jarvis",
                "ask_jarvis_hard_bind": True,
                "map_view_model": {
                    "destination": {
                        "label": (
                            "Jordan-Hare Stadium, 251 South Donahue Drive, "
                            "Auburn, Alabama 36849, United States"
                        )
                    }
                },
            }
        ]
    )


def test_retired_jarvis_name_is_not_an_active_route_alias():
    assert not is_argus_command("Ask Jarvis: get me a map route to Tallahassee, FL")


def test_embedded_ask_argus_access_matches():
    assert is_argus_command(
        "Do you have access to ask Argus to get me a map route to Tallahassee?"
    )


def test_embedded_ask_argus_matches():
    assert is_argus_command(
        "Hey Biggy, ask Argus to map us a route to Jordan-Hare Stadium."
    )


def test_stt_getting_argus_map_variant_stays_hard_bound():
    assert is_argus_command(
        "Hey Biggy about getting Argus to get me a map routed to Jordan-Hare Stadium."
    )


def test_leading_ask_argus_colon_matches():
    assert is_argus_command("Ask Argus: map a route to Tallahassee, FL")


def test_need_argus_to_matches():
    assert is_argus_command(
        "I need Argus to get me a map routing to Tallahassee, Florida"
    )


def test_need_argus_for_matches():
    assert is_argus_command("I need Argus for a weather update")


def test_unrelated_mention_of_jarvis_does_not_match():
    assert not is_argus_command(
        "That is untrue. Jarvis has been providing maps for a week now."
    )


def test_biggy_story_request_does_not_route_to_argus():
    assert not is_argus_command(
        "Hey Biggy, tell me a story about a Marine in a foxhole."
    )


def test_jarvis_manual_location_followup_stays_hard_bound():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _jarvis_session_for_followup_tests(),
        "Take a look in the Vendor Data folder under Honeywell - TDC3000",
    )

    assert objective is not None
    assert objective.startswith("Ask Argus:")
    assert "Honeywell - TDC3000" in objective


def test_jarvis_numbered_selection_stays_hard_bound():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _jarvis_session_for_followup_tests(), "Selection 1"
    )

    assert objective is not None
    assert "Selection 1" in objective


def test_explicit_biggy_address_releases_jarvis_followup_binding():
    from api.routes import _argus_active_followup_objective

    assert (
        _argus_active_followup_objective(
            _jarvis_session_for_followup_tests(), "Hey Biggy, change subjects."
        )
        is None
    )


def test_argus_event_venue_clarification_stays_in_active_travel_lane():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _argus_travel_session_for_followup_tests(),
        "The Auburn and Florida game is going to be played September the 19th at Jordan-Hare.",
    )

    assert objective is not None
    assert "Start a fresh A.R.G.U.S. travel resolution" in objective
    assert "do not carry forward a destination from an earlier map card" in objective
    assert "Owner request: The Auburn and Florida game" in objective
    assert "five-day forecast" in objective


def test_argus_multi_category_travel_retry_uses_prior_verified_destination():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _argus_travel_session_for_followup_tests(),
        (
            "Ask Argus: map a route to the Auburn versus Florida game on September 19 "
            "and get weather, meals, and lodging."
        ),
    )

    assert objective is not None
    assert "Start a fresh A.R.G.U.S. travel resolution" in objective
    assert "route, lodging, meal, fuel, and weather" in objective


def test_destination_followup_reuses_verified_map_without_repeating_it():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _argus_travel_session_for_followup_tests(),
        "What will the weather be there?",
    )

    assert objective is not None
    assert "owner-confirmed destination exactly as" in objective
    assert "Jordan-Hare Stadium" in objective
    assert "Owner request: What will the weather be there?" in objective


def test_new_explicit_map_destination_never_reuses_prior_card_destination():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _argus_travel_session_for_followup_tests(),
        "Have Argus pull a map to Bryant-Denny Stadium from Lynn Haven.",
    )

    assert objective is not None
    assert "Bryant-Denny Stadium" in objective
    assert "Jordan-Hare Stadium" not in objective
    assert "do not carry forward a destination from an earlier map card" in objective


def test_argus_pa_core_empty_response_uses_governed_briefing_fallback():
    from api.routes import _run_argus_with_transport_fallback

    calls = []

    def _core(*_args, **_kwargs):
        calls.append("core")
        return {"handled": True, "ok": False, "error": "JSONDecodeError"}

    def _briefing(*_args, **_kwargs):
        calls.append("briefing")
        return {"handled": True, "ok": True, "map_view_model": {"available": True}}

    result = _run_argus_with_transport_fallback(
        "map Jordan-Hare Stadium",
        pa_core_enabled=True,
        biggy_ingress_ts=1.0,
        correlation_id="corr-1",
        session_id="session-1",
        try_pa_core=_core,
        try_briefing=_briefing,
        route_planner=_verified_route_plan,
    )

    assert calls == ["core", "briefing"]
    assert result["ok"] is True
    assert result["transport_fallback"] is True
    assert result["primary_transport_error"] == "JSONDecodeError"


def test_argus_completed_map_request_without_map_model_uses_governed_fallback():
    """COMPLETED prose is not a completed route when the card model is absent."""
    from api.routes import _run_argus_with_transport_fallback

    calls = []

    def _core(*_args, **_kwargs):
        calls.append("core")
        return {
            "handled": True,
            "ok": True,
            "reply": "Route is 480.6 miles.",
            "map_view_model": None,
        }

    def _briefing(*_args, **_kwargs):
        calls.append("briefing")
        return {
            "handled": True,
            "ok": True,
            "map_view_model": {"schema": "argus.map_view_model.v1", "available": True},
        }

    result = _run_argus_with_transport_fallback(
        "Ask Argus to map me a route to the Tennessee-Auburn game.",
        pa_core_enabled=True,
        biggy_ingress_ts=1.0,
        correlation_id="corr-map-contract",
        session_id="session-map-contract",
        try_pa_core=_core,
        try_briefing=_briefing,
        route_planner=_verified_route_plan,
    )

    assert calls == ["core", "briefing"]
    assert result["ok"] is True
    assert result["map_view_model"]["available"] is True
    assert result["transport_fallback"] is True
    assert result["primary_transport_error"] == "MISSING_REQUIRED_MAP_VIEW_MODEL"


def test_verified_n8n_route_is_not_reparsed_or_rematerialized_by_biggy():
    from api.routes import _run_argus_with_transport_fallback

    primary = {
        "handled": True,
        "ok": True,
        "map_view_model": {
            "schema": "argus.map_view_model.v1",
            "available": True,
            "destination": {"label": "Jordan-Hare Stadium, Auburn, Alabama"},
        },
        "route_contract": {
            "schema": "argus.route_acceptance.v2",
            "status": "VERIFIED",
            "authority": "n8n_pa_core",
        },
    }

    result = _run_argus_with_transport_fallback(
        "Map me a route to Jordan-Hare Stadium next weekend and check my calendar.",
        pa_core_enabled=True,
        biggy_ingress_ts=1.0,
        correlation_id="corr-n8n-route-authority",
        session_id="session-n8n-route-authority",
        try_pa_core=lambda *_a, **_k: primary,
        try_briefing=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no fallback")),
        route_planner=lambda **_kwargs: (_ for _ in ()).throw(AssertionError("no second route")),
    )

    assert result is primary
    assert result["route_contract"]["authority"] == "n8n_pa_core"


def test_pa_core_adapter_preserves_n8n_route_authority(monkeypatch):
    """The transport adapter must not discard n8n's terminal route contract."""
    import api.argus_route as route

    payload = {
        "status": "COMPLETED",
        "correlationId": "corr-adapter-contract",
        "operationId": "op-adapter-contract",
        "spokenText": "I mapped the verified route.",
        "requestedTools": ["maps", "calendar_read"],
        "map_view_model": {
            "schema": "argus.map_view_model.v1",
            "available": True,
            "destination": {"label": "Jordan-Hare Stadium, Auburn, Alabama"},
        },
        "route_contract": {
            "schema": "argus.route_acceptance.v2",
            "status": "VERIFIED",
            "authority": "n8n_pa_core",
        },
    }

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(route, "_pa_core_token", lambda: "test-token")
    monkeypatch.setattr(route.urllib.request, "urlopen", lambda *_a, **_k: _Response())
    monkeypatch.setattr("api.jarvis_pa_strategy_memory.record_outcome", lambda **_k: None)
    monkeypatch.setattr("api.jarvis_pa_conversation_memory.record_turn", lambda *_a, **_k: None)

    result = route.try_argus_pa_core(
        "Map the route and check the calendar.",
        correlation_id="corr-adapter-contract",
        session_id="session-adapter-contract",
    )

    assert result["ok"] is True
    assert result["map_view_model"]["available"] is True
    assert result["route_contract"] == payload["route_contract"]


def test_try_argus_pa_core_calendar_native_agenda_uses_biggy_speaker(monkeypatch):
    import api.argus_route as route

    agenda = "Today you have one verified calendar block."
    payload = {
        "status": "COMPLETED",
        "correlationId": "corr-cal-native",
        "operationId": "op-cal",
        "spokenText": "legacy spoken",
        "requestedTools": ["calendar_read"],
        "calendar_evidence": {
            "outcome": "conflicts",
            "event_count": 1,
            "agenda_text": agenda,
            "spoken": agenda,
        },
    }

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(route, "_pa_core_token", lambda: "test-token")
    monkeypatch.setattr(route.urllib.request, "urlopen", lambda *_a, **_k: _Response())
    monkeypatch.setattr("api.jarvis_pa_strategy_memory.record_outcome", lambda **_k: None)
    monkeypatch.setattr("api.jarvis_pa_conversation_memory.record_turn", lambda *_a, **_k: None)

    result = route.try_argus_pa_core(
        "What is on my schedule today?",
        correlation_id="corr-cal-native",
        session_id="session-cal-native",
    )

    assert result["ok"] is True
    assert result["spoken_text"] == agenda
    assert result["reply"] == agenda
    assert "**A.R.G.U.S.**" not in result["reply"]
    assert result.get("voice_personality") == "biggy"
    assert result.get("tts_voice_id") is None


def test_argus_map_request_fails_closed_when_both_transports_omit_map_model():
    from api.routes import _run_argus_with_transport_fallback

    def _missing(*_args, **_kwargs):
        return {"handled": True, "ok": True, "reply": "Route ready.", "map_view_model": None}

    result = _run_argus_with_transport_fallback(
        "Map a route to Neyland Stadium.",
        pa_core_enabled=True,
        biggy_ingress_ts=1.0,
        correlation_id="corr-map-missing",
        session_id="session-map-missing",
        try_pa_core=_missing,
        try_briefing=_missing,
        route_planner=lambda **_kwargs: {"ok": False, "reason": "ROUTE_NOT_FOUND"},
    )

    assert result["ok"] is False
    assert result["error"] == "ROUTE_CONTRACT_FAILED"
    assert result["map_view_model"] is None


def test_weather_only_followup_does_not_require_a_redundant_map_model():
    from api.routes import _run_argus_with_transport_fallback

    calls = []

    def _core(*_args, **_kwargs):
        calls.append("core")
        return {"handled": True, "ok": True, "weather_briefing": {"zip": "30313"}}

    result = _run_argus_with_transport_fallback(
        (
            "Ask Argus: Continue the active A.R.G.U.S. travel task. "
            "Owner request: What will the weather be there?. "
            "Complete each requested route, lodging, meal, fuel, and weather category independently."
        ),
        pa_core_enabled=True,
        biggy_ingress_ts=1.0,
        correlation_id="corr-weather-only",
        session_id="session-weather-only",
        try_pa_core=_core,
        try_briefing=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no fallback")),
    )

    assert calls == ["core"]
    assert result["ok"] is True


def test_argus_verified_negative_does_not_cross_transport_boundary():
    from api.routes import _run_argus_with_transport_fallback

    calls = []

    def _core(*_args, **_kwargs):
        calls.append("core")
        return {"handled": True, "ok": False, "error": "NO_VERIFIED_EVIDENCE"}

    def _briefing(*_args, **_kwargs):
        calls.append("briefing")
        return {"handled": True, "ok": True}

    result = _run_argus_with_transport_fallback(
        "find an unverified place",
        pa_core_enabled=True,
        biggy_ingress_ts=1.0,
        correlation_id="corr-2",
        session_id="session-2",
        try_pa_core=_core,
        try_briefing=_briefing,
    )

    assert calls == ["core"]
    assert result["error"] == "NO_VERIFIED_EVIDENCE"


def test_argus_travel_recovery_discards_injected_library_matches():
    from api.routes import _argus_active_followup_objective

    objective = _argus_active_followup_objective(
        _argus_travel_session_for_followup_tests(),
        (
            "The game is at Jordan-Hare.\n\n"
            "———— library matches ————\n"
            "Electrical OCR excerpt that must never enter the PA objective."
        ),
    )

    assert objective is not None
    assert "The game is at Jordan-Hare" in objective
    assert "Electrical OCR" not in objective


def test_travel_language_without_prior_argus_map_is_not_auto_bound():
    from types import SimpleNamespace
    from api.routes import _argus_active_followup_objective

    assert (
        _argus_active_followup_objective(
            SimpleNamespace(messages=[]),
            "The game is going to be played September 19 at Jordan-Hare.",
        )
        is None
    )


def test_ask_jarvis_reply_is_attributed_in_chat_bubble(monkeypatch):
    """The chat-bubble ``reply`` text must name Jarvis as the answerer.

    The window/session label may stay on the host profile (Smedley/Biggy),
    but the per-message text must not silently pass off Jarvis's answer as
    the host's own — that is the mislabeling Rick flagged as unacceptable.
    """
    import pathlib
    import subprocess

    import api.argus_route as ajr

    fake_payload = {
        "speak": "Route to Tallahassee is 285 miles, about 4.5 hours.",
        "citations": [],
        "correlation_id": "test-corr-1",
    }

    class _FakeProc:
        stdout = __import__("json").dumps(fake_payload)
        stderr = ""
        returncode = 0

    monkeypatch.setattr(pathlib.Path, "is_file", lambda self: True)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _FakeProc())

    result = ajr.try_ask_jarvis("Ask Argus: get me a map route to Tallahassee, FL")
    assert result is not None
    assert result["reply"].startswith("**A.R.G.U.S.:**")
    assert "Tallahassee" in result["reply"]


def test_legacy_backend_name_is_rebranded_in_public_reply(monkeypatch):
    import json
    import pathlib
    import subprocess

    import api.argus_route as ajr

    class _FakeProc:
        stdout = json.dumps({"speak": "Jarvis has mapped the route.", "citations": []})
        stderr = ""
        returncode = 0

    monkeypatch.setattr(pathlib.Path, "is_file", lambda self: True)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _FakeProc())

    result = ajr.try_ask_jarvis("Ask Argus: map the route")
    assert result is not None
    assert result["reply"] == "**A.R.G.U.S.:** Argus has mapped the route."


def test_pa_core_carries_biggy_session_id_for_short_term_memory(monkeypatch):
    """A follow-up must retain its chat identity, never a request correlation."""
    import json

    import api.argus_route as ajr
    import api.jarvis_pa_conversation_memory as conversation_memory
    import api.jarvis_pa_strategy_memory as strategy_memory

    captured = {}

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b'{"status":"COMPLETED","spokenText":"I found the manual.","citations":[]}'

    def _urlopen(request, timeout):
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return _Response()

    monkeypatch.setenv("GPT_BIGGY_PROPOSE_TOKEN", "test-token")
    monkeypatch.setattr(ajr.urllib.request, "urlopen", _urlopen)
    monkeypatch.setattr(strategy_memory, "record_outcome", lambda **_kwargs: None)
    monkeypatch.setattr(
        conversation_memory,
        "recent_context",
        lambda _session_id: [{"objective": "Prior manual request", "status": "COMPLETED", "summary": "Prior turn", "tools": ["rag_core"]}],
    )
    monkeypatch.setattr(conversation_memory, "record_turn", lambda *_args, **_kwargs: None)

    result = ajr.try_jarvis_ii_pa_core(
        "Find the 1756-IB32 manual.",
        correlation_id="request-123",
        session_id="biggy-chat-456",
    )

    assert result["ok"] is True
    assert captured["payload"]["session_id"] == "biggy-chat-456"
    assert captured["payload"]["correlation_id"] == "request-123"
    assert captured["payload"]["conversation_context"][0]["objective"] == "Prior manual request"


def test_pa_core_recovers_empty_success_without_replaying_workflow(monkeypatch):
    """An empty n8n body is recovered by correlation, never re-executed."""
    import api.argus_route as ajr
    import api.argus_n8n_recovery as n8n_recovery
    import api.jarvis_pa_conversation_memory as conversation_memory
    import api.jarvis_pa_strategy_memory as strategy_memory

    calls = []

    class _Response:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return self.body

    def _urlopen(request, timeout):
        calls.append(request)
        return _Response(b"")

    monkeypatch.setenv("GPT_BIGGY_PROPOSE_TOKEN", "test-token")
    monkeypatch.setattr(ajr.urllib.request, "urlopen", _urlopen)
    monkeypatch.setattr(
        n8n_recovery,
        "recover_pa_result",
        lambda _corr: {
            "status": "COMPLETED",
            "spokenText": "Route ready.",
            "requestedTools": ["maps"],
            "citations": [],
            "map_view_model": {
                "schema": "jarvis.map_view_model.v1",
                "available": True,
            },
            "recovered_from_execution_id": "991",
        },
    )
    monkeypatch.setattr(strategy_memory, "record_outcome", lambda **_kwargs: None)
    monkeypatch.setattr(conversation_memory, "record_turn", lambda *_a, **_k: None)

    result = ajr.try_jarvis_ii_pa_core(
        "Ask Argus: map a route to Jordan-Hare Stadium.",
        correlation_id="same-correlation",
        session_id="biggy-chat",
    )

    assert len(calls) == 1
    assert result["ok"] is True
    assert result["map_view_model"]["available"] is True


def test_schema_less_live_map_model_still_uses_compact_travel_tts():
    import api.argus_route as route

    mvm = {
        "available": True,
        "origin": {"label": "Lynn Haven, Florida"},
        "destination": {"label": "Jordan-Hare Stadium, Auburn, Alabama"},
        "route": {"distance_miles": 202.3},
    }
    is_travel_package = bool(
        isinstance(mvm, dict)
        and (
            str(mvm.get("schema") or "").startswith(("argus.map_view_model", "jarvis.map_view_model"))
            or bool(mvm.get("destination") or mvm.get("origin") or mvm.get("route") or mvm.get("geometry"))
        )
    )
    assert is_travel_package is True

    spoken = route.compact_travel_tts(
        "I verified the destination as Jordan-Hare Stadium, 251 South Donahue Drive, Auburn, Alabama. "
        "I mapped the drive from Lynn Haven, Florida to Jordan-Hare Stadium — about 202.3 miles. "
        "I put public lodging, meals, entertainment, and fuel options on the screen. "
        "No schedule conflicts were found for the travel window."
    )
    assert spoken == (
        "Venue is Jordan-Hare Stadium. Destination is Auburn, Alabama. "
        "Route is 202.3 miles. No schedule conflicts for the travel window."
    )
    assert len(spoken) < 180


def test_short_term_pa_context_is_bounded_and_session_scoped():
    """The continuity window is transient and cannot cross from one Biggy chat to another."""
    from api.jarvis_pa_conversation_memory import record_turn, recent_context

    session_id = "test-short-term-pa-context"
    for number in range(12):
        record_turn(
            session_id,
            objective=f"Manual request {number}",
            status="PLANNED",
            spoken_summary="Checking the library.",
            tools=["rag_core"],
        )

    turns = recent_context(session_id)
    assert len(turns) == 10
    assert turns[0]["objective"] == "Manual request 2"
    assert recent_context("another-biggy-chat") == []


def test_short_term_pa_context_retains_bounded_destination_zip():
    from api.jarvis_pa_conversation_memory import record_turn, recent_context

    session_id = "test-trip-destination-context"
    record_turn(
        session_id,
        objective="Map the Auburn game.",
        status="COMPLETED",
        spoken_summary="Route ready.",
        tools=["maps", "lodging_poi"],
        context={
            "trip": {
                "destination": "Mercedes-Benz Stadium, Atlanta, GA 30313",
                "postal_code": "30313",
                "event_date": "2026-09-05T00:00:00Z",
                "ignored": "must not survive",
            }
        },
    )

    trip = recent_context(session_id)[-1]["context"]["trip"]
    assert trip == {
        "destination": "Mercedes-Benz Stadium, Atlanta, GA 30313",
        "postal_code": "30313",
        "event_date": "2026-09-05T00:00:00Z",
    }


def test_pa_adapter_returns_destination_weather_briefing(monkeypatch):
    import api.argus_route as ajr
    from api import jarvis_pa_conversation_memory as conversation_memory
    from api import jarvis_pa_strategy_memory as strategy_memory

    monkeypatch.setattr(ajr, "_pa_core_token", lambda: "test-token")
    monkeypatch.setattr(strategy_memory, "record_outcome", lambda **_kwargs: None)
    monkeypatch.setattr(conversation_memory, "record_turn", lambda *_a, **_k: None)
    forecast = {
        "schema": "jarvis.weather_briefing.v1",
        "location_echo": "30313",
        "forecast": {"periods": [{"day": "Saturday", "high_f": 84}]},
    }

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({
                "status": "COMPLETED",
                "spokenText": "I loaded the destination forecast.",
                "weather_briefing": forecast,
                "requestedTools": ["weather"],
                "citations": [],
            }).encode("utf-8")

    monkeypatch.setattr(ajr.urllib.request, "urlopen", lambda *_a, **_k: Response())
    result = ajr.try_jarvis_ii_pa_core(
        "Ask Argus for the destination forecast.", session_id="weather-card-test"
    )

    assert result["ok"] is True
    assert result["weather_briefing"]["location_echo"] == "30313"


def test_argus_identity_and_server_tts_guard_are_durable():
    """Every UI shell must receive an explicit A.R.G.U.S. identity and avoid a second TTS pass."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    routes = (root / "api" / "routes.py").read_text(encoding="utf-8")
    ui = (root / "static" / "ui.js").read_text(encoding="utf-8")
    messages = (root / "static" / "messages.js").read_text(encoding="utf-8")

    assert '"assistant_identity": "argus"' in routes
    assert "message.assistant_identity" in ui
    assert "startData.tts_final_queued" in messages


def test_explicit_ask_jarvis_does_not_default_to_legacy_document_shortcut():
    """Hard-bound PA/RAG delegation must win unless an operator opts into legacy routing."""
    from pathlib import Path

    routes = (Path(__file__).resolve().parents[1] / "api" / "routes.py").read_text(
        encoding="utf-8"
    )
    assert "HERMES_WEBUI_ASK_JARVIS_DOCUMENT_FAST_PATH" in routes
    assert "_ask_jarvis_document_fast_path\n                        and _is_aj_document" in routes
