"""One fixed, observable Chief attachment lifecycle. Never sends or calls."""
import contextlib
import json
import os
import stat
import subprocess
import threading
import time
import uuid
from pathlib import Path

SCHEMA = 'chief.connect-status.v1'
COMMAND = 'chief.connect-command.v1'
_GATE_UNTIL = 0

def connection_active():
    return int(time.time()*1000) < _GATE_UNTIL

def _gate(until):
    global _GATE_UNTIL
    _GATE_UNTIL = until

DIAGNOSTIC_SCHEMA = 'chief.connect-diagnostic.v1'
DIAGNOSTIC_REASONS = frozenset({
    'wrong_target','room_identity_unavailable','profile_identity_unavailable',
    'foreign_or_ambiguous_dialog','ambiguous_profile_controls',
    'profile_controls_unavailable','native_call_active','profile_idle',
    'profile_closed','probe_unavailable',
})

def qualification_diagnostic(value, outcome):
    """Bounded public control facts only; never accepts page/draft text or identity overrides."""
    if outcome=='attach_unavailable':
        if (not isinstance(value,dict) or set(value)!={'schema','stage','error_type'}
                or value.get('schema')!='chief.attach-diagnostic.v1'
                or value.get('stage') not in ('target_selection','tab_creation','helper_injection','document_probe','generation_poll','permit_injection','observer_binding','observer_injection','observer_facts_poll','result_report')
                or value.get('error_type') not in ('Error','TypeError','RangeError','DOMException','Other')):
            raise ValueError('Invalid bounded attachment diagnostic')
        return dict(value)
    expected={'schema','stage','reason','qualified','draft_present','composer_state'}
    if (outcome not in ('target_unqualified','probe_waiting') or not isinstance(value,dict)
            or set(value)!=expected or value['schema']!=DIAGNOSTIC_SCHEMA
            or value['stage'] not in ('document_probe','draft_guard')
            or value['reason'] not in DIAGNOSTIC_REASONS
            or type(value['qualified']) is not bool
            or value['draft_present'] is not None and type(value['draft_present']) is not bool
            or value['composer_state'] not in ('missing','ambiguous','draft_present','empty','unavailable')):
        raise ValueError('Invalid bounded connection diagnostic')
    if (value['stage']=='document_probe' and value['qualified'] is not False
            or value['stage']=='draft_guard' and
            (value['qualified'] is not True or value['draft_present'] is not True)):
        raise ValueError('Connection diagnostic stage disagreement')
    return dict(value)

PATH = Path.home()/'.hermes/webui/chief-gui/connect-state.json'


def wake_chrome(run=subprocess.run):
    """Fixed app-only background wake; no URL, profile files, shell, or restart."""
    result = run(['/bin/ps', '-A', '-o', 'comm='], capture_output=True,
                 text=True, timeout=3, check=True)
    if any(line.strip().endswith('/Google Chrome.app/Contents/MacOS/Google Chrome')
           for line in result.stdout.splitlines()):
        return 'chrome_running'
    run(['/usr/bin/open', '-g', '-b', 'com.google.Chrome'], capture_output=True,
        text=True, timeout=3, check=True)
    return 'chrome_launch_requested'


