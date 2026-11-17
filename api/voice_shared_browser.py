"""Original-page browser teardown attestation for schema-4 shared custody.

A valid attestation is an authenticated same-origin page's statement that its
own tracked media and asynchronous setup have stopped. It is not acoustic
proof. A missing, stale or replaced page remains held.
"""
import hashlib,hmac,os,re
from api.voice_managed_authority import AuthorityRefused
from api.voice_session_lock import VoiceSessionBusy,voice_session_locks


def finish_browser(owner,session,body,*,get_session,session_lock,yielding=False):
    required={'session_id','lease','close_token','proof'}|({'yield_nonce'} if yielding else set())
    if (not isinstance(body,dict) or set(body)!=required
        or body.get('session_id')!=getattr(session,'session_id',None)
        or body.get('proof')!='original-page-media-stopped-v1'
        or not isinstance(body.get('lease'),str) or not isinstance(body.get('close_token'),str)
        or (yielding and (not isinstance(body.get('yield_nonce'),str) or not 1<=len(body['yield_nonce'])<=128))
        or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',body['close_token'])):
        raise AuthorityRefused('browser_teardown_identity_invalid')
    entered=False
    try:
        with voice_session_locks(owner.lock,session_lock(session.session_id),timeout=2):
            entered=True
            if get_session(session.session_id) is not session or getattr(owner,'shared_owner_pid',None)!=os.getpid():
                raise AuthorityRefused('browser_teardown_owner_changed')
            lease=owner._receipt_lease(session,body);store=getattr(getattr(owner,'managed_audio',None),'store',None)
            identity=lease.get('shared_identity')
            if (getattr(store,'schema',2)!=4 or lease.get('transport')!='browser'
                or lease.get('managed_release_deferred') is not True or not isinstance(identity,dict)
                or identity.get('session_id')!=session.session_id or identity.get('transport')!='browser'
                or identity.get('owner_instance')!=getattr(owner,'shared_owner_instance',None)
                or not hmac.compare_digest(identity.get('lease_sha256',''),hashlib.sha256(body['lease'].encode()).hexdigest())
                or getattr(owner,'_browser_output_senders',set())):
                raise AuthorityRefused('browser_teardown_owner_changed')
            intent=getattr(owner,'physical_intent',None)
            acknowledge=bool(yielding and isinstance(intent,dict) and intent.get('sid')==session.session_id
                and isinstance(intent.get('nonce'),str) and hmac.compare_digest(intent['nonce'],body['yield_nonce'])
                and owner.clock()<intent.get('expires',0) and not intent.get('acknowledged')
                and not lease.get('handoff') and session.session_id not in owner.native_pending)
            with store.transaction():
                store.release_attested_browser_turn(identity,body['close_token'])
                # History is preserved as uncertain before the journal commits.
                owner._abandon_pending(session)
            owner.lease=None
            if acknowledge:intent['acknowledged']=True
            result={'ok':True,'session_id':session.session_id,'browser_teardown_attested':True,
                    'acoustic_delivery_verified':False,'replayed':False}
            if yielding:result['yield_acknowledged']=acknowledge
            return result
    except VoiceSessionBusy:
        # Only lock acquisition failure before entering the critical section
        # proves this attestation attempt made no mutation.
        raise AuthorityRefused('browser_teardown_unknown' if entered else 'browser_teardown_busy') from None


def browser_terminal_status(owner,session,body):
    """Read-only exact attestation lookup; never touches an active/new lease."""
    if (not isinstance(body,dict) or set(body)!={'session_id','lease','close_token'}
        or body.get('session_id')!=getattr(session,'session_id',None)):
        raise AuthorityRefused('browser_terminal_identity_invalid')
    store=getattr(getattr(owner,'managed_audio',None),'store',None)
    if getattr(store,'schema',2)!=4:raise AuthorityRefused('shared_custody_unavailable')
    with owner.lock,store.transaction():
        stopped=store.browser_terminal_status(session.session_id,body['lease'],body['close_token'])
    return {'ok':True,'session_id':session.session_id,'state':'stopped' if stopped else 'unknown',
            'browser_teardown_attested':stopped,'acoustic_delivery_verified':False,'replayed':False}


def finish_physical(owner,session,body,*,get_session,session_lock):
    """Accept only the exact originating pedal's local-process attestation.

    This cannot establish acoustic delivery or account for unregistered legacy
    hardware producers. Those remain separate release gates for this candidate.
    """
    if (not isinstance(body,dict) or set(body)!={'session_id','lease','close_token','proof','press_id','selection_epoch'}
        or body.get('session_id')!=getattr(session,'session_id',None)
        or body.get('proof')!='original-pedal-process-stopped-v1'
        or any(not isinstance(body.get(k),str) or not body[k] for k in ('lease','close_token','press_id','selection_epoch'))
        or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',body['close_token'])):
        raise AuthorityRefused('physical_teardown_identity_invalid')
    try:
        with voice_session_locks(owner.lock,session_lock(session.session_id),timeout=.2):
            if get_session(session.session_id) is not session or getattr(owner,'shared_owner_pid',None)!=os.getpid():
                raise AuthorityRefused('physical_teardown_owner_changed')
            lease=owner._receipt_lease(session,body);store=getattr(getattr(owner,'managed_audio',None),'store',None)
            identity=lease.get('shared_identity')
            if (getattr(store,'schema',2)!=4 or lease.get('transport')!='physical_pedal'
                or lease.get('managed_release_deferred') is not True or not isinstance(identity,dict)
                or lease.get('press_id')!=body['press_id'] or lease.get('selection_epoch')!=body['selection_epoch']
                or identity.get('session_id')!=session.session_id or identity.get('transport')!='physical_pedal'
                or identity.get('owner_instance')!=getattr(owner,'shared_owner_instance',None)
                or not hmac.compare_digest(identity.get('lease_sha256',''),hashlib.sha256(body['lease'].encode()).hexdigest())
                or not hmac.compare_digest(identity.get('physical_close_sha256',''),hashlib.sha256(body['close_token'].encode()).hexdigest())
                or getattr(owner,'_browser_output_senders',set())):
                raise AuthorityRefused('physical_teardown_owner_changed')
            if getattr(owner,'_managed_stop_record',None) is not None:
                raise AuthorityRefused('physical_teardown_output_unconfirmed')
            with store.transaction():
                operation_id=lease.get('managed_operation_id')
                if operation_id:
                    receipt=store.read()['settled'].get(operation_id) or {};op=receipt.get('identity') or {}
                    if (receipt.get('terminal') is not True or op.get('operation_id')!=operation_id
                        or op.get('session_id')!=session.session_id or op.get('press_id')!=lease['press_id']
                        or op.get('selection_epoch')!=lease['selection_epoch']
                        or op.get('lease_sha256')!=identity['lease_sha256']):
                        raise AuthorityRefused('physical_teardown_output_unconfirmed')
                store.release_attested_physical_turn(identity,body['close_token'],body['press_id'],body['selection_epoch'])
            if operation_id:
                from api.voice_managed_authority import retain_physical_output_terminal
                retain_physical_output_terminal(owner,session,op)
            owner._abandon_pending(session)
            owner.lease=None
            return {'ok':True,'session_id':session.session_id,'pedal_teardown_attested':True,
                    'acoustic_delivery_verified':False,'replayed':False}
    except VoiceSessionBusy:
        raise AuthorityRefused('physical_teardown_busy') from None


def physical_terminal_status(owner,session,body):
    required={'session_id','lease','close_token','press_id','selection_epoch'}
    if (not isinstance(body,dict) or set(body)!=required or body.get('session_id')!=getattr(session,'session_id',None)):
        raise AuthorityRefused('physical_terminal_identity_invalid')
    store=getattr(getattr(owner,'managed_audio',None),'store',None)
    if getattr(store,'schema',2)!=4:raise AuthorityRefused('shared_custody_unavailable')
    with owner.lock,store.transaction():
        sid=body['session_id'];lease=body['lease'];close=body['close_token']
        stopped=store.physical_terminal_status(sid,lease,close,body['press_id'],body['selection_epoch'])
        key=(sid,hashlib.sha256(lease.encode()).hexdigest(),hashlib.sha256(close.encode()).hexdigest(),
             body['press_id'],body['selection_epoch'])
        pending=getattr(owner,'_physical_terminal_pending',None)==key
    return {'ok':True,'session_id':sid,'state':'stopped' if stopped else 'pending' if pending else 'unknown',
            'pedal_teardown_attested':stopped,'acoustic_delivery_verified':False,'replayed':False}


def request_physical(owner,session,body,*,get_session,session_lock,thread_factory=None,clock=None,pause=None):
    """Wait locally for an already-requested exact sidecar stop to settle.

    No Stop, provider or physical request is repeated. The capability stays in
    this process only; restart, timeout or identity change leaves custody held.
    """
    import threading,time
    clock=clock or time.monotonic
    pause=pause or (lambda:threading.Event().wait(.1))
    retryable={'physical_teardown_output_unconfirmed','shared_custody_unsettled',
        'physical_teardown_busy','journal_lock_busy'}
    try:
        return finish_physical(owner,session,body,get_session=get_session,session_lock=session_lock)
    except AuthorityRefused as exc:
        if str(exc) not in retryable:raise
    key=(body['session_id'],hashlib.sha256(body['lease'].encode()).hexdigest(),
         hashlib.sha256(body['close_token'].encode()).hexdigest(),body['press_id'],body['selection_epoch'])
    with owner.lock:
        pending=getattr(owner,'_physical_terminal_pending',None)
        if pending is not None:
            if pending!=key:raise AuthorityRefused('physical_teardown_owner_changed')
            return {'ok':True,'pedal_teardown_attested':False,'state':'pending','replayed':False}
        owner._physical_terminal_pending=key
    def wait_for_receipt():
        try:
            deadline=clock()+15
            while clock()<deadline:
                try:
                    finish_physical(owner,session,body,get_session=get_session,session_lock=session_lock)
                    return
                except AuthorityRefused as error:
                    if str(error) not in retryable:return
                except Exception:return
                pause()
        finally:
            with owner.lock:
                if getattr(owner,'_physical_terminal_pending',None)==key:owner._physical_terminal_pending=None
    try:
        if thread_factory is None:thread_factory=lambda fn:threading.Thread(target=fn,daemon=True,name='physical-terminal-wait').start()
        thread_factory(wait_for_receipt)
    except Exception:
        with owner.lock:
            if getattr(owner,'_physical_terminal_pending',None)==key:owner._physical_terminal_pending=None
        raise AuthorityRefused('physical_teardown_busy') from None
    return {'ok':True,'pedal_teardown_attested':False,'state':'pending','replayed':False}
