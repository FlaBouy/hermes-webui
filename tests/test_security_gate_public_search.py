"""Public-query purpose, durable single-use consent, and fixed provider protocol."""
import hashlib
import io
import json
import uuid
from email.message import Message
from concurrent.futures import ThreadPoolExecutor
import pytest
from api.security_gate.approval_store import Denied,Uncertain
from api.security_gate.public_search import PublicSearch,ENROLLMENT
from api.security_gate import ddg_worker,ddg_connector
from tests.test_security_gate_local_runtime import local_gate as local_gate,login,ORIGIN,prepare as mail_prepare

PW='synthetic-only-fixture-password'
@pytest.fixture
def public(local_gate):
    e=local_gate;p=e.root/'public-search.json';p.write_text(json.dumps(ENROLLMENT));p.chmod(0o600)
    calls=[]
    def connector(query,attempt):
        calls.append(query);return {'attempt':attempt,'query_hash':hashlib.sha256(query.encode()).hexdigest(),'worker_sha256':'a'*64,'status':'ok','results':[{'title':'Public result','snippet':'Public snippet','url':'https://example.com/'}]}
    e.search=PublicSearch(e.runtime,connector=connector);e.sent=calls;e.cookie,e.csrf=login(e)
    return e

def stage(e,text='Weather near alice@example.invalid'):
    return e.search.prepare(e.cookie,e.csrf,ORIGIN,uuid.uuid4().hex,text)
def approve(e,p):return e.search.approve(e.cookie,e.csrf,ORIGIN,p['id'],p['preview_hash'],PW,True)
def send(e,p):return e.search.send(e.cookie,e.csrf,ORIGIN,p['id'],p['preview_hash'])

def test_exact_masked_query_only_after_fresh_explicit_consent(public):
    e=public;p=stage(e)
    assert not e.sent and p['query']=='Weather near [PRIVATE_0]'
    assert b'alice@example.invalid' not in (e.root/'public-search.sqlite').read_bytes()
    with pytest.raises(Denied):send(e,p)
    approve(e,p);assert not e.sent
    result=send(e,p);assert result['state']=='SENT' and e.sent==[p['query']]
    with pytest.raises(Denied):send(e,p)
    with pytest.raises(Denied):approve(e,p)
    assert e.sent==[p['query']] and not (e.root/'public-search.sqlite').stat().st_mode&0o077

def test_negative_detection_is_not_permission(public):
    e=public;p=stage(e,'Public weather forecast')
    assert p['stats']['redactions']==0
    with pytest.raises(Denied):send(e,p)
    assert not e.sent

@pytest.mark.parametrize('text',['password=supersecret','PLC program for turbine','local host 192.168.0.25','route ::1','!g weather'])
def test_local_only_or_redirect_shortcut_is_held(public,text):
    with pytest.raises(Denied):stage(public,text)
    assert not public.sent

@pytest.mark.parametrize('change',['ack','password','hash','csrf','origin'])
def test_approval_must_match_exact_owner_review(public,change):
    e=public;p=stage(e);args=[e.cookie,e.csrf,ORIGIN,p['id'],p['preview_hash'],PW,True]
    index={'ack':6,'password':5,'hash':4,'csrf':1,'origin':2}[change];args[index]=False if change=='ack' else 'wrong'
    with pytest.raises(Denied):e.search.approve(*args)
    assert not e.sent

def test_identical_prepare_recovers_but_changed_text_cannot_reuse_id(public):
    e=public;p=stage(e);n=len(e.scans)
    assert e.search.prepare(e.cookie,e.csrf,ORIGIN,p['id'],'Weather near alice@example.invalid')==p
    assert len(e.scans)==n
    with pytest.raises(Denied):e.search.prepare(e.cookie,e.csrf,ORIGIN,p['id'],'Different text')

def test_foreign_session_cannot_adopt_query(public):
    e=public;p=stage(e);other,csrf=login(e)
    with pytest.raises(Denied):e.search.approve(other,csrf,ORIGIN,p['id'],p['preview_hash'],PW,True)
    assert not e.sent

@pytest.mark.parametrize('change',['generation','logout','scanner','connector','expiry','config'])
def test_context_or_destination_change_cannot_send(public,monkeypatch,change):
    e=public;p=stage(e);approve(e,p)
    if change=='generation':e.generation[0]+=1
    elif change=='logout':e.runtime.sessions.logout(e.cookie)
    elif change=='scanner':e.runtime.detector.version='new-scanner'
    elif change=='connector':monkeypatch.setattr(ddg_connector,'version',lambda:'changed')
    elif change=='expiry':e.search.store.clock=lambda:__import__('time').time()+61
    else:(e.root/'public-search.json').unlink()
    with pytest.raises(Denied):send(e,p)
    assert not e.sent

def test_concurrent_send_reserves_one_attempt(public):
    e=public;p=stage(e);approve(e,p)
    def once():
        try:return send(e,p)['state']
        except Denied:return 'denied'
    with ThreadPoolExecutor(max_workers=2) as pool:states=list(pool.map(lambda _:once(),range(2)))
    assert sorted(states)==['SENT','denied'] and e.sent==[p['query']]

@pytest.mark.parametrize('failure',['timeout','bad-receipt'])
def test_uncertainty_is_consumed_without_automatic_retry(public,failure):
    e=public;p=stage(e);approve(e,p);calls=[]
    def broken(query,attempt):
        calls.append(query)
        if failure=='timeout':raise TimeoutError()
        return {'attempt':'wrong','query_hash':'wrong'}
    e.search.connector=broken
    with pytest.raises(Uncertain):send(e,p)
    assert e.search.preview(e.cookie,ORIGIN,p['id'])['state']=='UNCERTAIN'
    with pytest.raises(Denied):send(e,p)
    assert len(calls)==1

