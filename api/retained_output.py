"""Biggy retained-row output authority. No input, provider token or tool grant.

One exact source row and playback UUID own the existing OWNER audio slot.
The private cleanup ledger survives restart; live capabilities never do.
"""
from __future__ import annotations
import hashlib,hmac,io,json,logging,secrets,time,uuid
from email.message import Message
from pathlib import Path
from api.input_capture import Metadata as BaseMetadata,empty_metadata,_biggy_startup_instance,_capture,_cleanup,_digest,_id,_record_digest,_epoch
from api.result_audio_chunks import ChunkStore,ChunkRefused,segment

SOFT_SECONDS=35
HARD_SECONDS=600
PURPOSES={'local_voice_final','listen','auto_read','review_smedley'}
ENGINES={'browser','native_tts','existing_voice','sidecar'}
class OutputRefused(ValueError):pass
class Metadata(BaseMetadata):
    extra_record_fields=frozenset({'namespace'})
    optional_record_fields=frozenset()
    def read(self):
        value=super().read()
        if any(record['namespace'] not in {'biggy','review_smedley'} for record in list(value['settled'].values())+([value['active']] if value['active'] else [])):raise OutputRefused('Output namespace is unavailable.')
        return value


def row_request_id(row):
    return row.get('request_id') or row.get('biggy_native_request_id') or (row.get('voice_timing') or {}).get('request_id')
def _hash(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def source_row(session,selector,*,initial=True,sanitize=None,location_validator=None):
    """Current authoritative text; caller prose is never a replacement source."""
    if getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False):raise OutputRefused('Writable Biggy source conversation required.')
    if not isinstance(selector,dict):raise OutputRefused('Exact retained assistant selector required.')
    rows=session.messages
    if set(selector)=={'request_id'}:
        rid=selector['request_id']
        if not isinstance(rid,str) or not 1<=len(rid)<=200:raise OutputRefused('Invalid source request identity.')
        matches=[(i,r) for i,r in enumerate(rows) if isinstance(r,dict) and r.get('role')=='assistant' and row_request_id(r)==rid]
        if len(matches)!=1:raise OutputRefused('Retained assistant request is missing or ambiguous.')
        index,row=matches[0]
    elif set(selector)=={'index','content_sha256','revision'}:
        index=selector['index']
        if type(index) is not int or not 0<=index<len(rows):raise OutputRefused('Retained assistant index changed.')
        row=rows[index]
        if initial and selector['revision']!=getattr(session,'updated_at',None):raise OutputRefused('Conversation revision changed. Select the current reply again.')
        if not isinstance(selector['content_sha256'],str) or not hmac.compare_digest(selector['content_sha256'],_digest(str(row.get('content','')))):raise OutputRefused('Retained reply content changed.')
    else:raise OutputRefused('Native request ID or exact index/hash/revision required.')
    if not isinstance(row,dict) or row.get('role')!='assistant' or not isinstance(row.get('content'),str) or not row['content'].strip():raise OutputRefused('Retained assistant text required.')
    if row.get('delivery_state') not in (None,'completed') or (row.get('biggy_realtime') or {}).get('state')=='pending':raise OutputRefused('A pending or failed reply is not an output source.')
    text=row.get('spoken_text')
    if row.get('backend')=='argus_document_location' or row.get('answer_mode')=='document_location' or (row.get('retrieval_receipt') or {}).get('backend')=='argus_document_location':
        if not row.get('document_route') or row.get('backend')!='argus_document_location' or row.get('answer_mode')!='document_location' or row.get('model_used','missing') is not None:raise OutputRefused('Document qualification flags are inconsistent.')
        receipt=row.get('retrieval_receipt') or {}
        if location_validator is None:
            from api.rag_document_location_route import validated_location_reply
            location_validator=validated_location_reply
        reply,cites=location_validator({'answer_mode':'document_location','model_used':None,'status':'LOCATED' if row.get('citations') else 'NEEDS_REVIEW','citations':row.get('citations') or []},receipt.get('target'))
        if row['content']!='**A.R.G.U.S.:** '+reply or receipt.get('citations')!=cites:raise OutputRefused('Current document provenance changed.')
        text=('Located '+cites[0]['source'].rsplit('/',1)[-1]+', PDF page '+str(cites[0]['pdf_page'])+'. The original document link is in this conversation.') if cites else reply
    elif not isinstance(text,str) or not text.strip():
        if sanitize is None:
            from api.smedley_document_route import sanitize_for_spoken_output
            sanitize=sanitize_for_spoken_output
        text=sanitize(row['content'])
    if not isinstance(text,str) or not text.strip() or len(text)>24000:raise OutputRefused('Retained speech is empty or exceeds the bounded output contract.')
    # Output progress is intentionally excluded: writing a playback receipt must
    # not change this immutable source identity. Source/voice changes must.
    binding=_hash({'index':index,'request_id':row_request_id(row),'timestamp':row.get('timestamp'),'content':row['content'],'speech_text':text,
                   'voice_personality':row.get('voice_personality'),'assistant_identity':row.get('assistant_identity'),
                   'citations':row.get('citations'),'retrieval_receipt':row.get('retrieval_receipt'),
                   'backend':row.get('backend'),'document_route':row.get('document_route'),'answer_mode':row.get('answer_mode'),'model_used':row.get('model_used'),
                   'tts_owner':row.get('tts_owner'),'delivery_state':row.get('delivery_state'),'source':row.get('source'),'local_voice_request':row.get('local_voice_request')})
    return {'row':row,'index':index,'text':text,'binding':binding,'request_id':row_request_id(row)}

