"""Synthetic source/transport tests for PA attribution and the native display boundary."""
import copy
import threading
from types import SimpleNamespace

import pytest

from api import biggy_native_mapbox as mapbox
from api import olympus_control as control
from api.biggy_pa_ownership import mixed_exact_document, result_ownership


@pytest.mark.parametrize("objective,expected", [
    ("Olympus route from Austin to Chicago", "olympus"),
    ("Biggy, put the route to Chicago in OLYMPUS", "olympus"),
    ("Olympus, route from Austin to Chicago", "olympus"),
    ("Show directions to Chicago", "travel"),
    ('Route to Chicago. I read "put it in Olympus" yesterday.', "travel"),
    ("Show it in the travel pane, not in Olympus", "travel"),
    ("Olympus, don't map the route", "travel"),
    ("Show the route on Olympus Mons", "travel"),
])
def test_scope(objective, expected):
    assert control.route_scope(objective) == expected


def test_owner_lanes_and_mixed_named_refusal():
    assert result_ownership(["maps_read", "calendar_read"]) == {
        "assistant_identity": "biggy", "capability_owners": {"pa": "biggy"}}
    assert result_ownership(["rag_read"]) == {"assistant_identity": "argus", "capability_owners": {"rag": "argus"}}
    assert result_ownership(["rag_core", "weather_read"])["capability_owners"] == {"pa": "biggy", "rag": "argus"}
    assert mixed_exact_document("Find the 1756-IA16 wiring schematic and check my calendar tomorrow")
    assert not mixed_exact_document("Find the 1756-IA16 wiring schematic")
    assert not mixed_exact_document("Ask ARGUS for a route and check my calendar tomorrow")
    assert not mixed_exact_document("Map a route to the Manual High School and check my calendar")


def test_exact_named_mixed_runs_neither_native_nor_pa(monkeypatch):
    from api.native_gpt_entry import _invoke_composer_gpt_primary_turn
    def called(*args, **kwargs):
        pytest.fail("mixed exact-document request reached an executor")
    monkeypatch.setattr("api.realtime_tool_handoff.try_turn", called)
    result = _invoke_composer_gpt_primary_turn(
        SimpleNamespace(profile="biggy", session_id="s"), "Find the 1756-IA16 wiring schematic and check my calendar",
        request_id="mixed", system_context="", voice_personality="biggy",
        request_fast_voice_reply=called, record_pending_gpt_handoff=called)
    assert result["status"] == "routing_error"
    assert result["light"]["suppress_speech"]
    assert "Neither request was submitted" in result["light"]["error"]


def test_follow_up_generation_and_intervening_result():
    prior = control.Receiver("session", "a" * 36)
    next_owner = control.Receiver("session", "b" * 36)
    messages = [{"role": "assistant", "route_display": "olympus",
                 "olympus_receipt": {"state": "committed", "generation": prior.fingerprint}}]
    session = SimpleNamespace(messages=messages)
    correction = "Actually, change the route to Dallas"
    assert control.route_scope(correction, previous_route=control.last_route_scope(session, correction, prior)) == "olympus"
    assert control.route_scope(correction, previous_route=control.last_route_scope(session, correction, next_owner)) == "travel"
    messages.append({"role": "assistant", "content": "A calendar answer"})
    assert control.last_route_scope(session, correction, prior) is None
    assert control.route_scope("Show a new route to Houston", previous_route="olympus") == "travel"


def route_result(correlation="test-route"):
    return {"ok": True, "response_status": "COMPLETED", "core_return_correlation": correlation,
            "reply": "I mapped the drive. The route is on the screen.", "spoken_text": "The route is on the screen.",
            "route_contract": {"status": "VERIFIED", "authority": "n8n_pa_core",
                               "origin_query": "Austin", "destination_query": "Chicago",
                               "resolved_destination": "Chicago"},
            "map_view_model": {"schema": "argus.map_view_model.v1", "emitted_by": "A.R.G.U.S. PA Tool", "available": True,
                               "origin": {"label": "Austin"}, "destination": {"label": "Chicago"},
                               "source": control.ROUTE_SOURCE, "route": {"distance_m": 1806421.25, "duration_min": 1013.81, "mode": "driving",
                               "geometry": {"type": "LineString", "coordinates": [[-97.7431, 30.2672], [-90.2, 38.6], [-87.6298, 41.8781]]}}}}


