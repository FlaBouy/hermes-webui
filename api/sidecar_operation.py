"""Main8790 bridge for one exact managed5004 operation; no legacy fallback.

Cancellation capabilities stay in private0600 output receipts, never browser
URLs or provider credentials. All network/process effects are test-injectable.
"""
import hashlib,json,re,secrets,threading,time,uuid,urllib.parse,urllib.request
from api.managed_speech import digest
class SidecarRefused(ValueError):pass
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise SidecarRefused('Managed sidecar redirect refused.')

def target():
    from api.extensions import resolve_extension_sidecar_proxy_target
    value=resolve_extension_sidecar_proxy_target('biggy-brand','speak')
    parsed=urllib.parse.urlparse(value['upstream_url'])
    if parsed.scheme!='http' or parsed.hostname not in {'127.0.0.1','localhost','::1'} or parsed.port!=5004 or parsed.username or parsed.password:raise SidecarRefused('Configured managed speech target is not the existing local5004.')
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if value.get('auth_token'):headers['X-Hermes-Sidecar-Token']=value['auth_token']
    return urllib.parse.urlunparse((parsed.scheme,parsed.netloc,'','','','')),headers

def rpc(destination,path,*,body=None,timeout=3):
    origin,headers=destination
    request=urllib.request.Request(origin+path,data=json.dumps(body).encode() if body is not None else None,headers=headers,method='POST' if body is not None else 'GET')
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect()).open(request,timeout=timeout) as response:
        raw=response.read(65537)
        if len(raw)>65536:raise SidecarRefused('Managed sidecar receipt exceeds bound.')
        value=json.loads(raw)
    if not isinstance(value,dict):raise SidecarRefused('Managed sidecar returned no operation receipt.')
    return value

def _bound(operation,receipt):
    if not isinstance(receipt,dict) or any(receipt.get(k)!=operation.get(k) for k in ('operation_id','request_digest','reservation_epoch')):raise SidecarRefused('Managed speech operation proof does not match.')
    return receipt

def _settle_shared_retained(current, sid, playback_id, operation, receipt):
    """Retire only the exact shared operation after its terminal sidecar receipt."""
    if operation.get('shared_contract') != 'retained-output-v1':
        return  # A pre-existing legacy operation has no shared reservation.
    authority=current.owner.managed_audio
    with current.owner.lock:
        with authority.store.transaction():
            state=authority.store.read();active=state.get('active')
            settled=state.get('settled',{}).get(operation['operation_id'])
            record=active if active and active.get('operation_id')==operation['operation_id'] else (settled or {}).get('identity')
            if record is None:
                # The retained record can exist before shared reservation. A
                # terminal exact sidecar Stop prevents a future late start.
                if active is not None:raise SidecarRefused('Another shared audio operation owns custody.')
                if (receipt.get('terminal') is not True or receipt.get('state') not in {'cancelled_before_start','retired_generation'}
                    or receipt.get('evidence') not in {'exact_cancel_before_admission','old_generation_cannot_start'}):
                    raise SidecarRefused('Sidecar no-start proof unavailable.')
                return
            if (record.get('origin')!='retained_output' or record.get('session_id')!=sid
                or record.get('playback_id')!=playback_id
                or any(record.get(k)!=operation.get(k) for k in ('operation_id','request_digest','reservation_epoch','cancel_token'))):
                raise SidecarRefused('Retained/shared operation identity mismatch.')
            if settled is not None:
                if settled.get('terminal') is not True or settled.get('state')!=receipt.get('state'):
                    raise SidecarRefused('Shared terminal receipt changed.')
                return
        # Do not nest shared-journal transactions: settle acquires its own.
        authority.settle(record,receipt)

