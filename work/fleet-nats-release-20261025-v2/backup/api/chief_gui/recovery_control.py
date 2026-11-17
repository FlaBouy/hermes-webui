"""Explicit fixed Chief recovery lane, authenticated separately from native sends."""
import hashlib,json,time
from pathlib import Path
from .control_journal import Journal
PREVIOUS_WRITER_SHA256='f4e6d3c416143c6c990baca2e2e6958f44a83d75f5d7bca97802570253296336'
CONTROL_PROTOCOL='chief.background-control.v1'
EXTENSION_ID='acnamomppijpghladglmclljlnpmpdbb'
CONTROL_PATH=Path.home()/'.hermes/webui/chief-gui/control-commands.json'

def control_active():
    return CONTROL_PATH.exists() and Journal(CONTROL_PATH).active()

class ControlService:
    def __init__(self,runtime,*,journal=None,voice=None,now_ms=lambda:int(time.time()*1000)):
        self.runtime=runtime;self.journal=journal or Journal(CONTROL_PATH);self.voice=voice;self.now_ms=now_ms;self.last_poll=None
    def _voice(self):
        from .native_call import voice_owner
        return self.voice or voice_owner()
    def _safe(self,relay):
        from .native_call import voice_idle,text_idle,store
        if not voice_idle(self._voice()):raise RuntimeError('Disconnect Biggy voice before recovery')
        if store().peek()['phase'] not in ('idle','refused'):raise RuntimeError('Chief Call audio custody is held or uncertain')
        if not text_idle(relay):raise RuntimeError('Chief text delivery remains unresolved')
    def request(self,data):
        if not isinstance(data,dict) or set(data)!={'request_id','action'}:raise ValueError('Invalid fixed recovery request')
        # Validate before explicit receiver startup.
        import uuid
        if data['action'] not in ('reconnect','reload_extension') or str(uuid.UUID(data['request_id']))!=data['request_id']:raise ValueError('Invalid recovery identity')
        if self.journal.path.exists():
            prior=self.journal.latest()
            if prior and prior.get('request_id')==data['request_id']:
                if prior['action']!=data['action']:raise ValueError('Recovery identity changed')
                return prior
        relay=self.runtime.start();relay.control_service=self;owner=self._voice()
        with owner.lock,relay.lock:
            self._safe(relay)
            from .native_call import store
            with store().recovery_admission():
                return self.journal.enqueue(data['request_id'],data['action'])
    def status(self):
        now=self.now_ms();fresh=bool(self.last_poll and 0<=now-self.last_poll['at_ms']<=15000)
        return {'schema':'chief.control-status.v1','background_reachable':fresh,'pending':self.journal.active() if self.journal.path.exists() else False,'latest':self.journal.latest() if self.journal.path.exists() else None,'message':'Extension control reachable; Chief identity is qualified separately.' if fresh else 'Extension control not recently reachable; stopped/disabled extensions need ordinary owner recovery.'}
    def _binding(self,headers):
        from .writer_readiness import EXPECTED_WRITER_SHA256,EXPECTED_BROWSER_PROFILE_HASH,source_current
        import uuid
        expected={'X-Chief-Extension':EXTENSION_ID,'X-Chief-Control':CONTROL_PROTOCOL,'X-Chief-Profile':EXPECTED_BROWSER_PROFILE_HASH}
        source=headers.get('X-Chief-Source');boot=headers.get('X-Chief-Boot')
        if source not in (EXPECTED_WRITER_SHA256,PREVIOUS_WRITER_SHA256):raise PermissionError('Unknown recovery source version')
        try:
            if str(uuid.UUID(boot))!=boot:raise ValueError()
        except (ValueError,TypeError,AttributeError):raise PermissionError('Recovery boot identity unavailable') from None
        if any(headers.get(k)!=v for k,v in expected.items()):raise PermissionError('Recovery browser binding unavailable')
        origin=headers.get('Origin')
        if origin and origin!='chrome-extension://'+EXTENSION_ID:raise PermissionError('Recovery origin unavailable')
        if not source_current(EXPECTED_WRITER_SHA256):raise PermissionError('Recovery source unavailable')
        return hashlib.sha256(json.dumps(expected,sort_keys=True).encode()).hexdigest(),boot,source
    def poll(self,headers):
        binding,boot,source=self._binding(headers);relay=self.runtime.relay
        if relay is None:return {'command':None}
        owner=self._voice()
        with owner.lock,relay.lock:
            self.last_poll={'at_ms':self.now_ms(),'binding':binding}
            from .writer_readiness import EXPECTED_WRITER_SHA256
            if source==EXPECTED_WRITER_SHA256:self.journal.acknowledge_boot(binding,boot)
            try:self._safe(relay)
            except RuntimeError:return {'command':None,'blocked':True}
            from .native_call import store
            with store().recovery_admission():
                return {'command':self.journal.claim(binding,boot)}
    def result(self,headers,data):
        binding,boot,source=self._binding(headers)
        if not isinstance(data,dict) or set(data)!={'request_id','outcome'}:raise ValueError('Invalid recovery result')
        return self.journal.result(data['request_id'],data['outcome'],binding,boot)
