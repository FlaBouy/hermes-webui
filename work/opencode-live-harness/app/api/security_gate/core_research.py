"""Core research proposals and reuse of completed exact-query DDG receipts.

No connector call exists here. Core cannot approve, send, supply destinations or
attach conversation context. The owner adopts a masked proposal in the GUI.
"""
import hashlib
import hmac
import uuid
from .approval_store import Store,Denied,hashed
from .policy import Gate,Denied as PolicyDenied

class CoreResearch:
    def __init__(self,runtime):
        self.r=runtime;path=runtime.root/'research-proposals.sqlite'
        key=hmac.new(runtime.store.key,b'biggy-core-research-proposals-v1',hashlib.sha256).digest();self.store=Store(path,key,create=not path.exists())
    def context(self):return {**self.r.context(),'scan_version':getattr(self.r.detector,'version','injected-test-only')}
    def verify(self,body):
        if body.get('context')!=self.context() or not body['created']<=self.store.clock()<=body['created']+900:raise Denied('Research proposal context changed or expired')
    def read(self,query):
        if not isinstance(query,str) or not 0<len(query)<=512 or len(query.encode())>2048:raise Denied('One bounded research query is required')
        query=' '.join(query.split());source_id='core-query:'+uuid.uuid4().hex
        with self.store.connection() as c:
            existing=c.execute("SELECT id FROM candidates WHERE json_extract(body,'$.source.payload_hash')=? AND json_extract(body,'$.source.provenance_hash')=? ORDER BY rowid DESC LIMIT 1",(hashed(query),hashed(self.context()))).fetchone()
        if existing:
            body=self.store.preview(existing['id'])
            try:self.verify(body)
            except Denied:body=None
            if body and body.get('public_id'):
                search=self.r.public_search();sent=search.store.preview(body['public_id'])
                if sent['state']=='SENT' and sent['binding']==body['public_binding'] and sent['context']==self.r.context() and sent['destination']=='https://html.duckduckgo.com/html/' and sent['result']['status']=='ok':
                    with search.store.connection() as c:
                        row=c.execute("SELECT body FROM receipts WHERE candidate=? AND kind='sent' ORDER BY id DESC LIMIT 1",(sent['id'],)).fetchone()
                        import json
                        at=json.loads(row['body'])['at']
                    if at<=search.store.clock()<=at+600:
                        return {'success':True,'data':{'web':[{'title':x['title'],'url':x['url'],'description':x['snippet']} for x in sent['result']['results']]},'gate':{'status':'completed_reviewed_public_search','provider':'duckduckgo-html','fetched_at':at,'external_request_made_by_core':False,'untrusted_external_evidence':True}}
            if body:return self.held(body['id'])
        if not self.r.work_lock.acquire(False):raise Denied('Local inspection busy; research held')
        try:
            context=self.context();scan=self.r.detector(query)
            if not isinstance(scan,dict) or scan.get('complete') is not True:raise Denied('Complete local research inspection required')
            try:prepared=Gate().prepare(query,scan['spans'],scope='public',destination='synthetic-local-sink')
            except PolicyDenied:raise Denied('Research question contains protected material; it stays local') from None
            if context!=self.context():raise Denied('Research context changed during inspection')
            with self.store.connection() as c:
                if c.execute('SELECT count(*) FROM candidates').fetchone()[0]>=256:raise Denied('Research proposal budget reached')
            self.store.publish_source(source_id,1,query,profile='biggy',account=self.r.config['account'],scope='public',provenance_hash=hashed(context))
            body=self.store.stage(source_id,1,query,prepared.payload,prepared.binding)
            with self.store.transaction() as c:
                body=self.store.candidate(c,body['id']);body['context']=context;self.store.write_candidate(c,body);self.store.event(c,body['id'],'staged',binding=body['binding'])
            return self.held(body['id'])
        finally:self.r.work_lock.release()
    @staticmethod
    def held(identity):return {'success':False,'data':{'web':[]},'gate':{'status':'owner_review_required','proposal_id':identity,'external_request_made_by_core':False,'message':'Open Security Gate → Review → Pending research. Only an explicitly approved exact query may leave.'}}
    def pending(self):
        result=[]
        with self.store.connection() as c:
            self.store.verify_audit(c)
            for row in c.execute('SELECT id FROM candidates ORDER BY rowid DESC LIMIT 30'):
                body=self.store.candidate(c,row['id'])
                try:self.verify(body)
                except Denied:continue
                result.append({'id':body['id'],'query':body['payload'],'created':body['created'],'adopted':bool(body.get('public_id'))})
        return result
    def adopt(self,cookie,csrf,origin,proposal,identity):
        search=self.r.public_search();search.identity(cookie,origin,csrf,write=True)
        body=self.store.preview(proposal);self.verify(body)
        if body.get('public_id'):return search.preview(cookie,origin,body['public_id'])
        prepared=search.prepare(cookie,csrf,origin,identity,body['payload'])
        with self.store.transaction() as c:
            body=self.store.candidate(c,proposal);self.verify(body)
            if body.get('public_id') and body['public_id']!=prepared['id']:raise Denied('Research proposal already adopted')
            body.update(public_id=prepared['id'],public_binding=prepared['preview_hash']);self.store.write_candidate(c,body);self.store.event(c,proposal,'staged',binding=body['binding'])
        return prepared