def test_scoped_mapbox_exact_data_and_ordinary_route(monkeypatch):
    result = route_result()
    before = copy.deepcopy(result)
    plan = {"allowed_read_tools": ["maps_read"], "route_parameters": {"origin": "Austin", "destination": "Chicago"}}
    owner = control.Receiver("s", "a" * 36)
    calls = []
    def execute(receiver, rid, command, **kwargs):
        calls.append((receiver, rid, command))
        return {"state": "committed"}
    monkeypatch.setattr(control.BROWSER_COMMANDS, "execute", execute)
    session = SimpleNamespace(messages=[])
    routine = control.apply_route_delivery(result, session, "Route from Austin to Chicago", plan, owner,
                                           request_id="req", correlation_id="test-route")
    assert routine is result and not calls
    mounted = control.apply_route_delivery(result, session, "Olympus route from Austin to Chicago", plan, owner,
                                           request_id="req", correlation_id="test-route")
    assert result == before and mounted["route_display"] == "olympus"
    assert "displayed in OLYMPUS" in mounted["spoken_text"]
    evidence = calls[0][2]["evidence"]
    route = before["map_view_model"]["route"]
    assert evidence["geometry"] == route["geometry"]
    assert evidence["distance_m"] == route["distance_m"] and evidence["duration_min"] == route["duration_min"]
    assert evidence["source"] == control.ROUTE_SOURCE
    assert calls[0][:2] == (owner, "req")
    bad = control.apply_route_delivery(result, session, "Route in Olympus", plan, owner,
                                       request_id="req-other", correlation_id="wrong-correlation")
    assert bad["olympus_receipt"]["state"] == "rejected" and len(calls) == 1


@pytest.mark.parametrize("change", ["source", "metrics", "point", "contract"])
def test_invalid_route_never_dispatches(change):
    result = route_result()
    if change == "source":
        result["map_view_model"]["source"] = "OpenStreetMap / OSRM"
    if change == "metrics":
        result["map_view_model"]["route"]["distance_m"] = float("nan")
    if change == "point":
        result["map_view_model"]["route"]["geometry"]["coordinates"][0][0] = 200
    if change == "contract":
        result["route_contract"]["authority"] = "browser"
    with pytest.raises(ValueError):
        control.route_command(result, correlation_id="test-route")


def claim(broker, receiver):
    for _ in range(100):
        reply = broker.poll(receiver)
        if reply.get("command_id"):
            return reply
        threading.Event().wait(.01)
    pytest.fail("command not queued")


def test_broker_exact_browser_and_real_ack(monkeypatch):
    broker = control.BrowserCommands()
    first = control.Receiver("session", "a" * 36, "client-a")
    second = control.Receiver("session", "b" * 36, "client-b")
    other = control.Receiver("other-session", "c" * 36)
    for r in (first, second, other):
        broker.poll(r)
    monkeypatch.setattr(control, "BROWSER_COMMANDS", broker)
    with control.request_browser_scope({"X-Biggy-Olympus-Generation": second.generation}):
        assert control.request_ticket("session") == second
        assert control.request_ticket("other-session") is None
    assert control.request_ticket("session") is None
    replies = []
    t = threading.Thread(target=lambda: replies.append(broker.execute(second, "view-request", {"action": "get_view"})))
    t.start()
    posted = claim(broker, second)
    cid = posted["command_id"]
    assert broker.poll(first)["pending_id"] is None
    assert not broker.confirm(first, cid)["ok"] and not broker.ack(other, cid, True)
    assert not broker.ack(second, cid, True)   # No frame started.
    assert broker.confirm(second, cid)["ok"]
    assert not broker.confirm(second, cid)["ok"]  # One mutation permit.
    assert not broker.ack(second, cid, True)  # Missing view.
    assert broker.ack(second, cid, True, {"latitude": 30.25, "longitude": -97.75, "height_m": 600})
    t.join(2)
    assert not t.is_alive()
    assert replies[0]["state"] == "committed" and replies[0]["request_id"] == "view-request"
    assert "30.2500" in control.action_reply("get_view", replies[0])
    assert not broker.ack(second, cid, True) and broker.poll(second)["pending_id"] is None


