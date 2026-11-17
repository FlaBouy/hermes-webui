from types import SimpleNamespace
from api import realtime_tool_handoff as fast

def plan():
 return {'read_objective':'Check my inbox','structured_intent':{'kind':'inbox_review','needs_evidence':True,'write_requested':False},'allowed_read_tools':['mail_read'],'responding_assistant':'biggy'}

def setup(monkeypatch,tmp_path):
 import api.config
 monkeypatch.setattr(api.config,"STATE_DIR",tmp_path)
 import api.biggy_realtime,api.governed_presentation,api.argus_route
 monkeypatch.setattr(api.biggy_realtime,'is_handoff',lambda *a:True)
 monkeypatch.setattr(api.governed_presentation,'session_native_planning',lambda *a:None)
 api.biggy_realtime.OWNER.handoff_origins[('s','r')]={'read_plan':plan()}
 return api.argus_route

def test_requires_actual_reserved_handoff(monkeypatch):
 import api.biggy_realtime
 monkeypatch.setattr(api.biggy_realtime,'is_handoff',lambda *a:False)
 # No classifier exists; unreserved requests cannot execute tools.
 assert fast.try_turn(SimpleNamespace(profile='biggy',session_id='s'),'question','r') is None

def test_model_selected_read_and_no_native_planning(monkeypatch,tmp_path):
 route=setup(monkeypatch,tmp_path);calls=[]
 def run(*a,**k):calls.append(k);return {'ok':True,'spoken_text':'Verified public answer','citations':[{'url':'https://example.com'}]}
 monkeypatch.setattr(route,'try_argus_pa_core',run)
 r=fast.try_turn(SimpleNamespace(profile='biggy',session_id='s',messages=[]),'public question','r')
 assert r['status']=='completed' and r['routed']['voice_personality']=='biggy'
 assert calls==[{'session_id':'s','correlation_id':'read-r','realtime_read_plan':plan()}]
 assert fast.try_turn(SimpleNamespace(profile='biggy',session_id='s',messages=[]),'public question','r')['status']=='routing_error'
 assert len(calls)==1

def test_uncertain_dispatch_never_falls_through(monkeypatch,tmp_path):
 route=setup(monkeypatch,tmp_path)
 def fail(*a,**k):raise TimeoutError()
 monkeypatch.setattr(route,'try_argus_pa_core',fail)
 assert fast.try_turn(SimpleNamespace(profile='biggy',session_id='s',messages=[]),'public question','r')['status']=='routing_error'

def test_missing_model_plan_cannot_execute(monkeypatch,tmp_path):
 route=setup(monkeypatch,tmp_path)
 import api.biggy_realtime
 api.biggy_realtime.OWNER.handoff_origins[('s','r')]={}
 monkeypatch.setattr(route,'try_argus_pa_core',lambda *a,**k:(_ for _ in ()).throw(AssertionError('private dispatched')))
 assert fast.try_turn(SimpleNamespace(profile='biggy',session_id='s',messages=[]),'my mail','r') is None

def test_sync_and_async_entries_use_same_public_path(monkeypatch):
 from api import native_gpt_entry as entry
 monkeypatch.setattr(fast,'try_turn',lambda *a:{'status':'completed','routed':{'reply':'public answer','delivery_state':'completed'}})
 def native(*a,**k):raise AssertionError('second native planning invoked')
 session=SimpleNamespace(profile='biggy',session_id='s',messages=[])
 kw={'request_id':'r','system_context':'','voice_personality':'biggy','request_fast_voice_reply':native,'record_pending_gpt_handoff':native}
 assert entry.run_composer_gpt_primary_gate(session,'question',**kw)['status']=='handled_completed'
 assert entry.execute_sync_composer_gpt_primary_turn(session,'question',None,**kw)['status']=='completed'
