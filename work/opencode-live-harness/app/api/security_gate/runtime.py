"""Local-only mail review; separate explicit public-query service, never mail export."""
import copy
import json
import os
from pathlib import Path
import secrets
import stat
import threading
import uuid
from .approval_store import Store,Denied
from .gmail_binding import BoundGmailTransport,account_id
from .source_adapters import TypedAdapters
from .owner_gateway import OwnerGateway
from .step_up import FreshOwnerApproval
from .sessions import OwnerSessions
from .detector import LocalDetector
from .warm_control import WarmControl


def private_json(path,limit=16384):
    if any(p.is_symlink() for p in (path,*path.parents)):raise Denied('Local configuration path unavailable')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>limit:raise Denied('Private configuration required')
        return json.load(stream)


class LocalReviewGateway(OwnerGateway):
    def policy_gate(self):
        from .policy import Gate
        return Gate(local_review=True)
    def export(self,*args,**kw):
        raise Denied('External export is disabled in local review mode')


class Runtime:
    def __init__(self,home,config,auth,source,profiles,monitor,*,detector=None):
        self.home=Path(home).resolve();self.root=self.home/'webui-state/security-gate';self.config=copy.deepcopy(config);self.source=source;self.profiles=profiles;self.monitor=monitor;self.jobs={};self.jobs_lock=threading.Lock();self.work_lock=threading.Lock()
        if set(config)!={'schema','mode','owner','profile','binding','account','origins','detector_python','model_dir'} or config['schema']!='biggy.local-gate.config.v1' or config['mode']!='local-review-only' or config['profile']!='biggy' or not isinstance(config['owner'],str) or not config['owner'] or not isinstance(config['origins'],list) or not config['origins'] or any(x not in ('http://127.0.0.1:8790','http://localhost:8790') for x in config['origins']):raise Denied('Explicit local-only configuration required')
        if not self.root.is_dir() or self.root.is_symlink() or self.root.stat().st_mode&0o077 or self.root.stat().st_uid!=os.getuid():raise Denied('Private gate state required')
        keypath=self.root/'ledger.key'
        if not keypath.exists():
            fd=os.open(keypath,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno())
        fd=os.open(keypath,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as f:
            info=os.fstat(f.fileno());key=f.read(33)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1 or len(key)!=32:raise Denied('Private ledger key unavailable')
        self.local_context()
        self.store=Store(self.root/'review.sqlite',key,create=not(self.root/'review.sqlite').exists())
        self.sessions=OwnerSessions(self.root/'identity.sqlite',key,auth,owner=config['owner'],context=self.context)
        self.detector=detector or LocalDetector(config['detector_python'],config['model_dir'])
        self.warm_control=WarmControl(self.root,self.detector) if isinstance(self.detector,LocalDetector) else None
        from .public_search import enrolled
        search_enabled=enrolled(self.root)
        self.token=monitor.attach(environment='local-only',coverage=['mail-inspection']+(['public-search'] if search_enabled else []),policy='privacy-gate-v1',outbound_holds=[],public_search='duckduckgo' if search_enabled else None)
        from .route_audit import RouteAudit
        self.route_audit=RouteAudit(self)
        self.search_lock=threading.Lock();self._public_search=None;self._core_research=None
        self.stop=threading.Event();self.heartbeat_thread=threading.Thread(target=self.heartbeat,daemon=True);self.heartbeat_thread.start()
    def core_research(self):
        from .core_research import CoreResearch
        with self.search_lock:
            if self._core_research is None:self._core_research=CoreResearch(self)
            return self._core_research
    def public_search(self):
        from .public_search import PublicSearch
        with self.search_lock:
            if self._public_search is None:self._public_search=PublicSearch(self)
            return self._public_search
    def heartbeat(self):
        while not self.stop.wait(3):
            try:self.monitor.heartbeat(self.token)
            except ValueError:break
    def close(self):
        if self.warm_control:self.warm_control.close()
        elif hasattr(self.detector,"close"):self.detector.close()
        self.stop.set();self.heartbeat_thread.join(timeout=4)
        try:self.monitor.detach(self.token)
        except ValueError:pass
    def local_context(self):
        if self.profiles.get_active_profile_name()!='biggy' or Path(self.profiles.get_active_hermes_home()).resolve()!=self.home or self.source._hermes_home().resolve()!=self.home or self.source._daily_profile(self.home)!=self.config['binding']:raise Denied('Gate profile binding changed')
        fence=self.source._daily_fence()
        return {'profile':'biggy','binding':self.config['binding'],'generation':self.source._daily_generation(self.home,self.config['account'],fence)}
    def context(self):return {**self.local_context(),'account':self.config['account']}
    def transport(self):
        return BoundGmailTransport(expected_context=self.context(),read_local_context=self.local_context,service_factory=lambda:self.source._google_service('gmail','v1'))
    def qualify_account(self):
        service=self.source._google_service('gmail','v1')
        try:
            before=self.local_context();identity=account_id(service.users().getProfile(userId='me').execute(num_retries=0))
            if identity!=self.config['account'] or self.local_context()!=before:raise Denied('Existing account cannot be qualified')
        except Denied:raise
        except Exception:raise Denied('Existing account cannot be qualified') from None
        finally:service.close()
    def login(self,password):
        # Password verification precedes account metadata access; enrollment
        # captures authorization generation only after normal credential refresh.
        return self.sessions.login(password,qualify=self.qualify_account)
    def gateway(self,origin):
        if origin not in self.config['origins']:raise Denied('Local gate origin required')
        adapter=TypedAdapters(self.store,expected_context=self.context(),read_context=self.context,read_mail=self.transport(),read_record=lambda id:None,scan_version=getattr(self.detector,'version','injected-test-only'))
        def no_connector(*args):raise Denied('External export disabled')
        return LocalReviewGateway(self.store,self.sessions,owner=self.config['owner'],profile='biggy',origin=origin,source_resolver=adapter,connector=no_connector)
    def require(self,cookie):
        if not self.sessions.get_session_info(cookie):raise Denied('Gate sign-in required')
    def prepare(self,cookie,csrf,origin,thread,expected):
        g=self.gateway(origin);g.identity(cookie,csrf=csrf,origin=origin,write=True)
        if expected!={'binding_id':self.context()['binding'],'account_id':self.context()['account'],'generation':self.context()['generation']}:raise Denied('Refresh the selected Mail account before inspection')
        # An identical retained preview is readable after fresh sign-in, but
        # never mints another approval or silently restages a consumed grant.
        with self.store.connection() as c:
            retained=c.execute("SELECT id FROM candidates WHERE json_extract(body,'$.source.source_id')=? ORDER BY rowid DESC LIMIT 1",('mail:'+thread,)).fetchone()
        if retained:
            try:
                result=self.preview(cookie,origin,retained[0]);result['existing']=True;return result
            except Denied:
                # Changed source must go through a new complete inspection.
                pass
        if not self.work_lock.acquire(False):raise Denied('Another local inspection is in progress')
        job=uuid.uuid4().hex;self.monitor.emit(self.token,job=job,phase='scanning')
        try:
            with self.store.connection() as c:
                if c.execute('SELECT count(*) FROM candidates').fetchone()[0]>=256:raise Denied('Private review storage limit reached')
            body=g.prepare_from_adapter('mail:'+thread,self.detector)
            with self.jobs_lock:self.jobs[body['id']]=job
            self.monitor.emit(self.token,job=job,phase='awaiting_review',reason='private_review')
            return self.preview(cookie,origin,body['id'])
        except Denied:
            self.monitor.emit(self.token,job=job,phase='blocked',reason='unsupported_content');raise
        except Exception:
            self.monitor.emit(self.token,job=job,phase='error',reason='scan_failed');raise Denied('Local inspection unavailable') from None
        finally:self.work_lock.release()
    def preview(self,cookie,origin,identity):
        body=self.gateway(origin).preview(identity,cookie)
        if not body.get('presentation'):raise Denied('Refresh inspection to create a readable email review')
        return {'id':body['id'],'preview_hash':body['preview_hash'],'payload':body['payload'],'presentation':body['presentation'],'state':'reviewed_locally' if body['state']=='APPROVED' else 'awaiting_review','mode':'local-review-only','external_export':False}
    def review(self,cookie,csrf,origin,identity,preview_hash,password):
        g=self.gateway(origin);fresh=FreshOwnerApproval(g,owner_binding={'owner':self.config['owner'],'profile':'biggy','method':'password'})
        fresh.approve(identity,preview_hash,cookie,csrf,origin,password=password,reviewed=True)
        with self.jobs_lock:job=self.jobs.get(identity)
        if job:
            self.monitor.emit(self.token,job=job,phase='approved',reason='owner_approved')
        return {'state':'reviewed_locally','external_export':False}
