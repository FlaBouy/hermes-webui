"""Typed owner Send through existing Core. Reservations precede each one-shot POST."""
import fcntl
import hashlib
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from api.chief_gui_lease import CHIEF

LOCK=threading.RLock()

class TextStore:
    def __init__(self, root, lease, request, core_post):
        self.root=Path(root);self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_uid!=os.getuid() or self.root.stat().st_mode&0o077:
            raise ValueError('unsafe_text_store')
        self.lease,self.request,self.core_post=lease,request,core_post

    @contextmanager
    def locked(self):
        with LOCK:
            fd=os.open(self.root/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX);yield
            finally:os.close(fd)

    def path(self, turn):
        if not isinstance(turn,str) or str(uuid.UUID(turn))!=turn:raise ValueError('invalid_text_turn')
        return self.root/(turn+'.json')

    def load(self, turn):
        path=self.path(turn)
        if not path.exists():return None
        if path.is_symlink() or path.stat().st_size>65536 or path.stat().st_uid!=os.getuid() or path.stat().st_mode&0o077:raise ValueError('unsafe_text_record')
        return json.loads(path.read_text())

    def save(self, job):
        path=self.path(job['turn_id']);temp=path.with_suffix('.tmp')
        fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as f:json.dump(job,f);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
        fd=os.open(self.root,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)

    def live(self, generation):
        if not self.lease.status(generation)['gui_alive']:raise ValueError('gui_session_not_live')

    def accept(self, job, row):
        if not isinstance(row,dict) or row.get('request_id')!=job['request_id'] or row.get('target_chief_id')!=CHIEF or row.get('task_id')!='chief_general' or row.get('payload',{}).get('question')!=job['text']:
            raise ValueError('text_queue_binding_mismatch')
        digest=row.get('payload_hash','')
        if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):raise ValueError('text_queue_hash_invalid')
        if job.get('payload_hash') and job['payload_hash']!=digest:raise ValueError('text_queue_hash_changed')
        job.update(state='queued',payload_hash=digest,request=row)
        self.save(job)
        return {'request':row,'turn_id':job['turn_id'],'target':CHIEF,'generation':job['generation'],'request_id':row['request_id'],'payload_hash':digest}

    def existing(self, job):
        # Restart/duplicate/uncertainty only performs GET. Never re-POST Core or outbox.
        result=self.request('GET','/api/v1/chief-outbox/'+job['request_id'])
        return self.accept(job,result.get('request',result))

    def submit(self, body):
        if not isinstance(body,dict) or set(body)-{'turn_id','generation','question','parent_request_id'}:raise ValueError('invalid_text_body')
        turn=body['turn_id'];self.path(turn)
        generation=body['generation'];self.path(generation)
        text=body['question']
        if not isinstance(text,str) or not text.strip() or len(text.strip())>2000:raise ValueError('invalid_text')
        text=text.strip();parent=body.get('parent_request_id')
        if parent is not None and (not isinstance(parent,str) or not parent.startswith('cobx_')):raise ValueError('invalid_parent')
        with self.locked():
            job=self.load(turn)
            if job:
                if (job['generation'],job['text'],job.get('parent_request_id'))!=(generation,text,parent):raise ValueError('text_turn_conflict')
                return self.existing(job)
            self.live(generation)
            # Global pending guard prevents a fresh ID bypassing uncertain delivery.
            for path in self.root.glob('*.json'):
                prior=self.load(path.stem)
                if prior['state'] in ('core_submitting','queue_submitting','uncertain'):raise ValueError('previous_text_delivery_unresolved')
            if parent:
                result=self.request('GET','/api/v1/chief-outbox/'+parent)
                row=result.get('request',result)
                if row.get('target_chief_id')!=CHIEF:raise ValueError('foreign_parent')
            queue={'task_id':'chief_general','revision':1,'kind':'general','question':text,
                   'request_id':'cobx_'+hashlib.sha256((CHIEF+':'+turn).encode()).hexdigest()[:32]}
            if parent:queue['parent_request_id']=parent
            job={'turn_id':turn,'generation':generation,'text':text,'parent_request_id':parent,
                 'target':CHIEF,'request_id':queue['request_id'],'body':queue,'ticket':uuid.uuid4().hex,
                 'state':'core_submitting','created_at':time.time(),'auto_resend':False}
            self.save(job)
        try:
            receipt=self.core_post({'authority':'owner_chief_text','source':'chief_text','mode':'CHIEF_TEXT',
                'objective':text,'requester':'rick-chief','session_id':generation,'correlation_id':turn,
                'idempotency_key':turn,'chief_target':CHIEF,'chief_ticket':job['ticket']})
            with self.locked():
                current=self.load(turn)
                if current.get('state')!='queued' or receipt.get('request_id')!=current['request_id'] or receipt.get('payload_hash')!=current['payload_hash'] or receipt.get('target')!=CHIEF:
                    raise ValueError('unverified_core_text_receipt')
                return self.existing(current)
        except Exception:
            with self.locked():
                current=self.load(turn)
                if current['state']=='core_submitting':current['state']='uncertain';self.save(current)
            raise ValueError('core_text_delivery_unknown_no_resend')

    def core_turn(self, body):
        if not isinstance(body,dict) or set(body)!={'turn_id','generation','target','text','ticket'}:raise ValueError('invalid_core_text_body')
        with self.locked():
            job=self.load(body['turn_id'])
            if not job or any(job[k]!=body[k] for k in ('turn_id','generation','target','text','ticket')):raise ValueError('core_text_binding_mismatch')
            if job['state']!='core_submitting':return self.existing(job)
            self.live(job['generation'])
            job['state']='queue_submitting';self.save(job)
        try:
            result=self.request('POST','/api/v1/chief-outbox',job['body'])
            with self.locked():return self.accept(self.load(job['turn_id']),result.get('request',result))
        except Exception:
            with self.locked():
                current=self.load(job['turn_id']);current['state']='uncertain';self.save(current)
            raise ValueError('text_queue_delivery_unknown_no_resend')

def store():
    from api.chief_gui_session import STORE
    from api.biggy_workspace_embed import owner_product_request
    from api.chief_call import core_post
    from api.config import HOST,PORT,TLS_ENABLED
    origin=('https' if TLS_ENABLED else 'http')+'://'+('127.0.0.1' if HOST in ('0.0.0.0','::') else HOST)+':'+str(PORT)
    request=lambda method,path,body=None:owner_product_request(method,path,body,origin=origin)
    return TextStore(Path(__file__).resolve().parents[1]/'chief-text-state',STORE,request,core_post)

def handle_http(handler, path, read_json, respond):
    try:
        if handler.headers.get('Transfer-Encoding'):raise ValueError('transfer_encoding_refused')
        body=read_json(handler)
        service=store()
        result=service.submit(body) if path.endswith('/send') else service.core_turn(body)
        return respond(result,200)
    except (ValueError,KeyError,TypeError):
        return respond({'error':'chief_core_text_unverified','auto_resend':False},409)
    except Exception:
        return respond({'error':'chief_core_text_unavailable','auto_resend':False},503)
