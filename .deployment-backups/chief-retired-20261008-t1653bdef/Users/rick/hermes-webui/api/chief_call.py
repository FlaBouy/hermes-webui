"""Owner-authenticated Chief conversational Call via the existing n8n ingress.
No capture or playback here. Reservations precede the only Core POST.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from api.chief_ptt import VoiceJournal
from biggy_workspace.chief_outbox import CHIEF_TARGET_ID

LOCK = threading.RLock()
OWNER = 'rick-chief'
STOP = Path.home() / '.jarvis-ptt/sentinel-speech-stop'

def identifier(value):
    if not isinstance(value,str) or str(uuid.UUID(value)) != value: raise ValueError('invalid_call_id')
    return value

def stop_token():
    if not STOP.exists(): return ''
    if STOP.is_symlink() or STOP.stat().st_uid != os.getuid() or STOP.stat().st_mode & 0o077:
        raise ValueError('unsafe_speech_stop_marker')
    return STOP.read_text()[:128]

class CallVoiceJournal(VoiceJournal):
    def path(self, turn):
        if not isinstance(turn,str) or not re.fullmatch(r'ptt-20000101T000000-[a-f0-9]{32}',turn):
            raise ValueError('invalid_call_voice_turn')
        return self.root/(turn+'.json')

class CallStore:
    def __init__(self, root, request, core_post):
        self.root = Path(root); self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_uid != os.getuid() or self.root.stat().st_mode & 0o077:
            raise ValueError('call_store_not_private')
        self.voice = CallVoiceJournal(self.root/'voice',request)
        self.core_post = core_post

    @contextlib.contextmanager
    def locked(self):
        with LOCK:
            fd=os.open(self.root/'.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
            try:
                st=os.fstat(fd)
                if st.st_uid!=os.getuid() or st.st_mode & 0o077:raise ValueError('unsafe_call_lock')
                fcntl.flock(fd,fcntl.LOCK_EX);yield
            finally:os.close(fd)

    def load(self, name):
        path = self.root/name
        if path.is_symlink(): raise ValueError('unsafe_call_record')
        if not path.exists(): return None
        if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077 or path.stat().st_size > 65536:
            raise ValueError('unsafe_call_record')
        return json.loads(path.read_text())

    def save(self,name,value):
        path=self.root/name; tmp=path.with_suffix('.tmp')
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as out:
            json.dump(value,out);out.flush();os.fsync(out.fileno())
        os.replace(tmp,path)
        fd=os.open(self.root,os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)

    def ready(self):
        meta=self.voice.request('GET','/api/v1/chief-outbox/connection'); lease=meta.get('worker_lease') or {}
        if meta.get('execution_target_id') != CHIEF_TARGET_ID or lease.get('state') != 'reported_active' or lease.get('verification') != 'authenticated_product_report' or lease.get('remaining_ms',0)<=0:
            raise ValueError('chief_call_transport_unavailable')

    def start(self, call):
        identifier(call)
        self.ready()
        with self.locked():
            active=self.load('active.json')
            if active and active['state']=='active':
                if active['call_id'] != call: raise ValueError('call_already_active')
                return active
            session={'owner':OWNER,'call_id':call,'target':CHIEF_TARGET_ID,'state':'active','started_at':time.time()}
            self.save('active.json',session);return session

    def session(self,call):
        identifier(call);session=self.load('active.json')
        if not session or session['call_id']!=call or session['target']!=CHIEF_TARGET_ID or session['owner']!=OWNER or session['state']!='active':
            raise ValueError('call_ended_or_not_current')
        return session

    @contextlib.contextmanager
    def speech_edge(self):
        fd=os.open(self.root/'.speech-edge',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            st=os.fstat(fd)
            if st.st_uid!=os.getuid() or st.st_mode & 0o077:raise ValueError('unsafe_speech_edge')
            fcntl.flock(fd,fcntl.LOCK_EX);yield
        finally:os.close(fd)

    def end(self,call):
        identifier(call)
        with self.speech_edge(),self.locked():
            session=self.load('active.json')
            if not session or session['call_id'] != call:raise ValueError('call_not_current')
            session.update(state='ended',ended_at=time.time());self.save('active.json',session)
            return session

    def turn(self,call,turn,text):
        identifier(turn)
        if not isinstance(text,str) or not text.strip() or len(text.strip())>2000:raise ValueError('invalid_call_text')
        text=text.strip();name=turn+'.json'
        with self.locked():
            self.session(call);existing=self.load(name)
            if existing and (existing['call_id'],existing['text'],existing['target'])!=(call,text,CHIEF_TARGET_ID):raise ValueError('call_turn_conflict')
            paths=list(self.root.glob('*.json'))
            if len(paths)>=4096:raise ValueError('call_capacity_requires_review')
            prior=[self.load(path.name) for path in paths if path.name!='active.json' and path.name!=name]
        if existing:return self.refresh(existing)
        for old in prior:self.refresh(old)
        self.ready() # No remote I/O under Call lock; End remains responsive.
        with self.locked():
            self.session(call)
            existing=self.load(name)
            if existing:
                if (existing['call_id'],existing['text'],existing['target'])!=(call,text,CHIEF_TARGET_ID):raise ValueError('call_turn_conflict')
                return existing
            for path in self.root.glob('*.json'):
                if path.name!='active.json' and self.load(path.name)['state'] not in ('completed','failed','cancelled'):raise ValueError('previous_call_delivery_unresolved')
            voice_id='ptt-20000101T000000-'+hashlib.sha256((call+turn).encode()).hexdigest()[:32]
            for path in self.root.glob('*.json'):
                if path.name!='active.json' and self.load(path.name).get('voice_id')==voice_id:raise ValueError('call_voice_id_collision')
            job={'owner':OWNER,'call_id':call,'turn_id':turn,'target':CHIEF_TARGET_ID,'text':text,
                 'voice_id':voice_id,'ticket':uuid.uuid4().hex,'stop_token':stop_token(),
                 'state':'submitting','speech_state':'not_ready','created_at':time.time(),'auto_resend':False}
            self.save(name,job)
            payload={'authority':'owner_chief_call','source':'chief_call','mode':'CHIEF_CALL',
                     'objective':text,'requester':OWNER,'session_id':call,'correlation_id':turn,
                     'idempotency_key':turn,'chief_target':CHIEF_TARGET_ID,'chief_ticket':job['ticket']}
        try:
            receipt=self.core_post(payload)
            with self.locked():
                current=self.load(name)
                if receipt.get('call_id')!=call or receipt.get('turn_id')!=turn or receipt.get('target')!=CHIEF_TARGET_ID or not current.get('request_id') or receipt.get('request_id')!=current['request_id'] or receipt.get('payload_hash')!=current['payload_hash']:raise ValueError('unverified_core_call_receipt')
            return self.refresh(current)
        except Exception:
            with self.locked():
                current=self.load(name)
                if current['state']=='submitting':current['state']='uncertain';self.save(name,current)
                return current

    def core_turn(self,body):
        if not isinstance(body,dict) or set(body)!={'call_id','turn_id','target','text','ticket'}:raise ValueError('invalid_core_call_body')
        identifier(body['call_id']);identifier(body['turn_id'])
        with self.locked():
            self.session(body['call_id']);job=self.load(body['turn_id']+'.json')
            if not job or any(job[a]!=body[b] for a,b in [('call_id','call_id'),('turn_id','turn_id'),('target','target'),('text','text'),('ticket','ticket')]):raise ValueError('core_call_binding_mismatch')
        result=self.voice.submit(job['voice_id'],job['text'])
        if not result.get('request_id') or not result.get('payload_hash'):raise ValueError('core_queue_unverified')
        with self.locked():
            current=self.load(job['turn_id']+'.json')
            current.update(request_id=result['request_id'],payload_hash=result['payload_hash'],state=result['status'])
            self.save(job['turn_id']+'.json',current)
        return self.refresh(current)

    def get(self,call,turn):
        identifier(call);identifier(turn)
        with self.locked():
            job=self.load(turn+'.json')
            if not job or job['call_id']!=call:raise ValueError('call_turn_not_found')
        return self.refresh(job)

    def refresh(self,job):
        if not job or not job.get('request_id'):return job
        result=self.voice.get(job['voice_id'])
        if result['request_id']!=job['request_id'] or result['payload_hash']!=job['payload_hash'] or result['target']!=job['target']:raise ValueError('call_receipt_mismatch')
        with self.locked():
            current=self.load(job['turn_id']+'.json');current['state']=result['status']
            if result['status']=='completed':
                current.update(reply=result['reply'],native_turn_id=result['native_turn_id'],response_id=result['response_id'])
                if current['speech_state']=='not_ready':current['speech_state']='ready'
            self.save(current['turn_id']+'.json',current);return current

    @staticmethod
    def public(job):
        return {k:v for k,v in job.items() if k not in ('ticket','text','stop_token','voice_id')}

def core_post(payload):
    from api.argus_route import _pa_core_token, _PA_CORE_WEBHOOK_URL
    import requests
    token=_pa_core_token()
    if not token:raise ValueError('core_call_auth_unavailable')
    response=requests.post(_PA_CORE_WEBHOOK_URL,json=payload,headers={'Authorization':'Bearer '+token},timeout=8,allow_redirects=False)
    if response.status_code!=200:raise ValueError('core_call_unavailable')
    return response.json()

def store():
    from api.chief_product import _bridge
    if _bridge is None:raise ValueError('chief_transport_unavailable')
    return CallStore(_bridge.root/'call',_bridge.request,core_post)
