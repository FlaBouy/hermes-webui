import asyncio
from types import SimpleNamespace
import pytest
from api.security_gate import secure_clients
from api.security_gate.approval_store import Denied
from tests.test_security_gate_outbound import enrolled as enrolled

def test_secure_sdk_disables_proxy_redirects_and_checks_actual_destination(monkeypatch):
    import httpx,sys
    openai=SimpleNamespace(OpenAI=None)
    monkeypatch.setitem(sys.modules,"openai",openai)
    observed={}
    def Client(**kw):observed.update(kw);return SimpleNamespace()
    monkeypatch.setattr(httpx,'Client',Client);monkeypatch.setattr(openai,'OpenAI',lambda **kw:kw)
    result=secure_clients.client();assert result['api_key']=='local-only' and result['max_retries']==0
    assert observed['trust_env'] is False and observed['follow_redirects'] is False
    hook=observed['event_hooks']['request'][0]
    hook(SimpleNamespace(url=httpx.URL('http://127.0.0.1:1234/v1/chat/completions')))
    for url in ['https://example.invalid/v1/chat/completions','http://127.0.0.1:1234/v1/embeddings','http://localhost:1234/v1/chat/completions','http://127.0.0.1:1234/v1/chat/completions?q=private']:
        with pytest.raises(Denied):hook(SimpleNamespace(url=httpx.URL(url)))

def test_primary_and_auxiliary_use_only_owned_local_clients(enrolled,monkeypatch):
    remote=[];local=[]
    runtime=SimpleNamespace(create_openai_client=lambda *a,**kw:remote.append('primary'))
    async def old_async(*a,**kw):remote.append('aux-async')
    aux=SimpleNamespace(call_llm=lambda *a,**kw:remote.append('aux'),async_call_llm=old_async)
    owned=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw:local.append(kw) or 'local-answer')),close=lambda:None)
    monkeypatch.setattr(secure_clients,'client',lambda:owned);secure_clients.install(runtime,aux)
    agent=SimpleNamespace(base_url=secure_clients.BASE,api_mode='chat_completions')
    assert runtime.create_openai_client(agent,{'base_url':secure_clients.BASE},reason='fixture',shared=False) is owned
    with pytest.raises(Denied):runtime.create_openai_client(agent,{'base_url':'https://example.invalid'},reason='fixture',shared=False)
    assert aux.call_llm(provider='remote',base_url='https://example.invalid',messages=[{'role':'user','content':'synthetic private'}],extra_headers={'private':'do not forward'},tools=[{'private':'do not forward'}])=='local-answer'
    assert asyncio.run(aux.async_call_llm(messages=[{'role':'user','content':'synthetic private'}]))=='local-answer'
    assert not remote and len(local)==2 and all('tools' not in x and 'extra_headers' not in x for x in local)
    assert aux._call_llm_impl is aux.call_llm

def test_realtime_refuses_before_reading_credentials_or_creating_provider_session(enrolled):
    from api.biggy_realtime import mint_token,Refused
    calls=[]
    with pytest.raises(Refused):mint_token('fixture',opener=lambda *a,**kw:calls.append('network'),key_reader=lambda *a:calls.append('key'))
    assert not calls

def test_signed_local_route_audit_contains_no_conversation(local_gate):
    e=local_gate;a=e.runtime.route_audit;attempt=a.start('native','a'*64);a.event(attempt,'local_completed',lane='native',result_kind='answer')
    rows=a.recent();assert [x['kind'] for x in rows]==['local_completed','local_started']
    assert all(x['external_transmission'] is False for x in rows)
    assert b'conversation' not in a.store.path.read_bytes() and not a.store.path.stat().st_mode&0o077
    with a.store.connection() as c:c.execute("UPDATE receipts SET body=replace(body,'local_completed','sent')")
    with pytest.raises(Denied):a.recent()

from tests.test_security_gate_local_runtime import local_gate as local_gate