class ConnectService:
    def __init__(self, runtime, *, path=PATH, now_ms=lambda: int(time.time()*1000),
                 wake=wake_chrome, safe_attach=None):
        self.runtime, self.path, self.now_ms = runtime, Path(path), now_ms
        self.wake, self.safe_attach = wake, safe_attach
        self.lock = threading.RLock()
        self.last_poll = None
        self.last_attach_gate = None
        self.launch_thread = None
        prior=self._read()
        if prior and prior['phase']=='connecting':
            _gate(prior['expires_at_ms'])

    def _read(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        except FileNotFoundError:
            return None
        with os.fdopen(fd, 'rb') as src:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                raise RuntimeError('Chief connection state is not a file')
            raw = src.read(16385)
        if len(raw)>16384:
            raise RuntimeError('Chief connection state is oversized')
        value=json.loads(raw)
        if (not isinstance(value,dict) or value.get('schema')!=SCHEMA
                or value.get('phase') not in ('connecting','connected','unavailable')
                or type(value.get('expires_at_ms'))is not int):
            raise RuntimeError('Chief connection state is invalid')
        return value

    def _save(self, value):
        from .local_runtime import atomic_private_json
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.parent.is_symlink():
            raise RuntimeError('Chief connection directory unavailable')
        atomic_private_json(self.path,value)

    def _identity_fresh(self):
        from .writer_readiness import writer_identity
        relay=self.runtime.relay
        if relay is None:
            return False
        with relay.lock:
            captured=(relay.snapshot or {}).get('native_call',{}).get('captured_at_ms')
            return (self._previous_observer_id()==relay.owner
                    and writer_identity(relay,now_ms=self.now_ms()) is not None
                    and type(captured)is int and 0<=self.now_ms()-captured<=1500)

    @contextlib.contextmanager
    def _admission(self):
        if self.safe_attach is not None:
            yield
            return
        from .native_call import voice_owner
        owner=voice_owner()
        with owner.lock,self.runtime.relay.lock:
            yield

    def _attach_allowed(self):
        if self.safe_attach is not None:
            return self.safe_attach()
        from .native_call import store, voice_owner, voice_idle
        relay=self.runtime.relay
        owner=voice_owner()
        with owner.lock,relay.lock:
            if not voice_idle(owner) or not store().observation_attach_allowed():
                return False
            # Attaching cannot create a fresh browser worker for a queued/claimed Send.
            return not (relay.job and relay.job.get('phase') in ('queued','claimed'))

    def _custody_request_id(self):
        if self.safe_attach is not None:return None
        from .native_call import store
        return store().peek().get('request_id')

    def _previous_observer_id(self):
        relay=self.runtime.relay
        if self.safe_attach is not None:return relay.owner
        # A freshly auto-attached content script can own the relay before its
        # continuity with a held call has been proved. Saved custody is authority.
        from .native_call import store
        custody=store();state=custody.peek()
        if state['phase'] in ('idle','refused'):return relay.owner
        chain=state.get('recovery_observer_chain',[])
        baseline=state.get('call_lifecycle_baseline',{})
        return chain[-1]['observer_id'] if chain else baseline.get('observer_id')

    def _status(self):
        value=self._read()
        if self._identity_fresh():
            if value and value['phase']=='connecting':
                value.update(phase='connected',reason='observer_verified',finished_at_ms=self.now_ms())
                self._save(value)
                _gate(0)
            return {**(value or {}),'schema':SCHEMA,'phase':'connected',
                    'reason':'observer_verified','pending':False,'observed_at_ms':self.now_ms()}
        if value and value['phase']=='connecting' and self.now_ms()>value['expires_at_ms']:
            value.update(phase='unavailable',reason='paired_extension_or_login_unavailable')
            self._save(value)
            _gate(0)
        if value and value['phase']=='connected':
            # Old connection ACK never establishes current native readiness.
            value={**value,'phase':'unavailable','reason':'observer_stale'}
        return {**(value or {}),'schema':SCHEMA,
                'phase':(value or {}).get('phase','unavailable'),
                'reason':(value or {}).get('reason','not_connected'),
                'pending':bool(value and value['phase']=='connecting'),
                'observed_at_ms':self.now_ms(),
                'extension_poll':{'observed_at_ms':(self.last_poll or {}).get('at_ms'),
                    'recent':bool(self.last_poll and 0<=self.now_ms()-self.last_poll['at_ms']<=15000)},
                'attachment_admission':self.last_attach_gate}

    def status(self):
        with self.lock:
            return self._status()

    def request(self, data):
        if (not isinstance(data,dict) or set(data)!={'request_id','trigger'}
                or data['trigger'] not in ('boot','reconnect','reconnect_existing')
                or not isinstance(data['request_id'],str)
                or str(uuid.UUID(data['request_id']))!=data['request_id']):
            raise ValueError('Invalid Chief connect request')
        relay=self.runtime.start()
        relay.connect_service=self
        with self.lock,self._admission():
            status=self._status()
            if status['phase']=='connected' or status['pending']:
                return status
            prior=self._read()
            if prior and prior.get('request_id')==data['request_id']:
                return status  # Retry of same effect generation is observation only.
            if not self._attach_allowed():
                return {**status,'phase':'unavailable','pending':False,
                        'reason':'native_or_text_custody_held'}
            now=self.now_ms()
            value={'schema':SCHEMA,'request_id':data['request_id'],'phase':'connecting',
                   'reason':'waiting_for_paired_extension','issued_at_ms':now,
                   'expires_at_ms':now+60000,'create_claimed':False,'launch_claimed':False,
                   'existing_only':data['trigger']=='reconnect_existing',
                   'custody_request_id':self._custody_request_id()}
            self._save(value)
            _gate(value['expires_at_ms'])
            if not value['existing_only'] and (not self.last_poll or not 0<=now-self.last_poll['at_ms']<=5000):
                value['launch_claimed']=True
                self._save(value)  # Fence before OS launch; never repeated on process restart.
                self.launch_thread=threading.Thread(target=self._wake,args=(value['request_id'],),daemon=True)
                self.launch_thread.start()
            return self._status()

    def _wake(self, rid):
        try:
            outcome=self.wake()
        except (OSError,RuntimeError,subprocess.SubprocessError):
            outcome='chrome_launch_unavailable'
        with self.lock:
            value=self._read()
            if value and value.get('request_id')==rid:
                value['launch_result']=outcome
                self._save(value)

    def _binding(self,headers):
        service=self.runtime.control_service
        binding,boot,source=service._binding(headers)
        from .writer_readiness import EXPECTED_WRITER_SHA256
        if source!=EXPECTED_WRITER_SHA256:
            raise PermissionError('Current Chief extension source required')
        return binding,boot

    def poll(self,headers):
        binding,boot=self._binding(headers)
        with self.lock:
            self.last_poll={'at_ms':self.now_ms(),'binding':binding,'boot':boot}
            status=self._status()
            if not status['pending']:
                return {'connect':None,'status':status}
            admitted=self._attach_allowed()
            self.last_attach_gate={'request_id':status['request_id'],'observed_at_ms':self.now_ms(),
                'allowed':admitted,'reason':'admitted' if admitted else 'native_or_text_custody_held'}
            if not admitted:
                return {'connect':None,'status':{**status,'reason':'native_or_text_custody_held'}}
            return {'connect':{'schema':COMMAND,'request_id':status['request_id'],
                    'expires_at_ms':status['expires_at_ms'],'allow_create':not status['create_claimed'] and not status.get('existing_only',False),
                    'previous_observer_id':self._previous_observer_id()},
                    'status':status}

    def result(self,headers,data):
        self._binding(headers)
        allowed={'observer_attached','observer_probed','created_inactive','target_ambiguous',
                 'target_unqualified','observer_owned','attach_unavailable','document_changed','probe_waiting'}
        if (not isinstance(data,dict)
                or set(data) not in ({'request_id','outcome'},{'request_id','outcome','diagnostic'})
                or data.get('outcome') not in allowed):
            raise ValueError('Invalid Chief attach result')
        diagnostic=qualification_diagnostic(data['diagnostic'],data['outcome']) if 'diagnostic' in data else None
        if data['outcome']=='probe_waiting' and diagnostic is None:
            raise ValueError('Waiting probe requires bounded diagnostic')
        with self.lock:
            value=self._read()
            if not value or value.get('request_id')!=data['request_id']:
                raise ValueError('Chief connect generation changed')
            if data['outcome']!='probe_waiting':
                value['attachment_result']=data['outcome']
            if diagnostic is not None:
                value['qualification_diagnostic']={**diagnostic,'observed_at_ms':self.now_ms()}
            if data['outcome'] in {'target_ambiguous','target_unqualified','observer_owned','attach_unavailable','document_changed'}:
                value.update(phase='unavailable',reason=data['outcome'])
                _gate(0)
            self._save(value)
            return self._status()

    def claim_create(self,headers,data):
        self._binding(headers)
        if not isinstance(data,dict) or set(data)!={'request_id'}:
            raise ValueError('Invalid fixed Chief creation claim')
        with self.lock:
            status=self._status()
            if (not status['pending'] or status.get('request_id')!=data['request_id']
                    or status.get('create_claimed') or status.get('existing_only')
                    or not self._attach_allowed()):
                return {'allowed':False}
            value=self._read();value['create_claimed']=True;self._save(value)
            return {'allowed':True}

    def bind_observer(self,headers,data):
        """Current paired extension has proved one exact public target document."""
        self._binding(headers)
        if (not isinstance(data,dict) or set(data)!={'request_id','tab_id','document_id','previous_observer_id','previous_absent'}
                or not isinstance(data['tab_id'],str) or not data['tab_id'].isdigit()
                or not 1<=len(data['tab_id'])<=20
                or not isinstance(data['document_id'],str) or not 1<=len(data['document_id'])<=128):
            raise ValueError('Invalid fixed observer binding')
        with self.lock,self._admission():
            status=self._status()
            if (not status['pending'] or status.get('request_id')!=data['request_id']
                    or not self._attach_allowed()):
                return {'allowed':False}
            relay=self.runtime.relay
            previous_observer_id=self._previous_observer_id()
            if data['previous_observer_id']!=previous_observer_id:return {'allowed':False}
            if previous_observer_id!=data['tab_id'] and data['previous_absent'] is not True:return {'allowed':False}
            value=self._read()
            if value.get('custody_request_id')!=self._custody_request_id():return {'allowed':False}
            prior=value.get('target')
            target={'tab_id':data['tab_id'],'document_id':data['document_id']}
            if prior and prior!=target:
                return {'allowed':False}
            if (relay.owner!=data['tab_id'] or previous_observer_id!=data['tab_id']) and self.safe_attach is None:
                from .native_call import store
                from .writer_readiness import EXPECTED_WRITER_SHA256
                try:
                    store().bind_recovery_observer(
                        previous_observer_id=previous_observer_id,observer_id=data['tab_id'],
                        source_sha256=EXPECTED_WRITER_SHA256,connect_request_id=data['request_id'],
                        document_id=data['document_id'],previous_absent=data['previous_absent'])
                except (RuntimeError,OSError,ValueError,TypeError):
                    return {'allowed':False}
            value['target']=target
            self._save(value)
            relay=self.runtime.relay
            # Connection identity only; historical jobs/receipts/gui owner/fences untouched.
            if relay.owner!=data['tab_id']:
                relay.owner=data['tab_id']
                relay.snapshot=None
                relay.last_seen=0
                relay.snapshot_received_at_ms=0
            return {'allowed':True}