def test_claim_cancel_before_permit_and_expiry():
    now = [1.0]
    broker = control.BrowserCommands(lambda: now[0])
    owner = control.Receiver("s", "a" * 36)
    broker.poll(owner)
    cancel = threading.Event()
    replies = []
    t = threading.Thread(target=lambda: replies.append(broker.execute(owner, "req", {"action": "open"}, cancelled=cancel.is_set)))
    t.start()
    posted = claim(broker, owner)
    cancel.set()
    broker.revoke(owner)
    t.join(2)
    assert replies[0]["state"] == "outcome_unknown"
    assert not broker.confirm(owner, posted["command_id"])["ok"]
    assert not broker.ack(owner, posted["command_id"], True)
    broker.poll(owner)
    now[0] = 8.0
    assert broker.ticket("s") is None


@pytest.mark.parametrize("action,text", [
    ({"action": "open"}, "Open Olympus"),
    ({"action": "close"}, "Close Olympus"),
    ({"action": "home"}, "Olympus, go Home"),
    ({"action": "get_view"}, "Olympus, what is the current view?"),
    ({"action": "layer", "layerId": "flights", "enabled": True}, "Show the flights layer in Olympus"),
    ({"action": "track", "query": "AAL123", "layerId": "flights"}, "Track AAL123 in Olympus"),
    ({"action": "clear_route"}, "Clear the route in Olympus"),
    ({"action": "fit_route"}, "Fit the route in Olympus"),
    ({"action": "fly_route", "speed": "normal"}, "Fly through the route in Olympus"),
    ({"action": "stop_fly"}, "Stop the fly-through in Olympus"),
])
def test_native_action_allowlist(action, text):
    assert control.validate_action_for_owner(action, text) == action
    with pytest.raises(ValueError):
        control.validate_action_for_owner({**action, "script": "alert(1)"}, text)


def test_scoped_no_hypothetical_or_direct_open_fallback():
    for request in ('Why did you open Olympus?', "Don't open Olympus", 'I said "open Olympus"'):
        with pytest.raises(ValueError):
            control.validate_action_for_owner({"action": "open"}, request)


@pytest.mark.parametrize("profile,provider", [("car","driving"), ("foot","walking"), ("bike","cycling")])
def test_mounted_mapbox_directions_profiles_steps_and_rate(monkeypatch, profile, provider):
    monkeypatch.setattr(mapbox, "_recent", mapbox.deque())
    calls = []
    coords = [[-97.7431, 30.2672], [-87.6298, 41.8781]]
    def provider_request(url, params, timeout):
        calls.append((url, params, timeout))
        return {"code": "Ok", "routes": [{"distance": 1806421.25, "duration": 60826.1,
                 "geometry": {"type": "LineString", "coordinates": coords}, "legs": [{"steps": [
                 {"distance": 100, "duration": 10, "maneuver": {"location": coords[0], "instruction": "Head east"}}
                 ]}]}]}
    query = f"profile={profile}&coords=-97.7431,30.2672%3B-87.6298,41.8781&steps=1"
    status, route = mapbox.route(query, request=provider_request)
    assert status == 200 and route["source"] == "Mapbox Directions v5"
    assert route["geometry"] == coords and route["distanceM"] == 1806421.25
    assert route["durationS"] == 60826.1 and route["steps"][0]["instruction"] == "Head east"
    assert calls[0][0].startswith(f"https://api.mapbox.com/directions/v5/mapbox/{provider}/")
    assert calls[0][1]["overview"] == "full" and calls[0][1]["steps"] == "true"
    assert mapbox.route(query, request=provider_request)[0] == 429 and len(calls) == 1


def test_mapbox_malformed_and_bounded_inputs(monkeypatch):
    monkeypatch.setattr(mapbox, "_recent", mapbox.deque())
    status, error = mapbox.route("coords=1,2%3B3,4", request=lambda *a, **kw: ["PRIVATE_INVALID_RESPONSE"])
    assert status == 200 and error["ok"] is False and "PRIVATE" not in str(error)
    for query in ("coords=181,0;0,0", "coords=1,2;3,4&coords=5,6;7,8",
                  "coords=1,2;3,4&profile=truck", "coords=1,2;3,4&steps=2"):
        assert mapbox.route(query, request=lambda *a, **kw: pytest.fail("invalid upstream request"))[0] == 400


