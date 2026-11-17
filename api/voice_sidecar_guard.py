"""Bind sidecar playback admission to the existing shared operation journal.

This guard authenticates an exact already-admitted operation, not a user. A
failed or missing journal never falls back to a sidecar-local playback grant.
"""
import hmac
import os
import threading
import time
from api.voice_shared_config import open_configured_shared_journal

class SidecarGuardRefused(ValueError):
    pass

class ManagedSidecarGuard:
    def __init__(self, path):
        self.pid = os.getpid()
        self.store = open_configured_shared_journal(path)

    def require_operation(self, body):
        if os.getpid() != self.pid or not isinstance(body, dict):
            raise SidecarGuardRefused('sidecar_process_or_operation_changed')
        with self.store.transaction():
            active = self.store.read().get('active')
            if not isinstance(active, dict) or active.get('state') != 'submitted_unknown':
                raise SidecarGuardRefused('shared_operation_unavailable')
            for request_key, shared_key in (('operation_id','operation_id'),
                    ('request_digest','request_digest'), ('expected_epoch','reservation_epoch'),
                    ('cancel_token','cancel_token')):
                actual, expected = body.get(request_key), active.get(shared_key)
                if not isinstance(actual, str) or not isinstance(expected, str) or not hmac.compare_digest(actual, expected):
                    raise SidecarGuardRefused('shared_operation_mismatch')
        return True

_guard = None
_guard_lock = threading.Lock()
def require_managed_operation(body):
    global _guard
    with _guard_lock:
        if _guard is None:
            _guard = ManagedSidecarGuard(os.environ.get('BIGGY_SHARED_AUDIO_JOURNAL', ''))
        guard = _guard
    return guard.require_operation(body)

class LegacySidecarManager:
    """Sidecar process reserves shared custody before a legacy producer queues.

    Process and terminal callbacks are the same ones used by managed speech;
    stop only requests cancellation of an exact capability-bound operation.
    """
    def __init__(self, store, *, launch_lock, sidecar_available, launch, identify,
                 wait, group_empty, admitted, thread_factory=None, clock_ns=time.monotonic_ns):
        import secrets
        self.store=store;self.pid=os.getpid();self.instance=secrets.token_hex(16)
        self.launch_lock=launch_lock;self.sidecar_available=sidecar_available
        self.launch=launch;self.identify=identify;self.wait=wait;self.group_empty=group_empty;self.admitted=admitted
        self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True))
        self.clock_ns=clock_ns
        self.lock=threading.Lock();self.records={}

    def submit(self, text, voice_id=None, *, wait=False):
        import hashlib,secrets,uuid
        if os.getpid()!=self.pid or not isinstance(text,str) or not text.strip():raise SidecarGuardRefused('legacy_request_invalid')
        token=secrets.token_urlsafe(32);operation=str(uuid.uuid4())
        identity={'transport':'legacy_sidecar','sidecar_instance':self.instance,'operation_id':operation,'stop_sha256':hashlib.sha256(token.encode()).hexdigest()}
        record={'identity':identity,'token':token,'cancel':threading.Event(),'done':threading.Event(),'result':None}
        with self.lock:
            # Timestamp the actual reservation under the same journal and
            # process locks. An edge during commit then cancels pending work;
            # no worker or capability can escape before that commit.
            with self.store.transaction():
                self.store.claim_legacy_sidecar(identity);record['admitted_ns']=self.clock_ns()
            # Discard only old terminal bookkeeping; active/unknown operations
            # are never evicted or converted into permission to play.
            if len(self.records)>=512:
                for key,old in list(self.records.items()):
                    if old['done'].is_set() and old['result'] and old['result'].get('status')!='unknown':self.records.pop(key)
                    if len(self.records)<512:break
            self.records[operation]=record
        if wait:self._work(record,text,voice_id)
        else:
            try:self.thread_factory(lambda:self._work(record,text,voice_id)).start()
            except Exception:
                self._unknown(record);raise SidecarGuardRefused('legacy_start_uncertain') from None
        if wait:
            result=record['result']
            return dict(result) if isinstance(result,dict) else {'status':'unknown','waited':False,'auto_resend':False}
        return {'status':'queued','operation_id':operation,'stop_token':token,'auto_resend':False}

    def request_stop(self, operation_id, stop_token):
        if os.getpid()!=self.pid or not isinstance(operation_id,str) or not isinstance(stop_token,str):raise SidecarGuardRefused('legacy_stop_invalid')
        with self.lock:
            record=self.records.get(operation_id)
            if not record or not hmac.compare_digest(record['token'],stop_token):raise SidecarGuardRefused('legacy_stop_mismatch')
            if record['done'].is_set():return {'status':'unknown' if not record['result'] or record['result'].get('status')=='unknown' else 'already_terminal','auto_resend':False}
            record['cancel'].set()
        return {'status':'stopping','auto_resend':False}

    def request_stop_before_edge(self, edge_ns):
        """Request Stop for the one local operation admitted before an edge.

        Caller MUST authenticate and fence the physical edge separately. This
        method never releases custody or treats a cancellation as terminal.
        """
        if os.getpid()!=self.pid or not isinstance(edge_ns,int) or isinstance(edge_ns,bool) or edge_ns<0:
            raise SidecarGuardRefused('pedal_edge_invalid')
        with self.lock:
            with self.store.transaction():current=self.store.shared_turn()
            identity=current.get('identity') if current else None
            if not isinstance(identity,dict) or identity.get('transport')!='legacy_sidecar':return {'status':'no_matching_operation','auto_resend':False}
            record=self.records.get(identity.get('operation_id'))
            if (not record or record['identity']!=identity or record['done'].is_set()
                or record.get('admitted_ns',edge_ns)>=edge_ns):
                return {'status':'no_matching_operation','auto_resend':False}
            record['cancel'].set()
        return {'status':'stopping','auto_resend':False}

    def status(self,operation_id,stop_token):
        if os.getpid()!=self.pid or not isinstance(operation_id,str) or not isinstance(stop_token,str):raise SidecarGuardRefused('legacy_status_invalid')
        with self.lock:
            record=self.records.get(operation_id)
            if not record or not hmac.compare_digest(record['token'],stop_token):raise SidecarGuardRefused('legacy_status_mismatch')
            if not record['done'].is_set():return {'status':'pending','auto_resend':False}
            return dict(record['result']) if isinstance(record['result'],dict) else {'status':'unknown','auto_resend':False}

    def cancel_current_for_mute(self):
        """Local mute may request cancellation but never asserts termination."""
        with self.lock:
            for record in self.records.values():
                if not record['done'].is_set():record['cancel'].set()

    def _unknown(self,record):
        try:
            with self.store.transaction():self.store.mark_shared_turn_unknown(record['identity'])
        except Exception:pass
        with self.lock:record['result']={'status':'unknown','waited':False,'auto_resend':False};record['done'].set()

    def _finish(self,record,proof,process_identity=None):
        if not isinstance(proof,dict) or proof.get('terminal') is not True:
            return self._unknown(record)
        if process_identity is None:
            if proof.get('evidence')!='no_process_launched':return self._unknown(record)
        elif proof.get('waited') is not True or self.group_empty(process_identity) is not True:
            return self._unknown(record)
        try:
            with self.store.transaction():self.store.release_legacy_sidecar(record['identity'],record['token'])
        except Exception:return self._unknown(record)
        result={'status':proof.get('state','unknown'),'waited':proof.get('waited') is True,'fallback_used':False,'auto_resend':False}
        for key in ('returncode','playback_started_at'):
            if key in proof:result[key]=proof[key]
        with self.lock:record['result']=result;record['done'].set()

    def _work(self,record,text,voice_id):
        try:
            with self.launch_lock:
                if not self.sidecar_available():return self._unknown(record)
                if record['cancel'].is_set() or not self.admitted():
                    return self._finish(record,{'terminal':True,'state':'cancelled_before_start' if record['cancel'].is_set() else 'not_started_busy','waited':False,'evidence':'no_process_launched'})
                proc=self.launch(text,voice_id)
                # The local launch lock has remained held since the checked
                # empty sidecar slot; a None return means this call launched no child.
                if proc is None:return self._finish(record,{'terminal':True,'state':'not_started_busy','waited':False,'evidence':'no_process_launched'})
                process_identity=self.identify(proc)
                if not isinstance(process_identity,dict):raise SidecarGuardRefused('legacy_process_identity_unavailable')
            proof=self.wait(proc,process_identity,lambda:self.admitted() and not record['cancel'].is_set())
            self._finish(record,proof,process_identity)
        except Exception:self._unknown(record)

