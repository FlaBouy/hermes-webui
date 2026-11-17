import base64
import hashlib
import re
import subprocess
import sys
from types import SimpleNamespace
import pytest
from api.security_gate.runtime import Runtime
from api.security_gate.sessions import OwnerSessions
from api.security_gate.approval_store import Denied,hashed
from api.security_gate.gmail_binding import account_id
from api.security_gate_monitor import Monitor
from tests.security_gate_support import load_auth

ORIGIN='http://127.0.0.1:8790'
@pytest.fixture
def local_gate(tmp_path,monkeypatch):
    monkeypatch.delenv('HERMES_WEBUI_PASSWORD',raising=False);monkeypatch.delenv('HERMES_WEBUI_COOKIE_NAME',raising=False)
    settings={};auth=load_auth(tmp_path/'auth',settings);settings['password_hash']=auth._hash_password('synthetic-only-fixture-password')
    home=tmp_path/'biggy';root=home/'webui-state/security-gate';root.mkdir(mode=0o700,parents=True);generation=[1];calls=[];scans=[]
    raw=[b'From: sender@example.invalid\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nContact alice@example.invalid']
    email='fixture@example.invalid';account=account_id({'emailAddress':email});binding='profile:'+hashlib.sha256(str(home).encode()).hexdigest()[:24]
    class Request:
        def __init__(self,kind,args):self.kind=kind;self.args=args
        def execute(self,**kw):
            assert kw=={'num_retries':0};calls.append((self.kind,self.args))
            if self.kind=='profile':return {'emailAddress':email}
            if self.kind=='thread':return {'id':'thread1','historyId':'42','messages':[{'id':'message1','threadId':'thread1','sizeEstimate':len(raw[0])}]}
            return {'id':'message1','threadId':'thread1','raw':base64.urlsafe_b64encode(raw[0]).decode()}
    class Service:
        def users(self):return self
        def getProfile(self,**kw):return Request('profile',kw)
        def threads(self):return SimpleNamespace(get=lambda **kw:Request('thread',kw))
        def messages(self):return SimpleNamespace(get=lambda **kw:Request('raw',kw))
        def close(self):pass
    source=SimpleNamespace(_hermes_home=lambda:home,_daily_profile=lambda h:binding,_daily_fence=lambda:generation[0],_daily_generation=lambda h,a,f:hashed([str(h),a,f]),_google_service=lambda *args:Service())
    profiles=SimpleNamespace(get_active_profile_name=lambda:'biggy',get_active_hermes_home=lambda:home)
    config={'schema':'biggy.local-gate.config.v1','mode':'local-review-only','owner':'fixture-owner','profile':'biggy','binding':binding,'account':account,'origins':[ORIGIN],'detector_python':'unused','model_dir':'unused'}
    def detector(text):
        scans.append(1);return {'complete':True,'spans':[{'start':m.start(),'end':m.end(),'label':'private_email'} for m in re.finditer(r'[A-Za-z]+@example\.invalid',text)]}
    monitor=Monitor();runtime=Runtime(home,config,auth,source,profiles,monitor,detector=detector)
    yield SimpleNamespace(runtime=runtime,auth=auth,root=root,calls=calls,scans=scans,raw=raw,generation=generation,monitor=monitor,source=source)
    runtime.close()

def login(e):
    cookie=e.runtime.login('synthetic-only-fixture-password');csrf=e.runtime.sessions.csrf_token_for_session(cookie);return cookie,csrf

def expected(e):
    c=e.runtime.context();return {'binding_id':c['binding'],'account_id':c['account'],'generation':c['generation']}

def prepare(e,cookie,csrf):return e.runtime.prepare(cookie,csrf,ORIGIN,'thread1',expected(e))

def test_wrong_password_never_reads_account_or_mail(local_gate):
    e=local_gate
    with pytest.raises(Denied):e.runtime.login('wrong')
    assert not e.calls and not e.scans

def test_local_login_binds_real_password_primitives_and_only_account_metadata(local_gate):
    e=local_gate;cookie,csrf=login(e)
    assert e.runtime.sessions.get_session_info(cookie)['username']=='fixture-owner'
    assert e.runtime.sessions.verify_csrf_token(cookie,csrf)
    assert [c[0] for c in e.calls]==['profile'] and not e.scans

@pytest.mark.parametrize('method',['trusted','local-socket','password'])
def test_existing_non_gate_cookie_cannot_enter_local_review(local_gate,method):
    e=local_gate;cookie=e.auth.create_session(auth_type=method,username='fixture-owner',bound_profile='biggy')
    assert e.runtime.sessions.get_session_info(cookie) is None
    with pytest.raises(Denied):prepare(e,cookie,e.auth.csrf_token_for_session(cookie))
    assert not e.calls

def test_gate_session_expires_even_when_underlying_cookie_remains_valid(local_gate):
    e=local_gate;cookie,_=login(e);e.runtime.sessions.clock=lambda:__import__('time').time()+901
    assert e.auth.verify_session(cookie) and e.runtime.sessions.get_session_info(cookie) is None

def test_generation_change_revokes_owner_session_before_mail_read(local_gate):
    e=local_gate;cookie,csrf=login(e);e.calls.clear();e.generation[0]+=1
    with pytest.raises(Denied):prepare(e,cookie,csrf)
    assert not e.calls and not e.scans

