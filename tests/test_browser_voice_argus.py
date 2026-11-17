import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import pytest

ROOT=Path(os.environ.get('BROWSER_VOICE_CANDIDATE',Path(__file__).resolve().parents[1]))

def voice():
    spec=importlib.util.spec_from_file_location('api.browser_voice_candidate',ROOT/'api/biggy_realtime.py')
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    return module

ASK='Hey Biggie, if ARGUS pulled me a map routing to... The next Auburn. for a home game. And check my calendar for that period of time for conflicts.'
FOLLOWUP='Yes, Auburn is Auburn football. And the destination is Jordan Hare.'

def test_saved_owner_clarification_reaches_next_model_context(monkeypatch):
    v=voice()
    from api import active_trip_context
    monkeypatch.setattr(active_trip_context,'active_trip_context_block',lambda s:'')
    rows=[{'role':'user','content':ASK},{'role':'assistant','content':'Do you mean football at Jordan-Hare?',
           'biggy_realtime':{'state':'completed','completed_playback_text':'Do you mean football at Jordan-Hare?'}},
          {'role':'user','content':FOLLOWUP},{'role':'assistant','content':'','biggy_realtime':{'state':'pending'}}]
    session=SimpleNamespace(messages=rows,context_messages=[],session_id='gui')
    text='\n'.join(item['content'][0]['text'] for item in v.context_for(session))
    assert ASK in text and FOLLOWUP in text
    assert 'existing Auburn football' in text and 'Jordan-Hare Stadium' in text
    assert 'does not establish a game date' in text
    assert 'Current server time:' in text

@pytest.mark.parametrize('prompt',['Tell me about Auburn','Map to Auburn High School home game','Map to Auburn basketball home game','Map to Portland','No, route somewhere else'])
def test_no_blanket_auburn_assumption(prompt):
    v=voice();rows=[{'role':'user','content':ASK},{'role':'user','content':prompt}]
    assert v.auburn_route_context(rows)==''


def owner_fixture(v):
    owner=v.ConversationOwner(clock=lambda:1)
    owner.lease={'sid':'gui','token':'lease','expires':100,'turn':'turn','delivery_mode':'audio','transport':'browser'}
    session=SimpleNamespace(session_id='gui',messages=[{'role':'assistant','content':'','biggy_realtime':{'state':'pending','turn_id':'turn'}}],context_messages=[],save=lambda:None)
    return owner,session


def test_empty_reply_cannot_be_saved_as_completed():
    v=voice();owner,session=owner_fixture(v)
    with pytest.raises(v.Refused):owner.action('finish',session,{'lease':'lease','turn_id':'turn','text':'','heard':'','state':'completed'})
    assert session.messages[0]['biggy_realtime']['state']=='pending'
    assert owner.lease['turn']=='turn'


def test_redacted_provider_outcome_saved_without_arguments_or_secrets():
    v=voice();owner,session=owner_fixture(v)
    owner.action('finish',session,{'lease':'lease','turn_id':'turn','text':'','heard':'','state':'interrupted',
        'provider_response_status':'completed','provider_output_types':['function_call','invented',{},'message'],
        'provider_tool_handoff':'handoff_to_pa_core','arguments':'private not retained'})
    meta=session.messages[0]['biggy_realtime']
    assert meta['provider_output_types']==['function_call','message']
    assert meta['provider_tool_handoff']=='handoff_to_pa_core'
    assert 'arguments' not in meta and 'lease' not in meta
    assert owner.lease['turn'] is None


