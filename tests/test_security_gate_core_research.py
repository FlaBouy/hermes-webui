import subprocess
import uuid
from pathlib import Path
import pytest
from api.security_gate.approval_store import Denied
from tests.test_security_gate_public_search import public as public,approve,send
from tests.test_security_gate_local_runtime import local_gate as local_gate,ORIGIN


def test_core_proposal_never_sends_and_can_only_reuse_actual_completed_receipt(public):
    e=public;e.runtime._public_search=e.search;broker=e.runtime.core_research();query='Public news for alice@example.invalid'
    held=broker.read(query);assert not e.sent and held['gate']['status']=='owner_review_required'
    pending=broker.pending();assert pending[0]['query']=='Public news for [PRIVATE_0]'
    assert b'alice@example.invalid' not in broker.store.path.read_bytes()
    proposal=pending[0]['id'];candidate=broker.adopt(e.cookie,e.csrf,ORIGIN,proposal,uuid.uuid4().hex)
    assert not e.sent and broker.read(query)['gate']['status']=='owner_review_required'
    approve(e,candidate);assert broker.read(query)['success'] is False and not e.sent
    send(e,candidate);result=broker.read(query)
    assert result['success'] and result['data']['web'][0]['description']=='Public snippet'
    assert result['gate']['external_request_made_by_core'] is False and e.sent==[candidate['query']]
    again=broker.read(query);assert again['success'] and len(e.sent)==1
    assert broker.read('Different question')['success'] is False and len(e.sent)==1


def test_core_cannot_approve_or_adopt_without_owner_session(public):
    e=public;e.runtime._public_search=e.search;broker=e.runtime.core_research();p=broker.read('Public science question')['gate']['proposal_id']
    with pytest.raises(Denied):broker.adopt('',None,ORIGIN,p,uuid.uuid4().hex)
    assert not e.sent


def test_protected_core_question_is_held_without_proposal_or_connector(public):
    e=public;broker=e.runtime.core_research()
    with pytest.raises(Denied):broker.read('PLC program for internal plant 10.0.0.1')
    assert not broker.pending() and not e.sent


def test_core_receipt_reuse_expires_and_context_change_refuses(public):
    e=public;e.runtime._public_search=e.search;broker=e.runtime.core_research();query='Public science question';p=broker.read(query)['gate']['proposal_id']
    candidate=broker.adopt(e.cookie,e.csrf,ORIGIN,p,uuid.uuid4().hex);approve(e,candidate);send(e,candidate)
    now=e.search.store.clock();e.search.store.clock=lambda:now+601
    assert not broker.read(query)['success'] and len(e.sent)==1
    e.generation[0]+=1
    with pytest.raises(Denied):broker.adopt(e.cookie,e.csrf,ORIGIN,p,uuid.uuid4().hex)


def test_core_workflow_patch_preserves_graph_and_replaces_only_exact_research_nodes():
    from api.security_gate.core_workflow_patch import patch,NAMES,TARGET
    bridge={'name':'Load Durable Context','parameters':{'headerParameters':{'parameters':[{'name':'Authorization','value':'synthetic-only-no-real-token'}]}}}
    nodes=[bridge]+[{'name':name,'type':'n8n-nodes-base.httpRequest','parameters':{'url':'https://api.firecrawl.dev/v2/search','jsonBody':'={{ JSON.stringify({query: '+query+',limit:5}) }}'},'credentials':{'httpHeaderAuth':{'id':'synthetic'}}} for name,query in NAMES.items()]
    original={'nodes':nodes,'connections':{'synthetic':['preserved']},'version':'synthetic'};result=patch(original)
    assert result['connections']==original['connections'] and len(result['nodes'])==len(nodes) and result['nodes'][0]==bridge
    assert all(n['parameters']['url']==TARGET and not n.get('credentials') and n['retryOnFail'] is False for n in result['nodes'][1:])
    original['nodes'][1]['parameters']['url']='https://other.invalid'
    with pytest.raises(Denied):patch(original)


def test_node_core_egress_blocks_providers_raw_sockets_and_native_child_relays():
    guard=Path(__file__).resolve().parents[1]/'api/security_gate/core_egress.cjs'
    script="""const g=require(process.argv[1]);const assert=require('node:assert');
    for(const host of ['api.firecrawl.dev','api.openai.com','api.anthropic.com','evil.invalid'])assert(!g.socketAllowed(host,443));
    assert(g.socketAllowed('postgres',5432));assert(g.socketAllowed('host.docker.internal',1234));
    assert(g.permitted(new URL('http://host.docker.internal:8790/api/jarvis-ii/pa-calendar'),'POST'));
    assert(!g.permitted(new URL('http://host.docker.internal:8790/api/tts'),'POST'));
    assert(!g.permitted(new URL('http://host.docker.internal:8790/api/jarvis-ii/pa-travel'),'POST'));
    assert(!g.permitted(new URL('https://gmail.googleapis.com/gmail/v1/users/me/messages/send'),'POST'));
    assert(g.permitted(new URL('https://gmail.googleapis.com/gmail/v1/users/me/messages'),'GET'));
    let blocked=0;for(const f of [()=>require('https').request('https://api.openai.com/v1/responses',{method:'POST'}),()=>require('net').connect(443,'api.firecrawl.dev'),()=>require('child_process').spawn('curl',['https://example.invalid'])]){try{f()}catch(e){assert(e.code==='BIGGY_PRIVACY_GATE_HELD');blocked++;}}assert(blocked===3);console.log('bounded-core-egress-ok');"""
    p=subprocess.run(['node','-e',script,str(guard)],capture_output=True,text=True,timeout=5)
    assert p.returncode==0 and p.stdout.strip()=='bounded-core-egress-ok',p.stderr
