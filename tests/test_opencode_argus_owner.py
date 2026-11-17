"""ARGUS-only propagation of an existing admitted owner-device identity."""
from contextlib import nullcontext
from email.message import Message
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

ROOT=Path(os.environ.get('IDENTITY_CANDIDATE',Path(__file__).resolve().parents[1]))


@pytest.fixture
def setup_owner(monkeypatch):
    import api
    from api import auth,profiles,config,models,opencode_recovery
    from api.opencode_transport import OpenCodeProcess
    spec=importlib.util.spec_from_file_location('api.opencode_nats_bridge',ROOT/'api/opencode_nats_bridge.py')
    bridge=importlib.util.module_from_spec(spec);monkeypatch.setitem(sys.modules,'api.opencode_nats_bridge',bridge);spec.loader.exec_module(bridge);monkeypatch.setattr(api,'opencode_nats_bridge',bridge,raising=False)
    for name,value in {'HERMES_WEBUI_TRUST_TAILSCALE_SERVE':'1','HERMES_WEBUI_TAILSCALE_SERVE_HOSTS':'owner.example.ts.net','HERMES_WEBUI_TAILSCALE_SERVE_OWNERS':'fixture-owner@example.test','HERMES_WEBUI_TAILSCALE_SERVE_DEVICES':'100.64.0.1'}.items():monkeypatch.setenv(name,value)
    headers=Message()
    for name,value in {'Host':'owner.example.ts.net','X-Forwarded-Proto':'https','Tailscale-User-Login':'fixture-owner@example.test','X-Forwarded-For':'100.64.0.1','Origin':'https://owner.example.ts.net','Sec-Fetch-Site':'same-origin'}.items():headers[name]=value
    owner=SimpleNamespace(headers=headers,client_address=('127.0.0.1',10000),command='POST',_local_trust_actor='tailscale-serve',_local_trust_user='fixture-owner@example.test',_local_trust_peer='100.64.0.1',_local_trust_reason='tailscale-serve-owner-device')
    monkeypatch.setattr(auth,'is_auth_enabled',lambda:True);monkeypatch.setattr(auth,'parse_cookie',lambda _:None);monkeypatch.setattr(auth,'verify_session',lambda _:False);monkeypatch.setattr(auth,'get_session_info',lambda _:None)
    monkeypatch.setattr(auth,'create_session',lambda **kw:pytest.fail('must not mint credentials'))
    monkeypatch.setattr(profiles,'get_active_profile_name',lambda:'biggy')
    session=SimpleNamespace(profile='biggy',agent_runtime='opencode',active_stream_id='stream')
    agent=OpenCodeProcess.__new__(OpenCodeProcess);agent.native_session_id='native';agent.session_id='gui'
    monkeypatch.setattr(config,'AGENT_INSTANCES',{'stream':agent});monkeypatch.setattr(config,'_get_session_agent_lock',lambda _:nullcontext());monkeypatch.setattr(models,'get_session',lambda _:session)
    monkeypatch.setattr(opencode_recovery,'status',lambda *a:{'held':True,'stream_id':'stream','request_id':'req_1'})
    monkeypatch.setattr(bridge,'_verify_engine_secret',lambda secret:secret=='fixture-secret')
    tool=SimpleNamespace(client_address=('127.0.0.1',10100))
    return bridge,owner,session,tool


def test_redacted_diagnostic_establishes_cookie_guard_without_changing_signed_contract(setup_owner,caplog):
    bridge,owner,_,_=setup_owner
    binding,reason=bridge.capture_owner_result(owner)
    assert binding is None and reason=='missing_signed_cookie'
    assert bridge.capture_owner(owner) is None
    bridge.note_owner_diagnostic('gui','req_1','POST',reason)
    assert 'reason=missing_signed_cookie' in caplog.text
    assert 'fixture-owner@example.test' not in caplog.text and '100.64.0.1' not in caplog.text


def test_existing_admitted_transport_is_argus_only_and_bound_to_original_request(setup_owner,monkeypatch):
    from api import opencode_recovery
    bridge,owner,_,tool=setup_owner
    binding=bridge.capture_argus_transport_owner(owner,'gui','req_1');assert binding is not None
    assert all(name.lower() not in ('cookie','authorization') for name,_ in binding.headers)
    bridge.register('stream',binding)
    assert bridge._active_owner('native','fixture-secret',tool,capability='argus_travel_read')==(binding.principal,None)
    for capability in (None,'fleet_status_read','office_planner_read'):
        with pytest.raises(PermissionError):bridge._active_owner('native','fixture-secret',tool,capability=capability)
    monkeypatch.setattr(opencode_recovery,'status',lambda *a:{'stream_id':'stream','request_id':'different'})
    assert bridge.current_owner_binding('stream',capability='argus_travel_read') is None
    bridge.release('stream');assert 'stream' not in bridge._BINDINGS