class PedalStopTarget:
    """Stop the exact already-admitted sidecar operation at a physical edge.

    Managed-operation capabilities already belong to the shared journal;
    this adapter neither creates nor exposes one, and never retires custody.
    """
    def __init__(self,legacy,managed,*,boot_id,thread_factory=None):
        if not isinstance(boot_id,str) or len(boot_id)!=64 or any(c not in '0123456789abcdef' for c in boot_id):raise SidecarGuardRefused('pedal_boot_identity_invalid')
        self.legacy=legacy;self.managed=managed;self.store=legacy.store;self.instance=legacy.instance;self.boot_id=boot_id
        self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True,name='pedal-managed-stop'))
    def request_stop_before_edge(self,edge_ns):
        if type(edge_ns) is not int or edge_ns<=0:raise SidecarGuardRefused('pedal_edge_invalid')
        operation=None
        with self.store.transaction():
            entry=self.store.read().get('active')
            if entry is not None:
                if not isinstance(entry,dict) or not isinstance(entry.get('operation_id'),str):raise SidecarGuardRefused('managed_operation_unknown')
                timing=self.store.audio_edge(entry['operation_id'])
                if not timing or timing['boot_id']!=self.boot_id or timing['admitted_ns']>=edge_ns:
                    return {'status':'no_matching_operation','auto_resend':False}
                keys=('operation_id','request_digest','reservation_epoch','cancel_token')
                if any(not isinstance(entry.get(key),str) or not entry[key] for key in keys):raise SidecarGuardRefused('managed_operation_unknown')
                operation={key:entry[key] for key in keys}
        if operation is None:return self.legacy.request_stop_before_edge(edge_ns)
        def stop():
            try:self.managed.stop(operation)
            except Exception:pass  # Exact shared custody remains held; no retry.
        try:self.thread_factory(stop).start()
        except Exception:raise SidecarGuardRefused('managed_stop_unconfirmed') from None
        return {'status':'stopping','auto_resend':False}