def test_typed_native_governed_read_projects_once_and_preserves_legacy_map_contract(monkeypatch):
    from api.biggy_gpt_governed_bridge import ENVELOPE_ATTR
    from api.governed_direct_read import try_direct_governed_read
    from api import argus_route
    session = SimpleNamespace(profile="biggy", session_id="test-session", messages=[])
    plan = {"provenance": "native_gpt_dynamic_tool", "allowed_read_tools": ["maps_read"],
            "read_objective": "Drive Austin to Chicago", "route_parameters": {"origin": "Austin", "destination": "Chicago"}}
    setattr(session, ENVELOPE_ATTR, {"bound_request_id": "test-native-request", "gpt_planning": plan})
    monkeypatch.setattr(argus_route, "argus_pa_core_enabled", lambda: True)
    calls = []
    def core(objective, **kwargs):
        calls.append((objective,kwargs))
        return route_result(kwargs["correlation_id"])
    monkeypatch.setattr(argus_route, "try_argus_pa_core", core)
    monkeypatch.setattr("api.workspace_read_lifecycle.record_outcome", lambda *a, **kw: None)
    receiver = control.Receiver("test-session", "a"*36)
    control.BROWSER_COMMANDS.poll(receiver)
    dispatches = []
    def render(ticket, request_id, command, **kwargs):
        dispatches.append((ticket, request_id, command))
        return {"state": "committed"}
    monkeypatch.setattr(control.BROWSER_COMMANDS, "execute", render)
    with control.request_browser_scope({"X-Biggy-Olympus-Generation": receiver.generation}):
        display = try_direct_governed_read(session,"Olympus route from Austin to Chicago",session_id=session.session_id)
    assert display["route_display"] == "olympus" and display["olympus_receipt"]["state"] == "committed"
    assert dispatches[0][:2] == (receiver, "test-native-request")
    assert display["map_view_model"]["emitted_by"] == "A.R.G.U.S. PA Tool"
    assert not getattr(session, ENVELOPE_ATTR, None)
    assert try_direct_governed_read(session,"Olympus route from Austin to Chicago",session_id=session.session_id) is None
    assert len(calls) == len(dispatches) == 1