class OutputGate:
    def __init__(self,owner,metadata,chunks,*,source,admission,busy=lambda:False,persist=lambda sid,row:None,hardware_settle=None,namespace='biggy',clock=time.monotonic):
        self.owner=owner;self.metadata=metadata;self.chunks=chunks;self.source=source;self.admission=admission;self.busy=busy;self.persist=persist;self.hardware_settle=hardware_settle;self.clock=clock;self.namespace=namespace
    def _read(self):
        try:return self.metadata.read()
        except Exception as exc:
            lease=self.owner.lease or {}
            if lease.get('transport')=='retained_output':lease.update(expires=0,hard=0,restore_state='metadata_unknown')
            raise OutputRefused('Output cleanup metadata is unavailable. Stop playback and preserve its cleanup receipt.') from exc
    @staticmethod
    def _key(lease):
        return {k:lease.get(k) for k in ('sid','transport','client_id','playback_id','purpose','source_binding')}
    def claim(self,body):
        if (not isinstance(body,dict) or set(body)!={'session_id','client_id','playback_id','cleanup_token','purpose','selector','expected_epoch'} or not _epoch(body['expected_epoch']) or not _id(body['session_id']) or not _id(body['client_id']) or not _capture(body['playback_id']) or not _cleanup(body['cleanup_token']) or body['purpose'] not in PURPOSES):raise OutputRefused('Exact retained output claim required.')
        review_selector=isinstance(body['selector'],dict) and set(body['selector'])=={'project_id','reply_id','prepared_sha256'}
        if review_selector!=(body['purpose']=='review_smedley'):raise OutputRefused('Review output requires its separate governed namespace.')
        projection=self.source(body['session_id'],body['selector'],initial=True)
        with self.owner.lock,self.admission():
            intent=getattr(self.owner,'physical_intent',None)
            from api.voice_managed_authority import audio_unsettled
            if audio_unsettled(self.owner):raise OutputRefused('Managed audio is active or unresolved.')
            if self.owner.lease or self.owner.native_pending or self.owner.handoffs or getattr(self.owner.device_output,'active',None) or (intent and self.clock()<intent.get('expires',float('inf'))) or self.busy():raise OutputRefused('Existing input, output or work custody is active or unsettled.')
            current=self.source(body['session_id'],body['selector'],initial=False)
            if current['binding']!=projection['binding']:raise OutputRefused('Retained output source changed before admission.')
            value=self._read()
            if body['expected_epoch']!=value['admission_epoch']:raise OutputRefused('Output admission generation changed. No automatic retry.')
            if value['active'] is not None or body['playback_id'] in value['settled']:raise OutputRefused('Playback identity was already active or settled. Nothing was replayed.')
            if self.chunks.progress(body['session_id'],body['playback_id'],projection['text']) is not None:raise OutputRefused('Playback was already attempted. Nothing was replayed.')
            row=projection['row'];assignments=row.get('retained_output_assignments') or {}
            if body['purpose']=='local_voice_final':
                request=row.get('local_voice_request') or {}
                if not row.get('local_voice_result') or request.get('client_id')!=body['client_id'] or request.get('request_id')!=projection['request_id']:raise OutputRefused('Exact retained local Voice request/client required.')
            if not isinstance(assignments,dict):raise OutputRefused('Output assignment metadata unavailable.')
            if body['purpose']!='listen' and assignments.get(body['purpose']):raise OutputRefused('Automatic output for this retained reply was already assigned.')
            now=self.clock();record={'capture_id':body['playback_id'],'client_id':body['client_id'],'session_id':body['session_id'],'cleanup_sha256':_digest(body['cleanup_token']),'created_at_ms':int(time.time()*1000),'reservation_epoch':body['expected_epoch'],'namespace':'review_smedley' if body['purpose']=='review_smedley' else 'biggy'}
            value['active']=record;value['admission_epoch']=secrets.token_hex(16);self.metadata.save(value)
            token=secrets.token_urlsafe(32)
            self.owner.lease={'transport':'retained_output','sid':body['session_id'],'client_id':body['client_id'],'playback_id':body['playback_id'],'purpose':body['purpose'],
                'token':token,'turn':body['playback_id'],'handoff':None,'selector':body['selector'],'source_binding':projection['binding'],'metadata_record_sha256':_record_digest(record),
                'expires':now+SOFT_SECONDS,'hard':now+HARD_SECONDS}
            if body['purpose']!='listen':row['retained_output_assignments']={**assignments,body['purpose']:body['playback_id']}
            row['retained_output_delivery']={'playback_id':body['playback_id'],'purpose':body['purpose'],'state':'not_attempted','completed_chars':0,'total_chars':len(projection['text']),'completed_playback_text':'','evidence':'no_playback_receipt'}
            self.persist(body['session_id'],row)
            return {'ok':True,'session_id':body['session_id'],'client_id':body['client_id'],'playback_id':body['playback_id'],'reservation_epoch':body['expected_epoch'],'lease':token,
                    'speech_text':projection['text'],'total_chars':len(projection['text']),'source_binding':projection['binding'],'source_request_id':projection['request_id'],
                    'source_speaker':'smedley' if body['purpose']=='review_smedley' else 'argus' if row.get('voice_personality')=='argus' else 'biggy',
                    'expires_in_ms':SOFT_SECONDS*1000,'hard_remaining_ms':HARD_SECONDS*1000,'input_authority':False,'tool_authority':False,'provider_token':False}
    def require(self,body,*,receipt_only=False):
        if not isinstance(body,dict) or not {'session_id','client_id','playback_id','lease'}<=set(body):raise OutputRefused('Exact live output receipt required.')
        with self.owner.lock:
            lease=self.owner.lease or {};now=self.clock()
            if (lease.get('transport')!='retained_output' or any(lease.get(k)!=body.get(v) for k,v in (('sid','session_id'),('client_id','client_id'),('playback_id','playback_id')))
                    or not isinstance(body.get('lease'),str) or not hmac.compare_digest(lease.get('token',''),body['lease']) or (not receipt_only and (now>=lease.get('expires',0) or now>=lease.get('hard',0)))):raise OutputRefused('Output ownership expired or changed. Stop and clean up; do not replay.')
            record=self._read()['active']
            if not record or not hmac.compare_digest(_record_digest(record),lease['metadata_record_sha256']):
                lease.update(expires=0,hard=0,restore_state='metadata_unknown');raise OutputRefused('Output cleanup identity changed. Stop playback.')
            try:projection=self.source(lease['sid'],lease['selector'],initial=False)
            except Exception as exc:
                lease.update(expires=0,hard=0,restore_state='source_unavailable');raise OutputRefused('Retained source unavailable. Stop playback; exact cleanup remains available.') from exc
            if projection['binding']!=lease['source_binding']:
                lease.update(expires=0,hard=0,restore_state='source_changed');raise OutputRefused('Retained source changed. No replacement audio was admitted.')
            return lease,projection
    def renew(self,body):
        with self.owner.lock,self.admission():
            lease,_=self.require(body);lease['expires']=min(lease['hard'],self.clock()+SOFT_SECONDS)
            return {'ok':True,'session_id':lease['sid'],'client_id':lease['client_id'],'playback_id':lease['playback_id'],'expires_in_ms':round(max(0,lease['expires']-self.clock())*1000),'hard_remaining_ms':round(max(0,lease['hard']-self.clock())*1000)}
    def reserve_segment(self,body):
        if set(body)!={'session_id','client_id','playback_id','lease','offset','engine'} or body['engine'] not in ENGINES:raise OutputRefused('Exact authoritative segment request required.')
        with self.owner.lock,self.admission():
            lease,source=self.require(body)
            if lease['purpose']=='review_smedley' and body['engine']!='sidecar':raise OutputRefused('Review Smedley uses its fixed governed sidecar voice.')
            if lease['purpose']=='local_voice_final' and body['engine'] not in {'existing_voice','sidecar'}:raise OutputRefused('Local Voice final uses existing Austin/qualified Argus and Room/Headset output.')
            if lease.get('engine') not in (None,body['engine']):raise OutputRefused('Playback engine changed within an attempt.')
            lease['engine']=body['engine'];identity={**self._key(lease),'engine':body['engine']}
            chunk=self.chunks.reserve(lease['sid'],lease['playback_id'],source['text'],body['offset'],identity)
            return {'ok':True,'session_id':lease['sid'],'client_id':lease['client_id'],'playback_id':lease['playback_id'],**chunk}
    def finish_segment(self,body):
        if set(body)!={'session_id','client_id','playback_id','lease','offset','next_offset','state'}:raise OutputRefused('Exact output chunk receipt required.')
        with self.owner.lock:
            lease,source=self.require(body,receipt_only=True)
            if lease.get('engine')=='sidecar' and body['state']=='completed':
                operations=[op for op in self.chunks.sidecar_operations(lease['sid'],lease['playback_id']) if op.get('offset')==body['offset'] and op.get('next_offset')==body['next_offset']]
                terminal=(operations[0].get('terminal_receipt') or {}) if len(operations)==1 else {}
                if terminal.get('state')!='completed' or terminal.get('terminal') is not True or terminal.get('waited') is not True or terminal.get('returncode')!=0 or type(terminal.get('playback_started_at')) not in (int,float):raise OutputRefused('Sidecar completion requires the matching verified server process receipt.')
            progress=self.chunks.finish(lease['sid'],lease['playback_id'],source['text'],body['offset'],body['next_offset'],body['state'],{**self._key(lease),'engine':lease.get('engine')})
            source['row']['retained_output_delivery']={'playback_id':lease['playback_id'],'purpose':lease['purpose'],'state':'completed' if progress['complete'] else 'chunks_pending' if body['state']=='completed' else body['state'],
                **{k:progress[k] for k in ('completed_chars','total_chars','completed_playback_text')},'evidence':'browser_reported_playback_only'}
            self.persist(lease['sid'],source['row'])
            return {'ok':True,'session_id':lease['sid'],'client_id':lease['client_id'],'playback_id':lease['playback_id'],**progress}
    def reserve_generation(self,body,engine):
        if set(body)!={'session_id','client_id','playback_id','lease','offset','next_offset'}:raise OutputRefused('Exact retained generation receipt required.')
        with self.owner.lock,self.admission():
            lease,source=self.require(body)
            if lease.get('engine')!=engine or engine not in ENGINES-{'browser'}:raise OutputRefused('Output generation engine does not own this attempt.')
            text,end=segment(source['text'],body['offset'],limit=760 if engine=='sidecar' else 2500)
            self.chunks.reserve_generation(lease['sid'],lease['playback_id'],source['text'],body['offset'],body['next_offset'],{**self._key(lease),'engine':engine})
            return text,source['row']
    def observe(self,body):
        if (not isinstance(body,dict) or set(body)!={'session_id','client_id','playback_id','reservation_epoch'} or not _epoch(body['reservation_epoch']) or not _id(body['session_id']) or not _id(body['client_id']) or not _capture(body['playback_id'])):raise OutputRefused('Exact output status identity required.')
        def matched(value):
            record=value['settled'].get(body['playback_id']) or value['active']
            if not record or any(record.get(k)!=body[v] for k,v in (('capture_id','playback_id'),('client_id','client_id'),('session_id','session_id'),('reservation_epoch','reservation_epoch'))):raise OutputRefused('Output status identity unavailable.')
            return record
        with self.owner.lock:
            value=self._read();record=matched(value);fingerprint=_record_digest(record)
            settled=body['playback_id'] in value['settled']
        # Observation only: exact managed status GET cannot retire a journal,
        # renew a capability or clear an OWNER slot. No lock across network I/O.
        try:
            if settled:hardware={'terminal':True,'hardware_obligation':'none'}
            elif self.hardware_settle:hardware=self.hardware_settle(body['session_id'],body['playback_id'],stop=False)
            else:hardware={'terminal':not bool(self.chunks.sidecar_operations(body['session_id'],body['playback_id'])),'hardware_obligation':'active_or_unknown' if self.chunks.sidecar_operations(body['session_id'],body['playback_id']) else 'none'}
        except Exception:hardware={'terminal':False,'hardware_obligation':'active_or_unknown'}
        with self.owner.lock:
            value=self._read();current=matched(value)
            if not hmac.compare_digest(fingerprint,_record_digest(current)):raise OutputRefused('Output status identity changed during observation.')
            lease=self.owner.lease or {};same=lease.get('transport')=='retained_output' and lease.get('playback_id')==body['playback_id'] and lease.get('sid')==body['session_id'] and lease.get('client_id')==body['client_id']
            revoked=bool(same and lease.get('permission_revoked'))
            return {'read_only':True,**body,'state':'settled' if body['playback_id'] in value['settled'] else 'active_or_unknown',
                    'live':bool(same and not revoked and self.clock()<lease.get('expires',0) and self.clock()<lease.get('hard',0)),
                    'permission_revoked':revoked,'hardware_terminal':hardware.get('terminal') is True,'can_retry_cleanup':hardware.get('terminal') is True,
                    'hardware_obligation':hardware.get('hardware_obligation','active_or_unknown'),'acoustic_delivery_verified':False}
    def release(self,body):
        base={'session_id','client_id','playback_id','cleanup_token','reservation_epoch'}
        revoking=isinstance(body,dict) and set(body)==base|{'permission_revocation'} and body.get('permission_revocation') is True
        stopped=isinstance(body,dict) and set(body)==base|{'stopped','state'} and body.get('stopped') is True and body.get('state') in {'completed','interrupted','unknown'}
        if (not (revoking or stopped) or not _epoch(body['reservation_epoch']) or not _id(body['session_id']) or not _id(body['client_id']) or not _capture(body['playback_id']) or not _cleanup(body['cleanup_token'])):raise OutputRefused('Exact stopped cleanup or explicit output permission revocation required.')
        state='unknown' if revoking else body['state']
        def receipt(**extra):return {'ok':True,**{k:body[k] for k in ('session_id','client_id','playback_id','reservation_epoch')},'permission_revoked':revoking,'os_output_state':'unknown','new_playback_requires_explicit_gesture':True,'acoustic_delivery_verified':False,**extra}
        record={'capture_id':body['playback_id'],'client_id':body['client_id'],'session_id':body['session_id'],'cleanup_sha256':_digest(body['cleanup_token']),'created_at_ms':int(time.time()*1000),'reservation_epoch':body['reservation_epoch'],'namespace':self.namespace}
        with self.owner.lock:
            value=self._read();active=value['active'];matching=bool(active and active['capture_id']==body['playback_id'])
            if active is None and (self.owner.lease or {}).get('transport')=='retained_output':raise OutputRefused('Output cleanup record is missing. Operator inspection required.')
            if matching:
                lease=self.owner.lease or {}
                if lease.get('transport')!='retained_output' or lease.get('playback_id')!=body['playback_id']:raise OutputRefused('Different audio custody exists; nothing was cleared.')
                if state=='completed':
                    _,source=self.require({**body,'lease':lease.get('token')},receipt_only=True)
                    progress=self.chunks.progress(lease['sid'],lease['playback_id'],source['text'])
                    if not progress or not progress['complete']:raise OutputRefused('All intended chunks need completed playback receipts.')
            try:changed,cleared,kind=self.metadata.retire(value,record,strict_session=True)
            except ValueError as exc:raise OutputRefused(str(exc)) from exc
            if not cleared:
                if changed:self.metadata.save(value)
                return receipt(cleanup_acknowledged=True,**{kind:True},state='settled_not_delivery_proof',hardware_obligation='none')
            original=self.owner.lease
            if revoking or state!='completed':original.update(expires=0,hard=0,permission_revoked=True)
        # No OWNER/session writer lock across managed status/stop network I/O.
        try:
            if self.hardware_settle:hardware=self.hardware_settle(body['session_id'],body['playback_id'],stop=revoking or state!='completed')
            else:hardware={'terminal':not bool(self.chunks.sidecar_operations(body['session_id'],body['playback_id'])),'hardware_obligation':'none' if not self.chunks.sidecar_operations(body['session_id'],body['playback_id']) else 'active_or_unknown'}
        except Exception:hardware={'terminal':False,'hardware_obligation':'active_or_unknown'}
        with self.owner.lock:
            value=self._read()
            try:changed,cleared,kind=self.metadata.retire(value,record,strict_session=True)
            except ValueError as exc:raise OutputRefused(str(exc)) from exc
            if not cleared:
                if changed:self.metadata.save(value)
                return receipt(cleanup_acknowledged=True,**{kind:True},state='settled_not_delivery_proof',hardware_obligation='none')
            if self.owner.lease is not original:raise OutputRefused('Output custody changed during cleanup; no other slot was cleared.')
            if hardware.get('terminal') is not True:
                original.update(expires=0,hard=0,permission_revoked=True,restore_state='hardware_unsettled')
                return receipt(cleanup_acknowledged=False,permission_revoked=True,hardware_obligation='active_or_unknown',hardware_terminal=False)
            self.metadata.save(value);self.owner.lease=None
            return receipt(cleanup_acknowledged=True,**{kind:True},state=state,hardware_obligation=hardware['hardware_obligation'],hardware_terminal=True)

