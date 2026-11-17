"""Owner-local Chief native-call custody. Stdlib only; import has no effects.

The physical pedal owns stream-boundary ACKs. Biggy owns authenticated requests
and the paired public-UI native Start call dispatch. Neither captures Chief audio.
"""
import contextlib
import copy
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time
import uuid

SCHEMA = 'biggy.chief-call-handoff.v1'
TARGET = {'origin': 'https://chatgpt.com', 'path': '/dots/home',
          'room': '212320ea54408196a7cdc61cb03f148a',
          'profile_marker': 'Open Master Chief’s profile', 'start_call_label': 'Start call'}
DEFAULT_PATH = Path.home() / '.jarvis-ptt' / 'chief-call-handoff.json'
CONTROL_PATH = Path.home()/'.hermes/webui/chief-gui/control-commands.json'
PHASES = {'idle', 'requested', 'releasing', 'mic_released', 'native_dispatching',
          'native_dispatched', 'active', 'ending', 'restoring', 'return_requested', 'reacquiring', 'uncertain', 'refused'}
NORMAL = {'idle', 'refused'}

class HandoffError(RuntimeError):
    pass

def _now_ms():
    return int(time.time() * 1000)

def _initial():
    return {'schema': SCHEMA, 'phase': 'idle', 'revision': 0,
            'request_id': None, 'target': copy.deepcopy(TARGET), 'dispatch_reserved': False,
            'input_released': False, 'output_released': False,
            'input_reacquired': False, 'output_reacquired': False}

def _valid(value):
    if not isinstance(value, dict) or value.get('schema') != SCHEMA or value.get('phase') not in PHASES or value.get('target') != TARGET:
        raise HandoffError('Invalid handoff state; existing bytes preserved')
    if type(value.get('revision')) is not int or value['revision'] < 0 or type(value.get('dispatch_reserved')) is not bool:
        raise HandoffError('Invalid handoff state revision')
    if any(type(value.get(name)) is not bool for name in ('input_released', 'output_released', 'input_reacquired', 'output_reacquired')):
        raise HandoffError('Invalid physical stream ACK flags')
    if value.get('request_id') is not None:
        try:
            if str(uuid.UUID(value['request_id'])) != value['request_id']: raise ValueError()
        except (ValueError, TypeError, AttributeError): raise HandoffError('Invalid request identity')
    elif value['phase'] != 'idle':
        raise HandoffError('Missing request identity')
    return value

def physical_ready(state,now_ms,generation=None):
    report=state.get('pedal_report',{})
    if state.get('phase') not in NORMAL or not isinstance(report,dict):return False
    current=report.get('generation')
    return (isinstance(current,str) and bool(current) and (generation is None or generation==current)
        and report.get('busy') is False
        and all(report.get(k+'_open') is True and type(report.get(k+'_at_ms'))is int
            and 0<=now_ms-report[k+'_at_ms']<=1500 for k in ('input','output')))