def test_managed_voice_action_and_core_receipt_no_replay(monkeypatch):
    from api import voice_olympus_control as voice
    from api.voice_realtime_core import RealtimeCoreTurns, RealtimeCoreRefused
    from threading import RLock

    sid, tid, rid = "voice-session", "v_"+"a"*28, "h_"+"a"*28
    session = SimpleNamespace(session_id=sid,profile="biggy")
    receiver = control.Receiver(sid,"b"*36)
    call = {"capability_id": voice.CAPABILITY, "correlation_id":rid, "deadline_ms":900000,
            "input":{"objective":"Open Olympus","olympus_request":{"action":"open"}}}
    checks, renders = [], []
    row = {"session":session,"core_call":call,"olympus_receiver":receiver,"cancelled":lambda:False}
    admission = SimpleNamespace(lock=RLock(),pending={tid:row},wall_time=lambda:1,
                                 authorize_tool_dispatch=lambda s,c:checks.append((s,c)))
    def render(receiver_arg, request, command, **kwargs):
        renders.append((receiver_arg,request,command))
        return {"state":"committed","action":"open","request_id":rid,"command_id":"d"*32,"generation":receiver.fingerprint}
    monkeypatch.setattr(control.BROWSER_COMMANDS,"execute",render)
    result = voice.execute(admission,session,tid,call)
    assert len(checks) == 2 and renders == [(receiver,rid,{"action":"open"})]
    assert result["state"] == "committed" and result["replay_allowed"] is False

    binding={"request_id":rid,"session_id":sid,"turn_id":tid,"conversation_scope_hash":"1"*64,
             "input_hash":"2"*64,"module_context_hash":"3"*64,"inference_tier":"ordinary"}
    provider={"provider_response_id":"provider","result_sha256":"4"*64}
    saved={}
    def transition(*args,**kwargs):
        if kwargs.get("disposition"):
            saved.update(state="decided",disposition_sha256=kwargs["disposition"])
    journal=SimpleNamespace(transition=transition,status=lambda request:saved)
    def disposition(bound,accept,output):
        return {**bound,"schema":"core.voice-realtime.disposition.v1","phase":"disposition",
                "permitted":True,"status":"RECEIPTED","final_answer":False,"policy_authorized":False,
                "decision_kind":"olympus_control_receipt","operation_id":accept["operation_id"],
                "realtime_output_receipt":output["realtime_output_receipt"],"validation_facts":output["validation_facts"]}
    gate=RealtimeCoreTurns(journal=journal,provider=SimpleNamespace(run=lambda:None,get_verified_result=lambda:None),
                          admission=lambda:None,disposition=disposition,authorize=lambda:None)
    gate.tool_pending[(sid,tid,rid)]={"binding":binding,"accepted":{"operation_id":"fixture-op"},
                                     "provider":provider,"current":lambda:None}
    coordinator={"schema":"biggy.voice-coordinator.v1","decision":"PA_CORE","voice_turn":{
      "session_id":sid,"turn_id":tid,"request_id":rid,"provider_response_id":"provider","provider_result_sha256":"4"*64},
      "core_result":{"request_id":rid,"state":"result_received_unverified","replay_allowed":False,"result":result}}
    gate.authorize_olympus(session,tid,rid,call,coordinator)
    assert gate.verify_olympus(session,tid,rid,call,coordinator)
    mutated=copy.deepcopy(coordinator)
    mutated["core_result"]["result"]["native_receipt"]["state"]="failed"
    assert not gate.verify_olympus(session,tid,rid,call,mutated)
    with pytest.raises(RealtimeCoreRefused,match="disposition_unavailable"):
        gate.authorize_olympus(session,tid,rid,call,coordinator)


def test_native_browser_handler_auth_origin_csrf_and_no_client_enqueue(monkeypatch):
    from api import auth, models, profiles
    monkeypatch.setattr(auth, "_sessions", {})
    monkeypatch.setattr(auth, "_save_sessions", lambda *_: None)
    monkeypatch.setattr(auth, "_signing_key", lambda: b"fixture-signing-key-only")
    monkeypatch.setattr(auth, "is_auth_enabled", lambda: True)
    monkeypatch.setattr(profiles, "get_active_profile_name", lambda: "biggy")
    monkeypatch.setattr(models, "get_session", lambda sid: SimpleNamespace(profile="biggy", session_id=sid))
    cookie=auth.create_session()
    headers={"Host":"127.0.0.1:43210","Origin":"https://127.0.0.1:43210",
             "Sec-Fetch-Site":"same-origin","Cookie":f"{auth._resolve_cookie_name()}={cookie}",
             auth.CSRF_HEADER_NAME:auth.csrf_token_for_session(cookie)}
    body={"session_id":"auth-fixture","generation":"a"*36,"client_id":"fixture-client","verb":"poll"}
    respond=lambda handler,data,status=200:(status,data)
    def call(request_headers, request_body=body):
        return control.browser_http(SimpleNamespace(headers=request_headers,command="POST"),
                                    request_body,respond=respond)
    assert call(headers)[0]==200
    assert call({**headers,"Cookie":""})[0]==403
    assert call({**headers,auth.CSRF_HEADER_NAME:"wrong"})[0]==403
    assert call({**headers,"Origin":"https://wrong.example","Sec-Fetch-Site":"cross-site"})[0]==403
    assert call({key:value for key,value in headers.items() if key not in ("Origin","Sec-Fetch-Site")})[0]==403
    assert call(headers,{**body,"verb":"enqueue","action":"open"})[0]==400
    assert call(headers,{**body,"session_id":"../foreign"})[0]==400


@pytest.mark.parametrize("objective,expected", [
    ("Route from Austin to Chicago", "olympus"),
    ("Route from Austin to Chicago in the travel pane", "travel"),
    ("Route from Austin to Chicago, not in Olympus", "travel"),
])
def test_native_chat_route_scope_and_explicit_travel_override(objective, expected):
    receiver = control.Receiver("session", "a" * 36, native_chat=True)
    assert control.route_scope(objective, receiver=receiver) == expected
    assert control.route_scope(objective) == "travel"


