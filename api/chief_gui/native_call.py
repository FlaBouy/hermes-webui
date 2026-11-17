"""One fixed Chief native Call handoff; no listener/browser/import side effects."""
import contextlib
import hashlib
import importlib.util
import threading
import time
from pathlib import Path

_helper=None
_helper_lock=threading.Lock()
HELPER_PATH=Path('/Users/rick/jarvis-pedal/chief_call_handoff.py')
HELPER_SHA256='38f3a0c0811c1a29b144004b0b0ac768a85185d6282f53d4634a843d2f9e6e70'

def helper():
    global _helper
    with _helper_lock:
        if _helper is None:
            if HELPER_PATH.is_symlink() or HELPER_PATH.stat().st_size>65536:
                raise RuntimeError('Chief audio handoff helper unavailable')
            raw=HELPER_PATH.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=HELPER_SHA256:raise RuntimeError('Chief audio handoff helper source changed')
            spec=importlib.util.spec_from_file_location('biggy_chief_call_handoff',HELPER_PATH)
            module=importlib.util.module_from_spec(spec);exec(compile(raw,str(HELPER_PATH),'exec'),module.__dict__)
            _helper=module
        return _helper

def store():return helper().Store()

def call_active():
    from .startup_connect import connection_active
    if connection_active():return True
    try:
        custody=store()
        return custody.peek()['phase'] not in ('idle','refused') or custody.recovery_active()
    except Exception:return True # No new voice claim while custody is unknown.

@contextlib.contextmanager
def voice_admission():
    from api.biggy_realtime import Refused
    try:
        from .startup_connect import connection_active
        if connection_active():raise RuntimeError('Chief is reconnecting')
        with store().voice_admission():yield
    except (RuntimeError,OSError,ValueError):
        raise Refused('Chief audio handoff is active or uncertain; no new Biggy voice connection was admitted.') from None

def voice_owner():
    from api.biggy_realtime import OWNER
    return OWNER

def voice_idle(owner):
    # Caller holds the actual voice manager lock. Never infer from health/streams.
    from api.biggy_realtime import reconcile_orphaned_handoffs, voice_lease_blocks_chief
    reconcile_orphaned_handoffs(owner)
    return not (voice_lease_blocks_chief(owner) or owner.native_pending or owner.handoffs
                or owner.physical_intent and owner.clock()<owner.physical_intent['expires'])

def call_text_status(relay, *, fresh=False):
    from .delivery import delivered, transport_resolved
    from .prequeue_reconciliation import proven_not_dispatched
    from .terminal_unknown import call_abandonments
    abandoned=call_abandonments(relay,fresh=fresh)
    blocked=[]
    for rid,row in relay.receipts.items():
        if rid in abandoned or proven_not_dispatched(row):continue
        receipt=row.get('receipt',{})
        if not delivered(row.get('job')) and (receipt.get('outcome')=='unknown'
            or receipt.get('accepted') is True and not transport_resolved(row.get('job'))):
            blocked.append(rid)
    current=relay.job
    if current and not transport_resolved(current) and current.get('request_id') not in abandoned:
        blocked.append(current.get('request_id'))
    return {'idle':not blocked,'abandoned':sorted(abandoned),'blocked':sorted(set(x for x in blocked if x))}

def text_idle(relay, *, fresh=False):
    return call_text_status(relay,fresh=fresh)['idle']

