"""Isolated existing-handler reuse. No route/listener/client/credential enrollment.
Production factory is gated and uncalled; tests inject synthetic host handlers.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from email.message import Message
from io import BytesIO
import hashlib, json, uuid
import re
from .ptt_contract.admission import Ledger, Rejected, validate
from .terminal_reconcile import reconcile_terminal_receipts
from .scoped_chat_response import ScopedChatBody
from .latency_trace import span
from .direct_conversation_receipt import direct_receipt_result
from .ptt_contract.backend import opencode_payload_digest, Binding, native_status, opencode_status


@dataclass(frozen=True)
class Target:
    owner: str
    profile: str
    conversation: str
    peer: str
    epoch: str
    expires_at: datetime

    def validate(self, peer, epoch, now):
        if (self.profile != 'biggy' or self.peer != peer or self.epoch != epoch
                or self.expires_at.tzinfo is None or now >= self.expires_at
                or any(not isinstance(v,str) or not v or len(v)>128 for v in
                       (self.owner,self.profile,self.conversation,self.peer))):
            raise Rejected('target_binding_not_admitted')
        if str(uuid.UUID(epoch)) != epoch:
            raise Rejected('invalid_epoch')


class BoundedBody(BytesIO):
    def write(self, data):
        if self.tell()+len(data)>65536:
            raise Rejected('existing_response_too_large')
        return super().write(data)


class CaptureHandler:
    """Capture only existing JSON response, delegate request context unchanged.
    Never return/log cookies/auth headers; never create an independent HTTP client.
    """
    def __init__(self, original, *, body=b'', content_type=None, expected_chat=None):
        self.original=original;self.rfile=BytesIO(body);self.wfile=ScopedChatBody(*expected_chat) if expected_chat is not None else BoundedBody()
        self.status=None;self.response_headers={};self._pending_set_cookies=[]
        self.headers=Message()
        for k,v in original.headers.items():
            if k.lower() not in {'content-type','content-length','accept-encoding'}:
                self.headers[k]=v
        self.headers['Content-Length']=str(len(body))
        if content_type:self.headers['Content-Type']=content_type
    def __getattr__(self, name):return getattr(self.original,name)
    def send_response(self,status,*args):self.status=status
    def send_header(self,key,value):
        # In particular, do not retain pending Set-Cookie or authentication values.
        if key.lower() in {'content-type','content-encoding'}:self.response_headers[key.lower()]=value
    def end_headers(self):pass
    def json(self):
        if self.status is None or self.response_headers.get('content-encoding'):
            raise Rejected('existing_response_unqualified')
        value=json.loads(self.wfile.getvalue())
        if not isinstance(value,dict):raise Rejected('existing_object_response_required')
        return self.status,value


def multipart_wav(audio):
    # Never include a supplied filename, arbitrary form field, cloud provider, or auth secret.
    boundary='biggy-ptt-'+uuid.uuid4().hex
    body=(f'--{boundary}\r\nContent-Disposition: form-data; name="local_only"\r\n\r\ntrue\r\n'
          f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="watch.wav"\r\n'
          'Content-Type: audio/wav\r\n\r\n').encode()+audio+f'\r\n--{boundary}--\r\n'.encode()
    return body,'multipart/form-data; boundary='+boundary


class ReuseJournal(Ledger):
    """Extends the existing task-local metadata ledger; no audio/text/auth storage."""
    def __init__(self,path):
        super().__init__(path)
        self.db.execute('''CREATE TABLE IF NOT EXISTS watch_binding(
          owner TEXT,rid TEXT,profile TEXT,epoch TEXT,audio_hash TEXT,chat_digest TEXT,
          peer TEXT,conversation TEXT,native_input_hash TEXT,native_thread_id TEXT,native_turn_id TEXT,http_start_seen INTEGER DEFAULT 0,
          PRIMARY KEY(owner,rid))''')
    def ensure_diagnostics(self):
        self.db.execute('CREATE TABLE IF NOT EXISTS watch_phase(owner TEXT,rid TEXT,phase TEXT,reason TEXT,PRIMARY KEY(owner,rid))')
    def phase(self,owner,rid,phase,reason=None):
        allowed={'preflight','uuid_check','asr','chat_intent','chat_start','terminal'}
        if phase not in allowed:raise Rejected('phase_allowlist')
        if reason is not None and (not isinstance(reason,str) or len(reason)>96 or not re.fullmatch('[a-z0-9_]+',reason)):raise Rejected('reason_allowlist')
        self.ensure_diagnostics()
        self.db.execute('INSERT INTO watch_phase VALUES(?,?,?,?) ON CONFLICT(owner,rid) DO UPDATE SET phase=excluded.phase,reason=excluded.reason',(owner,rid,phase,reason))
    def phase_row(self,owner,rid):
        self.ensure_diagnostics();row=self.db.execute('SELECT phase,reason FROM watch_phase WHERE owner=? AND rid=?',(owner,rid)).fetchone()
        return dict(row) if row else None
    def fail_before_chat(self,owner,rid,reason):
        # A durable nonnull chat digest precedes every possible backend start.
        # Never release an unknown/post-intent request or replay any audio.
        self.ensure_diagnostics()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            b=self.binding(owner,rid)
            if b is None or b['chat_digest'] is not None:raise Rejected('chat_intent_may_exist')
            changed=self.db.execute("UPDATE requests SET state='failed',sequence=sequence+1 WHERE owner=? AND rid=? AND state IN ('dispatch_intent','uncertain')",(owner,rid)).rowcount
            if changed:self.phase(owner,rid,'terminal',reason)
            self.db.execute('COMMIT');return bool(changed)
        except Exception:
            if self.db.in_transaction:self.db.execute('ROLLBACK')
            raise
    def binding(self,owner,rid):
        row=self.db.execute('SELECT * FROM watch_binding WHERE owner=? AND rid=?',(owner,rid)).fetchone()
        return dict(row) if row else None
    def bind(self,target,rid,audio_hash):
        if str(uuid.UUID(rid))!=rid or len(audio_hash)!=64 or any(c not in '0123456789abcdef' for c in audio_hash):raise Rejected('binding_identity')
        self.db.execute('INSERT INTO watch_binding VALUES(?,?,?,?,?,NULL,?,?,NULL,NULL,NULL,0)',
                        (target.owner,rid,target.profile,target.epoch,audio_hash,target.peer,target.conversation))
    def chat_digest(self,owner,rid,value):
        self.db.execute('UPDATE watch_binding SET chat_digest=? WHERE owner=? AND rid=?',(value,owner,rid))
    def record_start(self,target,rid,packet):
        self.db.execute('UPDATE watch_binding SET http_start_seen=1 WHERE owner=? AND rid=?',(target.owner,rid))
        grant=packet.get('core_admission_receipt');timing=packet.get('timing')
        if (isinstance(grant,dict) and isinstance(timing,dict) and packet.get('delivery_state')=='completed'
                and timing.get('request_id')==rid and grant.get('request_id')==rid
                and grant.get('scope_hash')==hashlib.sha256((target.profile+':'+target.conversation).encode()).hexdigest()
                and grant.get('status')=='accepted' and grant.get('native_rpc_allowed') is True
                and isinstance(grant.get('input_hash'),str) and re.fullmatch('[0-9a-f]{64}',grant['input_hash'])
                and timing.get('native_thread_id') and timing.get('native_turn_id')):
            self.db.execute('UPDATE watch_binding SET native_input_hash=?,native_thread_id=?,native_turn_id=? WHERE owner=? AND rid=?',
                            (grant['input_hash'],timing['native_thread_id'],timing['native_turn_id'],target.owner,rid))
    def seal_native_core_receipt(self,target,rid,snapshot):
        # UUID was verified unused and this journal permits one guarded submit.
        # Bind once to the EXISTING Core-authorized resolved-input receipt, which
        # is authoritative even when asynchronous HTTP start returns only stream ID.
        binding=Binding(target.owner,target.profile,target.conversation,rid,snapshot.get('input_hash'))
        row=snapshot.get('row')
        verified=native_status(binding,target.owner,row,snapshot.get('admission'),snapshot.get('disposition'))
        if verified.get('submission_accepted') is not True:return False
        self.db.execute('UPDATE watch_binding SET native_input_hash=?,native_thread_id=?,native_turn_id=? WHERE owner=? AND rid=? AND native_input_hash IS NULL',
            (snapshot['input_hash'],row['native_thread_id'],row['native_turn_id'],target.owner,rid))
        return True
    def seal_direct_discussion_receipt(self,target,rid,snapshot):
        result=direct_receipt_result(target,rid,snapshot);binding=self.binding(target.owner,rid);proof=snapshot['direct_receipt']
        if not binding or proof.get('chat_digest')!=binding['chat_digest']:return False
        if any(binding[k]!=v for k,v in {'profile':target.profile,'peer':target.peer,'conversation':target.conversation,'epoch':target.epoch}.items()):return False
        changed=self.db.execute('UPDATE watch_binding SET native_input_hash=?,native_thread_id=?,native_turn_id=? WHERE owner=? AND rid=? AND native_input_hash IS NULL AND chat_digest=?',
          (proof['input_hash'],proof['native_thread_id'],proof['native_turn_id'],target.owner,rid,binding['chat_digest'])).rowcount
        return bool(changed)
    def uncertain(self,owner,rid):
        self.db.execute("UPDATE requests SET state='uncertain',sequence=sequence+1 WHERE owner=? AND rid=? AND state='dispatch_intent'",(owner,rid))
    def settle(self,owner,rid,state):
        if state not in {'complete','failed','cancelled'}:return
        self.db.execute("UPDATE requests SET state=?,sequence=sequence+1 WHERE owner=? AND rid=? AND state!=?",(state,owner,rid,state))


def manifest(envelope, now):
    keys={'request','epoch','createdAt','durationMs','wavBytes','sha256'}
    if not isinstance(envelope,dict) or set(envelope)!=keys:
        raise Rejected('audio_envelope_allowlist')
    if type(envelope['createdAt']) is not int or type(envelope['wavBytes']) is not int or envelope['wavBytes']>960044:
        raise Rejected('bounded_audio_required')
    created=datetime.fromtimestamp(envelope['createdAt']/1000,timezone.utc)
    return {'protocol_version':1,'request_id':envelope['request'],'content_type':'audio/wav',
            'codec':'pcm_s16le','sample_rate_hz':16000,'channels':1,'byte_length':envelope['wavBytes'],
            'duration_ms':envelope['durationMs'],'sha256':envelope['sha256'],
            'created_at_utc':created.isoformat(),'expires_at_utc':(created+timedelta(seconds=120)).isoformat(),
            'enrollment_epoch':envelope['epoch']}


@dataclass(frozen=True)
class Ports:
    authorize: object       # existing handler+target auth/profile/CSRF admission
    transcribe: object      # existing handle_transcribe(CaptureHandler), local_only enforced
    chat_start: object      # actual existing native_turn -> _handle_chat_start
    observe: object         # scoped internal receipt+reply snapshot, never public shortened GET
    cancel: object          # existing bound control, or explicit uncertain if not qualified
    request_unused: object  # must positively exclude an old same-UUID backend receipt
    before_audio: object = lambda handler,target: True
    authorize_receipt: object = None  # existing owner/profile/session visibility, no old voice grant
    publish_terminal: object = None  # existing scoped session invalidation, never focus/input
    publish_progress: object = None  # admitted metadata only, before blocking ASR/chat
    prepare_text: object = lambda text:text  # same existing route normalization, before body digest


class ExistingWebUiReuse:
    def __init__(self,journal,ports,clock=None):self.journal,self.ports,self.clock=journal,ports,clock or (lambda:datetime.now(timezone.utc))
    def _auth(self,handler,target,peer,epoch,now):
        target.validate(peer,epoch,now)
        if self.ports.authorize(handler,target) is not True:
            raise Rejected('existing_authenticated_host_required')
    def _publish_verified_terminal(self,target,rid,state,previous):
        publisher=self.ports.publish_terminal
        if state not in {'complete','failed','cancelled'}or state==previous or not callable(publisher):return
        try:publisher(target,rid,state)
        except Exception:pass  # delivery result is durable; notification cannot trigger replay
    def _status(self,handler,target,rid,audio_hash):
        row=self.journal.status(target.owner,rid);binding=self.journal.binding(target.owner,rid)
        if not row:return {'state':'uncertain','retry_submit':False,'reason':'receipt_missing'}
        if (not binding or binding['epoch']!=target.epoch or binding['profile']!=target.profile
                or binding['audio_hash']!=audio_hash or binding['peer']!=target.peer
                or binding['conversation']!=target.conversation):
            raise Rejected('scoped_receipt_binding')
        if row['state']=='cancelled':return {'state':'cancelled','retry_submit':False}
        if row['state']=='failed':
            diagnostic=self.journal.phase_row(target.owner,rid)
            if diagnostic in ({'phase':'terminal','reason':'opencode_prepare_omitted_no_dispatch'},{'phase':'terminal','reason':'ordinary_reply_identity_rejected'},{'phase':'terminal','reason':'owner_closed_outcome_unknown'}):
                return {'state':'failed','retry_submit':False,'reason':diagnostic['reason']}
        if not binding['chat_digest']:
            diagnostic=self.journal.phase_row(target.owner,rid)
            if row['state']=='failed':return {'state':'failed','retry_submit':False,'reason':(diagnostic or {}).get('reason') or 'stopped_before_chat'}
            return {'state':'uncertain','retry_submit':False,'reason':'asr_or_start_intent_unresolved'}
        try:
            snapshot=self.ports.observe(handler,target,rid,binding['chat_digest'])
            if snapshot.get('runtime') in {'opencode','document_location'} and snapshot.get('input_hash')!=binding['chat_digest']:
                raise Rejected('original_chat_body_digest')
            if snapshot.get('runtime')=='native_direct':
                if not binding['native_input_hash']:
                    if not self.journal.seal_direct_discussion_receipt(target,rid,snapshot):return {'state':'uncertain','retry_submit':False,'reason':'direct_discussion_receipt_not_verified'}
                    binding=self.journal.binding(target.owner,rid)
                if snapshot.get('input_hash')!=binding['native_input_hash']or any(snapshot.get('row',{}).get(k)!=binding[k]for k in ['native_thread_id','native_turn_id']):raise Rejected('direct_discussion_bound_turn_conflict')
                result=direct_receipt_result(target,rid,snapshot)
                self.journal.settle(target.owner,rid,result['state']);self._publish_verified_terminal(target,rid,result['state'],row['state']);return result
            if snapshot.get('runtime')=='native' and not binding['native_input_hash']:
                if not self.journal.seal_native_core_receipt(target,rid,snapshot):
                    return {'state':'submitting' if binding['http_start_seen'] else 'uncertain','retry_submit':False,'reason':'native_core_admission_not_verified'}
                binding=self.journal.binding(target.owner,rid)
            if snapshot.get('runtime')=='native' and snapshot.get('input_hash')!=binding['native_input_hash']:
                raise Rejected('native_resolved_input_binding_conflict')
            if snapshot.get('runtime')=='native' and any(snapshot.get('row',{}).get(k)!=binding[k] for k in ['native_thread_id','native_turn_id']):
                raise Rejected('native_turn_receipt_mismatch')
            result=project_scoped_reply(target,rid,snapshot)
            self.journal.settle(target.owner,rid,result['state'])
            if result.get('reason')=='governed_read_no_verified_answer':
                self.journal.phase(target.owner,rid,'terminal',result['reason'])
            self._publish_verified_terminal(target,rid,result['state'],row['state'])
            return result
        except Exception:
            return {'state':'submitting' if binding['http_start_seen'] and not binding['native_input_hash'] else 'uncertain','retry_submit':False,'reason':'existing_scoped_receipt_not_ready'}
    def status(self,handler,target,peer,rid,epoch,audio_hash,*,now):
        self._auth(handler,target,peer,epoch,now)
        return self._status(handler,target,rid,audio_hash)
    def _reconcile_terminal_receipts(self,handler,target,rid):
        authorization=self.ports.authorize_receipt
        if not callable(authorization):return 0
        def original_terminal(binding):
            # Expired deliberately: this context is ONLY an original receipt identity.
            # Never validate it as live enrollment or call start/cancel/transcribe.
            original=Target(binding['owner'],binding['profile'],binding['conversation'],binding['peer'],binding['epoch'],datetime.fromtimestamp(0,timezone.utc))
            if authorization(handler,original) is not True:return None
            snapshot=self.ports.observe(handler,original,binding['rid'],binding['chat_digest'])
            if snapshot.get('runtime') in {'opencode','document_location'}:
                if snapshot.get('input_hash')!=binding['chat_digest']:return None
            elif snapshot.get('runtime')=='native':
                if binding['native_input_hash']:
                    if snapshot.get('input_hash')!=binding['native_input_hash']:return None
                    if any(snapshot.get('row',{}).get(k)!=binding[k] for k in ['native_thread_id','native_turn_id']):return None
                from .terminal_noanswer import qualify
                negative=qualify(original,binding['rid'],snapshot)
                if negative is not None:return negative['state']
                if not binding['native_input_hash'] or snapshot.get('input_hash')!=binding['native_input_hash']:return None
                if any(snapshot.get('row',{}).get(k)!=binding[k] for k in ['native_thread_id','native_turn_id']):return None
            elif snapshot.get('runtime')=='native_direct':
                proof=snapshot.get('direct_receipt',{})
                if proof.get('chat_digest')!=binding['chat_digest']:return None
                return direct_receipt_result(original,binding['rid'],snapshot).get('state')
            else:return None
            return project_scoped_reply(original,binding['rid'],snapshot).get('state')
        return reconcile_terminal_receipts(self.journal.db,owner=target.owner,profile=target.profile,peer=target.peer,exclude_request=rid,observe_terminal=original_terminal)
    def submit(self,handler,target,peer,envelope,audio,*,now):
        with span(envelope.get('request') if isinstance(envelope,dict) else None,'ingress'):
            self._auth(handler,target,peer,envelope.get('epoch') if isinstance(envelope,dict) else None,now)
            m=manifest(envelope,now);validate(m,audio,now);rid=m['request_id']
            self._reconcile_terminal_receipts(handler,target,rid)
            row=self.journal.admit(target.owner,peer,target.conversation,m,audio,now)
            if row['state']!='accepted':return self._status(handler,target,rid,m['sha256'])
            try:self.journal.mark_dispatch_intent(target.owner,rid)
            except Rejected:return self._status(handler,target,rid,m['sha256'])
            self.journal.bind(target,rid,m['sha256'])
            phase='preflight'
            try:
                if self.ports.publish_progress is not None and self.ports.publish_progress(self.journal,target,rid) is False:
                    return self._status(handler,target,rid,m['sha256'])
                self.journal.phase(target.owner,rid,phase)
                if self.ports.before_audio(handler,target) is not True:
                    self.journal.fail_before_chat(target.owner,rid,'existing_voice_or_session_busy')
                    return {'state':'failed','retry_submit':False,'reason':'existing_voice_or_session_busy'}
                phase='uuid_check';self.journal.phase(target.owner,rid,phase)
                if self.ports.request_unused(handler,target,rid) is not True:
                    self.journal.fail_before_chat(target.owner,rid,'backend_uuid_not_verified_unused')
                    return {'state':'failed','retry_submit':False,'reason':'backend_uuid_not_verified_unused'}
                phase='asr';self.journal.phase(target.owner,rid,phase)
                body,kind=multipart_wav(audio);capture=CaptureHandler(handler,body=body,content_type=kind)
                with span(rid,'asr'):
                    self.ports.transcribe(capture)
                status,result=capture.json()
                text=result.get('transcript')
                if status!=200 or result.get('ok') is not True or not isinstance(text,str) or not 1<=len(text.strip())<=8000:
                    reason='no_speech_detected' if status==200 and result.get('ok') is True and isinstance(text,str) and not text.strip() else result.get('error_code','local_asr_unqualified')
                    self.journal.fail_before_chat(target.owner,rid,reason)
                    return {'state':'failed','retry_submit':False,'reason':reason}
                # Cancellation before start prevents forwarding an already captured transcript.
                if self.journal.status(target.owner,rid)['state']!='dispatch_intent':
                    return {'state':'cancel_requested','retry_submit':False,'reason':'cancel_overtook_asr'}
                self._auth(handler,target,peer,envelope['epoch'],self.clock())
                prepared=self.ports.prepare_text(text.strip())
                if not isinstance(prepared,str)or not 1<=len(prepared.strip())<=8000:raise Rejected('chat_text_preparation')
                chat={'session_id':target.conversation,'request_id':rid,'message':prepared.strip()}
                # No browser/pedal speech flags, forced runtime/provider, attachments or caller owner fields.
                self.journal.chat_digest(target.owner,rid,opencode_payload_digest(chat))
                phase='chat_intent';self.journal.phase(target.owner,rid,phase)
                capture=CaptureHandler(handler,expected_chat=(target.conversation,rid))
                with span(rid,'conversation_call'):
                    self.ports.chat_start(capture,chat)
                code,packet=capture.json()
                # HTTP acceptance/start/stream metadata never proves completed work.
                if code not in {200,202}:
                    from .terminal_noanswer import accepted_http
                    if code==409 and accepted_http(packet,target,rid):
                        # HTTP flags are a hint only. _status independently reads
                        # exact saved native/Core/notice proof under current auth.
                        self._auth(handler,target,peer,envelope['epoch'],self.clock())
                        terminal=self._status(handler,target,rid,m['sha256'])
                        if terminal.get('state')=='failed' and terminal.get('reason')=='governed_read_no_verified_answer':
                            return terminal
                    safe=packet.get('error_code')
                    reason=safe if safe in {'cancelled_before_chat_start','opencode_reservation_refused'} else 'existing_start_http_'+str(code)
                    self.journal.phase(target.owner,rid,'chat_intent',reason)
                    self.journal.uncertain(target.owner,rid)
                    return {'state':'uncertain','retry_submit':False,'reason':'existing_route_refused_or_uncertain'}
                self.journal.record_start(target,rid,packet)
                phase='chat_start';self.journal.phase(target.owner,rid,phase)
                return self._status(handler,target,rid,m['sha256'])
            except Exception as exc:
                if phase in {'preflight','uuid_check','asr'}:
                    reason=phase+'_error'
                    if isinstance(exc,Rejected) and re.fullmatch('[a-z0-9_]{1,70}',exc.code):reason=phase+'_'+exc.code
                    self.journal.fail_before_chat(target.owner,rid,reason)
                    return {'state':'failed','retry_submit':False,'reason':reason}
                self.journal.uncertain(target.owner,rid)
                self.journal.phase(target.owner,rid,phase,'post_intent_outcome_unknown')
                return {'state':'uncertain','retry_submit':False,'reason':'existing_ingress_outcome_unknown'}
    def cancel(self,handler,target,peer,rid,epoch,audio_hash,*,now):
        self._auth(handler,target,peer,epoch,now)
        binding=self.journal.binding(target.owner,rid)
        if binding and (binding['epoch']!=epoch or binding['audio_hash']!=audio_hash or binding['peer']!=peer
                        or binding['conversation']!=target.conversation):raise Rejected('cancel_binding')
        if binding is None:self.journal.bind(target,rid,audio_hash)
        row=self.journal.cancel(target.owner,rid)
        if row['state']=='cancelled':return {'state':'cancelled','retry_submit':False,'undo_claimed':False}
        if row['state'] in {'complete','failed'}:return self._status(handler,target,rid,audio_hash) | {'undo_claimed':False}
        if not binding or not binding['chat_digest']:
            return {'state':'cancel_requested','retry_submit':False,'undo_claimed':False}
        try:
            result=self.ports.cancel(handler,target,rid,binding['chat_digest'])
            if result.get('state')=='cancelled' and result.get('scope')=='prestart_only':
                self.journal.settle(target.owner,rid,'cancelled')
            return result | {'retry_submit':False,'undo_claimed':False}
        except Exception:return {'state':'uncertain','retry_submit':False,'undo_claimed':False}


def project_scoped_reply(target,rid,snapshot):
    """Existing internal receipt maps; never trust phone-returned ownership/stream IDs."""
    if not isinstance(snapshot,dict):raise Rejected('internal_snapshot_required')
    runtime=snapshot.get('runtime');row=snapshot.get('row');input_hash=snapshot.get('input_hash')
    binding=Binding(target.owner,target.profile,target.conversation,rid,input_hash)
    if runtime=='document_location':
        proof=snapshot.get('document_location_receipt')
        if (not isinstance(proof,dict) or proof.get('request_id')!=rid or proof.get('session_id')!=target.conversation
                or proof.get('input_hash')!=input_hash or proof.get('completion_scope')!='verified_document_location_only'
                or proof.get('core_admission_created') is not False):raise Rejected('document_location_proof_missing')
        return {**proof,'text':bounded_text(proof.get('text')),'retry_submit':False}
    if runtime=='native':
        result=native_status(binding,target.owner,row,snapshot.get('admission'),snapshot.get('disposition'))
        if result.get('submission_accepted'):
            from .terminal_noanswer import qualify
            negative=qualify(target,rid,snapshot)
            if negative is not None:return negative
        if result.get('submission_accepted') and result['state']=='uncertain' and row.get('state')=='accepted':
            result=result | {'state':'processing'}
        # Ordinary discussion receipt is separate from completion of governed tools.
        if (result['submission_accepted'] and row.get('state')=='completed'
                and row.get('conversation_direct') is True and not row.get('governed_plan')
                and row.get('reply','').strip() not in {'','AGENT_TURN'}):
            return result | {'state':'complete','text':bounded_text(row['reply']),
                             'completion_scope':'discussion_only_not_governed_action'}
    elif runtime=='opencode':
        result=opencode_status(binding,target.owner,row,snapshot.get('journal'))
    else:raise Rejected('actual_runtime_required')
    if result['state']=='complete':
        reply=snapshot.get('reply')
        # Final text needs its own same-request/stream provenance, not just a terminal journal.
        if (not isinstance(reply,dict) or reply.get('request_id')!=rid or reply.get('session_id')!=target.conversation
                or reply.get('input_hash')!=input_hash or reply.get('final_answer_recorded') is not True
                or runtime=='opencode' and reply.get('stream_id')!=row.get('stream_id')):
            return result | {'state':'uncertain','reason':'completed_reply_not_scoped','retry_submit':False}
        return result | {'text':bounded_text(reply.get('text')),'retry_submit':False}
    return result | {'retry_submit':False}


def bounded_text(text):
    if not isinstance(text,str) or not text.strip() or len(text.encode())>10000:raise Rejected('bounded_final_text_required')
    return text


def publish_admitted_progress(journal,target,rid,*,publish):
    """Expose only the already admitted fresh bound ingress, never a model answer."""
    from . import presentation
    presentation.ensure(journal.db)
    journal.db.execute('BEGIN IMMEDIATE')
    try:
        row=journal.status(target.owner,rid);binding=journal.binding(target.owner,rid)
        if (row is None or binding is None or row['device']!=target.peer or row['conversation']!=target.conversation
                or any(binding[k]!=getattr(target,k)for k in ('profile','epoch','peer','conversation'))):
            raise Rejected('progress_scope')
        if row['state']!='dispatch_intent' or binding['chat_digest'] is not None:
            journal.db.execute('COMMIT');return False
        changed=presentation.record(journal.db,target,rid,0,'processing','request_processing')
        journal.db.execute('COMMIT')
    except BaseException:
        if journal.db.in_transaction:journal.db.execute('ROLLBACK')
        raise
    if changed:
        try:publish('watch_ptt:'+rid,profile=target.profile,session_id=target.conversation)
        except Exception:pass  # Committed metadata remains pollable; notification never gates voice.
    return True


def start_with_existing_reservation(handler,body,*,session,handle_post,native_turn,chat_start,respond):
    """Reuse the mandatory existing OpenCode prepare/start sequence, never bypass its fence.
    Called for a NEW admitted PTT request only. No retry or historical replay.
    """
    def guarded():
        if getattr(session,'agent_runtime','hermes')=='opencode':
            from urllib.parse import urlparse
            prepare_body=json.dumps({'chat':body},ensure_ascii=False,allow_nan=False).encode()
            capture=CaptureHandler(handler,body=prepare_body,content_type='application/json')
            capture.path='/api/opencode/start-reservation';capture.command='POST'
            handle_post(capture,urlparse(capture.path))
            code,packet=capture.json()
            if (code!=200 or packet.get('session_id')!=body['session_id']
                    or packet.get('request_id')!=body['request_id'] or packet.get('state')!='prepared'):
                reason='cancelled_before_chat_start' if code==200 and packet.get('state')=='cancelled' else 'opencode_reservation_refused'
                return respond(handler,{'error_code':reason,'auto_resend':False},status=409)
        return chat_start(handler,body)
    return native_turn(handler,body,guarded,respond,
        profile_for=lambda sid:session.profile if sid==session.session_id else None)


def bind_existing_routes(*,authorize_owner=None,local_asr_qualified=None,transcribe_override=None,observe=None,cancel=None,request_unused=None,production_activation=False):
    """Concrete existing function assembly, held until production activation approval.
    No credential entry/token creation/session login or existing runtime import now.
    observe/cancel require scoped internal readers, not an invented public endpoint.
    """
    if production_activation is not True:raise Rejected('production_activation_not_approved')
    if not callable(local_asr_qualified):raise Rejected('existing_local_asr_qualification_required')
    from api import auth,routes,upload,helpers,biggy_realtime
    if observe is None or cancel is None or request_unused is None:
        from .receipt_sources import ExistingReceiptSources
        source=ExistingReceiptSources()
        observe=observe or source.observe;cancel=cancel or source.cancel;request_unused=request_unused or source.request_unused
    def authorize(handler,target):
        # Reuse the EXISTING signed-session or verified Serve-owner/device admission.
        # auth_context rejects generic LAN/raw identity headers and checks matching
        # middleware proof. No new cookie/token/session/grant is created here.
        import hmac
        from api.fleet_nats.http import auth_context
        principal,profile,cookie=auth_context(handler)
        if not principal or profile!=target.profile or not hmac.compare_digest(principal,target.owner):return False
        if not routes._check_same_origin_browser_request(handler,require_provenance=True):return False
        csrf=handler.headers.get(auth.CSRF_HEADER_NAME) or handler.headers.get('X-CSRF-Token')
        if cookie and (not auth.verify_session(cookie) or not auth.verify_csrf_token(cookie,csrf or '')):return False
        if not routes._check_csrf(handler):return False
        info=auth.get_session_info(cookie) if cookie else None
        if info and not auth.trusted_session_allows_active_profile(info):return False
        if authorize_owner is not None and authorize_owner(handler,info,target) is not True:return False
        session=routes.get_session(target.conversation,metadata_only=True)
        return session.profile==target.profile and routes._session_visible_to_active_profile(session.profile,handler)
    def start(handler,body):
        session=routes.get_session(body['session_id'],metadata_only=True)
        return start_with_existing_reservation(handler,body,session=session,handle_post=routes.handle_post,
            native_turn=biggy_realtime.native_turn,chat_start=routes._handle_chat_start,respond=helpers.j)
    def before_audio(handler,target):
        if local_asr_qualified() is not True:return False
        session=routes.get_session(target.conversation,metadata_only=True)
        from api.chief_gui.native_call import call_active
        with biggy_realtime.OWNER.lock:
            # A fresh authenticated recording may interrupt only its own watch output.
            output=biggy_realtime.OWNER.device_output
            if output.busy():
                key=output.active['identity']
                if key[:5]==(target.owner,target.profile,target.conversation,target.peer,target.epoch):biggy_realtime.OWNER.release_device_output(target,key[5],key[6])
            # Same browser I/O fence native_turn applies before its start callback.
            # Checked here, before ASR and before any chat digest, a busy refusal is the
            # existing clean terminal failure instead of an uncertain request that holds the watch.
            from api.voice_managed_authority import audio_unsettled
            if ((biggy_realtime.OWNER.lease or {}).get('transport') in {'input_only','retained_output'}
                    or audio_unsettled(biggy_realtime.OWNER)):return False
            return not (call_active()or getattr(session,'active_stream_id',None) or biggy_realtime.OWNER.owns(target.conversation)
                        or target.conversation in biggy_realtime.OWNER.native_pending or biggy_realtime.OWNER.device_output.busy())
    def publish_terminal(target,rid,state):
        from . import presentation
        from . import ProfileJournal
        journal=ProfileJournal()
        try:presentation.record(journal.db,target,rid,0,{'complete':'ready','failed':'failed','cancelled':'paused'}[state],state)
        finally:journal.close()
        routes._publish_session_list_changed('watch_ptt_terminal',profile=target.profile,session_id=target.conversation)
    return Ports(authorize,transcribe_override or upload.handle_transcribe,start,observe,cancel,request_unused,before_audio,authorize_receipt=authorize,publish_terminal=publish_terminal,publish_progress=lambda journal,target,rid:publish_admitted_progress(journal,target,rid,publish=routes._publish_session_list_changed),prepare_text=lambda text:routes._normalize_biggy_wake_name(text).strip())
