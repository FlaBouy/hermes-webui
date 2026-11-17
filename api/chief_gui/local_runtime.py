"""Smedley-only lifecycle. Importing this module does not start a listener."""
import json
import copy
import os
import platform
import tempfile
import threading
import time
import uuid
from pathlib import Path
if __package__:
    from .gui_relay import GuiRelay
    from .completion import correlate_completion
    from .delivery import delivered,transport_resolved,prove_delivery
    from .core_submission import build_submission_binding, validate_send_grant, lifecycle_qualified, PUBLIC_LIFECYCLE_QUALIFICATION, load_parent_session, canonical_hash, text_hash, WRITER_PROTOCOL
else:
    from gui_relay import GuiRelay
    from completion import correlate_completion
    from delivery import delivered,transport_resolved,prove_delivery
    from core_submission import build_submission_binding, validate_send_grant, lifecycle_qualified, PUBLIC_LIFECYCLE_QUALIFICATION, load_parent_session, canonical_hash, text_hash, WRITER_PROTOCOL

ROOM = '212320ea54408196a7cdc61cb03f148a'
ORIGIN = 'https://smedley.tail061f03.ts.net:8790'

def validate_config(config, hostname):
    if hostname.upper() != 'SMEDLEY' or config.get('runtime_host') != 'SMEDLEY':
        raise ValueError('Smedley runtime host not qualified')
    if config.get('bind') != '127.0.0.1' or config.get('port') != 5017:
        raise ValueError('Local-only transport required')
    if config.get('room') != ROOM or config.get('gui_origin') != ORIGIN:
        raise ValueError('Wrong room or GUI origin')
    if config.get('installation_enabled') is not True:
        raise ValueError('Installation not authorized/enabled')
    if not isinstance(config.get('token'), str) or len(config['token']) < 32:
        raise ValueError('Private Smedley pairing material required')
    if not isinstance(config.get('browser_profile'), str) or not config['browser_profile'].strip():
        raise ValueError('Owner-qualified Smedley profile required')
    return config