@pytest.mark.parametrize('change',['origin','csrf','account','binding','generation'])
def test_wrong_request_fence_is_refused_before_read(local_gate,change):
    e=local_gate;cookie,csrf=login(e);e.calls.clear();ctx=expected(e);origin=ORIGIN
    if change=='origin':origin='https://foreign.example.invalid'
    elif change=='csrf':csrf='wrong'
    else:ctx[{'account':'account_id','binding':'binding_id','generation':'generation'}[change]]='foreign'
    with pytest.raises(Denied):e.runtime.prepare(cookie,csrf,origin,'thread1',ctx)
    assert not e.calls and not e.scans

def test_complete_local_review_stays_private_and_can_never_export(local_gate):
    e=local_gate;cookie,csrf=login(e);result=prepare(e,cookie,csrf)
    assert result['external_export'] is False and 'alice@' not in result['payload'] and e.scans==[1]
    assert e.monitor.snapshot()['environment']=='local-only' and not e.monitor.snapshot()['enforcing']
    e.runtime.review(cookie,csrf,ORIGIN,result['id'],result['preview_hash'],'synthetic-only-fixture-password')
    assert e.runtime.preview(cookie,ORIGIN,result['id'])['state']=='reviewed_locally'
    with pytest.raises(Denied):e.runtime.gateway(ORIGIN).export(result['id'],cookie,csrf,ORIGIN)
    assert e.monitor.snapshot()['counts']['sent']==0
    assert b'alice@example.invalid' not in (e.root/'review.sqlite').read_bytes()

def test_unsupported_mime_never_enters_detector(local_gate):
    e=local_gate;cookie,csrf=login(e);e.raw[0]=b'Content-Type: application/pdf\r\n\r\nunsupported-binary'
    with pytest.raises(Denied):prepare(e,cookie,csrf)
    assert not e.scans and e.monitor.snapshot()['phase']=='blocked'

def test_negative_scan_is_held_for_local_handling(local_gate):
    e=local_gate;cookie,csrf=login(e);e.runtime.detector=lambda text:{'complete':True,'spans':[]}
    with pytest.raises(Denied):prepare(e,cookie,csrf)
    with e.runtime.store.connection() as c:assert c.execute('SELECT count(*) FROM candidates').fetchone()[0]==0

def test_source_change_during_scan_cannot_return_old_preview(local_gate):
    e=local_gate;cookie,csrf=login(e);detector=e.runtime.detector
    def change(text):
        result=detector(text);e.raw[0]+=b' changed';return result
    e.runtime.detector=change
    with pytest.raises(Denied):prepare(e,cookie,csrf)
    assert e.monitor.snapshot()['counts']['sent']==0

def test_private_session_row_tampering_and_logout_refuse(local_gate):
    e=local_gate;cookie,_=login(e)
    with e.runtime.sessions.db() as c:c.execute("UPDATE sessions SET body=replace(body,'fixture-owner','intruder')")
    assert e.runtime.sessions.get_session_info(cookie) is None

def test_shared_rate_reservation_survives_processes_and_reopen(local_gate):
    e=local_gate;s=e.runtime.sessions
    script="from pathlib import Path;from api.security_gate.sessions import OwnerSessions;from api.security_gate.approval_store import Denied;import sys;s=OwnerSessions(Path(sys.argv[1]),Path(sys.argv[2]).read_bytes(),None,owner='fixture-owner',context=lambda:{});\ntry:s.reserve_attempt()\nexcept Denied:sys.exit(23)"
    jobs=[subprocess.Popen([sys.executable,'-c',script,str(s.path),str(e.root/'ledger.key')],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE) for _ in range(12)]
    codes=[p.wait(timeout=15) for p in jobs];assert codes.count(0)==5 and codes.count(23)==7
    again=OwnerSessions(s.path,s.key,e.auth,owner=s.owner,context=s.context)
    with pytest.raises(Denied):again.reserve_attempt()

def test_private_key_and_session_files_have_no_group_access(local_gate):
    e=local_gate
    for name in ['ledger.key','identity.sqlite','review.sqlite']:assert not (e.root/name).stat().st_mode&0o077

def test_identical_local_preview_resumes_without_scan_or_new_approval(local_gate):
    e=local_gate;cookie,csrf=login(e);first=prepare(e,cookie,csrf);second=prepare(e,cookie,csrf)
    assert first['id']==second['id'] and second['existing'] and e.scans==[1]
    e.runtime.review(cookie,csrf,ORIGIN,first['id'],first['preview_hash'],'synthetic-only-fixture-password')
    again=prepare(e,cookie,csrf);assert again['id']==first['id'] and again['state']=='reviewed_locally' and e.scans==[1]

def test_new_scanner_policy_cannot_resume_an_old_candidate(local_gate):
    e=local_gate;cookie,csrf=login(e);first=prepare(e,cookie,csrf)
    e.runtime.detector.version='changed-policy'
    second=prepare(e,cookie,csrf)
    assert first['id']!=second['id'] and e.scans==[1,1]
    from api.security_gate.approval_store import Denied
    with pytest.raises(Denied):e.runtime.preview(cookie,ORIGIN,first['id'])
