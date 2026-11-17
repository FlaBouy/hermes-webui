"""Explicit owner public-query purpose; never accepts mail/history/destinations."""
import hashlib
import hmac
import time
import re
import uuid
from pathlib import Path
from .approval_store import Store,Denied,Uncertain,hashed
from .policy import Gate,Denied as PolicyDenied
from . import ddg_connector
from .ddg_worker import ENDPOINT,PROVIDER,POLICY,MAX_QUERY_BYTES

ENROLLMENT={'schema':'biggy.public-search.enrollment.v1','provider':PROVIDER,'endpoint':ENDPOINT,'method':'POST'}


def enrolled(root):
    path=Path(root)/'public-search.json'
    if not path.exists():return False
    from .runtime import private_json
    if private_json(path)!=ENROLLMENT:raise Denied('Public search destination is not qualified')
    return True


class SearchLedger(Store):
    def stage_query(self,identity,source,query,scan_binding,context,creator,stats,scan_version):
        with self.transaction() as c:
            source=self.source(c,source)
            binding=hashed({'source':source,'query':query,'scan':scan_binding,'context':context,'connector':ddg_connector.version(),'destination':ENDPOINT,'policy':POLICY,'creator':creator})
            body={'id':identity,'request_id':identity,'binding':binding,'source':source,'payload':query,'context':context,'creator':creator,'stats':stats,'scan_binding':scan_binding,'scan_version':scan_version,'connector_version':ddg_connector.version(),'destination':ENDPOINT,'policy':POLICY,'state':'STAGED','created':self.clock(),'actor':None,'session':None,'expires':None,'attempt':None}
            raw,mac=self.seal(body);c.execute('INSERT INTO candidates VALUES(?,?,?,?,?)',(identity,binding,raw,mac,'STAGED'));self.event(c,identity,'staged',binding=binding)
            return body
    def approve_query(self,identity,binding,actor,session):
        with self.transaction() as c:
            body=self.candidate(c,identity);now=self.clock()
            renewable=body['state']=='STAGED' or (body['state']=='APPROVED' and now>body['expires'])
            if not renewable or body['policy']!=POLICY or body['binding']!=binding:raise Denied('Query changed or approval already used')
            body.update(state='APPROVED',actor=actor,session=session,approved=now,expires=now+60)
            self.write_candidate(c,body);self.event(c,identity,'approved',binding=body['binding'],actor=actor,session=session,expires=body['expires'])
    def claim_query(self,identity,binding,actor,session):
        with self.transaction() as c:
            body=self.candidate(c,identity);now=self.clock()
            if body['state']!='APPROVED' or body['policy']!=POLICY or body['binding']!=binding or body['actor']!=actor or body['session']!=session or not body['approved']<=now<=body['expires'] or self.source(c,body['source']['source_id'])!=body['source']:raise Denied('No current approval for this exact query')
            body.update(state='RESERVED',attempt=uuid.uuid4().hex);self.write_candidate(c,body);self.event(c,identity,'reserved',attempt=body['attempt']);return body
    def complete(self,identity,attempt,result):
        with self.transaction() as c:
            body=self.candidate(c,identity)
            if body['state']!='RESERVED' or body['attempt']!=attempt:raise Denied('Search receipt mismatch')
            body.update(state='SENT',result=result);self.write_candidate(c,body);self.event(c,identity,'sent',attempt=attempt,receipt_hash=hashed(result))