class CallService:
    def __init__(self,runtime,*,custody=None,voice=None,clock=time.monotonic,sleep=time.sleep,now_ms=lambda:int(time.time()*1000)):
        self.runtime,self.custody,self.voice=runtime,custody,voice
        self.clock,self.sleep,self.now_ms=clock,sleep,now_ms
    def state(self):return (self.custody or store()).snapshot()
    def _store(self):return self.custody or store()
    def _voice(self):return self.voice or voice_owner()
    def unavailable_reason(self,relay,owner):
        from api.biggy_realtime import voice_lease_blocks_chief
        if voice_lease_blocks_chief(owner):
            return ('Reconnect Biggy voice, then disconnect it before calling Chief.' if owner.clock()>=owner.lease.get('expires',0) else 'Disconnect Biggy voice before calling Chief.')
        if not voice_idle(owner):return 'Biggy voice work is pending; wait before calling Chief.'
        if not text_idle(relay):return 'Chief text delivery is pending or uncertain; nothing can be replayed. Review its owner disposition; reconnect does not clear this hold.'
        writer=(relay.snapshot or {}).get('writer',{})
        if writer.get('composer_empty') is False:
            return 'Chief has an unsent draft. It is preserved; finish or keep it in Chief. Reconnect does not clear or send drafts.'
        if writer.get('generation_idle') is False:
            return 'Chief is still responding. Wait for it to finish; reconnect does not resend the request.'
        if (relay.snapshot or {}).get('native_call',{}).get('launch_ready') is False:
            return 'Chief Observer is connected, but its exact native Start call control is unavailable. Check the existing Chief profile.'
        return 'The paired Chief page and native Start call control must be ready.'
    def _binding(self,relay,owner,*,text_status=None):
        from .startup_connect import connection_active
        if connection_active():return None
        from .writer_readiness import writer_readiness
        text_ok=(text_status or call_text_status(relay,fresh=True))['idle']
        ready=writer_readiness(relay,now_ms=self.now_ms(),require_slot=False)
        call=(relay.snapshot or {}).get('native_call',{})
        if not isinstance(call,dict):return None
        evidence=call.get('evidence')
        captured=call.get('captured_at_ms')
        if type(captured)is not int or not 0<=self.now_ms()-captured<=5000:return None
        if not ready or not text_ok or not voice_idle(owner) or call.get('launch_ready')is not True or not self._valid_evidence(evidence) or evidence['active'] or evidence['controls_present'] or not evidence['command_idle']:return None
        return {'target':helper().TARGET,'paired':True,'room_verified':True,'profile_verified':True,
                'start_call_available':True,'text_idle':True,'browser_voice_idle':True,
                'observer_id':str(relay.owner),'observed_at_ms':relay.snapshot_received_at_ms,
                'call_lifecycle_baseline':{'observer_id':str(relay.owner),'source_sha256':relay.snapshot['writer']['source_sha256'],
                    'timeline_ids':list(evidence['timeline_ids']),'ended_ids':list(evidence['ended_ids']),'manual_start_revision':evidence['manual_start_revision']}}
    @staticmethod
    def _valid_evidence(value):
        if not isinstance(value,dict) or set(value)!={'schema','active','controls_present','manual_start_revision','timeline_ids','ended_ids','command_idle','launch_ready'} or value['schema']!='chief.native-call-evidence.v1':return False
        if any(type(value[k])is not bool for k in ('active','controls_present','command_idle','launch_ready')):return False
        if type(value['manual_start_revision'])is not int or not 0<=value['manual_start_revision']<=1000000000:return False
        ids=value['timeline_ids'];ended=value['ended_ids']
        if not isinstance(ids,list) or not 1<=len(ids)<=64 or any(not isinstance(x,str) or len(x)>256 or not x.startswith(helper().TARGET['room']+'~') for x in ids) or len(set(ids))!=len(ids):return False
        if not isinstance(ended,list) or len(ended)>32 or any(not isinstance(x,str) or x not in ids or '~CalpicoMessage~' not in x for x in ended) or len(set(ended))!=len(ended):return False
        return True
    def observe_snapshot(self,observer):
        from .writer_readiness import writer_identity
        relay=self.runtime.relay
        if relay is None:return
        owner=self._voice()
        with owner.lock,relay.lock:
            if observer!=relay.owner:return
            identity=writer_identity(relay,now_ms=self.now_ms())
            if identity is None:return
            try:
                state=self._store().peek()
                if state['phase'] not in ('native_dispatching','native_dispatched','active','ending','return_requested','reacquiring','restoring','uncertain') or not state.get('call_lifecycle_baseline'):return
                call=(relay.snapshot or {}).get('native_call',{});value=call.get('evidence');captured=call.get('captured_at_ms')
                if type(captured)is not int or captured>self.now_ms() or not self._valid_evidence(value):return
                self._store().observe_native_call(state['request_id'],{'observer_id':str(observer),'source_sha256':identity['context']['source_sha256'],
                    'observed_at_ms':captured,**{k:value[k] for k in ('active','controls_present','manual_start_revision','timeline_ids','ended_ids','command_idle','launch_ready')}})
            except (RuntimeError,OSError,ValueError,TypeError,KeyError):
                self.lifecycle_unavailable=True # Audio remains held; unrelated text observation stays valid.
    def ended_for_observer(self,observer):
        relay=self.runtime.relay
        if relay is None or observer!=relay.owner:return None
        try:
            state=self._store().peek();proof=state.get('call_ended_receipt')
            if isinstance(proof,dict) and proof.get('observer_id')==observer and proof.get('request_id')==state.get('request_id'):return proof
        except (RuntimeError,OSError,ValueError,TypeError):pass
        return None
    def readiness(self,relay,owner):
        text_status=call_text_status(relay) if relay is not None else {'idle':False,'abandoned':[],'blocked':[]}
        state=self._store().peek();now=self.now_ms();phase=state['phase']
        report=state.get('pedal_report',{})
        age=now-getattr(relay,'snapshot_received_at_ms',0) if relay is not None else 999999
        from .writer_readiness import writer_identity
        fresh=relay is not None and 0<=age<=5000 and writer_identity(relay,now_ms=now) is not None
        ready=False;reason='Chief observation is unavailable.'
        if relay is not None:
            if phase not in helper().NORMAL:reason='Chief '+phase.replace('_',' ')+'.'
            elif not helper().physical_ready(state,now):reason='Smedley pedal or input/output stream observations are not ready.'
            elif not voice_idle(owner) or not text_status['idle']:reason=self.unavailable_reason(relay,owner)
            elif self._store().recovery_active():reason='Chief recovery is pending.'
            elif self._binding(relay,owner,text_status=text_status) is None:reason=self.unavailable_reason(relay,owner)
            else:
                ready=True
                reason=('Chief ready — LEFT starts. Previous text delivery remains unknown; owner abandoned it and replay stays blocked.'
                        if text_status['abandoned'] else 'Chief ready — LEFT starts; RIGHT hangs up during a call.')
        captured=(relay.snapshot or {}).get('native_call',{}).get('captured_at_ms') if relay is not None else None
        capture_ttl=max(0,5000-(now-captured)) if type(captured)is int and now>=captured else 0
        ttl=min(max(0,5000-age),capture_ttl) if fresh else 0
        ttl=min(ttl,*[max(0,1500-(now-report.get(k+'_at_ms',0))) for k in ('input','output')])
        if text_status['abandoned']:ttl=min(ttl,1000)
        ready=ready and ttl>0
        if not ttl:reason='Chief observations or Smedley pedal heartbeat are not recently verified.'
        mode=('idle' if ready else 'unavailable') if phase in helper().NORMAL else ('active' if phase=='active' else 'ending' if phase=='ending' else 'restoring' if phase in ('return_requested','reacquiring','restoring') else 'uncertain' if phase=='uncertain' else 'starting')
        if phase=='active':
            native=(relay.snapshot or {}).get('native_call',{}) if relay is not None else {}
            facts=native.get('evidence');stamp=native.get('captured_at_ms')
            current=(fresh and type(stamp)is int and 0<=now-stamp<=1500 and self._valid_evidence(facts))
            ttl=min(ttl,max(0,1500-(now-stamp))) if current else 0
            if not (current and facts['active'] and facts['controls_present']):
                mode='uncertain' if current and not facts['active'] and not facts['controls_present'] else 'unavailable'
                reason=('Chief audio ownership needs recovery. Use Reset audio.' if mode=='uncertain'
                        else 'Current Chief call state could not be verified; audio remains held.')
        if not ttl:mode='unavailable'
        return {'schema':'chief.call-readiness.v2','ready':ready,'phase':mode,'reason':reason,'revision':state['revision'],
            'observed_at_ms':now,'expires_at_ms':now+ttl,'pedal_generation':report.get('generation'),'request_id':state.get('request_id'),
            'text_transport':{'state':'blocked' if not text_status['idle'] else 'abandoned_unknown' if text_status['abandoned'] else 'idle',
                              'abandoned_request_ids':text_status['abandoned'],'blocked_request_ids':text_status['blocked'],'replay_permitted':False}}

    def current_native_status(self,relay):
        from .writer_readiness import writer_identity
        now=self.now_ms();value={'schema':'chief.current-native-state.v1','state':'unavailable','observed_at_ms':now,'expires_at_ms':now}
        if relay is None or writer_identity(relay,now_ms=now) is None:return value
        call=(relay.snapshot or {}).get('native_call',{});facts=call.get('evidence');stamp=call.get('captured_at_ms')
        if type(stamp)is not int or not 0<=now-stamp<=1500 or not self._valid_evidence(facts):return value
        if facts['active'] and facts['controls_present']:value['state']='active'
        elif (not facts['active'] and not facts['controls_present'] and facts['command_idle'] and facts['launch_ready']
              and (relay.snapshot or {}).get('writer',{}).get('generation_idle') is True):value['state']='idle'
        if value['state']!='unavailable':value.update(observed_at_ms=stamp,expires_at_ms=stamp+1500)
        return value

    def handle(self,action,data):
        custody=self._store();owner=self._voice()
        if action=='status':
            if data!={}:raise ValueError('Invalid Call status')
            result=custody.snapshot();relay=self.runtime.relay
            if relay is not None:
                with owner.lock,relay.lock:
                    relay.native_call_service=self
                    self.observe_snapshot(relay.owner)
                    result=custody.snapshot()
                    result['readiness']=self.readiness(relay,owner)
                    result['current_native']=self.current_native_status(relay)
            return result
        if action=='recover':
            if not isinstance(data,dict) or set(data)!={'request_id','recovery_id','issued_at_ms'}:
                raise ValueError('Invalid explicit current-idle recovery')
            relay=self.runtime.relay
            if relay is None:raise RuntimeError('Current Chief observation required')
            from .startup_connect import connection_active
            from .writer_readiness import writer_identity
            with owner.lock,relay.lock:
                if (connection_active() or not voice_idle(owner) or custody.recovery_active()
                    or relay.job and relay.job.get('phase') in ('queued','claimed')
                    or writer_identity(relay,now_ms=self.now_ms()) is None
                    or (relay.snapshot or {}).get('writer',{}).get('generation_idle') is not True
                    or (relay.snapshot or {}).get('writer',{}).get('slot_available') is not True):
                    raise RuntimeError('Current-idle recovery admission unavailable')
                call=(relay.snapshot or {}).get('native_call',{})
                evidence=call.get('evidence');captured=call.get('captured_at_ms')
                state=custody.peek();baseline=state.get('call_lifecycle_baseline',{});chain=state.get('recovery_observer_chain',[])
                if (self._valid_evidence(evidence) and type(captured)is int and 0<=self.now_ms()-captured<=1500
                    and (evidence['active'] or evidence['controls_present'])):
                    raise RuntimeError('Chief has active call controls. End that call before resetting audio.')
                if (relay.owner!=(chain[-1]['observer_id'] if chain else baseline.get('observer_id'))
                    or not self._valid_evidence(evidence) or type(captured)is not int
                    or not 0<=self.now_ms()-captured<=1500
                    or evidence['active'] or evidence['controls_present']
                    or not evidence['command_idle'] or not evidence['launch_ready']
                    or evidence['manual_start_revision']!=baseline.get('manual_start_revision')
                    or state.get('call_active_evidence',{}).get('anchor_id') not in evidence['timeline_ids']):
                    raise RuntimeError('Current native idle could not be verified; audio remains held')
                retained=baseline.get('timeline_ids',[]);timeline=evidence['timeline_ids']
                if not retained or retained[-1] not in timeline:
                    raise RuntimeError('Current Chief timeline continuity could not be verified')
                start=timeline.index(retained[-1]);overlap=min(len(retained),start+1)
                if (timeline[start-overlap+1:start+1]!=retained[-overlap:]
                    or any(x in retained for x in timeline[start+1:])):
                    raise RuntimeError('Current Chief timeline continuity changed; audio remains held')
                self.observe_snapshot(relay.owner)
                return custody.recover_current_idle(data['request_id'],recovery_id=data['recovery_id'],issued_at_ms=data['issued_at_ms'])
        if action=='return':
            if set(data)!={'request_id','owner_confirmed'}:raise ValueError('Invalid owner return')
            return custody.request_return(data['request_id'],owner_confirmed=data['owner_confirmed'])
        if action=='end':
            if not isinstance(data,dict) or set(data) not in ({'request_id','issued_at_ms'},{'schema','request_id','generation','issued_at_ms'}):raise ValueError('Invalid exact Chief end intent')
            if 'schema'in data and data['schema']!='chief.native-call-end.v2':raise ValueError('Invalid pedal end intent')
            relay=self.runtime.relay
            if relay is None:
                with owner.lock:return custody.request_end(data['request_id'],generation=data.get('generation'),issued_at_ms=data['issued_at_ms'])
            with owner.lock,relay.lock:
                return custody.request_end(data['request_id'],generation=data.get('generation'),issued_at_ms=data['issued_at_ms'])
        if action not in ('request','wake'):raise ValueError('Unknown Call action')
        if not isinstance(data,dict):raise ValueError('Invalid start event')
        expected={'request_id','issued_at_ms'} if action=='request' else {'schema','request_id','generation','issued_at_ms'}
        if set(data)!=expected or action=='wake' and data['schema']!='chief.native-call-wake.v2':raise ValueError('Invalid start event')
        import uuid
        if not isinstance(data['request_id'],str) or str(uuid.UUID(data['request_id']))!=data['request_id'] or type(data['issued_at_ms'])is not int or not 0<=self.now_ms()-data['issued_at_ms']<=1500:raise ValueError('Invalid or stale start event')
        relay=self.runtime.start();relay.native_call_service=self
        with owner.lock,relay.lock:
            existing=custody.peek()
            if existing.get('request_id')==data['request_id']:return existing # Once-only exact event, no new command.
            ready=self.readiness(relay,owner)
            if not ready['ready']:raise RuntimeError(ready['reason'])
            binding=self._binding(relay,owner)
            if binding is None:raise RuntimeError('Current Chief Call admission could not be verified; nothing called.')
            # Revoke only an idle Biggy transport while audio ownership is locked.
            # Stale browser heartbeats/turns then fail lease validation; active
            # turns and native handoffs were refused by readiness above.
            if owner.lease is not None:
                owner.lease = None
            state=custody.request('gui' if action=='request' else 'left_pedal',generation=data.get('generation'),
                request_id=data['request_id'],issued_at_ms=data['issued_at_ms'],binding=binding)
        # Physical adapters perform actual stream closure; no lock is held while waiting.
        end=self.clock()+4
        while self.clock()<end:
            state=custody.snapshot()
            if state['request_id']!=data['request_id']:raise ValueError('Call identity changed')
            if state['phase'] not in ('requested','releasing','mic_released'):return state
            self.sleep(.05)
        state=custody.snapshot()
        if not state['dispatch_reserved'] and state['phase'] in ('requested','releasing','mic_released'):
            custody.refuse_before_dispatch(state['request_id'],'Native Chief or physical audio release was not ready; no Call replayed')
        return custody.snapshot()
    def claim(self,observer):
        custody=self._store();owner=self._voice();relay=self.runtime.relay
        if relay is None:return None
        with owner.lock,relay.lock:
            state=custody.peek()
            if observer!=relay.owner:return None
            # A replacement observer recovers evidence only for this held transaction.
            if state.get('recovery_observer_chain') and state['phase'] not in helper().NORMAL:return None
            action=None
            if state['phase']=='mic_released':
                binding=self._binding(relay,owner)
                if binding is None:return None
                state=custody.reserve_dispatch(state['request_id'],binding);action='start'
            elif state['phase']=='ending' and state.get('end_requested') and not state.get('call_ended_receipt') and not state.get('hangup_reserved'):
                from .writer_readiness import writer_identity
                identity=writer_identity(relay,now_ms=self.now_ms());evidence=(relay.snapshot or {}).get('native_call',{}).get('evidence')
                if identity is None or type(relay.snapshot.get('native_call',{}).get('captured_at_ms'))is not int or not 0<=self.now_ms()-relay.snapshot['native_call']['captured_at_ms']<=1500 or not self._valid_evidence(evidence) or not evidence['active'] or not evidence['command_idle']:return None
                state=custody.reserve_hangup(state['request_id'],{'observer_id':str(observer),'source_sha256':identity['context']['source_sha256']});action='hangup'
            if action is None:return None
            return {'schema':'chief.native-call-command.v2','action':action,'request_id':state['request_id'],'target':state['target'],
                'observer_id':observer,'native_manual_revision':state['call_lifecycle_baseline']['manual_start_revision'],
                'source_sha256':relay.snapshot['writer']['source_sha256'],'expires_at_ms':self.now_ms()+1200}
    def observe(self,observer,data):
        relay=self.runtime.relay
        if relay is None or observer!=relay.owner:raise ValueError('Unbound Call observer')
        if set(data)!={'request_id','outcome','action'} or data['outcome'] not in ('dispatched','uncertain','not_dispatched') or data['action']not in ('start','hangup'):raise ValueError('Invalid native Call receipt')
        return self._store().dispatch_result(data['request_id'],data['outcome'],data['action'])