def test_mail_review_never_grants_public_search_or_mail_export(public):
    e=public;m=mail_prepare(e,e.cookie,e.csrf)
    e.runtime.review(e.cookie,e.csrf,ORIGIN,m['id'],m['preview_hash'],PW)
    with pytest.raises(Denied):e.search.send(e.cookie,e.csrf,ORIGIN,m['id'],m['preview_hash'])
    p=stage(e);approve(e,p)
    with pytest.raises(Denied):e.runtime.gateway(ORIGIN).export(p['id'],e.cookie,e.csrf,ORIGIN)
    assert not e.sent

def response(html):
    headers=Message();headers['Content-Type']='text/html'
    class Reply(io.BytesIO):
        status=200
        def geturl(self):return ddg_worker.ENDPOINT
    r=Reply(html.encode());r.headers=headers;return r

def test_worker_posts_only_q_to_fixed_endpoint_and_parses_inert_text():
    requests=[]
    def opener(req,timeout):
        requests.append(req);assert timeout==20
        return response('<script>secret script</script><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2F">A<br> title</a><a class="result__snippet">Useful <b>text</b></a>')
    result=ddg_worker.search('public [PRIVATE_0]',opener)
    req=requests[0];assert req.full_url==ddg_worker.ENDPOINT and req.method=='POST' and req.data==b'q=public+%5BPRIVATE_0%5D'
    assert not any(req.has_header(x) for x in ['Cookie','Authorization','Referer'])
    assert result=={'status':'ok','results':[{'title':'A title','url':'https://example.com/','snippet':'Useful text'}]}
    assert ddg_worker.NoRedirect().redirect_request(None,None,None,None,None,None) is None

@pytest.mark.parametrize('url',['http://localhost/x','http://127.0.0.1/','http://127.000.000.001/','http://10.0.0.1/','http://[::1]/','http://host.local./','file:///etc/passwd','https://user:pw@example.com/','https://example.com/\nx'])
def test_results_never_admit_local_or_unsafe_urls(url):assert ddg_worker.result_url(url) is None

def test_challenge_is_not_followed_or_retried():
    calls=[]
    def opener(req,timeout):calls.append(req);return response('<form id="challenge-form">challenge</form>')
    assert ddg_worker.search('public weather',opener)=={'status':'challenge','results':[]} and len(calls)==1

def test_enrollment_cannot_be_world_readable(public):
    e=public;(e.root/'public-search.json').chmod(0o644)
    with pytest.raises(Denied):stage(e)


def test_public_http_exact_fields_and_uncertain_response(public,monkeypatch):
    from tests.test_security_gate_http_local import gate_http
    e=public;monkeypatch.setattr(e.runtime,'public_search',lambda:e.search)
    gen=gate_http.__wrapped__(e,monkeypatch);_,call=gen
    kwargs={'method':'POST','cookie':e.cookie,'csrf':e.csrf}
    assert call('access',cookie=e.cookie)[1]['public_search']=='duckduckgo'
    for extra in [{'destination':'https://foreign.example.invalid'},{'history':['private']},{'thread':'thread1'}]:
        status,_,_=call('search/prepare',data={'id':uuid.uuid4().hex,'query':'public weather',**extra},**kwargs)
        assert status==403 and not e.sent
    status,p,_=call('search/prepare',data={'id':uuid.uuid4().hex,'query':'public weather'},**kwargs);assert status==200
    assert call('search/approve',data={'id':p['id'],'preview_hash':p['preview_hash'],'password':PW,'reviewed':True},**kwargs)[0]==200
    e.search.connector=lambda *a:(_ for _ in ()).throw(TimeoutError())
    status,result,_=call('search/send',data={'id':p['id'],'preview_hash':p['preview_hash']},**kwargs)
    assert status==409 and result['public_search_attempt']=='uncertain' and 'nothing was exported' not in result['error'].lower()
    assert call('search/preview?id='+p['id'],cookie=e.cookie)[1]['state']=='UNCERTAIN'


def test_connector_sanitizes_child_environment_and_does_not_retry(monkeypatch):
    import subprocess,os
    calls=[]
    monkeypatch.setenv('SYNTHETIC_SECRET','must-not-propagate')
    class Child:
        pid=99999999
        returncode=0
        def communicate(self,raw=None,timeout=None):
            data=json.loads(raw);assert set(data)=={'query','attempt','worker_sha256'} and timeout==35
            return json.dumps({**{k:data[k] for k in ['attempt','worker_sha256']},'query_hash':hashlib.sha256(data['query'].encode()).hexdigest(),'status':'challenge','results':[]}).encode(),None
        def poll(self):return 0
    def spawn(args,**kw):
        calls.append(args);assert kw['env'].get('SYNTHETIC_SECRET') is None and set(kw['env'])=={'PATH','HOME','TMPDIR','PYTHONNOUSERSITE'}
        assert '-I' in args and kw['stderr']==subprocess.DEVNULL and kw['start_new_session'];return Child()
    monkeypatch.setattr(subprocess,'Popen',spawn);monkeypatch.setattr(os,'killpg',lambda *a:None)
    result=ddg_connector.search('public weather',uuid.uuid4().hex)
    assert result['status']=='challenge' and len(calls)==1


def test_model_secret_classification_is_held_even_without_secret_pattern(public):
    e=public;e.runtime.detector=lambda text:{'complete':True,'spans':[{'start':0,'end':len(text),'label':'secret'}]}
    with pytest.raises(Denied):stage(e,'Sensitive access phrase')
    assert not e.sent