def output_metadata():
    from api.config import STATE_DIR
    return Metadata(Path(STATE_DIR)/'biggy-retained-output.json')

def restore_owner(owner):
    """No capability restoration or implicit missing-file initialization."""
    source=output_metadata()
    if not _biggy_startup_instance():
        try:source.path.lstat()
        except FileNotFoundError:return
        except OSError:pass
    try:record=source.read()['active']
    except Exception:record={'session_id':None,'capture_id':None,'client_id':None};state='metadata_unknown'
    else:state='unknown_after_restart'
    if record is not None and not owner.lease:
        owner.lease={'transport':'retained_output','sid':record['session_id'],'playback_id':record['capture_id'],'client_id':record['client_id'],'turn':record['capture_id'] or 'unknown_output_cleanup','handoff':None,'token':secrets.token_urlsafe(32),'expires':0,'hard':0,'restore_state':state,'purpose':'review_smedley' if record.get('namespace')=='review_smedley' else None}

def gate(handler):
    from api.biggy_realtime import OWNER
    from api.chief_gui.native_call import voice_admission
    from api import config,routes
    def source(sid,selector,*,initial):
        if isinstance(selector,dict) and set(selector)=={'project_id','reply_id','prepared_sha256'}:
            from api.review_speech_output import source as review_source
            return review_source(handler,sid,selector)
        session=routes.get_session(sid)
        if not routes._session_visible_to_active_profile(session.profile,handler) or routes._session_is_subagent_view_only(sid):raise OutputRefused('Retained source is not writable in this profile.')
        return source_row(session,selector,initial=initial)
    def persist(sid,row):
        writer=routes._get_session_agent_lock(sid)
        if not writer.acquire(blocking=False):raise OutputRefused('Source writer is busy. Output receipt is uncertain; nothing was replayed.')
        try:
            session=routes.get_session(sid)
            if not any(item is row for item in session.messages):raise OutputRefused('Retained source changed before receipt save.')
            session.save()
        finally:writer.release()
    def busy():
        for lock,rows in ((config.STREAMS_LOCK,config.STREAMS),(config.ACTIVE_RUNS_LOCK,config.ACTIVE_RUNS)):
            if not lock.acquire(blocking=False):return True
            try:
                if rows:return True
            finally:lock.release()
        return False
    current=OutputGate(OWNER,output_metadata(),ChunkStore(Path(config.STATE_DIR)/'biggy-retained-output-audio'),source=source,admission=voice_admission,busy=busy,persist=persist,namespace='review_smedley' if routes._get_active_profile_name()=='smedley' else 'biggy')
    from api.sidecar_operation import settle
    current.hardware_settle=lambda sid,playback_id,stop:settle(current,sid,playback_id,stop=stop)
    return current

