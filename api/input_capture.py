"""Input-only admission in the existing OWNER slot. No model/session/tool grant.

Metadata retains an unknown stopped/release obligation across process restart.
Only client-observed stopped cleanup can release the exact capture; a separate
live token is never persisted and cannot be restored or renewed from cleanup.
"""
from __future__ import annotations
import hashlib,hmac,io,json,os,re,secrets,stat,time,uuid
from pathlib import Path
SOFT_SECONDS=15
HARD_SECONDS=120
class InputRefused(ValueError):pass

def _id(value):return isinstance(value,str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',value))
def _capture(value):
    try:return isinstance(value,str) and str(uuid.UUID(value))==value
    except (ValueError,TypeError,AttributeError):return False
def _cleanup(value):return isinstance(value,str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{32,128}',value))
def _digest(value):return hashlib.sha256(value.encode()).hexdigest()
def _record_digest(value):return _digest(json.dumps(value,sort_keys=True,separators=(',',':')))
def _epoch(value):return isinstance(value,str) and bool(re.fullmatch('[a-f0-9]{32}',value))
def empty_metadata():return {'version':2,'admission_epoch':secrets.token_hex(16),'active':None,'settled':{}}
class Metadata:
    extra_record_fields=frozenset()
    optional_record_fields=frozenset({'review_project_id'})
    def __init__(self,path):self.path=Path(path)
    def read(self):
        # No runtime missing-file initialization: a lost durable obligation and
        # a never-installed feature are indistinguishable. First adoption must
        # initialize an explicit empty ledger under the operator's idle gate.
        fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd) as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_size>65536:raise InputRefused('Input cleanup receipt custody unavailable.')
            v=json.load(f)
        if not isinstance(v,dict) or set(v)!={'version','admission_epoch','active','settled'} or v['version']!=2 or not _epoch(v['admission_epoch']) or not isinstance(v['settled'],dict) or len(v['settled'])>64:raise InputRefused('Input cleanup metadata invalid.')
        values=list(v['settled'].values())+([v['active']] if v['active'] is not None else [])
        for r in values:
            if (not isinstance(r,dict) or not ({'capture_id','client_id','session_id','cleanup_sha256','created_at_ms','reservation_epoch'}|self.extra_record_fields)<=set(r)<=({'capture_id','client_id','session_id','cleanup_sha256','created_at_ms','reservation_epoch'}|self.extra_record_fields|self.optional_record_fields) or not _capture(r['capture_id']) or not _id(r['client_id']) or r['session_id'] is not None and not _id(r['session_id']) or not re.fullmatch('[a-f0-9]{64}',str(r['cleanup_sha256'])) or type(r['created_at_ms']) is not int or not _epoch(r['reservation_epoch'])):raise InputRefused('Input cleanup record invalid.')
            if 'review_project_id' in r and (r['session_id'] is not None or not _id(r['review_project_id'])):raise InputRefused('Review capture context invalid.')
        if any(key!=r['capture_id'] for key,r in v['settled'].items()):raise InputRefused('Input cleanup identity invalid.')
        return v
    @staticmethod
    def retire(value,record,*,strict_session=False):
        """Retire one generation without depending on an unbounded UUID list."""
        capture=record['capture_id'];saved=value['settled'].get(capture);active=value['active']
        existing=saved or (active if active and active['capture_id']==capture else None)
        if existing:
            if (any(existing[k]!=record[k] for k in ('capture_id','client_id','reservation_epoch')) or not hmac.compare_digest(existing['cleanup_sha256'],record['cleanup_sha256']) or (strict_session and existing['session_id']!=record['session_id'])):raise InputRefused('Cleanup cannot retire another receipt.')
            if saved:return False,False,'already_settled'
            value['active']=None;record=existing;cleared=True;kind='retired_active'
        else:
            if record['reservation_epoch']!=value['admission_epoch']:return False,False,'superseded_generation'
            cleared=False;kind='absent_from_current_custody'
        value['settled'][capture]=record;value['admission_epoch']=secrets.token_hex(16)
        while len(value['settled'])>64:value['settled'].pop(min(value['settled'],key=lambda k:(value['settled'][k]['created_at_ms'],k)))
        return True,cleared,kind
    def save(self,value):
        self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        tmp=self.path.with_name(self.path.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w') as f:json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
            fd=os.open(self.path.parent,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            try:tmp.unlink()
            except FileNotFoundError:pass

class Gate:
    def __init__(self,owner,metadata,*,admission,busy,validate_sid=lambda sid:False,validate_review=lambda project:False,clock=time.monotonic):
        self.owner=owner;self.metadata=metadata;self.admission=admission;self.busy=busy;self.validate_sid=validate_sid;self.validate_review=validate_review;self.clock=clock
    def _read_metadata(self):
        try:return self.metadata.read()
        except Exception as exc:
            # Losing the cleanup record during capture must revoke input power,
            # while leaving an addressable, explicit stopped-recovery obligation.
            # Never change another transport's custody on a metadata failure.
            r=self.owner.lease or {}
            if r.get('transport')=='input_only':
                r.update(expires=0,hard=0,restore_state='metadata_unknown')
            raise InputRefused('Input cleanup metadata unavailable. Stop capture before explicit metadata recovery.') from exc
    def reserve(self,body):
        required={'client_id','session_id','capture_id','cleanup_token','expected_epoch'}
        if (not isinstance(body,dict) or not required<=set(body)<=required|{'review_project_id'} or not _epoch(body['expected_epoch']) or not _id(body['client_id']) or not _capture(body['capture_id']) or not _cleanup(body['cleanup_token']) or body['session_id'] is not None and (not _id(body['session_id']) or not self.validate_sid(body['session_id']))):raise InputRefused('Exact writable input capture request required.')
        review=body.get('review_project_id')
        if 'review_project_id' in body and (body['session_id'] is not None or not _id(review) or not self.validate_review(review)):raise InputRefused('Current governed review capture context required.')
        with self.owner.lock,self.admission():
            intent=getattr(self.owner,'physical_intent',None)
            from api.voice_managed_authority import audio_unsettled
            if audio_unsettled(self.owner):raise InputRefused('Managed audio is active or unresolved.')
            if self.owner.lease or self.owner.native_pending or self.owner.handoffs or getattr(self.owner.device_output,'active',None) or (intent and self.clock()<intent.get('expires',float('inf'))) or self.busy():raise InputRefused('Existing audio or work custody is active or unsettled. Stop it explicitly first.')
            v=self._read_metadata()
            if body['expected_epoch']!=v['admission_epoch']:raise InputRefused('Capture admission generation changed. Stop this attempt; no automatic retry.')
            if v['active'] is not None or body['capture_id'] in v['settled']:raise InputRefused('Capture was already reserved or settled. Cleanup only; never resume or replay.')
            if review is not None and not self.validate_review(review):raise InputRefused('Review capture context changed before admission.')
            now=self.clock();r={'capture_id':body['capture_id'],'client_id':body['client_id'],'session_id':body['session_id'],'cleanup_sha256':_digest(body['cleanup_token']),'created_at_ms':int(time.time()*1000),'reservation_epoch':body['expected_epoch']}
            if review is not None:r['review_project_id']=review
            v['active']=r;v['admission_epoch']=secrets.token_hex(16);self.metadata.save(v) # Durable before live capture authority.
            lease=secrets.token_urlsafe(32)
            self.owner.lease={'sid':body['session_id'],'transport':'input_only','token':lease,'turn':body['capture_id'],'handoff':None,'capture_id':body['capture_id'],'client_id':body['client_id'],'metadata_record_sha256':_record_digest(r),'expires':now+SOFT_SECONDS,'hard':now+HARD_SECONDS,**({'review_project_id':review} if review is not None else {})}
            return {'ok':True,'capture_id':body['capture_id'],'reservation_epoch':body['expected_epoch'],'lease':lease,'expires_in_ms':SOFT_SECONDS*1000,'hard_remaining_ms':HARD_SECONDS*1000,'provider_token':False,'tool_authority':False,**({'review_project_id':review} if review is not None else {})}
    def require(self,body):
        if not isinstance(body,dict) or set(body)!={'client_id','capture_id','lease'}:raise InputRefused('Exact live input receipt required.')
        with self.owner.lock:
            r=self.owner.lease or {};now=self.clock()
            if (r.get('transport')!='input_only' or r.get('capture_id')!=body.get('capture_id') or r.get('client_id')!=body.get('client_id') or not isinstance(body.get('lease'),str) or not hmac.compare_digest(r.get('token',''),body['lease']) or now>=r.get('expires',0) or now>=r.get('hard',0)):
                raise InputRefused('Input capture expired or changed. Stop and clean up this exact capture; nothing was resumed.')
            saved=self._read_metadata().get('active')
            if not saved or not hmac.compare_digest(_record_digest(saved),str(r.get('metadata_record_sha256',''))):
                r.update(expires=0,hard=0,restore_state='metadata_unknown')
                raise InputRefused('Input cleanup record changed. Stop capture; operator metadata inspection is required.')
            if r.get('sid') is not None and not self.validate_sid(r['sid']):
                r.update(expires=0,hard=0,restore_state='bound_target_unavailable')
                raise InputRefused('Selected input conversation is no longer writable. Stop and clean up this exact capture.')
            if saved.get('review_project_id') is not None and not self.validate_review(saved['review_project_id']):
                r.update(expires=0,hard=0,restore_state='review_context_unavailable')
                raise InputRefused('Review capture context changed. Stop and clean up the exact capture.')
            return r
    def renew(self,body):
        with self.owner.lock,self.admission():
            r=self.require(body);r['expires']=min(r['hard'],self.clock()+SOFT_SECONDS)
            return {'ok':True,'capture_id':r['capture_id'],'expires_in_ms':round(max(0,r['expires']-self.clock())*1000),'hard_remaining_ms':round(max(0,r['hard']-self.clock())*1000),**({'review_project_id':r['review_project_id']} if r.get('review_project_id') is not None else {})}
    def cleanup(self,body):
        revoking=isinstance(body,dict) and set(body)=={'client_id','capture_id','cleanup_token','reservation_epoch','permission_revocation'} and body.get('permission_revocation') is True
        stopped=isinstance(body,dict) and set(body)=={'client_id','capture_id','cleanup_token','reservation_epoch','stopped'} and body.get('stopped') is True
        if (not (revoking or stopped) or not _epoch(body['reservation_epoch']) or not _id(body['client_id']) or not _capture(body['capture_id']) or not _cleanup(body['cleanup_token'])):raise InputRefused('Exact stopped cleanup or explicit permission-revocation receipt required.')
        def receipt(**extra):
            result={'ok':True,'capture_id':body['capture_id'],'reservation_epoch':body['reservation_epoch'],'cleanup_acknowledged':True,'hardware_closed_verified':False,**extra}
            if revoking:result.update(permission_revoked=True,os_capture_state='unknown',new_capture_requires_explicit_gesture=True)
            return result
        with self.owner.lock:
            value=self._read_metadata();active=value['active'];lease=self.owner.lease or {}
            matching=bool(active and active['capture_id']==body['capture_id'])
            if matching and (lease.get('transport')!='input_only' or lease.get('capture_id')!=body['capture_id']):raise InputRefused('Different audio custody exists; cleanup did not clear it.')
            if active is None and lease.get('transport')=='input_only':
                lease.update(expires=0,hard=0,restore_state='metadata_unknown');raise InputRefused('Input cleanup record is missing. Stop capture; operator inspection required.')
            record={'capture_id':body['capture_id'],'client_id':body['client_id'],'session_id':None,'cleanup_sha256':_digest(body['cleanup_token']),'created_at_ms':int(time.time()*1000),'reservation_epoch':body['reservation_epoch']}
            changed,cleared,kind=self.metadata.retire(value,record)
            if cleared:lease.update(expires=0,hard=0,permission_revoked=True)
            if changed:self.metadata.save(value)
            if cleared:self.owner.lease=None
            return receipt(**{kind:True})

def metadata():
    from api.config import STATE_DIR
    return Metadata(Path(STATE_DIR)/'biggy-input-capture.json')
def _biggy_startup_instance():
    # Scope this protocol's missing-ledger hold to the immutable named instance,
    # without inferring or changing the app's multi-profile isolation posture.
    from api.profiles import _INITIAL_HERMES_HOME
    home=Path(_INITIAL_HERMES_HOME or '').expanduser()
    return home.parent.name=='profiles' and home.name=='biggy'
def restore_owner(owner):
    """Read only. A restart can restore cleanup obligation, never capture power."""
    source=metadata()
    if not _biggy_startup_instance():
        try:source.path.lstat()
        except FileNotFoundError:return # Virgin non-Biggy neighbors are untouched.
        except OSError:pass # Existing but inaccessible obligations remain unknown.
    try:r=source.read()['active']
    except Exception:
        owner.lease={'transport':'input_only','sid':None,'turn':'unknown_input_cleanup','capture_id':None,'expires':0,'hard':0,'token':secrets.token_urlsafe(32),'restore_state':'metadata_unknown'};return
    if r is not None:
        owner.lease={'transport':'input_only','sid':r['session_id'],'turn':r['capture_id'],'capture_id':r['capture_id'],'client_id':r['client_id'],'expires':0,'hard':0,'token':secrets.token_urlsafe(32),'restore_state':'unknown_after_restart'}
def unsettled():
    import sys
    module=sys.modules.get('api.biggy_realtime');owner=getattr(module,'OWNER',None)
    return bool(owner and (owner.lease or {}).get('transport') in {'input_only','retained_output'})

def gate(handler=None):
    from api.biggy_realtime import OWNER
    from api.chief_gui.native_call import voice_admission
    from api.routes import get_session,_session_is_subagent_view_only
    from api import config
    def valid(sid):
        try:
            s=get_session(sid,metadata_only=True)
            return s.profile=='biggy' and not getattr(s,'read_only',False) and not _session_is_subagent_view_only(sid)
        except (KeyError,ValueError,TypeError):return False
    def busy():
        # Never wait on stream/run locks while OWNER is held. Unknown vetoes.
        for lock,rows in ((config.STREAMS_LOCK,config.STREAMS),(config.ACTIVE_RUNS_LOCK,config.ACTIVE_RUNS)):
            if not lock.acquire(blocking=False):return True
            try:
                if rows:return True
            finally:lock.release()
        return False
    return Gate(OWNER,metadata(),admission=voice_admission,busy=busy,validate_sid=valid,validate_review=lambda project:review_context_allowed(handler,project))

def review_context_allowed(handler,project_id):
    from api import routes
    from api.profiles import get_active_profile_name
    if handler is None or not _id(project_id):return False
    project=next((p for p in routes.load_projects() if str(p.get('project_id') or '')==project_id),None)
    if not project or project.get('profile')!='biggy' or (project.get('review') or {}).get('review_owner')!='smedley':return False
    sid=str((project.get('review') or {}).get('session_id') or '')
    if sid:return routes._authorize_biggy_smedley_review_dialog_access(handler,project,sid,emit_error=False)
    return get_active_profile_name()=='biggy'

def _review_scope(body):
    if not isinstance(body,dict):return False
    if body.get('review_project_id') is not None:return _id(body.get('review_project_id')) and body.get('session_id') is None
    try:
        value=metadata().read();record=value['settled'].get(body.get('capture_id')) or value['active']
        return bool(record and record.get('review_project_id') and record['capture_id']==body.get('capture_id') and record['client_id']==body.get('client_id'))
    except Exception:return False

def _authenticated(handler,*,mutating,review=False):
    from api.auth import is_auth_enabled
    from api.profiles import get_active_profile_name
    from api.routes import _check_same_origin_browser_request,_check_csrf
    return bool(is_auth_enabled() and (get_active_profile_name()=='biggy' or review and get_active_profile_name()=='smedley') and _check_same_origin_browser_request(handler,require_provenance=True) and (not mutating or _check_csrf(handler)))

def handle(handler,operation,body,*,respond):
    if not _authenticated(handler,mutating=True,review=_review_scope(body)):return respond(handler,{'error':'Existing authenticated Biggy/review input control required.'},status=403)
    try:
        current=gate(handler)
        result={'reserve':current.reserve,'renew':current.renew,'release':current.cleanup,'recover':lambda value:recover_unknown(value,current)}[operation](body)
        if operation in {'release','recover'}:
            with current.owner.lock:
                if current.owner.lease is None:
                    from api.retained_output import restore_owner as restore_output
                    restore_output(current.owner)
        return respond(handler,result)
    except KeyError:return respond(handler,{'error':'Unknown bounded input capture operation.'},status=404)
    except Exception:
        return respond(handler,{'error':'Input capture is unavailable, expired or unsettled. Stop capture and retain its exact cleanup receipt; no input was resumed.','recovery':'exact_stopped_cleanup_or_operator_metadata_recovery','hardware_closed_verified':False},status=409)

def admission_info(handler,*,respond):
    if not _authenticated(handler,mutating=False,review=True):return respond(handler,{'error':'Authenticated input admission read required.'},status=403)
    try:
        current=gate(handler)
        with current.owner.lock:
            value=current.metadata.read()
            return respond(handler,{'read_only':True,'admission_epoch':value['admission_epoch'],'unsettled':bool(value['active'] or current.owner.lease),'input_authority':False,'new_capture_requires_explicit_gesture':True})
    except Exception:return respond(handler,{'error':'Input admission metadata is unknown. No new permission was created.','read_only':True,'input_authority':False},status=409)

class _Body(io.BytesIO):
    def write(self,data):
        if self.tell()+len(data)>65536:raise InputRefused('Bounded transcription response required.')
        return super().write(data)
class _Response:
    def __init__(self,original,check):self.original=original;self.wfile=_Body();self.status=None;self._assert_input_capture=check
    def __getattr__(self,key):return getattr(self.original,key)
    def send_response(self,status,*a):self.status=status
    def send_header(self,*a):pass
    def end_headers(self):pass

def guarded_transcribe(handler,transcribe,*,respond):
    """Browser only. Existing enrolled Phone/Watch internal ASR stays separate."""
    receipt={'client_id':handler.headers.get('X-Biggy-Input-Client'),'capture_id':handler.headers.get('X-Biggy-Input-Capture'),'lease':handler.headers.get('X-Biggy-Input-Lease')}
    if not _authenticated(handler,mutating=True,review=_review_scope(receipt)):return respond(handler,{'error':'Authenticated exact input transcription receipt required.'},status=403)
    current=gate(handler)
    def check():
        if not _authenticated(handler,mutating=True,review=_review_scope(receipt)):raise InputRefused('Input profile/authentication changed during transcription.')
        current.require(receipt)
        from api.chief_gui.native_call import call_active
        if call_active():raise InputRefused('Chief audio is active or unknown. Browser transcription was not admitted.')
    try:
        check();capture=_Response(handler,check);transcribe(capture);check()
        if capture.status is None:raise InputRefused('No transcription disposition.')
        body=json.loads(capture.wfile.getvalue())
        if not isinstance(body,dict):raise InputRefused('Invalid transcription disposition.')
        return respond(handler,body,status=capture.status)
    except Exception:return respond(handler,{'error':'Input capture expired or changed before transcription delivery. Stop and clean up; nothing was resent.','auto_resend':False},status=409)

def _raw_metadata(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_size>65536:raise InputRefused('Metadata needs operator path/permission repair.')
        raw=f.read(65537)
    if len(raw)>65536:raise InputRefused('Metadata needs operator size repair.')
    return raw

def recovery_info(current=None):
    current=current or gate()
    with current.owner.lock:
        lease=current.owner.lease or {}
        if lease.get('transport')!='input_only' or lease.get('restore_state')!='metadata_unknown':return {'recovery_available':False,'hardware_closed_verified':False,'reason':'exact_cleanup_receipt_required'}
        try:
            raw=_raw_metadata(current.metadata.path)
            try:current.metadata.read()
            except (ValueError,UnicodeError):pass
            else:return {'recovery_available':False,'hardware_closed_verified':False,'reason':'metadata_now_valid_requires_inspection'}
            return {'recovery_available':True,'hardware_closed_verified':False,'reason':'stop_recording_then_explicit_input_only_recovery','metadata_sha256':hashlib.sha256(raw).hexdigest()}
        except Exception:return {'recovery_available':False,'hardware_closed_verified':False,'reason':'operator_path_or_permission_repair_required'}

def recover_unknown(body,current=None):
    """Explicit owner Stop recovery only; never a new capture/work permission."""
    if (not isinstance(body,dict) or set(body)!={'expected_metadata_sha256','stopped','confirm_input_only_recovery'} or body['stopped'] is not True or body['confirm_input_only_recovery'] is not True or not re.fullmatch('[a-f0-9]{64}',str(body['expected_metadata_sha256']))):raise InputRefused('Explicit already-stopped input-only recovery required.')
    current=current or gate()
    with current.owner.lock:
        info=recovery_info(current)
        if info.get('recovery_available') is not True or not hmac.compare_digest(info['metadata_sha256'],body['expected_metadata_sha256']):raise InputRefused('Recovery source/custody changed; nothing was cleared.')
        raw=_raw_metadata(current.metadata.path)
        if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),body['expected_metadata_sha256']):raise InputRefused('Recovery bytes changed; nothing was cleared.')
        archive=current.metadata.path.with_name('biggy-input-capture.corrupt.'+uuid.uuid4().hex+'.json')
        fd=os.open(archive,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        current.metadata.save(empty_metadata())
        current.owner.lease=None
        return {'ok':True,'input_permission_recovered':True,'new_capture_required':True,'hardware_closed_verified':False,'preserved_corrupt_sha256':body['expected_metadata_sha256']}
