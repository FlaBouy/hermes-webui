"""A current governed physical map handoff must not become a new native start."""
import importlib.util
import os
from pathlib import Path
import threading
from types import SimpleNamespace
import pytest

ROOT=Path(os.environ.get('PEDAL_CANDIDATE',Path(__file__).resolve().parents[1]))


def load_runtime():
    spec=importlib.util.spec_from_file_location('api.opencode_pedal_candidate',ROOT/'api/opencode_runtime.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


@pytest.fixture
def current_handoff(monkeypatch,tmp_path):
    from api import biggy_realtime,config
    from api.realtime_tool_plan import validate
    message='Have ARGUS show a route to Test Stadium and check my calendar next week.'
    plan=validate({'read_objective':message,'structured_intent':{'kind':'trip_check','needs_evidence':True,'write_requested':False},'allowed_read_tools':['maps_read','calendar_read'],'delivery_presentation':'text_only','route_parameters':{'origin':'Origin Town','destination':'Test Stadium'},'calendar_window':{'time_min':'2026-11-02T06:00:00Z','time_max':'2026-11-09T06:00:00Z','timezone':'America/Chicago','expression':'fixture next week'},'responding_assistant':'argus'},message)
    owner=SimpleNamespace(lock=threading.RLock(),native_pending={'gui'},handoffs={('gui','pedal_fixture_new')},handoff_origins={('gui','pedal_fixture_new'):{'read_plan':plan,'transport':'physical_pedal'}},lease={'sid':'gui','handoff':'pedal_fixture_new','transport':'physical_pedal'},live=True)
    owner.owns=lambda sid:owner.live and owner.lease.get('sid')==sid
    monkeypatch.setattr(biggy_realtime,'OWNER',owner);monkeypatch.setattr(config,'STATE_DIR',tmp_path)
    session=SimpleNamespace(session_id='gui',profile='biggy',agent_runtime='opencode',messages=[])
    body={'session_id':'gui','request_id':'pedal_fixture_new','message':message,'ptt_owned_tts':True,'voice_transport':'jarvis_physical_pedal'}
    return owner,session,body,plan


@pytest.mark.parametrize('transport',['physical_pedal','browser'])
def test_registered_active_map_handoff_uses_existing_governed_entry_once(current_handoff,monkeypatch,transport):
    from api import native_gpt_entry,argus_route
    owner,session,body,plan=current_handoff;runtime=load_runtime()
    if transport=='browser':
        owner.lease['transport']='browser'
        owner.handoff_origins[('gui',body['request_id'])]['transport']='browser'
        body.pop('voice_transport');body['ptt_owned_tts']=False
        body['message']='Yes, Auburn is Auburn football. And the destination is Jordan Hare.'
        plan['owner_request_verbatim']=body['message']
    assert not runtime.owns_conversation_request(session,body)
    calls=[];model={'available':True,'route':{'distance_m':1000,'duration_min':2,'geometry':{'type':'LineString','coordinates':[[0,0],[1,1]]}}}
    calendar={'coverage':{'complete':True},'event_count':0}
    def core(message,**kwargs):
        calls.append((message,kwargs));return {'ok':True,'spoken_text':'Fixture verified route','map_view_model':model,'calendar_evidence':calendar,'tts_voice_id':'fixture-preserved-voice'}
    monkeypatch.setattr(argus_route,'try_argus_pa_core',core)
    def no_model(*a,**kw):pytest.fail('existing selected read must not create a second model/native planning pass')
    kwargs={'request_id':body['request_id'],'system_context':'','voice_personality':'argus','request_fast_voice_reply':no_model,'record_pending_gpt_handoff':no_model,'body':body}
    result=native_gpt_entry.run_composer_gpt_primary_gate(session,body['message'],**kwargs)
    assert result['status']=='handled_completed' and result['light']['delivery_state']=='completed'
    assert result['light']['map_view_model']==model and result['light']['calendar_evidence']==calendar
    assert result['light']['tts_voice_id']=='fixture-preserved-voice' and result['light']['voice_personality']=='argus'
    assert calls==[(body['message'],{'session_id':'gui','correlation_id':'read-pedal_fixture_new','realtime_read_plan':plan})]
    duplicate=native_gpt_entry.run_composer_gpt_primary_gate(session,body['message'],**kwargs)
    assert duplicate['light']['delivery_state']=='delivery_uncertain' and len(calls)==1


@pytest.mark.parametrize('failure',['ordinary','not_pending','unregistered','expired','lease_request','different_text','no_plan','writes','non_map','browser','flag_only','attachment','profile','workspace_context','native_plan'])
def test_client_flags_or_stale_handoff_do_not_bypass_native_admission(current_handoff,failure,monkeypatch):
    owner,session,body,plan=current_handoff;runtime=load_runtime()
    if failure=='ordinary':body['request_id']='new-ordinary-request'
    elif failure=='not_pending':owner.native_pending.clear()
    elif failure=='unregistered':owner.handoffs.clear()
    elif failure=='expired':owner.live=False
    elif failure=='lease_request':owner.lease['handoff']='old-request'
    elif failure=='different_text':body['message']='Different owner objective'
    elif failure=='no_plan':owner.handoff_origins[('gui','pedal_fixture_new')]['read_plan']=None
    elif failure=='writes':plan['structured_intent']['write_requested']=True
    elif failure=='non_map':plan['allowed_read_tools']=['calendar_read'];plan.pop('route_parameters')
    elif failure=='browser':owner.lease['transport']='browser'
    elif failure=='flag_only':owner.handoff_origins.clear()
    elif failure=='attachment':body['attachments']=[{'path':'fixture'}]
    elif failure=='profile':session.profile='other'
    elif failure=='workspace_context':session.workspace_discussion_turn={}
    elif failure=='native_plan':
        from api import governed_presentation
        monkeypatch.setattr(governed_presentation,'session_native_planning',lambda _: {'fixture':'other current owner'})
    assert runtime.owns_conversation_request(session,body)


def test_uncertain_source_read_never_falls_through_or_dispatches_again(current_handoff,monkeypatch):
    from api import native_gpt_entry,argus_route
    _,session,body,_=current_handoff;runtime=load_runtime();assert not runtime.owns_conversation_request(session,body)
    calls=[]
    def core(*a,**kw):calls.append(kw);raise TimeoutError('fixture uncertain')
    monkeypatch.setattr(argus_route,'try_argus_pa_core',core)
    def no_model(*a,**kw):pytest.fail('uncertain read must not fall through')
    kwargs={'request_id':body['request_id'],'system_context':'','voice_personality':'argus','request_fast_voice_reply':no_model,'record_pending_gpt_handoff':no_model,'body':body}
    first=native_gpt_entry.run_composer_gpt_primary_gate(session,body['message'],**kwargs)
    assert first['light']['delivery_state']=='delivery_uncertain'
    second=native_gpt_entry.run_composer_gpt_primary_gate(session,body['message'],**kwargs)
    assert second['light']['delivery_state']=='delivery_uncertain' and len(calls)==1