def _authenticated(handler,*,mutating,review=False):
    from api.auth import is_auth_enabled
    from api.profiles import get_active_profile_name
    from api.routes import _check_same_origin_browser_request,_check_csrf
    return bool(is_auth_enabled() and (get_active_profile_name()=='biggy' or review and get_active_profile_name()=='smedley') and _check_same_origin_browser_request(handler,require_provenance=True) and (not mutating or _check_csrf(handler)))

def _review_namespace(body):
    if not isinstance(body,dict):return False
    if body.get('purpose')=='review_smedley':return True
    try:
        value=output_metadata().read();record=value['settled'].get(body.get('playback_id')) or value['active']
        return bool(record and record['namespace']=='review_smedley' and record['capture_id']==body.get('playback_id') and record['client_id']==body.get('client_id') and record['session_id']==body.get('session_id'))
    except Exception:return False

def handle(handler,operation,body,*,respond):
    if not _authenticated(handler,mutating=True,review=_review_namespace(body)):return respond(handler,{'error':'Existing authenticated Biggy output control required.'},status=403)
    try:
        current=gate(handler)
        callback={'claim':current.claim,'renew':current.renew,'segment':current.reserve_segment,'chunk-finish':current.finish_segment,'release':current.release}.get(operation)
        if callback is None:raise OutputRefused('Unknown bounded output operation.')
        result=callback(body)
        if operation=='release' and result.get('cleanup_acknowledged'):
            # Never erase a second persisted obligation if metadata was damaged
            # or a process restarted with conflicting old protocol records.
            with current.owner.lock:
                if current.owner.lease is None:
                    from api.input_capture import restore_owner as restore_input
                    restore_input(current.owner);restore_owner(current.owner)
        return respond(handler,result)
    except Exception:
        return respond(handler,{'error':'Retained output is unavailable, changed or unsettled. Stop the exact playback and preserve its cleanup receipt; nothing was replayed.','auto_resend':False,'acoustic_delivery_verified':False},status=409)

