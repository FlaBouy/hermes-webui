import hashlib,json
from api import biggy_gpt as gpt
from api.native_gpt_entry import run_core_admitted_native_call
from tests.test_biggy_gpt_thread_lifecycle import _FakeRpc

class CompleteRpc(_FakeRpc):
    def __init__(self,text,events):super().__init__();self.text=text;self.log=events;self.pending=[]
    def call(self,method,params,seconds=10):
        result=super().call(method,params,seconds)
        if method=='turn/start':
            self.log.append('inference')
            self.pending=[{'method':'item/completed','params':{'threadId':params['threadId'],'turnId':'turn-1','item':{'type':'agentMessage','phase':'final_answer','id':'answer-1','text':self.text}}},{'method':'turn/completed','params':{'threadId':params['threadId'],'turn':{'id':'turn-1','status':'completed'}}}]
        return result
    def read(self,deadline):return self.pending.pop(0)

def invoke(tmp_path,monkeypatch,text):
    monkeypatch.setattr(gpt,'enabled',lambda:True)
    log=[]
    def admit(p):
        log.append('admission')
        return {'request_id':p['request_id'],'scope_hash':p['scope_hash'],'input_hash':p['input_hash'],'status':'accepted','native_rpc_allowed':True,'core_execution_id':'execution','correlation_id':'correlation'}
    result=gpt.request_gpt_reply([{'role':'user','content':'current question'}],request_id='test-request',state_dir=tmp_path,rpc_factory=lambda:CompleteRpc(text,log),conversation_scope='biggy:test-session',expect_governed_plan=True,require_native_governed_plan=True,core_admission=admit,conversation_first=True)
    return result,log

def test_conversation_does_not_call_core(tmp_path,monkeypatch):
    result,log=invoke(tmp_path,monkeypatch,'We can discuss your trip preferences.')
    assert result['delivery_state']=='completed',result
    assert result['conversation_direct'] is True
    assert log==['inference']
    assert 'core_admission_receipt' not in result

def test_tools_still_require_core_after_native_plan(tmp_path,monkeypatch):
    plan={'read_objective':'List calendar entries read-only','structured_intent':{'kind':'calendar_daily_agenda','needs_evidence':True,'write_requested':False},'allowed_read_tools':['calendar_read'],'calendar_window':{'time_min':'2026-10-17T00:00:00-05:00','time_max':'2026-10-18T00:00:00-05:00','timezone':'America/Chicago','expression':'today'}}
    result,log=invoke(tmp_path,monkeypatch,json.dumps(plan)+'\nAGENT_TURN')
    assert result['delivery_state']=='completed',result
    assert not result.get('conversation_direct')
    assert log==['inference','admission']
    assert result['core_admission_receipt']['core_execution_id']=='execution'

def test_invalid_handoff_is_not_conversation(tmp_path,monkeypatch):
    result,log=invoke(tmp_path,monkeypatch,'AGENT_TURN')
    assert result['delivery_state']!='completed'
    assert log==['inference']

def test_direct_conversation_skips_disposition_but_not_native_validation():
    calls=[]
    def native(messages,admit):return {'delivery_state':'completed','conversation_direct':True,'reply':'hello'}
    def forbidden(*args):calls.append('forbidden');raise AssertionError('Core invoked')
    result=run_core_admitted_native_call([{'role':'user','content':'hello'}],request_id='r',conversation_scope='biggy:s',module_context=None,native_call=native,admission=forbidden,disposition=forbidden,native_output=lambda *a:{'decision_kind':'conversation'},journal_owned_admission=True,conversation_first=True)
    assert result['reply']=='hello' and calls==[]

def test_full_tool_path_keeps_bound_admission_and_disposition(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from api.biggy_gpt_governed_bridge import native_output_for_core_disposition
    monkeypatch.setattr(gpt,'enabled',lambda:True)
    events=[];scope='biggy:session';rid='bound-read'
    plan={'read_objective':'List calendar entries read-only','structured_intent':{'kind':'calendar_daily_agenda','needs_evidence':True,'write_requested':False},'allowed_read_tools':['calendar_read'],'calendar_window':{'time_min':'2026-10-17T00:00:00-05:00','time_max':'2026-10-18T00:00:00-05:00','timezone':'America/Chicago','expression':'today'}}
    def admit(binding):
        events.append('admission')
        return {**binding,'scope_hash':binding['conversation_scope_hash'],'phase':'admission','status':'accepted','permitted':True,'native_rpc_allowed':True,'operation_id':'operation','core_execution_id':'execution','correlation_id':'correlation'}
    def native(messages,admission):
        return gpt.request_gpt_reply(messages,request_id=rid,state_dir=tmp_path,rpc_factory=lambda:CompleteRpc(json.dumps(plan)+'\nAGENT_TURN',events),conversation_scope=scope,expect_governed_plan=True,require_native_governed_plan=True,core_admission=admission,conversation_first=True)
    def output(primary,binding):
        return native_output_for_core_disposition(SimpleNamespace(session_id='session',profile='biggy'),native_result=primary,request_id=rid,conversation_scope=scope,expected_input_hash=binding['input_hash'],state_dir=tmp_path,module_context=None)
    def disposition(binding,accepted,result):
        events.append('disposition')
        return {**accepted,'phase':'disposition','decision_kind':result['decision_kind']}
    def execute(*args):events.append('tools');return {'ok':True}
    result=run_core_admitted_native_call([{'role':'user','content':'Read my calendar'}],request_id=rid,conversation_scope=scope,module_context=None,native_call=native,admission=admit,disposition=disposition,native_output=output,journal_owned_admission=True,conversation_first=True,finish_read=execute)
    assert result=={'ok':True}
    assert events==['inference','admission','disposition','tools']
