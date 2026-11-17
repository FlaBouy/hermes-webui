"""Opt-in one-operation hardware speech receipts. No legacy/global stop calls.

All process effects are injected. Pure status never creates, expires or repairs
records. Missing/corrupt state and ambiguous restart remain unknown.
"""
import hashlib,hmac,json,math,os,re,secrets,stat,threading,time,uuid
from pathlib import Path
TERMINAL={'completed','cancelled_before_start','cancelled','not_started_busy','terminated_unknown','error'}
STATES=TERMINAL|{'queued','starting','running','unknown'}
MAX_TEXT_CHARS=800 # Larger input would be silently clipped by the pinned child.
class ManagedRefused(ValueError):pass
def digest(text,voice_id):return hashlib.sha256(json.dumps({'text':text,'voice_id':voice_id or None,'wait':True},sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def _hex(value,length):return isinstance(value,str) and bool(re.fullmatch('[a-f0-9]{'+str(length)+'}',value))
def _uuid(value):
    try:return isinstance(value,str) and str(uuid.UUID(value))==value
    except (ValueError,TypeError,AttributeError):return False
def _token(value):return isinstance(value,str) and bool(re.fullmatch('[A-Za-z0-9_-]{32,128}',value))
def empty_state():return {'version':1,'admission_epoch':secrets.token_hex(16),'active':None,'settled':{}}

class Store:
    def __init__(self,path):self.path=Path(path)
    def read(self):
        fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd) as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_size>131072:raise ManagedRefused('Managed speech state custody unavailable.')
            value=json.load(f)
        if not isinstance(value,dict) or set(value)!={'version','admission_epoch','active','settled'} or value['version']!=1 or not _hex(value['admission_epoch'],32) or not isinstance(value['settled'],dict) or len(value['settled'])>64:raise ManagedRefused('Managed speech state invalid.')
        records=list(value['settled'].values())+([value['active']] if value['active'] is not None else [])
        for r in records:
            if (not isinstance(r,dict) or not _uuid(r.get('operation_id')) or not _hex(r.get('request_digest'),64) or not _hex(r.get('cancel_sha256'),64) or not _hex(r.get('reservation_epoch'),32) or r.get('state') not in STATES or type(r.get('terminal')) is not bool or r['terminal']!=(r['state'] in TERMINAL) or type(r.get('created_at_ms')) is not int or type(r.get('cancel_requested')) is not bool or r.get('process_identity') is not None and not isinstance(r['process_identity'],dict)):raise ManagedRefused('Managed operation receipt invalid.')
            if set(r)-{'operation_id','request_digest','cancel_sha256','reservation_epoch','created_at_ms','state','terminal','process_identity','cancel_requested','launch_started_at_ms','waited','returncode','playback_started_at','evidence'}:raise ManagedRefused('Unexpected managed receipt fields.')
            if r['state']=='completed':
                marker=r.get('playback_started_at')
                if (not isinstance(r.get('process_identity'),dict) or r.get('waited') is not True or type(r.get('returncode')) is not int or r['returncode']!=0 or type(marker) not in (int,float) or not math.isfinite(marker) or marker<=0):raise ManagedRefused('Completed managed playback evidence is invalid.')
        if any(key!=r['operation_id'] for key,r in value['settled'].items()):raise ManagedRefused('Managed speech operation index invalid.')
        if any(not r['terminal'] for r in value['settled'].values()) or value['active'] is not None and value['active']['terminal']:raise ManagedRefused('Managed speech terminal custody invalid.')
        if value['active'] is not None and value['active']['operation_id'] in value['settled']:raise ManagedRefused('Managed active and terminal identities overlap.')
        return value
    def save(self,value):
        self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);tmp=self.path.with_name(self.path.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w') as f:json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path);fd=os.open(self.path.parent,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            try:tmp.unlink()
            except FileNotFoundError:pass

def public(record):
    return {k:record.get(k) for k in ('operation_id','request_digest','reservation_epoch','state','terminal','waited','returncode','playback_started_at','evidence')}

class Manager:
    def __init__(self,store,*,launch,identify,wait,stop,group_empty,admitted=lambda:False,launch_lock=None):
        self.store=store;self.launch=launch;self.identify=identify;self.wait=wait;self.stop_process=stop;self.group_empty=group_empty;self.admitted=admitted;self.lock=threading.RLock();self.processes={};self.launch_lock=launch_lock or threading.RLock()
    def admission(self):
        with self.lock:
            value=self.store.read()
            return {'read_only':True,'protocol':'managed_speech_v1','max_text_chars':MAX_TEXT_CHARS,'admission_epoch':value['admission_epoch'],'unsettled':value['active'] is not None,'speech_authority':False}
    def blocks_legacy(self):
        """Pure fail-closed local slot check; not an OS/Chief idle assertion."""
        with self.lock:
            try:return bool(self.store.read()['active'] or self.processes)
            except Exception:return True
    def _identity(self,body,*,speak=False):
        required={'operation_id','request_digest','cancel_token','reservation_epoch'}
        if speak:required={'operation_id','request_digest','cancel_token','expected_epoch','text','voice_id','wait'}
        if not isinstance(body,dict) or set(body)!=required or not _uuid(body['operation_id']) or not _hex(body['request_digest'],64) or not _token(body['cancel_token']) or not _hex(body['expected_epoch' if speak else 'reservation_epoch'],32):raise ManagedRefused('Exact managed speech identity required.')
        if speak and (body['wait'] is not True or not isinstance(body['text'],str) or not 1<=len(body['text'])<=MAX_TEXT_CHARS or not body['text'].strip() or body['voice_id'] is not None and (not isinstance(body['voice_id'],str) or not re.fullmatch('[A-Za-z0-9_-]{8,64}',body['voice_id'])) or body['request_digest']!=digest(body['text'],body['voice_id'])):raise ManagedRefused('Managed speech text/voice digest invalid.')
    def _lookup(self,value,body):
        op=body['operation_id'];record=value['active'] if value['active'] and value['active']['operation_id']==op else value['settled'].get(op)
        if record:
            expected=body.get('expected_epoch',body.get('reservation_epoch'))
            if record['request_digest']!=body['request_digest'] or record['reservation_epoch']!=expected or not hmac.compare_digest(record['cancel_sha256'],hashlib.sha256(body['cancel_token'].encode()).hexdigest()):raise ManagedRefused('Managed operation scope/capability mismatch.')
        return record
    @staticmethod
    def _retired(body):
        return {'operation_id':body['operation_id'],'request_digest':body['request_digest'],'reservation_epoch':body.get('reservation_epoch',body.get('expected_epoch')),'state':'retired_generation','terminal':True,'evidence':'old_generation_cannot_start'}
    def _settle(self,value,record,result,*,clear_active):
        # A late waiter must never rewrite an earlier terminal disposition or B.
        prior=value['settled'].get(record['operation_id'])
        if prior is not None:return public(prior)
        active=value['active']
        if clear_active and (active is None or active['operation_id']!=record['operation_id']):raise ManagedRefused('Managed active operation changed; nothing was retired.')
        record.update({k:v for k,v in result.items() if k in {'state','terminal','waited','returncode','playback_started_at','evidence'}})
        value['settled'][record['operation_id']]=record
        if clear_active:value['active']=None
        value['admission_epoch']=secrets.token_hex(16)
        while len(value['settled'])>64:value['settled'].pop(min(value['settled'],key=lambda key:(value['settled'][key]['created_at_ms'],key)))
        self.store.save(value);self.processes.pop(record['operation_id'],None);return public(record)
    def _finish(self,value,record,result):
        prior=value['settled'].get(record['operation_id'])
        if prior is not None:return public(prior)
        active=value['active']
        if active is None or active['operation_id']!=record['operation_id']:raise ManagedRefused('Managed operation changed before completion.')
        record=active;identity=record.get('process_identity')
        terminal=isinstance(result,dict) and result.get('terminal') is True and result.get('state') in TERMINAL
        if terminal and (record['state'] not in {'queued','starting'} or result['state']=='completed'):
            try:terminal=isinstance(identity,dict) and self.group_empty(identity) is True
            except Exception:terminal=False
        if terminal and result['state']=='completed':
            marker=result.get('playback_started_at')
            terminal=(result.get('waited') is True and type(result.get('returncode')) is int and result['returncode']==0 and type(marker) in (int,float) and math.isfinite(marker) and record.get('launch_started_at_ms',record['created_at_ms'])/1000-2<=marker<=time.time()+1)
            if terminal and record.get('cancel_requested'):result={**result,'state':'cancelled','evidence':'owned_process_finished_after_stop'}
        if not terminal:
            record.update(state='unknown',terminal=False,evidence='hardware_terminal_not_verified');self.store.save(value);return public(record)
        return self._settle(value,record,result,clear_active=True)
    def run(self,body):
        self._identity(body,speak=True)
        with self.lock:
            value=self.store.read();prior=self._lookup(value,body)
            if prior:return {**public(prior),'duplicate_receipt':True}
            if body['expected_epoch']!=value['admission_epoch']:raise ManagedRefused('Managed speech admission generation changed; no retry.')
            if value['active'] is not None:raise ManagedRefused('Another managed hardware operation is unsettled.')
            record={'operation_id':body['operation_id'],'request_digest':body['request_digest'],'cancel_sha256':hashlib.sha256(body['cancel_token'].encode()).hexdigest(),'reservation_epoch':body['expected_epoch'],'created_at_ms':int(time.time()*1000),'state':'queued','terminal':False,'process_identity':None,'cancel_requested':False}
            value['active']=record;value['admission_epoch']=secrets.token_hex(16);self.store.save(value)
        # This window deliberately permits a matching stop to cancel queued
        # work. A duplicate request never creates another executor.
        if not self.launch_lock.acquire(blocking=False):
            with self.lock:
                value=self.store.read();record=self._lookup(value,body)
                if record is None:return self._retired(body)
                return self._finish(value,record,{'state':'not_started_busy','terminal':True,'waited':False,'evidence':'launch_slot_busy_no_process'})
        proc=None
        try:
            try:
                with self.lock:
                    value=self.store.read();record=self._lookup(value,body)
                    if record is None:return self._retired(body)
                    if record['terminal']:return public(record)
                    if not self.admitted():return self._finish(value,record,{'state':'not_started_busy','terminal':True,'waited':False,'evidence':'no_process_launched'})
                    record.update(state='starting',launch_started_at_ms=int(time.time()*1000));self.store.save(value)
                proc=self.launch(body['text'],body['voice_id'])
                with self.lock:
                    value=self.store.read();record=self._lookup(value,body)
                    if proc is None:return self._finish(value,record,{'state':'not_started_busy','terminal':True,'waited':False,'evidence':'no_process_launched'})
                    self.processes[body['operation_id']]=proc
                    identity=self.identify(proc)
                    if not isinstance(identity,dict):raise ManagedRefused('Owned process identity unavailable.')
                    record.update(state='running',process_identity=identity);self.store.save(value);cancel=record['cancel_requested']
            finally:self.launch_lock.release()
            result=self.stop_process(proc,identity) if cancel else self.wait(proc,identity,self.admitted)
            with self.lock:
                value=self.store.read();record=self._lookup(value,body)
                if record is None:return self._retired(body)
                return self._finish(value,record,result)
        except Exception:
            with self.lock:
                value=self.store.read();record=self._lookup(value,body)
                if record is None:return self._retired(body)
                if record['terminal']:return public(record)
                record.update(state='unknown',terminal=False,evidence='launch_or_terminal_uncertain');self.store.save(value)
                return public(record)
    def mark_global_stop(self):
        """Only the existing explicit global-stop adapter calls this internally.

        Caller holds the shared launch lock. This method never signals a PID;
        a starting/running/unknown operation remains held for terminal proof.
        """
        with self.lock:
            value=self.store.read();record=value['active']
            if record is None:
                value['admission_epoch']=secrets.token_hex(16);self.store.save(value);return
            record['cancel_requested']=True
            if record['state']=='queued':return self._finish(value,record,{'state':'cancelled_before_start','terminal':True,'waited':False,'evidence':'explicit_global_stop_before_start'})
            self.store.save(value);return public(record)
    def observe(self,operation_id,request_digest,reservation_epoch):
        if not _uuid(operation_id) or not _hex(request_digest,64) or not _hex(reservation_epoch,32):raise ManagedRefused('Exact managed operation status required.')
        with self.lock:
            value=self.store.read();record=value['active'] if value['active'] and value['active']['operation_id']==operation_id else value['settled'].get(operation_id)
            if record:
                if record['request_digest']!=request_digest or record['reservation_epoch']!=reservation_epoch:raise ManagedRefused('Managed status digest/generation mismatch.')
                result=public(record)
                if not record['terminal'] and record.get('process_identity'):
                    try:
                        if self.group_empty(record['process_identity']) is True:result.update(state='terminated_unknown',terminal=True,evidence='verified_owned_group_empty',retirement_required=True)
                    except Exception:pass
                return {**result,'read_only':True}
            if reservation_epoch!=value['admission_epoch']:return {'read_only':True,'operation_id':operation_id,'request_digest':request_digest,'reservation_epoch':reservation_epoch,'state':'retired_generation','terminal':True,'evidence':'old_generation_cannot_start'}
            return {'read_only':True,'operation_id':operation_id,'request_digest':request_digest,'reservation_epoch':reservation_epoch,'state':'not_admitted','terminal':False}
    def stop(self,body):
        self._identity(body)
        with self.lock:
            value=self.store.read();record=self._lookup(value,body)
            if record is None:
                if body['reservation_epoch']!=value['admission_epoch']:return {'operation_id':body['operation_id'],'request_digest':body['request_digest'],'reservation_epoch':body['reservation_epoch'],'state':'retired_generation','terminal':True,'evidence':'old_generation_cannot_start'}
                record={'operation_id':body['operation_id'],'request_digest':body['request_digest'],'cancel_sha256':hashlib.sha256(body['cancel_token'].encode()).hexdigest(),'reservation_epoch':body['reservation_epoch'],'created_at_ms':int(time.time()*1000),'state':'cancelled_before_start','terminal':True,'process_identity':None,'cancel_requested':True}
                return self._settle(value,record,{'state':'cancelled_before_start','terminal':True,'waited':False,'evidence':'exact_cancel_before_admission'},clear_active=False)
            if record['terminal']:return {**public(record),'duplicate_receipt':True}
            record['cancel_requested']=True
            if record['state']=='queued':return self._finish(value,record,{'state':'cancelled_before_start','terminal':True,'waited':False,'evidence':'exact_queued_cancellation'})
            identity=record.get('process_identity');proc=self.processes.get(body['operation_id'])
            if identity:
                try:
                    if self.group_empty(identity) is True:return self._finish(value,record,{'state':'terminated_unknown','terminal':True,'waited':True,'evidence':'verified_owned_group_empty'})
                except Exception:pass
            self.store.save(value)
            if proc is None or identity is None:return public(record) # Ambiguous restart never authorizes a signal.
        result=self.stop_process(proc,identity)
        with self.lock:
            value=self.store.read();record=self._lookup(value,body)
            if record is None:return self._retired(body)
            if record['terminal']:return public(record)
            return self._finish(value,record,result)