def atomic_private_json(path, value):
    """The caller owns the private directory; no shared publication or secrets log."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix='.chief-', dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(value, out, ensure_ascii=False, separators=(',', ':'))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

class DurableRelay(GuiRelay):
    def __init__(self, token, state_path, port=5017):
        self.state_path = Path(state_path)
        self._lock_factory = threading.RLock
        self._defer_listener = True
        self.row_shape_diagnostic = None
        self.observer_health_diagnostic = None
        self.observer_ingress_diagnostic = None
        super().__init__(token, ORIGIN, port)
        try:
            if self.state_path.exists():
                state = json.loads(self.state_path.read_text(encoding='utf-8'))
                if state.get('schema') != 'chief.local-receipts.v1': raise ValueError('Unknown receipt schema')
                self.receipts = state['receipts']
                self.job = state['job']
                self.gui_owner = tuple(state['gui_owner']) if state['gui_owner'] else None
                from .terminal_unknown import REQUEST_ID, ROW_HASH
                historical=self.receipts.get(REQUEST_ID)
                preserve_historical=bool(historical and canonical_hash(historical)==ROW_HASH
                    and self.job and self.job.get('request_id')==REQUEST_ID)
                if self.job and self.job['phase'] not in ('replied', 'failed', 'unknown') and not preserve_historical:
                    self.job['phase'] = 'unknown'
                    self.job['capability_gap'] = 'restart_requires_read_only_reconciliation_no_resend'
                if not preserve_historical:self._persist()
            self.thread.start()
        except Exception:
            self.close()
            raise

    def _persist(self):
        atomic_private_json(self.state_path, {'schema':'chief.local-receipts.v1', 'receipts':self.receipts, 'job':self.job, 'gui_owner':self.gui_owner})

    def gui_call(self, method, data, origin, tab):
        with self.lock:
            if method == 'submit':
                if origin!=ORIGIN or not tab or data.get('schema')!='chief.gui-relay.v1' or data.get('room')!=ROOM:
                    raise ValueError('Invalid local submit binding')
                rid=data.get('request_id')
                if not isinstance(rid,str) or str(uuid.UUID(rid))!=rid:
                    raise ValueError('Invalid request ID')
                return {'schema':'chief.gui-relay.v1','room':ROOM,'observed_at_ms':int(time.time()*1000),'request_id':rid,'accepted':False,'outcome':'rejected_before_queue','capability_gap':'observer_only_no_submit'}
            before = (self.job, dict(self.receipts), self.gui_owner)
            result = super().gui_call(method, data, origin, tab)
            try:
                self._persist()  # held lock prevents /next claiming before durable acceptance
            except Exception:
                self.job, self.receipts, self.gui_owner = before
                raise RuntimeError('Receipt persistence failed before dispatch')
            return result

    def unresolved_owner_action(self, *, exclude_request_id=None, independent_data=None):
        from .prequeue_reconciliation import proven_not_dispatched
        from .terminal_unknown import independent_eligible, call_abandonments
        eligible = independent_data is not None and independent_eligible(self,independent_data)
        abandoned = call_abandonments(self,fresh=True) if eligible else set()
        for rid,row in self.receipts.items():
            if rid==exclude_request_id:continue
            if rid in abandoned:continue
            # Same immutable historical proof already honored by Call admission.
            # A proved prequeue refusal is not an uncertain native submission.
            if proven_not_dispatched(row):continue
            receipt=row.get('receipt',{})
            if not delivered(row.get('job')) and (receipt.get('outcome')=='unknown' or (receipt.get('accepted') is True and not transport_resolved(row.get('job')))):
                return rid
        return None

    def unresolved_call_action(self):
        """Call-only historical proof; ordinary text fences remain unchanged."""
        from .prequeue_reconciliation import proven_not_dispatched
        for rid,row in self.receipts.items():
            if proven_not_dispatched(row):continue
            receipt=row.get('receipt',{})
            if not delivered(row.get('job')) and (receipt.get('outcome')=='unknown' or (receipt.get('accepted') is True and not transport_resolved(row.get('job')))):
                return rid
        return None

    def reserve_owner_action(self, data, owner_scope):
        with self.lock:
            rid=data['request_id']
            old=self.receipts.get(rid)
            if old:
                if old.get('owner_scope')!=owner_scope or old.get('owner_action')!=data:
                    raise ValueError('Request owner or bytes mismatch')
                return copy.deepcopy(old['receipt'])
            from .terminal_unknown import independent_eligible
            eligible=independent_eligible(self,data)
            if not eligible:
                from .terminal_unknown import fresh_owner_send_available,reserve_exact_owner_send
                if fresh_owner_send_available(self,fresh=True):return reserve_exact_owner_send(self,data,owner_scope)
            if self.unresolved_owner_action(independent_data=data):raise ValueError('Chief owner request remains unresolved')
            if len(self.receipts)>=1024:raise ValueError('Receipt capacity')
            if not transport_resolved(self.job) and not eligible:
                raise ValueError('Chief request remains unresolved')
            receipt=dict(schema='chief.gui-relay.v1',room=ROOM,observed_at_ms=int(time.time()*1000),request_id=rid,accepted=False,outcome='unknown',capability_gap='core_authorization_pending_no_retry')
            self.receipts[rid]=dict(owner_action=copy.deepcopy(data),owner_scope=owner_scope,receipt=receipt)
            try:self._persist()
            except Exception:
                del self.receipts[rid]
                raise RuntimeError('Owner action persistence failed before Core')
            return None

    def submit_admitted(self, data, owner_scope, binding, qualification, grant):
        """Retain Core disposition and one-send fence before the existing queue."""
        with self.lock:
            rid=data['request_id'];row=self.receipts[rid]
            if row.get('owner_scope')!=owner_scope or row.get('owner_action')!=data or row.get('send_fence'):
                raise ValueError('Retained owner action conflict or duplicate fence')
            validate_send_grant(grant,binding,qualification,now_ms=int(time.time()*1000))
            from .native_call import call_active
            if call_active():raise ValueError('Chief native call active; owner binding retained')
            if (binding.get('request_id')!=rid or binding.get('session_id')!=data.get('session_id')
                    or binding.get('owner_scope_hash')!=text_hash(owner_scope)
                    or binding.get('input_hash')!=text_hash(data.get('text',''))
                    or binding.get('room')!=ROOM or binding.get('gui_origin')!=ORIGIN
                    or binding.get('profile')!='biggy' or data.get('room')!=ROOM
                    or data.get('schema')!='chief.gui-relay.v1'):
                raise ValueError('Core grant differs from retained current owner action')
            from .terminal_unknown import independent_eligible
            eligible=independent_eligible(self,data)
            if (not transport_resolved(self.job) and not eligible) or self.unresolved_owner_action(exclude_request_id=rid,independent_data=data):
                raise ValueError('Other Chief delivery remains unresolved; owner binding retained')
            previous_gui_owner=self.gui_owner
            identity=(ORIGIN,str(owner_scope))
            if self.gui_owner and self.gui_owner!=identity:
                # A fresh exact Core grant owns this action. Retire only the old
                # resolved transport's GUI scope; never change native observer identity.
                row['gui_binding_reconciliation']={'schema':'chief.gui-owner-rebind.v1',
                    'previous_binding_hash':canonical_hash(self.gui_owner),
                    'new_binding_hash':canonical_hash(identity),'request_id':rid,
                    'core_binding_hash':canonical_hash(binding),'prior_transport_resolved':transport_resolved(self.job),
                    'prior_disposition':'abandoned_unknown' if eligible else 'resolved'}
                self.gui_owner=identity
            row.update(send_fence=True,core_binding=copy.deepcopy(binding),core_qualification=copy.deepcopy(qualification),core_grant=copy.deepcopy(grant))
            try:self._persist() # A restart/uncertain outcome cannot reuse this request.
            except Exception:
                self.gui_owner=previous_gui_owner
                raise  # No queue call occurred; retained action remains fenced.
            before=copy.deepcopy((self.job,self.receipts,self.gui_owner))
            retained=self.receipts.pop(rid)
            queue_data={k:data[k] for k in ('schema','room','request_id','text')}
            try:
                if delivered(self.job) or eligible:self.job=None # Archive stays in prior receipt; only new Core-granted explicit action advances current pointer.
                result=super().gui_call('submit',queue_data,ORIGIN,owner_scope)
                if result.get('accepted') is True:
                    self.job.update(room=ROOM,admission='core_verified',core_binding=copy.deepcopy(binding),core_grant=copy.deepcopy(grant),retained_baseline=copy.deepcopy(self.snapshot['messages'][-62:]),transport_contract='chief.owner-echo-delivery.v1',writer_context=self.current_writer_readiness()['context'],queued_at_ms=int(time.time()*1000))
                    self.receipts[rid].update(retained)
                    self.receipts[rid]['receipt']=result
                    self.receipts[rid]['job']=self.job
                else:
                    self.receipts[rid]=retained
                    self.receipts[rid]['receipt']=result
                self._persist()
                return result
            except Exception:
                self.job,self.receipts,self.gui_owner=before
                self.receipts[rid]['receipt']['capability_gap']='dispatch_persistence_unknown_no_retry'
                raise RuntimeError('Queue outcome unknown; request fenced')

    def current_writer_readiness(self):
        if __package__:
            from .writer_readiness import writer_readiness
        else:
            from writer_readiness import writer_readiness
        return writer_readiness(self,now_ms=int(time.time()*1000))

    def claim_next(self, owner):
        with self.lock:
            if owner!=self.owner:raise ValueError('Unbound tab')
            from .startup_connect import connection_active
            if connection_active():return None
            if not self.job or self.job.get('phase')!='queued':return None
            try:
                row=self.receipts[self.job['request_id']]
                if row.get('send_fence') is not True:raise ValueError('Missing retained send fence')
                validate_send_grant(row['core_grant'],row['core_binding'],row['core_qualification'],now_ms=int(time.time()*1000))
                if (self.snapshot is None or time.monotonic()-self.last_seen>5
                        or self.snapshot.get('writer_protocol')!=WRITER_PROTOCOL
                        or (self.current_writer_readiness() or {}).get('binding_hash')!=row['core_binding']['observer_binding_hash']
                        or canonical_hash(self.snapshot['messages'][-62:])!=row['core_binding']['baseline_hash']):
                    raise ValueError('Baseline changed or stale before claim')
            except (KeyError,ValueError,TypeError):
                self.job.update(phase='unknown',capability_gap='grant_expired_or_binding_changed_before_claim_no_retry')
                self._persist()
                return None
            self.job['phase']='claimed'
            try:self._persist()
            except Exception:
                self.job['phase']='unknown'
                raise RuntimeError('Claim persistence failed; nothing dispatched')
            return copy.deepcopy(self.job)

    def delivery_for_observer(self,owner):
        with self.lock:
            if owner!=self.owner:return None
            if delivered(self.job):return copy.deepcopy(self.job['delivery_receipt'])
            return None

    def submit(self, text):
        raise RuntimeError('Observer-only relay cannot submit')

    def arm_experiment(self, *args, **kwargs):
        raise ValueError('Observer-only relay has no experimental arming')

    def owner_read_receipt(self):
        # Authenticated read-only viewer; never claims/mutates a writer lease.
        with self.lock:
            age_ms=int((time.monotonic()-self.last_seen)*1000) if self.snapshot is not None else None
            fresh=age_ms is not None and age_ms<=5000
            pending=bool(self.unresolved_owner_action() or not transport_resolved(self.job))
            if __package__:
                from .writer_readiness import writer_identity
            else:
                from writer_readiness import writer_identity
            verified=writer_identity(self,now_ms=int(time.time()*1000)) is not None
            result={'connection_verified':verified,'schema':'chief.gui-relay.v1','room':ROOM,'observed_at_ms':int(time.time()*1000),'connection':'unknown' if pending else 'ready' if fresh else 'disconnected','messages':self.snapshot.get('messages',[]) if self.snapshot else [],'snapshot_fresh':fresh,'snapshot_age_ms':age_ms}
            if self.job:result['job']={k:v for k,v in self.job.items() if k in ('request_id','phase','owner_message_id','reply_id','correlation','browser_observation','completion_receipt','delivery_receipt','transport_contract')}
            if self.job:
                observations=self.receipts.get(self.job.get('request_id'),{}).get('reference_reply_observations',[])
                if observations:result['reply_observations']=copy.deepcopy(observations)
                commands=self.receipts.get(self.job.get('request_id'),{}).get('lifecycle_command_observations',[])
                if commands:result['lifecycle_command_observations']=copy.deepcopy(commands)
            rid=self.unresolved_owner_action()
            if rid and (not self.job or self.job.get('request_id')!=rid):
                current=self.receipts.get((self.job or {}).get('request_id'),{})
                approval=current.get('independent_owner_approval',{})
                binding=current.get('core_binding',{})
                independent_current=bool(self.job and current.get('send_fence')is True
                    and current.get('receipt',{}).get('accepted')is True
                    and approval.get('request_id')==self.job.get('request_id')==binding.get('request_id')
                    and approval.get('input_sha256')==text_hash(self.job.get('text',''))
                    and current.get('core_grant',{}).get('binding_hash')==canonical_hash(binding))
                if independent_current:
                    result['retained_owner_action']={'request_id':rid,'phase':'unknown','replay_permitted':False}
                else:result['job']={'request_id':rid,'phase':'unknown','capability_gap':'retained_owner_action_unresolved_no_retry'}
            # Settle only the exact proved pre-Core refusal in the GUI view, so
            # the existing controller releases its same pending UUID without a
            # browser refresh. The immutable receipt and old transport stay put.
            from .prequeue_reconciliation import APPROVAL_REFUSAL_ID,proven_not_dispatched
            refusal=self.receipts.get(APPROVAL_REFUSAL_ID)
            if (self.job and self.job.get('request_id')=='01700d25-0aa6-4f15-9381-e717ad3a939a'
                    and refusal and proven_not_dispatched(refusal)):
                result['retained_transport_job']=result.get('job')
                result['job']={'request_id':APPROVAL_REFUSAL_ID,'phase':'failed',
                    'capability_gap':'reviewed_precore_refusal_not_dispatched',
                    'original_approval_outcome':'unknown','replay_permitted':False}
            return result

    def observer_identity_bootstrap(self, data, owner):
        """Acknowledge reviewed observer identity, NEVER accept its snapshot/binding.

        The installed background supplies its fixed identity after a successful
        metadata-only HTTP reply. That lets the unchanged extension prove the
        prior tab absent through bind_observer. All command claims still require
        the real bound observer. No transcript, job, receipt or liveness is saved.
        """
        from types import SimpleNamespace
        from .writer_readiness import writer_identity
        if (not isinstance(data, dict) or not isinstance(owner, str)
                or not owner.isdigit() or not 1 <= len(owner) <= 20):
            return False
        with self.lock:
            if (self.owner is None or self.owner == owner
                    or self.snapshot is not None and time.monotonic()-self.last_seen <= 5
                    or self.job and self.job.get('phase') in ('queued', 'claimed')):
                return False
            if (data.get('state') != 'UNKNOWN'
                    or data.get('state_advisory_only') is not True
                    or data.get('terminal_qualified') is not False
                    or 'job_id' in data or 'browser_progress' in data
                    or data.get('kind') is not None):
                return False
            messages = data.get('messages')
            if (not isinstance(messages, list) or not 1 <= len(messages) <= 64
                    or any(not isinstance(row, dict)
                        or not isinstance(row.get('id'), str)
                        or not row['id'].startswith(ROOM+'~')
                        or row.get('speaker') not in ('Rick', 'Chief')
                        or not isinstance(row.get('text'), str) for row in messages)):
                return False
            if not isinstance(data.get('writer'), dict) or data['writer'].get('slot_available') is not True:
                return False
            now = int(time.time()*1000)
            native = data.get('native_call')
            captured = native.get('captured_at_ms') if isinstance(native, dict) else None
            if type(captured) is not int or not -1000 <= now-captured <= 1500:
                return False
            candidate = SimpleNamespace(snapshot=data, owner=owner,
                snapshot_received_at_ms=now,
                browser_profile_hash=getattr(self, 'browser_profile_hash', None))
            return writer_identity(candidate, now_ms=now) is not None

    def observe_transport_result(self, code, status, size, kind, owner):
        # Existing /observe callback occurs only after private Host/key admission.
        # No keys, bodies, raw tab identifiers or message content are recorded.
        with self.lock:
            relation='unbound' if self.owner is None else 'matches_existing_observer' if self.owner==owner else 'different_existing_observer'
            record={'received_at_ms':int(time.time()*1000),'code':code,'http_status':status,'body_bytes':size,'packet_kind':kind,'binding_relation':relation}
            prior=self.observer_ingress_diagnostic or {}
            self.observer_ingress_diagnostic={
                'attempt_count':prior.get('attempt_count',0)+(1 if code=='STARTED' else 0),
                'latest':record,
                'last_http_result':record if status is not None else prior.get('last_http_result'),
                'last_rejected_observe':record if status is not None and status>=400 else prior.get('last_rejected_observe'),
                'last_accepted_transcript':record if code=='ACCEPTED' and kind=='transcript' else prior.get('last_accepted_transcript')}


    def observe(self, data, owner):
        if data.get('kind') == 'observer_health_diagnostic':
            if __package__:
                from .observer_health import validate_observer_health
            else:
                from observer_health import validate_observer_health
            value=validate_observer_health(data)
            if not isinstance(owner,str) or not owner.strip():raise ValueError('Diagnostic observer identity required')
            with self.lock:
                relation='unbound' if self.owner is None else 'matches_existing_observer' if self.owner==owner else 'different_existing_observer'
                self.observer_health_diagnostic={'received_at_ms':int(time.time()*1000),'binding_relation':relation,'diagnostic':value}
            return  # Diagnostic arrival never refreshes transcript heartbeat or state.
        if data.get('kind') == 'row_shape_diagnostic':
            if __package__:
                from .row_shape import validate_row_shape
            else:
                from row_shape import validate_row_shape
            value=validate_row_shape(data)
            if not owner:raise ValueError('Diagnostic observer identity required')
            with self.lock:
                if self.owner is not None and self.owner != owner:
                    raise ValueError('Different observed tab')
                self.row_shape_diagnostic={'observed_at_ms':int(time.time()*1000),'diagnostic':value}
            return  # Never updates snapshot, owner, last_seen, job or receipts.
        with self.lock:
            progress=data.get('browser_progress')
            if progress is not None:
                required={'job_id','request_id','phase','owner_message_id','reply_id','edge','reason','correlation','generation'}
                if not isinstance(progress,dict) or set(progress) not in (required,required|{'writer_evidence'}):
                    raise ValueError('Invalid browser progress')
                evidence=progress.get('writer_evidence')
                if evidence is not None:
                    import re
                    if (not isinstance(evidence,dict) or set(evidence)!={'stage','send_boundary','error_type','error_sha256'}
                            or (evidence['stage'],evidence['send_boundary']) not in {
                                ('pre_send_validation','not_invoked'),('send_invocation_started','possibly_invoked'),
                                ('send_returned','possibly_invoked'),('unavailable','unknown')}
                            or evidence['error_type'] not in (None,'Error','TypeError','RangeError','DOMException','Other','unavailable')
                            or (evidence['error_sha256'] is not None and (not isinstance(evidence['error_sha256'],str)
                                or not re.fullmatch('[a-f0-9]{64}',evidence['error_sha256'])))):
                        raise ValueError('Invalid writer stage evidence')
                job=self.job
                if not job or progress['job_id']!=job['id'] or progress['request_id']!=job.get('request_id') or progress['correlation']!='single_flight_browser_observation':
                    raise ValueError('Browser progress binding mismatch')
                if progress['phase'] not in ('claimed','waiting_owner_echo','observing','browser_finish_candidate','owner_echo_candidate','unknown'):
                    raise ValueError('Unknown browser progress phase')
                if progress['reason'] is not None and (not isinstance(progress['reason'],str) or len(progress['reason'])>200):raise ValueError('Invalid progress reason')
                messages=data.get('messages',[])
                owner_id=progress['owner_message_id'];reply_id=progress['reply_id']
                if owner_id and job.get('owner_message_id') and owner_id!=job['owner_message_id']:
                    raise ValueError('Progress owner identity changed')
                previous_reply=(job.get('browser_observation') or {}).get('reply_id')
                if reply_id and previous_reply and reply_id!=previous_reply:
                    raise ValueError('Progress reply identity changed')
                echo=next((m for m in messages if m.get('id')==owner_id and m.get('speaker')=='Rick' and m.get('text','').strip()==job['text'].strip()),None) if owner_id else None
                if owner_id and not echo:raise ValueError('Progress owner echo missing')
                if reply_id:
                    answer=next((m for m in messages if m.get('id')==reply_id and m.get('speaker')=='Chief'),None)
                    if not echo or not answer or messages.index(answer)<=messages.index(echo):raise ValueError('Progress reply scope invalid')
                edge=progress['edge']
                if edge is not None and (not isinstance(edge,dict) or set(edge)!={'kind','reply_id'} or edge['kind'] not in ('same_reply_aria_busy_true_to_false','room_stop_control_present_to_absent') or edge['reply_id']!=reply_id):raise ValueError('Invalid browser edge')
                if progress['phase']=='browser_finish_candidate' and (not reply_id or edge is None):raise ValueError('Browser finish candidate lacks observed edge')
            if self.owner is not None and self.owner != owner:raise ValueError('Different observed tab')
            super().observe(data, owner)
            self.snapshot_received_at_ms=int(time.time()*1000)
            job=self.job
            from .terminal_unknown import REQUEST_ID
            if job and job.get('request_id')==REQUEST_ID:
                # The reviewed historical row is immutable. Fresh transcript
                # observations may refresh the reader, but cannot backfill or
                # reclassify its original unknown receipt through normal delivery.
                return
            if progress is not None and progress.get('writer_evidence') is not None:
                # New observations only; never backfill the reviewed historical unknown.
                from .terminal_unknown import REQUEST_ID
                if job.get('request_id')!=REQUEST_ID:
                    row=self.receipts.get(job['request_id'],{})
                    item=dict(job_id=job['id'],request_id=job['request_id'],
                        evidence=copy.deepcopy(progress['writer_evidence']))
                    retained=row.setdefault('writer_stage_observations',[])
                    if not any(all(entry.get(k)==v for k,v in item.items()) for entry in retained):
                        if len(retained)>=32:raise ValueError('Writer stage evidence capacity reached')
                        retained.append(dict(**item,observed_at_ms=self.snapshot_received_at_ms))
            if progress is not None and job.get('phase')!='unknown' and not delivered(job):
                job['browser_observation']=copy.deepcopy(progress)
                if progress['phase']=='unknown':job['phase']='unknown'
                elif progress['owner_message_id'] and job['phase']=='claimed':
                    job.update(phase='sent',owner_message_id=progress['owner_message_id'])
            if job and not delivered(job):
                if __package__:
                    from .writer_readiness import writer_identity
                else:
                    from writer_readiness import writer_identity
                identity=writer_identity(self,now_ms=self.snapshot_received_at_ms)
                row=self.receipts.get(job['request_id'],{})
                proof=prove_delivery(job,row,data.get('messages',[]),identity,now_ms=self.snapshot_received_at_ms)
                if proof:
                    before_delivery=copy.deepcopy((job,row))
                    # Add an independent delivery fact. Historical phase/unknown/edge record is untouched.
                    job['delivery_receipt']=copy.deepcopy(proof)
                    row['delivery_receipt']=copy.deepcopy(proof)
                    row.setdefault('delivery_evidence',[]).append(copy.deepcopy(proof))
                    if isinstance(row.get('job'),dict):row['job']['delivery_receipt']=copy.deepcopy(proof)
                    try:self._persist()
                    except Exception:
                        self.job,self.receipts[job['request_id']]=before_delivery
                        raise RuntimeError('Delivery evidence persistence failed; transport remains locked')
                    return
            if job and delivered(job):
                from .writer_readiness import writer_identity
                from .reference_reply import observe_reference_replies
                from .lifecycle_command import observe_lifecycle_commands
                commands=observe_lifecycle_commands(job,self.receipts,data.get('messages',[]),
                    writer_identity(self,now_ms=self.snapshot_received_at_ms),now_ms=self.snapshot_received_at_ms)
                observed=observe_reference_replies(job,self.receipts,data.get('messages',[]),
                    writer_identity(self,now_ms=self.snapshot_received_at_ms),now_ms=self.snapshot_received_at_ms)
                if observed:
                    self.receipts[job['request_id']].setdefault('reference_reply_observations',[]).extend(observed)
                if commands:
                    self.receipts[job['request_id']].setdefault('lifecycle_command_observations',[]).extend(commands)
            self._persist()

class Runtime:
    """Owned by the existing GUI server lifecycle; no new OS registration."""
    def __init__(self, config, state_path, hostname=None, factory=DurableRelay, submission_authorizer=None, session_loader=load_parent_session, lifecycle_qualification=PUBLIC_LIFECYCLE_QUALIFICATION):
        self.config = config
        self.submission_authorizer = submission_authorizer
        self.session_loader = session_loader
        self.lifecycle_qualification = lifecycle_qualification
        self.hostname = hostname or platform.node()
        self.state_path = state_path
        self.factory = factory
        self.relay = None
        self.lock = threading.Lock()

    def start(self):
        with self.lock:
            validate_config(self.config, self.hostname)
            if self.relay is None:
                self.relay = self.factory(self.config['token'], self.state_path, self.config['port'])
                self.relay.browser_profile_hash=text_hash(self.config['browser_profile'])
                if hasattr(self,'control_service'):self.relay.control_service=self.control_service
                if hasattr(self,'connect_service'):self.relay.connect_service=self.connect_service
            return self.relay

    def call(self, method, data, owner_scope):
        if not owner_scope: raise ValueError('Authenticated owner scope required')
        if method not in ('ensure', 'read', 'submit'): raise ValueError('Unknown method')
        if not isinstance(data, dict) or data.get('schema') != 'chief.gui-relay.v1' or data.get('room') != ROOM:
            raise ValueError('Wrong Chief request schema or room')
        if method == 'submit':
            rid=data.get('request_id')
            if (set(data)!={'schema','room','request_id','text','session_id'} or not isinstance(rid,str)
                    or str(uuid.UUID(rid))!=rid or not isinstance(data.get('text'),str)
                    or not data['text'].strip() or len(data['text'])>8000):raise ValueError('Invalid owner action')
            # Read/ensure must have established the existing observer first.
            relay=self.relay
            if relay is None or not callable(self.submission_authorizer):
                return dict(schema='chief.gui-relay.v1',room=ROOM,request_id=rid,accepted=False,outcome='rejected_before_queue',capability_gap='core_submission_admission_unqualified')
            from .native_call import call_active
            with relay.lock:
                if call_active():
                    return dict(schema='chief.gui-relay.v1',room=ROOM,request_id=rid,accepted=False,outcome='rejected_before_queue',capability_gap='native_call_audio_handoff_active')
                old=relay.reserve_owner_action(data,owner_scope)
                if old is not None:return old
                try:
                    binding,qualification=build_submission_binding(data,owner_scope,relay,now_ms=int(time.time()*1000),session_loader=self.session_loader,lifecycle=self.lifecycle_qualification)
                    if not all(qualification['checks'].values()):raise ValueError('Server qualification unavailable')
                except Exception:
                    result=dict(schema='chief.gui-relay.v1',room=ROOM,request_id=rid,accepted=False,outcome='rejected_before_queue',capability_gap='server_submission_qualification_unavailable')
                    relay.receipts[rid]['receipt']=result;relay._persist();return result
            # Do not hold the browser receiver lock across the existing Core HTTP.
            try:
                grant=self.submission_authorizer(copy.deepcopy(binding),qualification=copy.deepcopy(qualification))
                with relay.lock:
                    current,current_q=build_submission_binding(data,owner_scope,relay,now_ms=int(time.time()*1000),session_loader=self.session_loader,lifecycle=self.lifecycle_qualification)
                    # Heartbeats can advance time, but neither rows nor observer may change.
                    for key in ('baseline_hash','observer_binding_hash','session_id','owner_scope_hash','input_hash'):
                        if current[key]!=binding[key]:raise ValueError('Binding changed during Core authorization')
                    if not all(current_q['checks'].values()):raise ValueError('Qualification changed during Core')
                    validate_send_grant(grant,binding,qualification,now_ms=int(time.time()*1000))
                    return relay.submit_admitted(data,owner_scope,binding,qualification,grant)
            except Exception:
                with relay.lock:
                    result=copy.deepcopy(relay.receipts[rid]['receipt'])
                    result['capability_gap']='core_or_dispatch_outcome_unknown_no_retry'
                    relay.receipts[rid]['receipt']=result;relay._persist();return result
        relay=self.start() if method=='ensure' else self.relay
        if relay is None:
            return dict(schema='chief.gui-relay.v1',room=ROOM,observed_at_ms=int(time.time()*1000),connection='disconnected',connection_verified=False,messages=[],snapshot_fresh=False,capabilities={'normal_submit':False,'delivery_contract':'chief.owner-echo-delivery.v1','work_status':'unconfirmed'})
        result=relay.owner_read_receipt()
        if method in ('ensure','read'):
            with relay.lock:
                ready=relay.current_writer_readiness() is not None
                unresolved=relay.unresolved_owner_action() is not None
                available=transport_resolved(relay.job)
            from .native_call import call_active
            native_active=call_active()
            from .terminal_unknown import fresh_owner_send_available
            with relay.lock:
                independent_available=not native_active and callable(self.submission_authorizer) and fresh_owner_send_available(relay)
            from .native_call import CallService
            service=getattr(self,'native_call_service',None) or CallService(self)
            with service._voice().lock,relay.lock:
                readiness=service.readiness(relay,service._voice())
                can_call=readiness['ready']
                call_reason=readiness['reason'] if not can_call else ''
                result['call_readiness']=readiness
            result['capabilities']={'native_call':can_call,'native_call_reason':call_reason,'normal_submit':not native_active and ready and callable(self.submission_authorizer) and available and not unresolved,'independent_submit':independent_available,'delivery_contract':'chief.owner-echo-delivery.v1','work_status':'unconfirmed'}
            with relay.lock:
                if relay.row_shape_diagnostic is not None:result['row_shape_diagnostic']=relay.row_shape_diagnostic
                if relay.observer_health_diagnostic is not None:result['observer_health_diagnostic']=relay.observer_health_diagnostic
                if relay.observer_ingress_diagnostic is not None:result['observer_ingress_diagnostic']=relay.observer_ingress_diagnostic
            if not result['capabilities']['normal_submit']:
                result['capability_gap']='writer_not_ready_or_retained_request_unresolved'
            with relay.lock:
                if result.get('snapshot_fresh') and relay.snapshot and relay.snapshot.get('public_observables'):
                    result['public_observables']=relay.snapshot['public_observables']
        return result

    def close(self):
        with self.lock:
            if self.relay is not None:
                self.relay.close()
                self.relay = None
