"""Private authenticated Realtime coordinator HTTP adapter.

Outer Realtime route supplies global authentication, CSRF, writable-session
checks and a loaded session. Runtime installation is explicit and private;
there is no automatic DB initialization, service start or fallback.
"""
import hmac,re,threading,time,logging
_lock=threading.RLock();_runtime=None

def cleanup_browser(handler,session,body,*,owner,respond):
    """Original-page stopped receipt, available even before runtime startup."""
    from types import SimpleNamespace
    from api.routes import _check_same_origin_browser_request
    from api.voice_browser_output import BrowserTurnOutput
    if (not _check_same_origin_browser_request(handler,require_provenance=True) or not isinstance(body,dict)
        or set(body)!={'session_id','client_id','playback_id','cleanup_token','stopped'} or body.get('session_id')!=session.session_id):
        return respond(handler,{'error':'Exact original-page cleanup is required.','auto_resend':False},status=403)
    try:
        output=BrowserTurnOutput(SimpleNamespace(owner=owner))
        result=output.stopped_cleanup(session_id=session.session_id,client_id=body['client_id'],playback_id=body['playback_id'],cleanup_token=body['cleanup_token'],stopped=body['stopped'])
        return respond(handler,{'ok':True,'session_id':session.session_id,'client_id':body['client_id'],'playback_id':body['playback_id'],**result})
    except Exception:return respond(handler,{'error':'Browser output cleanup is unconfirmed. Nothing was replayed.','auto_resend':False},status=409)

def cleanup_browser_status(handler,session,body,*,owner,respond):
    """Read-only exact proof that original-page output cleanup already committed."""
    from types import SimpleNamespace
    from api.routes import _check_same_origin_browser_request
    from api.voice_browser_output import BrowserTurnOutput
    required={'session_id','client_id','playback_id','cleanup_token','lease'}
    if (not _check_same_origin_browser_request(handler,require_provenance=True) or not isinstance(body,dict)
        or set(body)!=required or body.get('session_id')!=session.session_id):
        return respond(handler,{'error':'Exact original-page status is required.','auto_resend':False},status=403)
    try:
        output=BrowserTurnOutput(SimpleNamespace(owner=owner))
        result=output.stopped_status(session_id=session.session_id,client_id=body['client_id'],playback_id=body['playback_id'],cleanup_token=body['cleanup_token'],lease=body['lease'])
        return respond(handler,{'ok':True,'session_id':session.session_id,'client_id':body['client_id'],'playback_id':body['playback_id'],**result})
    except Exception:return respond(handler,{'error':'Exact browser cleanup status is unconfirmed.','auto_resend':False},status=409)

def install_runtime(runtime):
    global _runtime
    if not all(callable(getattr(runtime,k,None)) for k in ('ready','start_new','status','reserve_result')):raise ValueError('invalid_runtime')
    owner=runtime.admission.owner;permit=runtime.admission._begin_permission
    gate=getattr(runtime.admission,'realtime_core_gate',None)
    if gate is None or not callable(getattr(gate,'run',None)) or getattr(getattr(runtime.admission,'direct_core_authority',None),'__self__',None) is not gate:raise RuntimeError('realtime_core_gate_required')
    with _lock,owner.lock:
        if _runtime is not None and _runtime is not runtime:raise RuntimeError('runtime_already_installed')
        if _runtime is None and (owner.lease or owner.physical_intent or owner.native_pending or owner.handoffs):raise RuntimeError('voice_custody_not_idle')
        if _runtime is None and (getattr(owner,'managed_audio',None) is None or owner.managed_audio.blocked() or owner.device_output.busy()):raise RuntimeError('voice_audio_unsettled')
        if getattr(owner,'coordinator_begin_authority',None) not in (None,permit):raise RuntimeError('coordinator_authority_changed')
        for name,check in (('coordinator_ack_check',runtime.admission.is_pending_physical_ack),('coordinator_output_check',runtime.admission.is_decided_physical_output)):
            previous=getattr(owner,name,None)
            if previous is not None and previous!=check:raise RuntimeError('coordinator_authority_changed')
        owner.coordinator_ack_check=runtime.admission.is_pending_physical_ack
        owner.coordinator_output_check=runtime.admission.is_decided_physical_output
        owner.coordinator_begin_authority=permit
        _runtime=runtime