def test_native_chat_scope_is_pinned_to_exact_request_and_does_not_persist(monkeypatch):
    broker = control.BrowserCommands()
    original = control.Receiver("session", "a" * 36)
    broker.poll(original)
    monkeypatch.setattr(control, "BROWSER_COMMANDS", broker)
    headers = {"X-Biggy-Olympus-Generation": original.generation}
    with control.request_browser_scope(headers, native_chat=True):
        receiver = control.request_ticket("session")
        assert receiver.native_chat is True
        assert receiver == original
        assert control.request_ticket("other") is None
        action = {"action": "location", "query": "Tokyo"}
        assert control.validate_action_for_owner(action, "Fly to Tokyo", receiver=receiver) == action
        with pytest.raises(ValueError, match="olympus_command_scope_required"):
            control.validate_action_for_owner(action, "Fly to Tokyo in the travel pane", receiver=receiver)
        with pytest.raises(ValueError, match="olympus_command_scope_required"):
            control.validate_action_for_owner(action, "Hypothetically fly to Tokyo", receiver=receiver)
        broker.revoke(original)
        assert control.request_ticket("session") is receiver
        assert broker.execute(receiver, "request", action) == {"state": "rejected", "reason": "olympus_display_unavailable"}
    assert not control.native_chat_request()
    broker.poll(original)
    with control.request_browser_scope(headers):
        assert control.request_ticket("session").native_chat is False
        session = SimpleNamespace(messages=[{"role": "assistant", "route_display": "olympus",
            "olympus_receipt": {"state": "committed", "generation": original.fingerprint, "native_chat": True}}])
        assert control.last_route_scope(session, "Try Dallas", original) is None
        assert control.route_scope("Route from Austin to Chicago", receiver=original) == "travel"


@pytest.mark.parametrize("path", ["/api/chat/start", "/api/biggy/realtime/coordinator-start"])
def test_native_chat_surface_requires_biggy_browser_provenance_and_csrf(monkeypatch, path):
    monkeypatch.setattr("api.auth.is_auth_enabled", lambda: True)
    monkeypatch.setattr("api.auth.parse_cookie", lambda handler: "fixture-cookie")
    monkeypatch.setattr("api.auth.verify_csrf_token", lambda cookie, token: cookie == "fixture-cookie" and token == "fixture-csrf")
    monkeypatch.setattr("api.profiles.get_active_profile_name", lambda: "biggy")
    monkeypatch.setattr("api.routes._check_csrf", lambda handler: True)
    headers = {"Origin": "https://127.0.0.1:49392", "Host": "127.0.0.1:49392",
               "X-Biggy-Olympus-Generation": "a" * 36, control.NATIVE_CHAT_HEADER: "native-chat",
               "X-Hermes-CSRF-Token": "fixture-csrf"}
    assert control.browser_native_chat_allowed(SimpleNamespace(headers=headers, command="POST"), path)
    for changes in (
        {"Origin": "https://invalid.example", "Sec-Fetch-Site": "cross-site"},
        {"Origin": "", "Referer": ""},
        {"X-Hermes-CSRF-Token": ""},
        {"X-Biggy-Olympus-Generation": "invalid"},
    ):
        assert not control.browser_native_chat_allowed(SimpleNamespace(headers={**headers, **changes}, command="POST"), path)
    assert not control.browser_native_chat_allowed(SimpleNamespace(headers=headers, command="POST"), "/api/chat")


