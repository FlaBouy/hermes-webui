import io
import json
import pytest
from api.security_gate import local_reply
from api.security_gate.approval_store import Denied
from tests.test_security_gate_outbound import enrolled as enrolled

class Reply(io.BytesIO):
    status=200
    def geturl(self):return local_reply.URL

def reply(kind='answer',text='Private answer',**change):
    value={'model':local_reply.MODEL,'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'kind':kind,'reply':text})}}]};value.update(change);return Reply(json.dumps(value).encode())

def test_local_route_uses_fixed_loaded_model_without_proxy_tools_or_history_loss():
    calls=[];messages=[{'role':'user','content':'My private address is 10.0.0.1'},{'role':'assistant','content':'Local context'},{'role':'user','content':'What did I say?'}]
    def opener(req,timeout):
        payload=json.loads(req.data);calls.append(payload)
        assert req.full_url==local_reply.URL and timeout==45 and 'tools' not in payload
        assert json.loads(payload['messages'][1]['content'])==messages
        return reply(text='You gave a private address.')
    result=local_reply.answer(messages,lane='native',opener=opener)
    assert result['ok'] and result['external_export'] is False and result['backend']=='local_privacy_route'
    assert result['gate_route']['execution']=='local' and result['gate_route']['source_or_action_performed'] is False
    assert len(calls)==1 and '10.0.0.1' not in json.dumps(result)

@pytest.mark.parametrize('change',[{'model':'another-model'},{'choices':[{'finish_reason':'length','message':{'content':'{}'}}]},{'choices':[{'finish_reason':'stop','message':{'tool_calls':[{}],'content':'{}'}}]}])
def test_malformed_or_incomplete_local_reply_never_opens_fallback(change):
    with pytest.raises(Denied):local_reply.answer([{'role':'user','content':'private'}],lane='core',opener=lambda *a,**kw:reply(**change))

@pytest.mark.parametrize('messages',[[{'role':'user','content':'a'*(local_reply.MAX_INPUT_BYTES+1)}],[{'role':'user','content':[{'type':'image'}]}],[]])
def test_no_silent_private_context_truncation(messages):
    calls=[]
    with pytest.raises(Denied):local_reply.answer(messages,lane='native',opener=lambda *a,**kw:calls.append('sent'))
    assert not calls

def test_source_and_action_answers_are_not_execution_receipts():
    for kind in ['needs_source','needs_action']:
        result=local_reply.answer([{'role':'user','content':'Move my meeting'}],lane='core',opener=lambda *a,kind=kind,**kw:reply(kind=kind,text='This needs a confirmed calendar action.'))
        assert result['gate_route']['kind']==kind and not result['gate_route']['source_or_action_performed']

def test_failed_local_inference_stays_terminal_not_provider_fallback(enrolled,monkeypatch):
    monkeypatch.setattr(local_reply,'answer',lambda *a,**kw:(_ for _ in ()).throw(Denied('Local model busy; external transmission held')))
    result=local_reply.route([{'role':'user','content':'private'}],lane='native',request_id='fixture')
    assert result['error']=='privacy_gate_held' and result['external_export'] is False
    assert result.get('delivery_state')!='provider_unavailable'

def test_native_entry_uses_local_route_without_core_or_rpc(enrolled,monkeypatch):
    from api import biggy_gpt
    from api.security_gate import http
    from types import SimpleNamespace
    monkeypatch.setattr(http,'runtime',lambda:SimpleNamespace(context=lambda:{},route_audit=SimpleNamespace(start=lambda *a:'fixture',event=lambda *a,**kw:None),monitor=SimpleNamespace(emit=lambda *a,**kw:None),token='fixture'))
    calls=[];monkeypatch.setattr(biggy_gpt,'enabled',lambda:True)
    monkeypatch.setattr(local_reply,'answer',lambda messages,**kw:calls.append('local') or {'reply':'private local answer','backend':'local_privacy_route','gate_route':{'kind':'answer'}})
    result=biggy_gpt.request_gpt_reply([{'role':'user','content':'private'}],rpc_factory=lambda:calls.append('RPC'),core_admission=lambda *a:calls.append('Core'))
    assert calls==['local'] and result['backend']=='local_privacy_route'

@pytest.mark.parametrize('text,reason',[
 ('Authorization: Bearer SYNTHETIC_ONLY_TOKEN_123456789','credentials'),
 ('api_key=synthetic-only-not-real','credentials'),
 ('RSLogix internal ladder details','engineering'),
 ('XIC Pump_Run','engineering'),
 ('bank account number: 000000000','financial_record'),
 ('machine.private.internal','internal_hostname'),
 ('smb://machine/share','internal_hostname'),
 ('classification: confidential','private_source'),
 ('Address 192.168.2.4','private_routing'),
 ('Address ::1','private_routing')])
def test_protected_non_pii_material_cannot_be_sent_even_with_public_label(text,reason):
    from api.security_gate.classification import local_only_reasons
    from api.security_gate.policy import Gate,Denied as PolicyDenied
    assert reason in local_only_reasons(text)
    with pytest.raises(PolicyDenied):Gate().prepare(text,[],scope='public',destination='synthetic-local-sink')

def test_public_facts_are_not_confidentiality_authority():
    from api.security_gate.classification import local_only_reasons
    assert local_only_reasons('How does a rainbow form?')==[]

@pytest.mark.parametrize('flag',['expect_governed_plan','require_native_governed_plan'])
def test_governed_native_request_is_not_replaced_by_an_ordinary_answer(enrolled,monkeypatch,flag):
    from api import biggy_gpt
    monkeypatch.setattr(biggy_gpt,'enabled',lambda:True)
    calls=[];monkeypatch.setattr(local_reply,'route',lambda *a,**kw:calls.append('local'))
    result=biggy_gpt.request_gpt_reply([{'role':'user','content':'source read'}],**{flag:True})
    assert result['error']=='privacy_gate_held' and not calls


def test_private_tts_relay_is_held_before_provider_credentials_or_dispatch(enrolled,monkeypatch):
    from api import routes,auth,helpers
    from types import SimpleNamespace
    sent=[]
    monkeypatch.setattr(routes,'read_body',lambda h:{'text':'Synthetic private phrase','engine':'elevenlabs'})
    monkeypatch.setattr(auth,'is_auth_enabled',lambda:False)
    monkeypatch.setattr(helpers,'j',lambda h,data,**kw:sent.append((data,kw)))
    routes._handle_tts(SimpleNamespace(command='POST'),None)
    assert len(sent)==1 and sent[0][0]['error']=='privacy_gate_held' and sent[0][1]['status']==403


def test_private_speak_does_not_start_a_thread_or_contact_cloud_relay(enrolled,monkeypatch):
    from api import argus_route
    result=argus_route._queue_smedley_speak('Synthetic private phrase',voice_id='fixture',voice_name='fixture',role='final')
    assert result['queued'] is False and result['reason']=='privacy_gate_held'