class PublicSearch:
    def __init__(self,runtime,*,connector=None):
        self.r=runtime;self.connector=connector or ddg_connector.search;self.jobs={}
        key=hmac.new(runtime.store.key,b'biggy-public-search-ledger-v1',hashlib.sha256).digest()
        path=runtime.root/'public-search.sqlite';self.store=SearchLedger(path,key,create=not path.exists())
    def identity(self,cookie,origin,csrf=None,*,write=False):
        if not enrolled(self.r.root) or origin not in self.r.config['origins']:raise Denied('Reviewed public search is not enabled')
        self.r.require(cookie)
        if write and not self.r.sessions.verify_csrf_token(cookie,csrf):raise Denied('Gate request verification required')
        return hashed({'owner':self.r.config['owner'],'profile':'biggy'}),hashlib.sha256(cookie.encode()).hexdigest()
    def verify(self,body,session):
        if body['policy']!=POLICY or body['destination']!=ENDPOINT or body['connector_version']!=ddg_connector.version() or body['context']!=self.r.context() or body['creator']!=session or body['scan_version']!=getattr(self.r.detector,'version','injected-test-only') or (hasattr(self.r.detector,'code_version') and self.r.detector.code_version()!=self.r.detector.version):raise Denied('Search context, session or destination changed; prepare a new query')
        if body['state']=='STAGED' and not body['created']<=self.store.clock()<=body['created']+900:raise Denied('Query preview expired')
    def view(self,body):
        return {'id':body['id'],'preview_hash':body['binding'],'query':body['payload'],'provider':PROVIDER,'destination':ENDPOINT,'method':'POST','state':body['state'],'expires':body['expires'],'stats':body['stats'],'result':body.get('result'),'purpose':'reviewed-public-query','mail_export':False}
    def preview(self,cookie,origin,identity):
        _,session=self.identity(cookie,origin);body=self.store.preview(identity);self.verify(body,session);return self.view(body)
    def prepare(self,cookie,csrf,origin,identity,query):
        _,session=self.identity(cookie,origin,csrf,write=True)
        if not isinstance(identity,str) or not re.fullmatch('[0-9a-f]{32}',identity) or not isinstance(query,str):raise Denied('One new public query is required')
        query=' '.join(query.split())
        if not 0<len(query)<=512 or len(query.encode())>MAX_QUERY_BYTES or any(ord(c)<32 for c in query):raise Denied('Use a query of at most 512 characters and 2048 bytes')
        if re.search(r'(^|\s)![A-Za-z0-9_]+(\s|$)',query):raise Denied('Search shortcuts that redirect to another provider are not allowed')
        source_id='public-query:'+identity;context=self.r.context()
        with self.store.connection() as c:
            if c.execute('SELECT count(*) FROM candidates').fetchone()[0]>=256:raise Denied('Public search storage limit reached')
            row=c.execute('SELECT * FROM candidates WHERE id=?',(identity,)).fetchone()
            if row:
                body=self.store.candidate(c,identity);self.verify(body,session)
                if body['source']['payload_hash']!=hashed(query):raise Denied('Request identity was reused with different text')
                return self.view(body)
        if not self.r.work_lock.acquire(False):raise Denied('Another local inspection is in progress')
        job='public-'+uuid.uuid4().hex
        try:
            self.r.monitor.emit(self.r.token,job=job,phase='scanning',boundary='web')
            scan_version=getattr(self.r.detector,'version','injected-test-only')
            scan=self.r.detector(query)
            if not isinstance(scan,dict) or scan.get('complete') is not True:raise Denied('Complete local inspection required')
            if any(span.get('label')=='secret' for span in scan.get('spans',[])):raise Denied('Secrets require local handling; nothing was sent')
            try:prepared=Gate().prepare(query,scan.get('spans'),scope='public',destination='synthetic-local-sink',complete=True,scanner_ok=True)
            except PolicyDenied:raise Denied('This query contains content reserved for local handling; nothing was sent') from None
            # Negative detection never authorizes transmission. Fresh owner review
            # of this exact masked query and fixed endpoint is required below.
            if context!=self.r.context() or scan_version!=getattr(self.r.detector,'version','injected-test-only'):raise Denied('Gate context changed during preparation')
            self.store.publish_source(source_id,1,query,profile='biggy',account=self.r.config['account'],scope='public',mime='text/plain',provenance_hash=hashed({'purpose':'owner-public-query','context':context,'connector':ddg_connector.version(),'model':getattr(self.r.detector,'version','injected-test-only')}))
            from .presentation import merged_masks
            stats={'redactions':len(merged_masks(scan['spans']))}
            body=self.store.stage_query(identity,source_id,prepared.payload,prepared.binding,context,session,stats,scan_version)
            self.jobs[identity]=job;self.r.monitor.emit(self.r.token,job=job,phase='awaiting_review',reason='private_review',redactions=stats['redactions'],boundary='web')
            return self.view(body)
        except Exception:
            try:self.r.monitor.emit(self.r.token,job=job,phase='blocked',reason='local_only',boundary='web')
            except ValueError:pass
            raise
        finally:self.r.work_lock.release()
    def approve(self,cookie,csrf,origin,identity,binding,password,reviewed):
        actor,session=self.identity(cookie,origin,csrf,write=True)
        if reviewed is not True:raise Denied('Review the exact public query and destination first')
        body=self.store.preview(identity);self.verify(body,session)
        started=time.monotonic()
        try:verified=self.r.sessions.verify_password(password)
        except Exception:verified=False
        finally:password=None
        if verified is not True or time.monotonic()-started>10:raise Denied('Fresh owner verification refused')
        self.identity(cookie,origin,csrf,write=True);self.verify(self.store.preview(identity),session)
        self.store.approve_query(identity,binding,actor,session)
        if identity in self.jobs:self.r.monitor.emit(self.r.token,job=self.jobs[identity],phase='approved',reason='owner_approved',boundary='web')
        return self.preview(cookie,origin,identity)
    def send(self,cookie,csrf,origin,identity,binding):
        actor,session=self.identity(cookie,origin,csrf,write=True);self.verify(self.store.preview(identity),session)
        reserved=self.store.claim_query(identity,binding,actor,session)
        job=self.jobs.get(identity)
        try:
            # Commit reservation BEFORE child/network work. Any uncertain result
            # stays consumed; there is no resend or alternate-provider path.
            self.identity(cookie,origin,csrf,write=True);self.verify(reserved,session)
            if job:self.r.monitor.emit(self.r.token,job=job,phase='sending',boundary='web')
            result=self.connector(reserved['payload'],reserved['attempt'])
            if not isinstance(result,dict) or result.get('attempt')!=reserved['attempt'] or result.get('query_hash')!=hashlib.sha256(reserved['payload'].encode()).hexdigest():raise ValueError('Search acknowledgment mismatch')
            self.store.complete(identity,reserved['attempt'],result)
            if job:self.r.monitor.emit(self.r.token,job=job,phase='sent',reason='completed',boundary='web')
            return self.preview(cookie,origin,identity)
        except Exception:
            try:self.store.finish(identity,reserved['attempt'],'UNCERTAIN')
            except Exception:pass
            if job:
                try:self.r.monitor.emit(self.r.token,job=job,phase='error',reason='delivery_uncertain',boundary='web')
                except ValueError:pass
            raise Uncertain('Search attempt is unconfirmed; it will not be retried automatically') from None