@pytest.mark.parametrize("case,accepted", [
    ("local-origin", True),
    ("local-referer", True),
    ("local-fetch-site-only", False),
    ("local-cross-origin", False),
    ("local-host-rebind", False),
    ("local-forwarded-spoof", False),
    ("tailscale-owner-device", True),
    ("tailscale-wrong-device", False),
    ("tailscale-wrong-owner", False),
    ("tailscale-nonloopback", False),
    ("nonlocal-signed-cookie", True),
    ("nonlocal-wrong-csrf", False),
    ("nonlocal-missing-csrf", False),
    ("nonlocal-unsigned-cookie", False),
    ("wrong-profile", False),
    ("auth-disabled", False),
])
def test_broker_and_native_chat_follow_existing_browser_admission(monkeypatch, case, accepted):
    from email.message import Message
    from api import auth, models, profiles

    monkeypatch.setattr(auth, "_sessions", {})
    monkeypatch.setattr(auth, "_save_sessions", lambda *_: None)
    monkeypatch.setattr(auth, "_signing_key", lambda: b"isolated-auth-compatibility")
    monkeypatch.setattr(auth, "is_auth_enabled", lambda: case != "auth-disabled")
    monkeypatch.setattr(profiles, "get_active_profile_name", lambda: "other" if case == "wrong-profile" else "biggy")
    monkeypatch.setattr(models, "get_session", lambda sid: SimpleNamespace(profile="biggy", session_id=sid))
    monkeypatch.setattr(control, "BROWSER_COMMANDS", control.BrowserCommands())
    monkeypatch.setenv("HERMES_WEBUI_TRUST_TAILSCALE_SERVE", "1")
    monkeypatch.setenv("HERMES_WEBUI_TAILSCALE_SERVE_HOSTS", "smedley.tail061f03.ts.net")
    monkeypatch.setenv("HERMES_WEBUI_TAILSCALE_SERVE_OWNERS", "owner@fixture.example")
    monkeypatch.setenv("HERMES_WEBUI_TAILSCALE_SERVE_DEVICES", "100.64.0.10")
    monkeypatch.setenv("HERMES_WEBUI_LOCAL_TRUST_CIDRS", "192.0.2.0/24")
    monkeypatch.delenv("HERMES_WEBUI_ALLOWED_ORIGINS", raising=False)

    peer = "127.0.0.1"
    host = "127.0.0.1:49392"
    headers = {"Sec-Fetch-Site": "same-origin"}
    if case.startswith("tailscale"):
        host = "smedley.tail061f03.ts.net:8790"
        headers.update({"X-Forwarded-Proto": "https", "X-Forwarded-For": "100.64.0.10",
                        "Tailscale-User-Login": "owner@fixture.example"})
    if case == "tailscale-wrong-device":
        headers["X-Forwarded-For"] = "100.64.0.11"
    if case == "tailscale-wrong-owner":
        headers["Tailscale-User-Login"] = "other@fixture.example"
    if case == "tailscale-nonloopback" or case.startswith("nonlocal"):
        peer = "198.51.100.7"
    if case == "local-host-rebind":
        host = "rebind.fixture.example:49392"
    if case == "local-forwarded-spoof":
        headers["X-Forwarded-For"] = "127.0.0.1"
    headers.update(Host=host, Origin=f"https://{host}")
    if case == "local-referer":
        headers["Referer"] = headers.pop("Origin") + "/session/current"
    if case == "local-fetch-site-only":
        headers.pop("Origin")
        headers["Sec-Fetch-Site"] = "none"
    if case == "local-cross-origin":
        headers.update(Origin="https://external.fixture.example", **{"Sec-Fetch-Site":"cross-site"})
    if case.startswith("nonlocal"):
        signed = auth.create_session()
        headers["Cookie"] = f"{auth._resolve_cookie_name()}=" + ("invalid" if case == "nonlocal-unsigned-cookie" else signed)
        if case != "nonlocal-missing-csrf":
            headers[auth.CSRF_HEADER_NAME] = "wrong" if case == "nonlocal-wrong-csrf" else auth.csrf_token_for_session(signed)

    headers[control.NATIVE_CHAT_HEADER] = "native-chat"
    headers["X-Biggy-Olympus-Generation"] = "b" * 36
    request_headers = Message()
    for name, value in headers.items():
        request_headers[name] = value
    handler = SimpleNamespace(headers=request_headers, command="POST", client_address=(peer, 50001))
    body = {"session_id":"auth-compatible", "generation":"b"*36, "client_id":"fixture-client", "verb":"poll"}
    status, response = control.browser_http(handler, body, respond=lambda _, data, status=200: (status, data))
    assert (status == 200 and response.get("active") is True) is accepted
    for path in ("/api/chat/start", "/api/biggy/realtime/coordinator-start"):
        assert control.browser_native_chat_allowed(handler, path) is accepted
