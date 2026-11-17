import importlib.util
from pathlib import Path
import queue
import sys
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]

from api import deepseek_harness as h

@pytest.fixture
def setup(monkeypatch):
 from api import config as c,models,run_journal,turn_journal,routes
 maps=['STREAMS','CANCEL_FLAGS','AGENT_INSTANCES','STREAM_PARTIAL_TEXT','STREAM_REASONING_TEXT','STREAM_LIVE_TOOL_CALLS','STREAM_LAST_EVENT_ID']
 for name in maps:monkeypatch.setattr(c,name,{})
 for name in ['register_active_run','unregister_active_run','unregister_stream_owner']:
  monkeypatch.setattr(c,name,lambda *a,**kw:None)
 monkeypatch.setattr(turn_journal,'append_turn_journal_event_for_stream',lambda *a,**kw:None)
 monkeypatch.setattr(run_journal,'RunJournalWriter',lambda *a:SimpleNamespace(append_sse_event=lambda *a:{}))
 s=SimpleNamespace(profile='biggy',session_id='visible-session',harness_session_id=None,active_stream_id='stream-one',
                   messages=[],tool_calls=[],input_tokens=0,output_tokens=0,pending_started_at=100,
                   save=lambda **kw:None,compact=lambda:{'session_id':'visible-session','agent_runtime':'deepseek-harness'})
 monkeypatch.setattr(models,'get_session',lambda *a,**kw:s)
 monkeypatch.setattr(h,'inherited_settings',lambda *a:{'model':'owner-model','base_url':'http://127.0.0.1:1234/v1','context':64000,'reasoning':'medium'})
 monkeypatch.setattr(routes,'_checkpoint_user_message_for_eager_session_save',lambda session,prompt,*a:session.messages.append({'role':'user','content':prompt}))
 calls=[]
 class Client:
  def __init__(self,*a,**kw):self.notify=kw['on_notification']
  def request(self,method,params=None):
   calls.append((method,params))
   if method=='session/wait':
    def event(kind,data):self.notify({'method':'session.event','params':{'sessionId':s.harness_session_id,'event':{'type':kind,'data':data}}})
    self.notify({'method':'biggy.assistant-stream','params':{'sessionId':s.harness_session_id,'frame':{'type':'chunk','chunk':{'type':'text-delta','text':'live prefix'}}}})
    event('tool/call',{'name':'read','arguments':'{"path":"approved.txt"}','callId':'tool-one'})
    event('tool/result',{'message':{'toolCallId':'tool-one','content':[{'type':'text','text':'verified contents'}]}})
    event('assistant/message',{'message':{'content':[{'type':'text','text':'live prefix'}]},'usage':{'inputTokens':8,'outputTokens':2}})
    event('turn/end',{'reason':{'kind':'completed'}})
   return {}
  def shutdown(self):calls.append(('shutdown',None))
  def close(self):calls.append(('close',None))
 monkeypatch.setattr(h,'HarnessProcess',Client)
 return c,s,calls

def test_live_tokens_tools_and_final_writeback_use_existing_stream(setup):
 c,s,calls=setup;q=c.STREAMS['stream-one']=queue.Queue()
 h.run_stream(s.session_id,'approved prompt','owner-model',str(ROOT),'stream-one')
 frames=[]
 while not q.empty():frames.append(q.get())
 assert [f[0] for f in frames]==['token','tool','tool_complete','done']
 assert frames[0][1]['text']=='live prefix'
 assert s.messages==[{'role':'user','content':'approved prompt'},s.messages[1]]
 assert s.messages[1]['content']=='live prefix'
 assert s.tool_calls[0]['done'] and s.tool_calls[0]['result']=='verified contents'
 assert s.active_stream_id is None and s.pending_user_message is None
 assert not c.STREAMS and not c.CANCEL_FLAGS and not c.AGENT_INSTANCES
 native=s.harness_session_id
 c.STREAMS['stream-two']=queue.Queue();s.active_stream_id='stream-two'
 h.run_stream(s.session_id,'second prompt','owner-model',str(ROOT),'stream-two')
 assert ('session/resume',{'sessionId':native}) in calls
 assert s.harness_session_id==native
 assert len([x for x in calls if x[0]=='session/prompt'])==2