def status(handler,parsed,*,respond):
    from urllib.parse import parse_qs
    params=parse_qs(parsed.query,keep_blank_values=True)
    if set(params)!={'session_id','client_id','playback_id','reservation_epoch'} or any(len(v)!=1 for v in params.values()):return respond(handler,{'error':'Exact output status identity required.'},status=400)
    body={k:v[0] for k,v in params.items()}
    if not _authenticated(handler,mutating=False,review=_review_namespace(body)):return respond(handler,{'error':'Authenticated Biggy output status required.'},status=403)
    try:
        current=gate(handler)
        # Cleanup-only observation is ledger-bound, not a fresh source grant.
        # A closed/deleted/replaced source must not hide its old hardware hold.
        # Namespace authentication above preserves Biggy-only generic status.
        return respond(handler,current.observe(body))
    except Exception:return respond(handler,{'error':'Output status is unknown. Nothing was resumed.','read_only':True,'auto_resend':False},status=409)

def admission_info(handler,*,respond):
    if not _authenticated(handler,mutating=False,review=True):return respond(handler,{'error':'Authenticated Biggy output admission read required.'},status=403)
    try:
        current=gate(handler)
        with current.owner.lock:
            value=current.metadata.read()
            return respond(handler,{'read_only':True,'admission_epoch':value['admission_epoch'],'unsettled':bool(value['active'] or current.owner.lease),'output_authority':False})
    except Exception:return respond(handler,{'error':'Output admission metadata is unknown. No grant created.','read_only':True,'output_authority':False},status=409)