class Store:
    def __init__(self, path=DEFAULT_PATH, *, now_ms=_now_ms, lock_seconds=1.0):
        self.path = Path(path)
        self.lock_path = self.path.with_suffix(self.path.suffix + '.lock')
        self.now_ms = now_ms
        self.lock_seconds = lock_seconds

    @contextlib.contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.path.parent, 0o700)
        flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
        fd = os.open(self.lock_path, flags, 0o600)
        os.fchmod(fd, 0o600)
        deadline = time.monotonic() + self.lock_seconds
        try:
            while True:
                try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); break
                except BlockingIOError:
                    if time.monotonic() >= deadline: raise HandoffError('Handoff lock unavailable')
                    time.sleep(0.01)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _read(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        except FileNotFoundError:
            return _initial()
        try:
            with os.fdopen(fd, 'rb') as stream:
                raw = stream.read(16385)
            if len(raw) > 16384: raise HandoffError('Handoff state exceeds bound')
            return _valid(json.loads(raw))
        except (UnicodeError, json.JSONDecodeError):
            raise HandoffError('Unreadable handoff state; existing bytes preserved')

    def _write(self, state):
        _valid(state)
        raw = json.dumps(state, sort_keys=True, separators=(',', ':')).encode()
        if len(raw) > 16384: raise HandoffError('Handoff state exceeds bound')
        fd, temporary = tempfile.mkstemp(prefix='.chief-call-', dir=self.path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)

    def transaction(self, operation):
        with self._locked():
            state = self._read()
            before = copy.deepcopy(state)
            result = operation(state)
            if state != before:
                state['revision'] = before['revision'] + 1
                state['updated_at_ms'] = self.now_ms()
                self._write(state)
            return copy.deepcopy(result)

    def recovery_active(self):
        try:
            fd=os.open(CONTROL_PATH,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        except FileNotFoundError:return False
        try:
            with os.fdopen(fd,'rb') as stream:raw=stream.read(262145)
            if len(raw)>262144:raise HandoffError('Chief recovery state exceeds bound')
            value=json.loads(raw)
            if not isinstance(value,dict) or value.get('schema')!='chief.control-journal.v1' or not isinstance(value.get('commands'),list) or len(value['commands'])>32:raise HandoffError('Chief recovery state unavailable')
            for row in value['commands']:
                if not isinstance(row,dict) or row.get('phase') not in ('queued','claimed','done','blocked','uncertain','expired') or row.get('phase')=='queued' and type(row.get('expires_at_ms'))is not int:raise HandoffError('Chief recovery state unavailable')
            return any(row['phase'] in ('claimed','uncertain') or row['phase']=='queued' and type(row.get('expires_at_ms'))is int and self.now_ms()<=row['expires_at_ms'] for row in value['commands'])
        except (UnicodeError,ValueError):raise HandoffError('Chief recovery state unavailable') from None

    @contextlib.contextmanager
    def recovery_admission(self):
        """OWNER -> relay -> helper -> journal, held through finite journal mutation only."""
        with self._locked():
            state=self._read()
            if state['phase'] not in NORMAL:raise HandoffError('Chief audio custody prevents recovery')
            yield copy.deepcopy(state)

    @contextlib.contextmanager
    def voice_admission(self):
        """Hold only through server OWNER lease/intent assignment, never I/O.

        Caller holds OWNER.lock first. LEFT request uses the same flock, so it
        cannot reserve between an idle check and a new Biggy lease commit.
        """
        with self._locked():
            state = self._read()
            if state['phase'] not in NORMAL or self.recovery_active():
                raise HandoffError('Chief handoff or recovery owns audio; Biggy voice admission refused')
            yield copy.deepcopy(state)

    def peek(self):
        # Normal Biggy voice checks must not create a new state or lock directory.
        if not os.path.lexists(self.path):
            return _initial()
        return self.snapshot()

    def snapshot(self):
        return self.transaction(lambda state: state)

    def request(self, origin, *, generation=None, request_id=None, issued_at_ms=None, binding=None):
        if origin not in ('gui','left_pedal'):raise HandoffError('Unqualified request origin')
        rid=request_id or str(uuid.uuid4())
        if not isinstance(rid,str) or str(uuid.UUID(rid))!=rid:raise HandoffError('Invalid start event')
        def apply(state):
            if any(e.get('request_id')==rid and e.get('generation')==generation for e in state.get('cancelled_start_events',[])):raise HandoffError('Start was cancelled by exact RIGHT event')
            # Same event never starts twice, including an uncertain transport return.
            if state.get('request_id')==rid:return state
            now=self.now_ms()
            if type(issued_at_ms)is not int or not 0<=now-issued_at_ms<=1500:raise HandoffError('Stale start event')
            recent=state.get('recent_start_events',[])
            if rid in recent:raise HandoffError('Start event already consumed')
            if not physical_ready(state,now,generation) or self.recovery_active():raise HandoffError('Physical Chief start admission unavailable')
            report=copy.deepcopy(state['pedal_report']);cancelled=copy.deepcopy(state.get('cancelled_start_events',[]))
            if not isinstance(binding,dict) or not isinstance(binding.get('call_lifecycle_baseline'),dict):raise HandoffError('Coordinator admission binding missing')
            state.clear();state.update(_initial(),phase='requested',request_id=rid,origin=origin,
                requester_generation=report['generation'],requested_at_ms=now,deadline_ms=now+8000,
                pedal_report=report,cancelled_start_events=cancelled,call_lifecycle_baseline=copy.deepcopy(binding['call_lifecycle_baseline']),recent_start_events=(recent+[rid])[-32:],end_requested=False,hangup_reserved=False)
            return state
        return self.transaction(apply)

    def request_end(self,request_id,*,generation=None,issued_at_ms=None):
        def apply(state):
            if type(issued_at_ms)is not int or not 0<=self.now_ms()-issued_at_ms<=1500:raise HandoffError('Stale RIGHT event')
            if request_id!=state.get('request_id'):
                report=state.get('pedal_report',{})
                if not generation or generation!=report.get('generation'):raise HandoffError('Foreign pending start cancellation')
                try:
                    if str(uuid.UUID(request_id))!=request_id:raise ValueError()
                except (ValueError,TypeError,AttributeError):raise HandoffError('Invalid pending event')
                events=state.setdefault('cancelled_start_events',[])
                event={'request_id':request_id,'generation':generation}
                if event not in events:events.append(event);state['cancelled_start_events']=events[-32:]
                return state
            if generation is not None and generation!=state.get('requester_generation'):raise HandoffError('Foreign pedal generation')
            if state['phase'] in NORMAL or state['phase'] in ('return_requested','reacquiring','restoring'):raise HandoffError('No Chief call to hang up')
            if state['phase']=='uncertain':raise HandoffError('Chief call outcome unknown; no new native command')
            if state.get('end_requested'):return state
            state['end_requested']=True
            if not state['dispatch_reserved']:
                # No browser command has escaped; cancellation cannot race a future click.
                state.update(phase='return_requested',reason='owner_cancelled_before_dispatch',input_reacquired=False,output_reacquired=False)
                state['cancelled_before_dispatch']=True
            elif state['phase']=='active':state.update(phase='ending',reason='owner_requested_hangup')
            return state
        return self.transaction(apply)

    def reserve_hangup(self,request_id,binding):
        def apply(state):
            self._same(state,request_id)
            baseline=state.get('call_lifecycle_baseline',{})
            if (state['phase']!='ending' or not state.get('end_requested') or state.get('hangup_reserved')
                or not state.get('call_active_evidence') or binding.get('observer_id')!=baseline.get('observer_id')
                or binding.get('source_sha256')!=baseline.get('source_sha256')):raise HandoffError('Hangup command not admissible')
            state['hangup_reserved']=True;state['hangup_reserved_at_ms']=self.now_ms();return state
        return self.transaction(apply)

    def _same(self, state, request_id):
        if state.get('request_id') != request_id: raise HandoffError('Handoff identity changed')

    def reserve_dispatch(self, request_id, fresh_binding):
        def apply(state):
            self._same(state, request_id)
            if (state['phase'] != 'mic_released' or state['dispatch_reserved']
                or state.get('input_released') is not True or state.get('output_released') is not True):
                raise HandoffError('Native call not dispatchable; never replay')
            if self.now_ms() > state['deadline_ms']:
                raise HandoffError('Native call admission expired')
            b = fresh_binding
            if (not isinstance(b, dict) or b.get('target') != TARGET
                or any(b.get(k) is not True for k in ('paired', 'room_verified', 'profile_verified', 'start_call_available', 'text_idle', 'browser_voice_idle'))
                or not isinstance(b.get('observer_id'), str) or not 1 <= len(b['observer_id']) <= 200
                or type(b.get('observed_at_ms')) is not int
                or not 0 <= self.now_ms()-b['observed_at_ms'] <= 1500):
                raise HandoffError('Fresh paired native-call qualification missing')
            baseline=b.get('call_lifecycle_baseline')
            if not isinstance(baseline,dict) or set(baseline)!={'observer_id','source_sha256','manual_start_revision','timeline_ids','ended_ids'} or baseline['observer_id']!=b['observer_id'] or not isinstance(baseline['source_sha256'],str) or len(baseline['source_sha256'])!=64:raise HandoffError('Native call baseline missing')
            if type(baseline['manual_start_revision'])is not int or not 0<=baseline['manual_start_revision']<=1000000000:raise HandoffError('Invalid native call revision')
            self._call_ids(baseline['timeline_ids'],64)
            if not isinstance(baseline['ended_ids'],list) or len(baseline['ended_ids'])>32 or len(set(baseline['ended_ids']))!=len(baseline['ended_ids']) or any(x not in baseline['timeline_ids'] for x in baseline['ended_ids']):raise HandoffError('Invalid native call baseline')
            state['call_lifecycle_baseline']=copy.deepcopy(baseline)
            state.update(phase='native_dispatching', dispatch_reserved=True,
                         observer_id=b['observer_id'], dispatch_reserved_at_ms=self.now_ms())
            return state
        return self.transaction(apply)

    def _validated_ended_transaction(self, state):
        """Retained same-call end allows observation, never current idle or audio."""
        receipt=state.get('call_ended_receipt')
        baseline=state.get('call_lifecycle_baseline')
        active=state.get('call_active_evidence')
        if not all(isinstance(v,dict) for v in (receipt,baseline,active)):return False
        observers=[baseline.get('observer_id')]+[row.get('observer_id') for row in state.get('recovery_observer_chain',[]) if isinstance(row,dict)]
        started=active.get('observed_at_ms');ended=receipt.get('ended_observed_at_ms')
        return (receipt.get('schema')=='chief.native-call-ended.v1'
            and receipt.get('validated') is True
            and receipt.get('request_id')==state.get('request_id')
            and receipt.get('source_sha256')==baseline.get('source_sha256')
            and isinstance(baseline.get('source_sha256'),str)
            and receipt.get('observer_id') in observers
            and receipt.get('active_observed_at_ms')==started
            and type(started)is int and type(ended)is int and started<ended<=self.now_ms()
            and isinstance(receipt.get('end_message_id'),str)
            and receipt['end_message_id'].startswith(TARGET['room']+'~')
            and receipt['end_message_id'] not in baseline.get('ended_ids',[])
            and (not state.get('hangup_reserved') or state.get('hangup_result')=='dispatched'))

    def observation_attach_allowed(self, state=None):
        """Observation can recover lost evidence; it never grants audio or commands."""
        state=self.peek() if state is None else state
        if state['phase'] in NORMAL:return True
        return (state['phase'] in ('active','ending','uncertain','return_requested','reacquiring','restoring')
            and isinstance(state.get('call_active_evidence'),dict)
            and isinstance(state.get('call_lifecycle_baseline'),dict)
            and (not state.get('end_requested') or self._validated_ended_transaction(state))
            and not (state.get('hangup_reserved') and 'hangup_result' not in state))

    def bind_recovery_observer(self, *, previous_observer_id, observer_id, source_sha256,
                               connect_request_id, document_id, previous_absent):
        """Qualified background attests old tab absence. Retain original call provenance.

        No call outcome is inferred. New observer must still prove original timeline
        continuity, exact manual revision and a unique subsequent native end.
        """
        def apply(state):
            if state['phase'] in NORMAL:return state
            baseline=state.get('call_lifecycle_baseline',{})
            chain=state.get('recovery_observer_chain',[])
            if previous_absent is not True or str(uuid.UUID(connect_request_id))!=connect_request_id:
                raise HandoffError('Invalid observation connect identity')
            # Retry exact proved target after a crash, even if connect generation expired.
            # Retain the original binding receipt rather than rewriting provenance.
            if chain and all(chain[-1].get(k)==v for k,v in {
                'previous_observer_id':previous_observer_id,'observer_id':observer_id,
                'source_sha256':source_sha256,
                'document_id':document_id,'previous_absent':previous_absent}.items()):return state
            previous=chain[-1]['observer_id'] if chain else baseline.get('observer_id')
            if (previous_absent is not True or previous_observer_id!=previous
                or source_sha256!=baseline.get('source_sha256')
                or not isinstance(observer_id,str) or not observer_id.isdigit()
                or not isinstance(document_id,str) or not 1<=len(document_id)<=128
                or len(chain)>=8 or not self.observation_attach_allowed(state)):
                raise HandoffError('Call observation continuity unavailable')
            if str(uuid.UUID(connect_request_id))!=connect_request_id:
                raise HandoffError('Invalid observation connect identity')
            if observer_id==previous:return state
            state.setdefault('recovery_observer_chain',[]).append({
                'schema':'chief.call-observation-binding.v1',
                'previous_observer_id':previous,'observer_id':observer_id,
                'source_sha256':source_sha256,'document_id':document_id,
                'connect_request_id':connect_request_id,'previous_absent':True,
                'bound_at_ms':self.now_ms()})
            return state
        return self.transaction(apply)

    def observe_native_call(self, request_id, evidence):
        """Future-only server-qualified active -> new native end; never owner impersonation."""
        def apply(state):
            self._same(state, request_id)
            baseline=state.get('call_lifecycle_baseline')
            if state['phase'] not in ('native_dispatching','native_dispatched','active','ending','return_requested','reacquiring','restoring','uncertain') or not baseline:return state
            if not isinstance(evidence,dict) or set(evidence)!={'observer_id','source_sha256','observed_at_ms','active','controls_present','manual_start_revision','timeline_ids','ended_ids','command_idle','launch_ready'}:raise HandoffError('Invalid native call evidence')
            chain=state.get('recovery_observer_chain',[])
            expected_observer=chain[-1]['observer_id'] if chain else baseline['observer_id']
            if evidence['observer_id']!=expected_observer or evidence['source_sha256']!=baseline['source_sha256']:raise HandoffError('Native call binding changed')
            if type(evidence['manual_start_revision'])is not int or evidence['manual_start_revision']!=baseline['manual_start_revision']:raise HandoffError('Native call manual interference')
            if type(evidence['observed_at_ms'])is not int or not state.get('dispatch_reserved_at_ms',state.get('requested_at_ms',0))<=evidence['observed_at_ms']<=self.now_ms():raise HandoffError('Native facts precede this transaction or clock')
            if any(type(evidence[k])is not bool for k in ('active','controls_present','command_idle','launch_ready')):raise HandoffError('Invalid native controls')
            timeline=evidence['timeline_ids'];ended=evidence['ended_ids']
            self._call_ids(timeline,64);self._call_ids(ended,32,allow_empty=True)
            if any(x not in timeline for x in ended):raise HandoffError('Native end outside visible timeline')
            retained=baseline['timeline_ids'];anchor=retained[-1]
            if anchor not in timeline:return state
            start=timeline.index(anchor)
            # All visible retained baseline IDs through latest anchor must stay contiguous/in order.
            overlap_length=min(len(retained),start+1)
            if timeline[start-overlap_length+1:start+1]!=retained[-overlap_length:] or any(x in retained for x in timeline[start+1:]):return state
            if state['phase'] in ('return_requested','reacquiring','restoring'):
                # Physical ACKs alone never declare READY; fresh browser idle facts finish the transaction.
                ended=state.get('call_ended_receipt') or state.get('cancelled_before_dispatch') or state.get('owner_confirmed_ended') or state.get('observed_idle_recovery_receipt')
                if (ended and state.get('input_reacquired') and state.get('output_reacquired')
                    and 0<=self.now_ms()-evidence['observed_at_ms']<=1500
                    and not evidence['active'] and not evidence['controls_present'] and evidence['command_idle'] and evidence['launch_ready']):
                    state.update(phase='idle',reason=('observed_idle_recovery_physical_and_browser_ready' if state.get('observed_idle_recovery_receipt') else 'native_ended_physical_and_browser_ready'),browser_idle_at_ms=evidence['observed_at_ms'])
                return state
            if state.get('call_ended_receipt'):
                # Historical end proves the transaction, but only CURRENT idle permits physical reopen.
                if (state['phase'] in ('ending','uncertain') and self._validated_ended_transaction(state)
                    and state['call_ended_receipt']['end_message_id'] in evidence['ended_ids']
                    and 0<=self.now_ms()-evidence['observed_at_ms']<=1500
                    and evidence['observed_at_ms']>=state['call_ended_receipt']['ended_observed_at_ms']
                    and not evidence['active'] and not evidence['controls_present'] and evidence['command_idle'] and evidence['launch_ready']):
                    state.update(phase='return_requested',reason='verified_native_call_ended',input_reacquired=False,output_reacquired=False)
                return state
            active=state.get('call_active_evidence')
            if evidence['active'] is True:
                state.pop('idle_recovery_observations',None)
                if evidence['controls_present'] is not True:return state
                if active is None:
                    state['call_active_evidence']={'observed_at_ms':evidence['observed_at_ms'],'anchor_id':timeline[-1],'ended_ids':list(ended)}
                state['phase']='ending' if state.get('end_requested') else 'active'
                return state
            if (active and active['anchor_id'] in timeline and not evidence['active']
                and not evidence['controls_present'] and evidence['command_idle'] and evidence['launch_ready']
                and 0<=self.now_ms()-evidence['observed_at_ms']<=1500):
                observations=state.setdefault('idle_recovery_observations',[])
                sample={'observed_at_ms':evidence['observed_at_ms'],'observer_id':evidence['observer_id'],
                        'source_sha256':evidence['source_sha256'],'manual_start_revision':evidence['manual_start_revision'],
                        'active_anchor_id':active['anchor_id']}
                if observations and sample['observed_at_ms']-observations[-1]['observed_at_ms']>1500:
                    observations=[]
                if not observations or sample['observed_at_ms']-observations[-1]['observed_at_ms']>=500:
                    observations.append(sample);state['idle_recovery_observations']=observations[-2:]
            else:state.pop('idle_recovery_observations',None)
            if evidence['controls_present'] or not active or evidence['observed_at_ms']<=active['observed_at_ms']:return state
            if active['anchor_id'] not in timeline:return state
            new=[x for x in ended if x not in baseline['ended_ids'] and x not in active['ended_ids']]
            if len(new)!=1 or timeline.index(new[0])<=max(start,timeline.index(active['anchor_id'])):return state
            state.update(phase='ending',reason='native_end_observed_waiting_current_idle',
                         call_ended_receipt={'schema':'chief.native-call-ended.v1','validated':True,'request_id':request_id,
                                             'end_message_id':new[0],'observer_id':evidence['observer_id'],'source_sha256':baseline['source_sha256'],
                                             'active_observed_at_ms':active['observed_at_ms'],'ended_observed_at_ms':evidence['observed_at_ms']})
            if (0<=self.now_ms()-evidence['observed_at_ms']<=1500 and not evidence['active'] and not evidence['controls_present']
                and evidence['command_idle'] and evidence['launch_ready']):
                state.update(phase='return_requested',reason='verified_native_call_ended',input_reacquired=False,output_reacquired=False)
            return state
        return self.transaction(apply)

    @staticmethod
    def _call_ids(ids,limit,allow_empty=False):
        if not isinstance(ids,list) or (not ids and not allow_empty) or len(ids)>limit or any(not isinstance(x,str) or len(x)>256 or not x.startswith(TARGET['room']+'~') for x in ids) or len(set(ids))!=len(ids):raise HandoffError('Invalid native call timeline')

    def dispatch_result(self,request_id,outcome,action='start'):
        if outcome not in ('dispatched','uncertain','not_dispatched') or action not in ('start','hangup'):raise HandoffError('Invalid dispatch outcome')
        def apply(state):
            self._same(state,request_id)
            reserved=state['dispatch_reserved'] if action=='start' else state.get('hangup_reserved')
            if not reserved:raise HandoffError('No native command awaiting result')
            key=action+'_result'
            if key in state:
                if state[key]!=outcome:raise HandoffError('Conflicting native command result')
                return state
            state[key]=outcome
            if outcome=='not_dispatched' and action=='start' and not state.get('call_active_evidence') and not state.get('call_ended_receipt'):
                state.update(phase='return_requested',reason='verified_start_not_dispatched',cancelled_before_dispatch=True,input_reacquired=False,output_reacquired=False)
            if outcome=='not_dispatched' and action=='hangup' and not state.get('call_ended_receipt'):
                state.update(phase='uncertain',reason='hangup_not_dispatched_no_retry')
            if outcome=='uncertain' and not state.get('call_active_evidence') and not state.get('call_ended_receipt') and state['phase'] not in ('return_requested','reacquiring','restoring','idle'):state.update(phase='uncertain',reason=action+'_dispatch_uncertain')
            elif action=='start' and state['phase']=='native_dispatching':state.update(phase='native_dispatched',reason='start_click_issued')
            return state
        return self.transaction(apply)

    def refuse_before_dispatch(self, request_id, reason):
        if not isinstance(reason, str) or not 1 <= len(reason) <= 160: raise HandoffError('Invalid refusal reason')
        def apply(state):
            self._same(state, request_id)
            if state['dispatch_reserved']: raise HandoffError('Possible native call requires explicit owner return')
            if state['phase'] not in ('requested', 'releasing', 'mic_released'): raise HandoffError('Request cannot be refused now')
            # If the stream might have closed, use the same acknowledged reopen path.
            state.update(phase='refused' if state['phase'] == 'requested' else 'return_requested', reason=reason, cancelled_before_dispatch=True,
                         input_reacquired=False, output_reacquired=False)
            return state
        return self.transaction(apply)

    def recover_current_idle(self,request_id,*,recovery_id,issued_at_ms):
        """Explicit authenticated recovery of current idle; never a historical call end."""
        if not isinstance(recovery_id,str) or str(uuid.UUID(recovery_id))!=recovery_id:
            raise HandoffError('Invalid current-idle recovery identity')
        def apply(state):
            self._same(state,request_id)
            prior=state.get('observed_idle_recovery_receipt')
            if prior and prior.get('recovery_id')==recovery_id:return state
            now=self.now_ms();samples=state.get('idle_recovery_observations',[])
            chain=state.get('recovery_observer_chain',[]);baseline=state.get('call_lifecycle_baseline',{})
            if (type(issued_at_ms)is not int or not 0<=now-issued_at_ms<=1500
                or state['phase'] not in ('active','uncertain')
                or state.get('end_requested') or state.get('hangup_reserved')
                or state.get('start_result')!='dispatched' or len(samples)!=2):
                raise HandoffError('Current-idle recovery not admissible')
            observer=chain[-1]['observer_id'] if chain else baseline.get('observer_id');active=state.get('call_active_evidence',{})
            if (not 500<=samples[-1]['observed_at_ms']-samples[0]['observed_at_ms']<=1500):
                raise HandoffError('Two separate current-idle observations required')
            for sample in samples:
                if (not 0<=now-sample['observed_at_ms']<=1500 or sample['observer_id']!=observer
                    or sample['source_sha256']!=baseline.get('source_sha256')
                    or sample['manual_start_revision']!=baseline.get('manual_start_revision')
                    or sample['active_anchor_id']!=active.get('anchor_id')):
                    raise HandoffError('Current-idle proof changed or expired')
            state['observed_idle_recovery_receipt']={
                'schema':'chief.observed-idle-recovery.v1','recovery_id':recovery_id,'request_id':request_id,
                'basis':'two_current_qualified_idle_observations','observer_id':observer,
                'source_sha256':baseline['source_sha256'],'admitted_at_ms':now,
                'observations':copy.deepcopy(samples),'original_call_end':'unconfirmed'}
            state.update(phase='return_requested',reason='explicit_current_idle_recovery',
                         input_reacquired=False,output_reacquired=False)
            return state
        return self.transaction(apply)

    def request_return(self, request_id, *, owner_confirmed=False):
        if owner_confirmed is not True: raise HandoffError('Owner must end Chief call before returning microphone')
        def apply(state):
            self._same(state, request_id)
            if state['phase'] in NORMAL or state['phase'] == 'requested': raise HandoffError('No released microphone to return')
            state.update(phase='return_requested', reason='owner_confirmed_native_call_ended', owner_confirmed_ended=True,
                         input_reacquired=False, output_reacquired=False)
            return state
        return self.transaction(apply)

    def mark_uncertain(self, request_id, reason):
        def apply(state):
            self._same(state, request_id)
            state.update(phase='uncertain', reason=str(reason)[:160])
            return state
        return self.transaction(apply)

class PedalCustody:
    def __init__(self, store, generation, busy, clear_preroll=lambda: None):
        self.store, self.generation, self.busy = store, generation, busy
        self.clear_preroll = clear_preroll

    def center_edge(self, pressed, callback):
        # A previously accepted release is always delivered even if state is broken.
        if not pressed: return callback()
        def apply(state):
            if state['phase'] not in NORMAL: return False
            callback()
            return True
        return self.store.transaction(apply)

    def tick(self, *, input_open):
        return self._tick('input', input_open)

    def output_tick(self, *, output_open):
        return self._tick('output', output_open)

    def _tick(self, stream, opened):
        def apply(state):
            now=self.store.now_ms();report=state.get('pedal_report',{})
            if report.get('generation')!=self.generation:report={'generation':self.generation}
            reason=self.busy()
            if (report.get(stream+'_open') is not bool(opened) or now-report.get(stream+'_at_ms',0)>=500
                or report.get('busy') is not bool(reason)):
                report.update({stream+'_open':bool(opened),stream+'_at_ms':now,'busy':bool(reason)})
                state['pedal_report']=report
            phase=state['phase']
            if phase in NORMAL:return True
            if phase=='requested':
                if state.get('requester_generation')!=self.generation:
                    state.update(phase='refused',reason='requester_generation_changed');return True
                if now>state['deadline_ms'] or reason:
                    state.update(phase='refused',reason=str(reason or 'admission_expired')[:160]);return True
                state.update(phase='releasing',pedal_generation=self.generation);phase='releasing'
            if phase=='releasing':
                if state.get('pedal_generation')!=self.generation:
                    state.update(phase='uncertain',reason='pedal_generation_changed');return False
                if not opened:
                    if stream=='input':self.clear_preroll()
                    state[stream+'_released']=True
                    if state['input_released'] and state['output_released']:state['phase']='mic_released'
                return False
            if phase=='return_requested':
                state.update(phase='reacquiring',pedal_generation=self.generation,input_reacquired=False,output_reacquired=False);phase='reacquiring'
            if phase in ('reacquiring','restoring'):
                if state.get('pedal_generation')!=self.generation:
                    state.update(phase='uncertain',reason='pedal_generation_changed');return False
                if opened:
                    state[stream+'_reacquired']=True
                    if state['input_reacquired'] and state['output_reacquired']:state['phase']='restoring'
                return True
            if state.get('pedal_generation')!=self.generation:
                state.update(phase='uncertain',reason='pedal_restarted_during_handoff')
            return False
        return self.store.transaction(apply)
