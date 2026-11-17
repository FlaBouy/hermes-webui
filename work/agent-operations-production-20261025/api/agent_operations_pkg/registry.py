"""Evidence-backed observations; never task transitions, dispatch or reassignment.

Lease expiry describes lost assurance, not a stopped process or reusable worker.
Receipts are immutable, sequence-ordered and independently verified by an injected
server verifier. All late/duplicate/conflicting evidence stays in the existing ledger.
"""
import copy
import hashlib
import json
import re
import time

from .adapters import CATALOG, DisabledAdapter
from .contracts import VERSION, UnqualifiedVerifier

IDENTIFIER = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
SHA = re.compile(r'^[a-f0-9]{64}$')
STATES = {'accepted', 'running', 'heartbeat', 'progress', 'disconnected',
          'completed', 'failed', 'cancel_requested', 'cancelled', 'unknown_execution'}
TERMINAL = {'completion_verified', 'failed_reported', 'cancellation_confirmed'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError('invalid_identifier')


def integer(value):
    if type(value) is not int or value < 0:
        raise ValueError('invalid_timestamp_or_sequence')


def bounded(value):
    if len(json.dumps(value, allow_nan=False).encode()) > 32768:
        raise ValueError('observation_too_large')


class Registry:
    def __init__(self, store, authority, *, verifier=None, clock=None):
        self.store, self.authority = store, authority
        self.verifier = verifier or UnqualifiedVerifier()
        self.clock = clock or (lambda: int(time.time()*1000))

    def _event(self, kind, key, payload, **extra):
        event = dict(kind=kind, entity_id=key, at_ms=self.clock(), payload=copy.deepcopy(payload), **extra)
        bounded(event)
        self.store.append(event)

    def register(self, worker):
        """Server supplied discovery evidence; registration alone never means ready."""
        bounded(worker)
        identifier(worker['worker_id'])
        if worker['provider'] not in CATALOG:
            raise ValueError('unknown_provider')
        integer(worker['observed_at_ms']); integer(worker['expires_at_ms'])
        if worker['observed_at_ms'] > self.clock() or worker['expires_at_ms'] <= worker['observed_at_ms']:
            raise ValueError('invalid_qualification_window')
        if not isinstance(worker.get('capabilities'), list) or not isinstance(worker.get('permissions'), list):
            raise ValueError('invalid_envelope')
        for item in worker['capabilities'] + worker['permissions']:
            identifier(item)
        if worker.get('cancel') not in {'supported', 'unsupported', 'unknown'}:
            raise ValueError('invalid_cancel_capability')
        qualified = self.verifier.qualify(copy.deepcopy(worker), self.clock()) is True
        with self.store.transaction():
            self._event('worker', worker['worker_id'], worker, qualified=qualified)
        return qualified

    def _workers(self, events):
        workers = {}
        for event in events:
            if event['kind'] != 'worker':
                continue
            key = event['entity_id']
            previous = workers.get(key)
            if previous and previous['observed_at_ms'] > event['payload']['observed_at_ms']:
                continue
            workers[key] = dict(copy.deepcopy(event['payload']), qualified=event['qualified'])
        for worker in workers.values():
            worker['qualification'] = ('verified' if worker['qualified'] and
                worker['expires_at_ms'] > self.clock() else 'unverified_or_stale')
        return workers

    def assignment(self, assignment):
        """Mirror an already authorized assignment; cannot create one in task owner."""
        bounded(assignment)
        for field in ('task_id', 'worker_id', 'correlation_id', 'operation_id'):
            identifier(assignment[field])
        for field in ('task_revision', 'issued_at_ms', 'lease_until_ms', 'heartbeat_timeout_ms'):
            integer(assignment[field])
        if (not SHA.fullmatch(str(assignment.get('payload_sha256', ''))) or
            not 100 <= assignment['heartbeat_timeout_ms'] <= 3600000):
            raise ValueError('invalid_assignment_envelope')
        key = assignment['correlation_id']
        with self.store.transaction():
            events = self.store.events()
            previous = [e for e in events if e['kind'] == 'assignment' and e['entity_id'] == key]
            if previous:
                if digest(previous[0]['payload']) != digest(assignment):
                    raise ValueError('correlation_conflict')
                return False
            if not assignment['issued_at_ms'] <= self.clock() < assignment['lease_until_ms']:
                raise ValueError('invalid_assignment_window')
            worker = self._workers(events).get(assignment['worker_id'])
            if not worker or worker['qualification'] != 'verified':
                raise PermissionError('worker_unqualified')
            if not set(assignment['required_capabilities']) <= set(worker['capabilities']):
                raise PermissionError('capability_outside_envelope')
            if not set(assignment['required_permissions']) <= set(worker['permissions']):
                raise PermissionError('permission_outside_envelope')
            if self.authority.validate_assignment(copy.deepcopy(assignment), self.clock()) is not True:
                raise PermissionError('authoritative_assignment_unverified')
            self._event('assignment', key, assignment)
        return True

    def _assignments(self, events):
        return {e['entity_id']: copy.deepcopy(e['payload']) for e in events if e['kind'] == 'assignment'}

    def receipt(self, receipt):
        bounded(receipt)
        for field in ('receipt_id', 'correlation_id', 'worker_id', 'operation_id'):
            identifier(receipt[field])
        for field in ('sequence', 'observed_at_ms'):
            integer(receipt[field])
        if receipt['state'] not in STATES or receipt['observed_at_ms'] > self.clock():
            raise ValueError('invalid_receipt')
        progress = receipt.get('progress')
        if progress is not None and (type(progress) not in (int, float) or not 0 <= progress <= 100):
            raise ValueError('invalid_progress')
        with self.store.transaction():
            events = self.store.events()
            a = self._assignments(events).get(receipt['correlation_id'])
            if a is None:
                raise ValueError('unknown_correlation')
            prior = [e for e in events if e['kind'] == 'receipt' and
                     e['payload']['receipt_id'] == receipt['receipt_id']]
            if prior:
                if digest(prior[0]['payload']) != digest(receipt):
                    self._event('receipt_conflict', a['correlation_id'], receipt, disposition='quarantined')
                    return 'quarantined'
                return 'duplicate'
            valid = (receipt['worker_id'] == a['worker_id'] and receipt['operation_id'] == a['operation_id']
                     and receipt.get('payload_sha256') == a['payload_sha256']
                     and receipt['observed_at_ms'] >= a['issued_at_ms']
                     and self.verifier.receipt(copy.deepcopy(a), copy.deepcopy(receipt), self.clock()) is True)
            evidence = (valid and receipt['state'] == 'completed' and
                        self.verifier.evidence(copy.deepcopy(a), copy.deepcopy(receipt), self.clock()) is True)
            self._event('receipt', a['correlation_id'], receipt, valid=valid, evidence_verified=evidence)
        return 'retained' if valid else 'quarantined'

    def _view_assignment(self, a, events):
        receipts = [e for e in events if e['kind'] == 'receipt' and e['entity_id'] == a['correlation_id']]
        valid = [e for e in receipts if e['valid']]
        # Same-sequence differing observations are ambiguous, never last-writer wins.
        sequences = {}
        conflicts = set()
        for e in valid:
            seq = e['payload']['sequence']
            if seq in sequences and digest(sequences[seq]['payload']) != digest(e['payload']):
                conflicts.add(seq)
            sequences[seq] = e
        state, heartbeat, progress, native_id, evidence = 'unknown_execution', None, None, None, []
        last_sequence, last_observed = -1, a['issued_at_ms']
        for seq in sorted(sequences):
            e = sequences[seq]; r = e['payload']
            if seq in conflicts or r['observed_at_ms'] < last_observed:
                state = 'unknown_execution'; continue
            if state in TERMINAL:
                continue  # Retain later receipts; never resurrect a terminal observation.
            last_sequence, last_observed = seq, r['observed_at_ms']
            native_id = r.get('native_id', native_id)
            rs = r['state']
            if rs in {'running', 'heartbeat', 'progress'}:
                heartbeat = r['observed_at_ms']; state = 'running_reported'
                progress = r.get('progress', progress)
            elif rs == 'completed':
                state = 'completion_verified' if e['evidence_verified'] else 'completion_unverified'
                evidence = r.get('evidence_refs', [])
            else:
                state = {'accepted': 'accepted_not_execution', 'failed': 'failed_reported',
                         'cancel_requested': 'cancellation_uncertain', 'cancelled': 'cancellation_confirmed',
                         'disconnected': 'disconnected', 'unknown_execution': 'unknown_execution'}[rs]
        if conflicts:
            state = 'unknown_execution'
        expired = self.clock() >= a['lease_until_ms']
        if state not in TERMINAL and state != 'cancellation_uncertain':
            if expired:
                state = 'unknown_execution'
            elif state == 'running_reported' and heartbeat is not None and self.clock()-heartbeat > a['heartbeat_timeout_ms']:
                state = 'stalled'
        history = [dict(kind=e['kind'], at_ms=e['at_ms'], payload=e['payload']) for e in events
                   if e['entity_id'] == a['correlation_id'] and e['kind'] in {'recovery_proposal', 'receipt_conflict'}]
        return dict(**a, observation_state=state, lease_expired=expired, heartbeat_at_ms=heartbeat,
                    progress=progress, native_id=native_id, evidence_refs=evidence, last_sequence=last_sequence,
                    receipt_count=len(receipts), quarantined=sum(not e['valid'] for e in receipts),
                    recovery_history=history, auto_retry=False, task_transition=False)

    def propose_recovery(self, correlation_id, proposal_id, action, reason):
        """Review artifact only. No I/O, reset, retry, cancel or task transition."""
        identifier(correlation_id); identifier(proposal_id)
        if action not in {'trace_existing', 'request_cancel'} or not isinstance(reason, str) or not 1 <= len(reason) <= 2000:
            raise ValueError('invalid_recovery_proposal')
        with self.store.transaction():
            events = self.store.events()
            a = self._assignments(events).get(correlation_id)
            if a is None:
                raise ValueError('unknown_correlation')
            worker = self._workers(events).get(a['worker_id'], {})
            payload = dict(proposal_id=proposal_id, action=action, reason=reason,
                           operation_id=a['operation_id'], correlation_id=correlation_id,
                           cancel_capability=worker.get('cancel', 'unknown'),
                           execution='unperformed_requires_authoritative_owner_approval')
            for e in events:
                if e['kind'] == 'recovery_proposal' and e['payload']['proposal_id'] == proposal_id:
                    if e['payload'] != payload:
                        raise ValueError('proposal_conflict')
                    return copy.deepcopy(payload)
            self._event('recovery_proposal', correlation_id, payload)
        return payload

    def snapshot(self):
        # Consistent ledger read; no state writes, probes or automatic recovery.
        with self.store.transaction():
            events = self.store.events()
        return dict(schema=VERSION, observed_at_ms=self.clock(), authority='observations_only',
                    lifecycle=self.authority.snapshot(), live_acceptance='unexecuted',
                    workers=list(self._workers(events).values()),
                    assignments=[self._view_assignment(a, events) for a in self._assignments(events).values()],
                    providers=[DisabledAdapter(p).capabilities() for p in CATALOG],
                    dispatch_available=False, cancellation_available=False)