def proof_headers(handler):
    values={key:handler.headers.get('X-Biggy-Output-'+name) for key,name in (('session_id','Session'),('client_id','Client'),('playback_id','Playback'),('lease','Lease'))}
    for key,name in (('offset','Offset'),('next_offset','Next-Offset')):
        value=handler.headers.get('X-Biggy-Output-'+name)
        if not isinstance(value,str) or not value.isdecimal():raise OutputRefused('Exact output boundary headers required.')
        values[key]=int(value)
    return values

class _AudioBody(io.BytesIO):
    def write(self,data):
        if self.tell()+len(data)>16*1024*1024:raise OutputRefused('Bounded audio envelope exceeded.')
        return super().write(data)
class _Capture:
    def __init__(self,handler,payload):
        self.original=handler;raw=json.dumps(payload).encode();self.rfile=io.BytesIO(raw);self.wfile=_AudioBody();self.status=None;self.response_headers=[]
        self.headers=Message()
        for name,value in handler.headers.items():
            if name.lower()!='content-length' and not name.lower().startswith('x-biggy-output-'):self.headers[name]=value
        self.headers['Content-Length']=str(len(raw))
    def __getattr__(self,key):return getattr(self.original,key)
    def send_response(self,status,*a):self.status=status
    def send_header(self,name,value):self.response_headers.append((name,str(value)))
    def end_headers(self):pass

