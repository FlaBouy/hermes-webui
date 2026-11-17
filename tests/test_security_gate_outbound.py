"""No real outbound calls: spies prove the gate stops before dispatch."""
import json
from types import SimpleNamespace
import pytest
from api.security_gate.approval_store import Denied
from api.security_gate import outbound

@pytest.fixture
def enrolled(tmp_path,monkeypatch):
    from api import profiles
    root=tmp_path/'webui-state/security-gate';root.mkdir(parents=True,mode=0o700)
    (root/'config.json').write_text('{}')
    monkeypatch.setattr(profiles,'get_active_profile_name',lambda:'biggy')
    monkeypatch.setattr(profiles,'get_active_hermes_home',lambda:tmp_path)
    return root

def test_native_is_held_before_rpc_or_core(enrolled,monkeypatch):
    from api import biggy_gpt
    monkeypatch.setattr(biggy_gpt,'enabled',lambda:True)
    calls=[]
    result=biggy_gpt.request_gpt_reply([{'role':'user','content':'synthetic@example.invalid'}],request_id='fixture',rpc_factory=lambda:calls.append('rpc'),core_admission=lambda *a:calls.append('core'))
    assert not calls and result['delivery_state']=='privacy_gate_held'
    assert result['suppress_speech'] and 'synthetic@example.invalid' not in json.dumps(result)

def test_core_all_phases_stop_before_auth_and_transport(enrolled):
    from api.argus_route import exchange_native_core_phase
    calls=[]
    for phase in ['admission','disposition','source_result','final_disposition','action_result']:
        with pytest.raises(Denied):
            exchange_native_core_phase({'authority':'owner_fixture','correlation_id':'fixture','session_id':'fixture','scope':'public','source_packet':{'private':'synthetic@example.invalid'}},phase=phase,opener=lambda *a,**kw:calls.append('transport'),token_provider=lambda:calls.append('auth'))
    assert not calls

def test_core_handoff_is_terminal_not_fallback(enrolled,monkeypatch):
    from api import argus_route
    calls=[];monkeypatch.setattr(argus_route,'_pa_core_token',lambda:calls.append('auth'))
    result=argus_route.try_argus_pa_core('synthetic private source')
    assert result['handled'] and not result['ok'] and result['error']=='privacy_gate_held' and not calls

def test_web_guard_stops_before_vendor_and_logging(enrolled):
    calls=[]
    async def extract(*a,**kw):calls.append('extract');return 'sent'
    module=SimpleNamespace(web_search_tool=lambda *a,**kw:calls.append('search'),web_extract_tool=extract)
    outbound.install_web_guard(module)
    value=json.loads(module.web_search_tool('synthetic@example.invalid',limit=5))
    import asyncio
    other=json.loads(asyncio.run(module.web_extract_tool(['https://example.invalid/?token=synthetic'])))
    assert not calls and value['error']=='privacy_gate_held' and other['error']=='privacy_gate_held'
    assert 'synthetic' not in json.dumps([value,other])

def test_local_model_only_exact_pinned_loopback(enrolled):
    outbound.require_local_model('http://127.0.0.1:1234/v1')
    outbound.require_local_model('http://localhost:1234/v1')
    for url in ['https://api.example.invalid/v1','http://localhost.evil.invalid:1234/v1','http://127.0.0.1:1234@evil.invalid/v1','http://127.0.0.1:9999/v1','http://127.0.0.1:1234/v1?relay=cloud','']:
        with pytest.raises(Denied):outbound.require_local_model(url)

def test_malformed_enrollment_does_not_open_guard(enrolled):
    (enrolled/'config.json').write_text('not valid JSON')
    with pytest.raises(Denied):outbound.require_outbound('web')

def test_no_change_to_unenrolled_profiles(tmp_path,monkeypatch):
    from api import profiles
    monkeypatch.setattr(profiles,'get_active_profile_name',lambda:'default')
    monkeypatch.setattr(profiles,'get_active_hermes_home',lambda:tmp_path)
    outbound.require_outbound('native')


def test_missing_configuration_after_enrollment_still_holds(enrolled):
    (enrolled/'config.json').unlink()
    with pytest.raises(Denied):outbound.require_outbound('native')

def test_rpc_write_denies_before_any_pipe_bytes(enrolled):
    from api.biggy_gpt_rpc import Rpc
    calls=[]
    rpc=object.__new__(Rpc)
    rpc.p=SimpleNamespace(stdin=SimpleNamespace(write=lambda x:calls.append(x),flush=lambda:None))
    for value in [{'method':'turn/start','params':{'input':'synthetic private'}},{'method':'thread/resume','params':{}},{'id':1,'result':{'body':'synthetic private'}}]:
        with pytest.raises(Denied):rpc.write(value)
    assert not calls
    rpc.write({'method':'turn/interrupt','params':{'threadId':'synthetic'}})
    assert len(calls)==1


def test_wrapped_web_tool_preserves_other_profiles(enrolled,monkeypatch):
    calls=[]
    async def extract(*a,**kw):return 'local-fixture'
    module=SimpleNamespace(web_search_tool=lambda *a,**kw:calls.append('fixture') or 'local-fixture',web_extract_tool=extract)
    outbound.install_web_guard(module);first=module.web_search_tool;outbound.install_web_guard(module)
    assert module.web_search_tool is first
    from api import profiles
    monkeypatch.setattr(profiles,'get_active_profile_name',lambda:'default')
    assert module.web_search_tool('synthetic')=='local-fixture' and calls==['fixture']


def test_model_dispatch_rechecks_remote_fallback_and_api_mode(enrolled):
    calls=[]
    def dispatch(agent,*a,**kw):calls.append('local-fixture');return 'local-fixture'
    module=SimpleNamespace(_dispatch_nonstreaming_api_request=dispatch,interruptible_streaming_api_call=dispatch,handle_max_iterations=dispatch)
    outbound.install_model_guards(module)
    agent=SimpleNamespace(api_mode='chat_completions',provider='custom',base_url='http://127.0.0.1:1234/v1')
    assert module._dispatch_nonstreaming_api_request(agent,{})=='local-fixture'
    agent.base_url='https://api.example.invalid/v1'
    for fn in [module._dispatch_nonstreaming_api_request,module.interruptible_streaming_api_call,module.handle_max_iterations]:
        with pytest.raises(Denied):fn(agent,{})
    agent.base_url='http://127.0.0.1:1234/v1';agent.api_mode='codex_responses'
    with pytest.raises(Denied):module._dispatch_nonstreaming_api_request(agent,{})
    assert calls==['local-fixture']


def test_core_and_native_binding_survives_active_profile_switch(enrolled,monkeypatch):
    from api import profiles
    home=enrolled.parent.parent
    monkeypatch.setattr(profiles,'get_active_profile_name',lambda:'default')
    monkeypatch.setattr(profiles,'get_hermes_home_for_profile',lambda name:home)
    for lane in ['core','native']:
        with pytest.raises(Denied):outbound.require_outbound(lane)
