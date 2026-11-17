from types import SimpleNamespace
import pytest
from api import biggy_realtime as voice, realtime_tool_handoff as fast
MODEL={'schema':'argus.map_view_model.v1','emitted_by':'A.R.G.U.S. PA Tool','available':True}

def test_saved_actor_binding_conflict_selects_configured_argus_not_client_id(monkeypatch):
 from api import argus_route
 monkeypatch.setattr(argus_route,'argus_voice_id',lambda:'configured-alistar-fixture')
 row={'delivery_state':'completed','voice_personality':'biggy','tts_voice_profile':'argus_alistar','tts_voice_id':'untrusted-input-id','map_view_model':MODEL}
 assert voice.result_voice_id(row)=='configured-alistar-fixture'
 assert voice.result_speaker(row)=='argus'
 assert voice.result_voice_id({'voice_personality':'biggy'})==voice.AUSTIN
 assert voice.result_voice_id({**row,'map_view_model':{**MODEL,'emitted_by':'unverified'}})==voice.AUSTIN
 assert voice.result_voice_id({**row,'delivery_state':'delivery_uncertain'})==voice.AUSTIN

def test_verified_maps_keep_biggy_owner_and_existing_alistar_speech(monkeypatch,tmp_path):
 from api import config,governed_presentation,argus_route
 monkeypatch.setattr(config,'STATE_DIR',tmp_path);monkeypatch.setattr(voice,'is_handoff',lambda *a:True)
 monkeypatch.setattr(governed_presentation,'session_native_planning',lambda *a:None)
 monkeypatch.setattr(argus_route,'argus_voice_id',lambda:'configured-alistar-fixture')
 owner=voice.ConversationOwner(clock=lambda:1);owner.handoff_origins[('s','r')]={'read_plan':{'allowed_read_tools':['maps_read'],'responding_assistant':'biggy'}};monkeypatch.setattr(voice,'OWNER',owner)
 monkeypatch.setattr(argus_route,'try_argus_pa_core',lambda *a,**k:{'ok':True,'spoken_text':'Verified fixture','map_view_model':MODEL})
 result=fast.try_turn(SimpleNamespace(profile='biggy',session_id='s',messages=[]),'Owner route','r')['routed']
 assert result['assistant_identity']=='biggy'
 assert result['capability_owners']=={'pa':'biggy'}
 assert result['voice_personality']=='argus'
 assert voice.result_voice_id(result)=='configured-alistar-fixture'

@pytest.mark.parametrize('state,mode,allowed',[('completed','audio',True),('muted','displayed',True),('muted','audio',False),('unknown','audio',True),('interrupted','audio',True)])
def test_result_finish_receipt_is_correlated_and_releases_only_its_owner(state,mode,allowed):
 owner=voice.ConversationOwner(clock=lambda:1);owner.lease={'sid':'s','token':'lease','expires':100,'turn':None,'handoff':'r','delivery_mode':mode,'transport':'browser'};owner.handoffs.add(('s','r'))
 row={'role':'assistant','tts_owner':'api_realtime_austin','voice_timing':{'request_id':'r'},'delivery_state':'completed'}
 session=SimpleNamespace(session_id='s',messages=[row],save=lambda:None);body={'lease':'lease','request_id':'r','state':state}
 if not allowed:
  with pytest.raises(voice.Refused):owner.action('result-finish',session,body)
  assert owner.lease is not None
 else:
  assert owner.action('result-finish',session,body)=={'ok':True,'session_id':'s','request_id':'r','state':state}
  assert owner.lease is None and ('s','r') not in owner.handoffs

def test_foreign_result_cannot_release_current_owner():
 owner=voice.ConversationOwner(clock=lambda:1);owner.lease={'sid':'s','token':'lease','expires':100,'turn':None,'handoff':'r','transport':'browser'}
 session=SimpleNamespace(session_id='s',messages=[],save=lambda:None)
 with pytest.raises(voice.Refused):owner.action('result-finish',session,{'lease':'lease','request_id':'foreign','state':'completed'})
 assert owner.lease['handoff']=='r'


def test_actual_result_speech_handler_selects_alistar_and_reports_identity_once(monkeypatch):
 import io,json
 from urllib.parse import urlparse
 from api import argus_route
 from api.security_gate import outbound
 monkeypatch.setattr(argus_route,'argus_voice_id',lambda:'configured-alistar-fixture')
 monkeypatch.setattr(voice,'_private_key',lambda path:'fixture-only-key')
 monkeypatch.setattr(outbound,'enrolled',lambda *a:False)
 owner=voice.ConversationOwner(clock=lambda:1);owner.lease={'sid':'s','token':'lease','expires':100,'turn':None,'handoff':'r','transport':'browser'};owner.handoffs.add(('s','r'));monkeypatch.setattr(voice,'OWNER',owner)
 row={'role':'assistant','tts_owner':'api_realtime_austin','voice_timing':{'request_id':'r'},'delivery_state':'completed','voice_personality':'biggy','tts_voice_profile':'argus_alistar','map_view_model':MODEL,'spoken_text':'Fixture result'}
 session=SimpleNamespace(session_id='s',messages=[row]);requests=[]
 def upstream(request,**kw):requests.append(request);return io.BytesIO(b'fixture-not-real-audio')
 monkeypatch.setattr(voice.urllib.request,'urlopen',upstream)
 headers={};handler=SimpleNamespace(wfile=io.BytesIO(),send_response=lambda code:headers.update(status=code),send_header=lambda k,v:headers.update({k:v}),end_headers=lambda:None)
 respond=lambda handler,data,**kw:{'http_status':kw.get('status',200),**data}
 body={'session_id':'s','lease':'lease','request_id':'r'}
 assert voice.handle_post(handler,urlparse(voice.PREFIX+'result-speech'),body,session=session,respond=respond) is True
 assert headers['X-Biggy-Result-Speaker']=='argus' and headers['status']==200
 assert '/configured-alistar-fixture/' in requests[0].full_url
 assert json.loads(requests[0].data)['model_id']=='eleven_turbo_v2_5'
 assert json.loads(requests[0].data)['voice_settings']['speed']==.90
 duplicate=voice.handle_post(handler,urlparse(voice.PREFIX+'result-speech'),body,session=session,respond=respond)
 assert duplicate['http_status']==409 and len(requests)==1