def _current_check(current,proof):
    with current.owner.lock:
        current.require(proof)
        from api.chief_gui.native_call import call_active
        if call_active():raise OutputRefused('Chief output custody is active or unknown.')

def generate_legacy(handler,parsed,*,renderer,sidecar=False,respond):
    """Keep existing renderer settings, but require exact retained text authority."""
    if not _authenticated(handler,mutating=True,review=_review_namespace({k:handler.headers.get('X-Biggy-Output-'+v) for k,v in (('session_id','Session'),('client_id','Client'),('playback_id','Playback'))})):return respond(handler,{'error':'Authenticated retained output required.'},status=403)
    sent=False;current=None;stage='request'
    try:
        from api.routes import _read_json_request_body
        payload=_read_json_request_body(handler,max_bytes=16384)
        if not isinstance(payload,dict) or set(payload)-({'text','voice_id','wait','assistant_identity','require_jarvis_voice'} if sidecar else {'text','voice','voice_id','rate','pitch','engine'}):raise OutputRefused('Unsupported output renderer fields.')
        if sidecar and payload.get('wait') is not True:raise OutputRefused('Sidecar output requires completion wait.')
        if not sidecar and payload.get('engine','edge') not in {'edge','openai','elevenlabs'}:raise OutputRefused('Existing selected TTS engine is unsupported.')
        from api.security_gate.outbound import enrolled
        if enrolled('biggy'):raise OutputRefused('Existing private output export gate is held.')
        stage='source';proof=proof_headers(handler);current=gate(handler)
        # Shape/text are checked before the one generation attempt is consumed.
        _,source=current.require(proof);text,end=segment(source['text'],proof['offset'],limit=760 if sidecar else 2500)
        if proof['next_offset']!=end or ('text' in payload and payload['text']!=text):raise OutputRefused('Caller text or output boundary differs from retained source.')
        if sidecar and (current.owner.lease or {}).get('purpose')=='review_smedley':
            from api.project_review_speech import SMEDLEY_REVIEW_VOICE_ID
            if payload.get('voice_id') not in (None,'',SMEDLEY_REVIEW_VOICE_ID):raise OutputRefused('Review Smedley cannot replace its governed voice.')
            payload={**payload,'voice_id':SMEDLEY_REVIEW_VOICE_ID}
        elif sidecar and (current.owner.lease or {}).get('purpose')=='local_voice_final':
            from api.biggy_realtime import result_voice_id
            selected_voice=result_voice_id(source['row'])
            if payload.get('voice_id') not in (None,'',selected_voice):raise OutputRefused('Local Voice final cannot replace its existing performing voice.')
            payload={**payload,'voice_id':selected_voice}
        elif (sidecar and (current.owner.lease or {}).get('purpose')=='auto_read'
              and not payload.get('voice_id') and source['row'].get('voice_personality')=='biggy'
              and source['row'].get('assistant_identity')=='biggy'):
            from api.biggy_realtime import result_voice_id
            payload={**payload,'voice_id':result_voice_id(source['row'])}
        elif sidecar and not payload.get('voice_id'):
            from api.argus_route import argus_voice_id
            payload={**payload,'voice_id':argus_voice_id()}
        stage='generation_reserve';text,row=current.reserve_generation(proof,'sidecar' if sidecar else 'native_tts');payload={**payload,'text':text}
        check=lambda:_current_check(current,proof)
        check();started=time.time()
        if sidecar:
            from api.sidecar_operation import start
            stage='managed_sidecar'
            result=start(current,proof,text,payload.get('voice_id'),check=check)
            marker=result.get('playback_started_at')
            if (result.get('state')!='completed' or result.get('terminal') is not True or result.get('waited') is not True or result.get('returncode')!=0 or type(marker) not in (int,float) or not started-2<=marker<=time.time()+1):raise OutputRefused('Sidecar process completion is unknown; no replay.')
            stage='receipt_commit';progress=current.finish_segment({**proof,'state':'completed'})
            result.update(status='completed',output_receipt={k:proof[k] for k in ('session_id','client_id','playback_id','offset','next_offset')},playback_evidence='sidecar_process_completed_only',completed_chars=progress['completed_chars'],total_chars=progress['total_chars'],complete=progress['complete'])
            return respond(handler,result)
        capture=_Capture(handler,payload);renderer(capture,parsed,retained_data=payload,assert_output=check)
        check()
        if capture.status is None:raise OutputRefused('Renderer returned no HTTP disposition.')
        raw=capture.wfile.getvalue()
        if capture.status<300 and not any(name.lower()=='content-type' and value.lower().startswith('audio/') for name,value in capture.response_headers):raise OutputRefused('Renderer returned no qualified audio content.')
        handler.send_response(capture.status)
        for name,value in capture.response_headers:
            if name.lower() not in {'connection','transfer-encoding','content-length','set-cookie'}:handler.send_header(name,value)
        handler.send_header('Content-Length',str(len(raw)))
        for name,key in (('Offset','offset'),('Next-Offset','next_offset')):handler.send_header('X-Biggy-Audio-'+name,str(proof[key]))
        handler.send_header('X-Biggy-Audio-Total-Chars',str(len(source['text'])))
        handler.send_header('Cache-Control','no-store');handler.end_headers();sent=True
        for offset in range(0,len(raw),8192):check();handler.wfile.write(raw[offset:offset+8192])
        return True
    except Exception as exc:
        if sent:handler.close_connection=True;return True
        kind=type(exc).__name__ if type(exc).__name__ in {'OutputRefused','SidecarRefused','AuthorityRefused','ChunkRefused','HTTPError','URLError','TimeoutError','OSError','ValueError'} else 'OtherError'
        logging.getLogger(__name__).warning('Retained speech stage=%s error_class=%s',stage,kind)
        hardware='none'
        if sidecar and current is not None:
            try:
                ops=current.chunks.sidecar_operations(proof['session_id'],proof['playback_id'])
                if ops:hardware='terminal_verified' if all((op.get('terminal_receipt') or {}).get('terminal') is True for op in ops) else 'active_or_unknown'
            except Exception:hardware='active_or_unknown'
        return respond(handler,{'error':'Retained output generation failed, changed or is uncertain. Stop this playback; nothing was retried.','auto_resend':False,'hardware_obligation':hardware},status=409)