def handle(operation,session,body,*,owner,respond,handler):
    base={'session_id','turn_id','lease'};browser={'client_id','playback_id','cleanup_token'}
    allowed={'coordinator-ready':{'session_id','lease'},'coordinator-start':base|{'text','delivery_mode'},'coordinator-status':base,
             'coordinator-browser-segment':base|browser|{'offset'},'coordinator-browser-speech':base|browser|{'offset','next_offset'},
             'coordinator-browser-receipt':base|browser|{'offset','next_offset','state','stopped'},'coordinator-browser-complete':base|browser}
    if operation=='coordinator-start':valid=isinstance(body,dict) and set(body) in (allowed[operation],allowed[operation]|{'document_only'})
    elif operation=='coordinator-result':valid=isinstance(body,dict) and set(body) in (base,base|browser)
    else:valid=operation in allowed and isinstance(body,dict) and set(body)==allowed[operation]
    if not valid:
        return respond(handler,{'error':'Exact voice turn identity is required.','auto_resend':False},status=400)
    sid,turn_id,lease=body['session_id'],body.get('turn_id'),body['lease']
    if (sid!=session.session_id or (operation!='coordinator-ready' and (not isinstance(turn_id,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_id)))
            or (operation=='coordinator-start' and (not isinstance(body.get('text'),str) or not 1<=len(body['text'].strip())<=8000))
            or (operation=='coordinator-start' and body.get('delivery_mode') not in {'audio','displayed'})
            or (operation=='coordinator-start' and 'document_only' in body and (body['document_only'] is not True or body.get('delivery_mode')!='displayed'))
            or not isinstance(lease,str) or not lease):return respond(handler,{'error':'Exact voice turn identity is required.','auto_resend':False},status=400)
    if operation=='coordinator-start':
        from api.olympus_control import native_chat_request,request_ticket
        if native_chat_request() and (body['delivery_mode']!='displayed' or not request_ticket(sid)):
            return respond(handler,{'error':'The OLYMPUS Chat display changed. Nothing was submitted.','auto_resend':False},status=409)
    with _lock:runtime=_runtime
    if runtime is None:return respond(handler,{'error':'Voice coordination is unavailable. Your question was not resent.','auto_resend':False},status=503)
    def cancelled():
        with owner.lock:
            current=owner.lease or {};token=current.get('token')
            return (current.get('sid')!=sid or current.get('turn')!=turn_id or not isinstance(token,str)
                    or not hmac.compare_digest(token,lease) or owner.clock()>=current.get('expires',0)
                    or current.get('managed_release_deferred') is True)
    headers_started=False;stage='dispatch';started=time.monotonic()
    try:
        if operation=='coordinator-ready':
            # Readiness never submits, reserves, or dispatches a voice turn.
            # A contention failure here is safe to distinguish from uncertain
            # coordinator-start and output failures; never auto-resend.
            from api.voice_session_lock import VoiceSessionBusy
            try:result=runtime.ready(session,lease=lease)
            except VoiceSessionBusy:
                return respond(handler,{'error':'Voice is briefly busy. Your question was not sent.',
                    'reason_code':'voice_ready_busy','request_state':'not_submitted',
                    'session_id':sid,'auto_resend':False},status=409)
        elif operation=='coordinator-start':
            from api.biggy_pa_ownership import mixed_exact_document, DOCUMENT_PA_SEPARATION
            if mixed_exact_document(body['text']):
                runtime.ready(session,lease=lease)
                return respond(handler,{'error':DOCUMENT_PA_SEPARATION,
                    'reason_code':'document_pa_separate_requests','request_state':'not_submitted',
                    'session_id':sid,'turn_id':turn_id,'auto_resend':False},status=409)
            extra={'request_handler':handler} if (getattr(runtime,'worker_observations',False) or
                    callable(getattr(runtime,'capture_rea',None))) else {}
            if body.get('document_only') is True:extra['document_only']=True
            from api.voice_coordinator_admission import AdmissionBeforeLockBusy
            try:result=runtime.start_new(session,turn_id,body['text'],lease=lease,delivery_mode=body['delivery_mode'],cancelled=cancelled,**extra)
            except AdmissionBeforeLockBusy:
                return respond(handler,{'error':'Voice is briefly busy. Your question was not sent.',
                    'reason_code':'voice_admission_busy','request_state':'not_submitted',
                    'session_id':sid,'turn_id':turn_id,'auto_resend':False},status=409)
        elif operation=='coordinator-status':
            # Status is read-only. Only its pre-read lock contention is safe
            # to poll again; no turn, tool, reservation or output is replayed.
            from api.voice_session_lock import VoiceSessionBusy
            try:result=runtime.status(session,turn_id,lease=lease)
            except VoiceSessionBusy:result={'state':'status_temporarily_busy','auto_resend':False}
        elif operation=='coordinator-result':
            browser_claim={k:body[k] for k in browser} if browser<=set(body) else None
            result=runtime.reserve_result(session,turn_id,lease=lease,browser=browser_claim)
        else:
            kw={k:body[k] for k in browser};kw['lease']=lease
            for k in ('offset','next_offset','state','stopped'):
                if k in body:kw[k]=body[k]
            kind=operation.removeprefix('coordinator-browser-')
            if kind=='speech':
                stage='render';data=runtime.browser_action('render',session,turn_id,**kw)
                def headers(length):
                    nonlocal headers_started
                    handler.send_response(200);handler.send_header('Content-Type','audio/mpeg');handler.send_header('Content-Length',str(length));handler.send_header('Cache-Control','no-store');handler.send_header('Connection','close');handler.end_headers();headers_started=True;handler.close_connection=True
                def write(chunk):handler.wfile.write(chunk);handler.wfile.flush()
                handler.connection.settimeout(2)
                stage='send';runtime.browser_action('send',session,turn_id,data=data,headers=headers,write=write,**kw)
                return True
            stage=kind if kind in {'segment','receipt','complete'} else 'dispatch';result=runtime.browser_action(kind,session,turn_id,**kw)
        return respond(handler,result)
    except Exception as error:
        kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
        status=getattr(error,'status',None);status=status if type(status) is int and 100<=status<=599 else 0
        logging.getLogger('biggy.voice.diagnostic').warning('voice_http operation=%s stage=%s exception=%s status=%d elapsed_ms=%d headers_started=%s',operation,stage,kind,status,round((time.monotonic()-started)*1000),headers_started)
        if headers_started:return True
        # The operation may have crossed an external fence. Do not claim it
        # failed before dispatch and never instruct an automatic retry.
        return respond(handler,{'error':'Voice turn is unavailable or unconfirmed. Check the retained conversation; nothing was resent.','auto_resend':False},status=409)