def test_failed_resume_never_replaces_native_identity(setup,monkeypatch):
 c,s,calls=setup;s.harness_session_id='exact-existing-native';q=c.STREAMS['stream-one']=queue.Queue()
 class Missing:
  def __init__(self,*a,**kw):pass
  def request(self,method,params):
   calls.append((method,params))
   if method=='session/resume':raise RuntimeError('exact native session missing')
  def close(self):pass
 monkeypatch.setattr(h,'HarnessProcess',Missing)
 h.run_stream(s.session_id,'must not replay','owner-model',str(ROOT),'stream-one')
 assert s.harness_session_id=='exact-existing-native'
 assert not any(method=='session/prompt' for method,_ in calls)
 assert q.get()[0]=='apperror'
 assert not c.STREAMS


def test_selected_runtime_reaches_existing_stream_start(setup,monkeypatch):
 from api import routes as r
 c,s,calls=setup;s.model='owner-model';s.model_provider='lmstudio';s.workspace=str(ROOT)
 monkeypatch.setattr(r,'_resolve_chat_workspace_with_recovery',lambda session,workspace:workspace or session.workspace)
 monkeypatch.setattr(r,'_read_profile_model_config',lambda *a:('lmstudio','owner-model',{}))
 monkeypatch.setattr(r,'_resolve_compatible_session_model_state',lambda model,provider,**kw:(model,provider,False))
 monkeypatch.setattr(r,'_start_chat_stream_for_session',lambda session,**kw:calls.append(('stream-start',kw)) or {'stream_id':'exact-stream'})
 monkeypatch.setattr(r,'j',lambda handler,payload,status=200:(status,payload))
 result=h.start_from_request(object(),s,{},'owner prompt',[])
 assert result==(200,{'stream_id':'exact-stream'})
 args=calls[-1][1]
 assert args['model']=='owner-model' and args['model_provider']=='lmstudio'
 assert args['msg']=='owner prompt' and args['external_runtime_owned'] is False


def test_cancel_has_durable_terminal_without_success_writeback(setup,monkeypatch):
 from api import run_journal
 c,s,calls=setup;q=c.STREAMS['stream-one']=queue.Queue();events=[]
 monkeypatch.setattr(run_journal,'RunJournalWriter',lambda *a:SimpleNamespace(append_sse_event=lambda name,payload:events.append((name,payload)) or {}))
 class Cancelled:
  def __init__(self,*a,**kw):pass
  def request(self,method,params):
   if method=='session/wait':
    c.CANCEL_FLAGS['stream-one'].set();s.active_stream_id=None
    raise RuntimeError('Owned process interrupted')
   return {}
  def close(self):pass
 monkeypatch.setattr(h,'HarnessProcess',Cancelled)
 h.run_stream(s.session_id,'cancel this','owner-model',str(ROOT),'stream-one')
 assert [name for name,_ in events]==['cancel']
 assert s.messages==[] and not c.STREAMS and not c.AGENT_INSTANCES


def test_managed_source_routes_keep_their_existing_authorization_owner():
    selected=SimpleNamespace(agent_runtime='deepseek-harness')
    assert h.owns_conversation_request(selected, {'message':'ordinary turn'})
    assert not h.owns_conversation_request(selected, {'workspace_discussion':{}})
    assert not h.owns_conversation_request(selected, {'original_directory_recovery':{}})
    assert not h.owns_conversation_request(SimpleNamespace(agent_runtime='hermes'), {})

from api.models import Session


def test_runtime_defaults_to_hermes():
    session=Session(session_id='harness-default-test')
    assert session.compact()['agent_runtime']=='hermes'


def test_runtime_and_native_identity_survive_reload(tmp_path,monkeypatch):
    import api.models as models
    monkeypatch.setattr(models,'SESSION_DIR',tmp_path)
    session=Session(session_id='harness-contract-test',agent_runtime='deepseek-harness',harness_session_id='native-exact-id',
                    harness_effective_settings={'model':'owner-model','context':64000,'reasoning':'medium'})
    session.save(skip_index=True)
    restored=Session.load(session.session_id)
    assert restored.agent_runtime=='deepseek-harness'
    assert restored.harness_session_id=='native-exact-id'
    assert restored.compact()['harness_effective_settings']==session.harness_effective_settings
    assert restored.messages==[]