def test_browser_production_handoff_event_path():
    result=subprocess.run(['node',str(ROOT/'tests/browser_voice_handoff.mjs'),str(ROOT/'static/biggy-realtime.js')],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr


def test_real_browser_reservation_reaches_existing_map_gate_once(monkeypatch,tmp_path):
    from api import biggy_realtime,config,biggy_sync_progress,native_gpt_entry,argus_route
    owner=biggy_realtime.ConversationOwner(clock=lambda:1)
    owner.lease={'sid':'gui','token':'lease','expires':100,'turn':None,'transport':'browser'}
    monkeypatch.setattr(biggy_realtime,'OWNER',owner);monkeypatch.setattr(config,'STATE_DIR',tmp_path)
    monkeypatch.setattr(biggy_sync_progress,'start',lambda *a:None)
    monkeypatch.setattr(biggy_sync_progress,'set_governed_quick_ack',lambda *a:None)
    spec=importlib.util.spec_from_file_location('api.browser_voice_runtime_candidate',ROOT/'api/opencode_runtime.py')
    runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
    session=SimpleNamespace(session_id='gui',profile='biggy',agent_runtime='opencode',messages=[])
    plan={'read_objective':'Map the next Auburn home football game at Jordan-Hare and check calendar conflicts',
          'structured_intent':{'kind':'trip_check','needs_evidence':True,'write_requested':False},
          'allowed_read_tools':['maps_read','calendar_read'],'responding_assistant':'argus',
          'delivery_presentation':'text_only','route_parameters':{'origin':'Lynn Haven, Florida','destination':'Jordan-Hare Stadium'},
          'calendar_window':{'time_min':'2026-11-07T06:00:00Z','time_max':'2026-11-08T06:00:00Z','timezone':'America/Chicago','expression':'fixture event day'}}
    body={'session_id':'gui','lease':'lease','request_id':'browser_fixture_new','text':FOLLOWUP,'read_plan':plan}
    calls=[]
    monkeypatch.setattr(argus_route,'try_argus_pa_core',lambda *a,**kw:calls.append((a,kw)) or {'ok':True,'spoken_text':'Verified fixture','map_view_model':{'available':True}})
    def callback(request):
        assert request['ptt_owned_tts'] is False
        assert not runtime.owns_conversation_request(session,request)
        result=native_gpt_entry.run_composer_gpt_primary_gate(session,request['message'],request_id=request['request_id'],body=request,
            system_context='',voice_personality='argus',request_fast_voice_reply=lambda *a,**kw:pytest.fail('second planner'),record_pending_gpt_handoff=lambda *a,**kw:pytest.fail('second planner'))
        assert result['status']=='handled_completed'
        return result
    def respond(handler,data,**kwargs):return {'http_status':kwargs.get('status',200),**data}
    first=biggy_realtime.handoff(None,session,body,state_dir=tmp_path,callback=callback,respond=respond)
    assert first.get('status')=='handled_completed' and len(calls)==1,first
    assert calls[0][0][0]==FOLLOWUP
    duplicate=biggy_realtime.handoff(None,session,body,state_dir=tmp_path,callback=callback,respond=respond)
    assert duplicate['http_status']==409 and duplicate['auto_resend'] is False and len(calls)==1


def test_tool_only_transfer_is_not_interrupted_speech():
    v=voice();owner,session=owner_fixture(v)
    receipt={'lease':'lease','turn_id':'turn','text':'','heard':'','state':'transferred',
        'provider_response_status':'completed','provider_output_types':['function_call'],
        'provider_tool_handoff':'handoff_to_pa_core'}
    owner.action('finish',session,receipt)
    row=session.messages[0]
    assert row['biggy_realtime']['state']=='transferred'
    assert 'Playback interrupted' not in row['content']
    assert 'execution is not yet confirmed' in row['content']
    assert v.inference_assistant_content(row)==''
    v=voice();owner,session=owner_fixture(v)
    with pytest.raises(v.Refused):owner.action('finish',session,{**receipt,'provider_output_types':['message']})


def test_invalid_plan_refusal_is_conclusive_only_without_existing_reservation(monkeypatch,tmp_path,caplog):
    import hashlib,json
    from api import biggy_realtime as v
    from api import biggy_sync_progress
    owner=v.ConversationOwner(clock=lambda:1)
    owner.lease={'sid':'gui','token':'secret-lease','expires':100,'turn':None,'transport':'browser'}
    monkeypatch.setattr(v,'OWNER',owner)
    session=SimpleNamespace(session_id='gui',profile='biggy',messages=[])
    body={'session_id':'gui','lease':'secret-lease','request_id':'rejected_fixture','text':'Map next game','read_plan':{}}
    callback=lambda request:pytest.fail('Rejected work executed')
    respond=lambda handler,data,**kw:{'http_status':kw.get('status',200),**data}
    result=v.handoff(None,session,body,state_dir=tmp_path,callback=callback,respond=respond)
    assert result['http_status']==409 and result['request_state']=='not_admitted'
    assert result['request_id']==body['request_id'] and not owner.native_pending
    assert 'secret-lease' not in caplog.text and 'Map next game' not in caplog.text
    root=tmp_path/'biggy-realtime-handoffs';root.mkdir(exist_ok=True)
    path=root/(hashlib.sha256(b'gui:rejected_fixture').hexdigest()+'.json');path.write_text('{}')
    existing=v.handoff(None,session,body,state_dir=tmp_path,callback=callback,respond=respond)
    assert existing['request_state']=='check_retained' and path.read_text()=='{}'