@pytest.mark.parametrize('failure',['middleware','owner','device','host','origin','csrf','profile','cookie'])
def test_invalid_or_unadmitted_identity_never_gets_transport_binding(setup_owner,monkeypatch,failure):
    from api import routes,profiles,auth
    bridge,owner,_,_=setup_owner
    if failure=='middleware':owner._local_trust_actor='spoofed-header'
    elif failure=='owner':owner.headers.replace_header('Tailscale-User-Login','other@example.test')
    elif failure=='device':owner.headers.replace_header('X-Forwarded-For','100.64.0.2')
    elif failure=='host':owner.headers.replace_header('Host','other.example.ts.net')
    elif failure=='origin':owner.headers.replace_header('Origin','https://evil.example')
    elif failure=='csrf':monkeypatch.setattr(routes,'_check_csrf',lambda *a:False)
    elif failure=='profile':monkeypatch.setattr(profiles,'get_active_profile_name',lambda:'other')
    elif failure=='cookie':monkeypatch.setattr(auth,'parse_cookie',lambda _:'invalid-fixture-cookie')
    assert bridge.capture_argus_transport_owner(owner,'gui','req_1') is None


def test_revocation_native_identity_and_turn_guards_remain_required(setup_owner,monkeypatch):
    bridge,owner,session,tool=setup_owner;binding=bridge.capture_argus_transport_owner(owner,'gui','req_1');bridge.register('stream',binding)
    for native,secret,handler in [('other','fixture-secret',tool),('native','wrong-secret',tool),('native','fixture-secret',SimpleNamespace(client_address=('192.0.2.1',1)))]:
        with pytest.raises(PermissionError):bridge._active_owner(native,secret,handler,capability='argus_travel_read')
    session.active_stream_id='new-stream'
    with pytest.raises(PermissionError):bridge._active_owner('native','fixture-secret',tool,capability='argus_travel_read')
    session.active_stream_id='stream';session.profile='other'
    with pytest.raises(PermissionError):bridge._active_owner('native','fixture-secret',tool,capability='argus_travel_read')
    session.profile='biggy';monkeypatch.setenv('HERMES_WEBUI_TAILSCALE_SERVE_DEVICES','100.64.0.2')
    with pytest.raises(PermissionError):bridge._active_owner('native','fixture-secret',tool,capability='argus_travel_read')


def test_signed_cookie_path_keeps_other_tool_authority_and_expiry_checks(setup_owner,monkeypatch):
    from api import auth
    bridge,_,_,tool=setup_owner;cookie='fixture-signed-session';principal=hashlib.sha256(cookie.encode()).hexdigest()
    monkeypatch.setattr(auth,'verify_session',lambda value:value==cookie);monkeypatch.setattr(auth,'get_session_info',lambda value:{'fixture':True} if value==cookie else None)
    bridge.register('stream',(principal,cookie));assert bridge._active_owner('native','fixture-secret',tool)==(principal,cookie)
    monkeypatch.setattr(auth,'verify_session',lambda _:False)
    with pytest.raises(PermissionError):bridge._active_owner('native','fixture-secret',tool)


def test_runtime_logs_strict_predicate_before_argus_only_propagation(setup_owner,monkeypatch,caplog):
    from api import deepseek_harness
    bridge,owner,_,_=setup_owner
    spec=importlib.util.spec_from_file_location('api.opencode_runtime_identity_candidate',ROOT/'api/opencode_runtime.py');runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
    captured=[]
    monkeypatch.setattr(deepseek_harness,'start_from_request',lambda *a,**kw:captured.append(kw) or {'test':'admitted'})
    session=SimpleNamespace(session_id='gui')
    body={'session_id':'gui','request_id':'req_1','message':'Have ARGUS map a route'}
    runtime.start_from_request(owner,session,body,body['message'],[])
    assert isinstance(captured[0]['opencode_owner_binding'],bridge._ArgusTransportOwner)
    assert captured[0]['opencode_start_identity'][:2]==('gui','req_1')
    assert caplog.text.index('missing_signed_cookie')<caplog.text.index('admitted_transport_bound')


def test_invalid_server_proof_or_gui_scope_cannot_authorize(setup_owner):
    from dataclasses import replace
    bridge,owner,_,tool=setup_owner
    binding=bridge.capture_argus_transport_owner(owner,'gui','req_1')
    for invalid in (replace(binding,proof=object()),replace(binding,session_id='other-gui')):
        bridge.register('stream',invalid)
        with pytest.raises(PermissionError):bridge._active_owner('native','fixture-secret',tool,capability='argus_travel_read')