def start(current,proof,text,voice_id,*,check,destination=None,request=rpc):
    if not isinstance(text,str) or not 1<=len(text)<=800 or not text.strip():raise SidecarRefused('Managed sidecar text exceeds its strict child bound.')
    destination=destination or target()
    admission=request(destination,'/speak/managed-admission')
    epoch=admission.get('admission_epoch')
    if admission.get('max_text_chars')!=800:raise SidecarRefused('Managed sidecar text bound is unavailable; no playback attempted.')
    if admission.get('protocol')!='managed_speech_v1' or admission.get('read_only') is not True or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise SidecarRefused('Managed speech protocol unavailable; legacy playback was not attempted.')
    check()
    operation={'operation_id':str(uuid.uuid4()),'request_digest':digest(text,voice_id),'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32),'shared_contract':'retained-output-v1'}
    # Atomic owner check + private cancellation receipt before any speak POST.
    with current.owner.lock:
        check();lease,source=current.require(proof)
        managed={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
        managed.update(origin='retained_output',session_id=proof['session_id'],request_id=proof['playback_id'],
            playback_id=proof['playback_id'],lease_sha256=hashlib.sha256(proof['lease'].encode()).hexdigest(),
            source_binding=lease['source_binding'],purpose=lease['purpose'],offset=str(proof['offset']),
            next_offset=str(proof['next_offset']),total_chars=str(len(source['text'])))
        current.chunks.attach_sidecar_operation(proof['session_id'],proof['playback_id'],proof['offset'],operation)
        current.owner.managed_audio.reserve(managed)
        current.owner.managed_audio.dispatch(managed)
    payload={'text':text,'voice_id':voice_id or None,'wait':True,'operation_id':operation['operation_id'],'request_digest':operation['request_digest'],'expected_epoch':epoch,'cancel_token':operation['cancel_token']}
    state={};done=threading.Event()
    def submit():
        try:
            # Revalidate in the executor immediately before upload. A queued
            # thread may start after source/selection/Chief custody changes.
            check();current.owner.managed_audio.validate_dispatch(managed)
            state['receipt']=request(destination,'/speak/managed',body=payload,timeout=180)
        except Exception:state['error']=True
        finally:done.set()
    worker=threading.Thread(target=submit,daemon=True,name='owned-managed-speech');worker.start()
    revoked=False;stop_sent=False;deadline=time.monotonic()+185
    while not done.wait(.2):
        try:check()
        except Exception:revoked=True
        if revoked and not stop_sent:
            stop_sent=True
            try:
                stop_body={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
                stopped=_bound(operation,request(destination,'/speak/operation-stop',body=stop_body,timeout=4))
                if stopped.get('terminal') is True and not stopped.get('retirement_required'):current.chunks.record_sidecar_terminal(proof['session_id'],proof['playback_id'],operation['operation_id'],stopped)
            except Exception:pass # Keep exact hardware obligation, never global stop.
        if time.monotonic()>=deadline:break
    receipt=state.get('receipt')
    if receipt is None:
        query=urllib.parse.urlencode({k:operation[k] for k in ('operation_id','request_digest','reservation_epoch')})
        receipt=request(destination,'/speak/operation-status?'+query,timeout=3)
    receipt=_bound(operation,receipt)
    if receipt.get('terminal') is True and not receipt.get('retirement_required'):
        current.chunks.record_sidecar_terminal(proof['session_id'],proof['playback_id'],operation['operation_id'],receipt)
        _settle_shared_retained(current,proof['session_id'],proof['playback_id'],operation,receipt)
    if revoked:raise SidecarRefused('Output permission changed; matching managed hardware stop/terminal evidence is retained.')
    check()
    return receipt

def settle(current,sid,playback_id,*,stop=False,destination=None,request=rpc):
    # Inspect the exact chunk journal before interpreting an empty operation
    # list. A generation attempt with no durable operation has no exact
    # hardware disposition; an empty list alone is not terminal proof.
    from api.result_audio_chunks import _LOCK as chunks_lock
    with chunks_lock:
        row=current.chunks._read(sid,playback_id)
        if row is not None:
            owner=row.get('owner');chunks=row.get('chunks')
            if not isinstance(owner,dict) or not isinstance(chunks,list):raise SidecarRefused('Retained speech journal identity unavailable.')
            if owner.get('sid')!=sid or owner.get('playback_id')!=playback_id or owner.get('transport')!='retained_output':raise SidecarRefused('Retained speech journal ownership changed.')
            if owner.get('engine') not in {'sidecar','browser','native_tts','existing_voice'}:raise SidecarRefused('Retained speech engine unavailable.')
            for chunk in chunks:
                if not isinstance(chunk,dict):raise SidecarRefused('Retained speech chunk unavailable.')
                operation=chunk.get('sidecar_operation')
                if operation is not None and (owner.get('engine')!='sidecar' or not chunk.get('generation_state') or not isinstance(operation,dict)):
                    raise SidecarRefused('Retained sidecar operation is inconsistent.')
                if owner.get('engine')=='sidecar' and chunk.get('generation_state') and operation is None:
                    return {'terminal':False,'hardware_obligation':'active_or_unknown'}
        operations=current.chunks.sidecar_operations(sid,playback_id)
    if not operations:return {'terminal':True,'hardware_obligation':'none'}
    destination=destination or target()
    retirement_required=False
    for operation in operations:
        prior=operation.get('terminal_receipt')
        if prior and prior.get('terminal') is True:
            _bound(operation,prior)
            if stop:_settle_shared_retained(current,sid,playback_id,operation,prior)
            continue
        if stop:
            body={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
            receipt=request(destination,'/speak/operation-stop',body=body,timeout=4)
        else:
            query=urllib.parse.urlencode({k:operation[k] for k in ('operation_id','request_digest','reservation_epoch')})
            receipt=request(destination,'/speak/operation-status?'+query,timeout=3)
        receipt=_bound(operation,receipt)
        if receipt.get('terminal') is not True or stop and receipt.get('retirement_required'):return {'terminal':False,'hardware_obligation':'active_or_unknown'}
        retirement_required=retirement_required or bool(receipt.get('retirement_required'))
        if stop:
            current.chunks.record_sidecar_terminal(sid,playback_id,operation['operation_id'],receipt)
            _settle_shared_retained(current,sid,playback_id,operation,receipt)
    return {'terminal':True,'hardware_obligation':'active_or_unknown' if retirement_required else 'terminal_verified','retirement_required':retirement_required}