def speech(handler,body,*,respond):
    """Existing Austin/Argus bytes under output-only authority, API input off allowed."""
    if not _authenticated(handler,mutating=True):return respond(handler,{'error':'Authenticated retained speech required.'},status=403)
    sent=False
    try:
        current=gate(handler);text,row=current.reserve_generation(body,'existing_voice')
        check=lambda:_current_check(current,body)
        from api.biggy_realtime import open_retained_output_audio,result_speaker
        deadline=time.monotonic()+40
        upstream=open_retained_output_audio(text,row,assert_custody=check)
        with upstream:
            from api.complete_audio import read_complete
            audio=read_complete(upstream,max_bytes=16*1024*1024,check=check,deadline=deadline)
            check();handler.send_response(200);handler.send_header('Content-Type','audio/mpeg');handler.send_header('Content-Length',str(len(audio)));handler.send_header('Cache-Control','no-store');handler.send_header('Connection','close')
            for name,key in (('Offset','offset'),('Next-Offset','next_offset')):handler.send_header('X-Biggy-Audio-'+name,str(body[key]))
            _,source=current.require(body);handler.send_header('X-Biggy-Audio-Total-Chars',str(len(source['text'])));handler.send_header('X-Biggy-Result-Speaker',result_speaker(row));handler.end_headers();sent=True;handler.close_connection=True
            for offset in range(0,len(audio),8192):check();handler.wfile.write(audio[offset:offset+8192]);handler.wfile.flush()
        return True
    except Exception:
        if sent:handler.close_connection=True;return True
        return respond(handler,{'error':'Retained speech unavailable or changed. Nothing was replayed.','auto_resend':False},status=409)
