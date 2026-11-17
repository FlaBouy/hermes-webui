"""Exact-task Hermes adapter. Never ticks the board dispatcher or closes tasks.

The caller is the canonical orchestrator, not an owner HTTP packet. It must commit
its once-only operation fence and independently attest current Chief/owner/card/
profile permissions before calling. Native claim is the second durable fence.
Uncertain spawn is parked, never retried. All native run events are retained.
"""
from __future__ import annotations
from dataclasses import asdict, is_dataclass
import copy
import hashlib
import json
import re
import signal
import time
from datetime import datetime,timezone

SCHEMA = 'chief.agent-operations.exact-task.v1'
ID = re.compile(r'^[A-Za-z0-9_-]{1,100}$')
TASK_FIELDS = ('id','title','body','assignee','workspace_kind','workspace_path','skills',
               'max_runtime_seconds','max_retries','model_override','provider_override','completion_contract')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
        ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def task_digest(task):
    return digest({key:task.get(key) for key in TASK_FIELDS})


def native_observation(receipt):
    """Map only native fields/events actually retained in this adapter's receipt.

    Called by the trusted source signer after native execution, not a browser
    packet importer. This does not independently verify work product.
    """
    if receipt.get('schema')!=SCHEMA:raise Refused('native_receipt_schema')
    snapshot=receipt['native'];task=snapshot['task'];run_id=receipt.get('native_run_id')
    def stamp(seconds):
        return datetime.fromtimestamp(seconds,timezone.utc).isoformat() if type(seconds) is int and seconds>0 else None
    return dict(schema='chief.coordination.native-observation.v1',native_task_id=receipt['native_task_id'],
        native_run_id=run_id,job_key=task.get('idempotency_key'),lease_until=stamp(task.get('claim_expires')),
        heartbeat_at=stamp(task.get('last_heartbeat_at')),progress=None,
        cancellation_observation=(receipt['outcome'] if receipt['outcome'].startswith('cancellation_') else None),
        execution_observation=receipt['outcome'],
        native_evidence_refs=[dict(source='hermes.kanban.task_events',board=receipt['board'],
            task_id=receipt['native_task_id'],run_id=run_id,event_id=e['id'],kind=e['kind'],
            sha256=digest(e)) for e in snapshot['events'] if e.get('run_id')==run_id and run_id is not None])


class Refused(ValueError):
    pass


class SpawnUncertain(RuntimeError):
    def __init__(self,evidence):
        super().__init__('native_claim_changed_during_spawn')
        self.native_evidence=evidence


class ExactTaskAdapter:
    """authority.verify must authenticate server-retained context and fence.

    verify(purpose, context, now_ms) returns bool. It must never trust fields
    copied from an owner request. native is a host-installed runtime, never
    selected from registry/HTTP/env input. Missing dependencies deny all writes.
    """
    def __init__(self, native, authority=None, *, clock=None):
        self.native, self.authority = native, authority
        self.clock = clock or (lambda: time.time_ns()//1_000_000)

    def _admit(self, purpose, context, deadline_ms):
        if not isinstance(context, dict) or self.authority is None:
            raise Refused('canonical_authority_unavailable')
        c = copy.deepcopy(context)
        if len(json.dumps(c,allow_nan=False).encode()) > 65536:
            raise Refused('context_too_large')
        data = c.get('data')
        if not isinstance(data, dict):raise Refused('assignment_data_required')
        for value in (c.get('request_id'),c.get('operation_id'),data.get('native_task_id')):
            if not isinstance(value,str) or not ID.fullmatch(value):raise Refused('exact_identity_required')
        if type(deadline_ms) is not int or not self.clock() < deadline_ms <= self.clock()+30000:
            raise Refused('bounded_deadline_required')
        if data.get('board') != 'fleet-coordination' or data.get('purpose') not in {'maintenance','light_change'}:
            raise Refused('native_scope_refused')
        if self.authority.verify(purpose,copy.deepcopy(c),self.clock()) is not True:
            raise Refused('canonical_authority_or_fence_unverified')
        return c, data

    def _receipt(self,c,snapshot,outcome,**extra):
        run_id=c['data'].get('native_run_id')
        if run_id is None:
            marker=self.native.claim_marker(digest(c))
            matches=[r.get('id') for r in snapshot['runs'] if r.get('claim_lock')==marker]
            run_id=matches[0] if len(matches)==1 else None
        return dict(schema=SCHEMA,receipt_id=digest([c['operation_id'],snapshot,outcome,extra]),
            context_hash=digest(c),request_id=c['request_id'],operation_id=c['operation_id'],
            native_task_id=c['data']['native_task_id'],native_run_id=run_id,board=c['data']['board'],
            observed_at_ms=self.clock(),outcome=outcome,native=snapshot,auto_retry=False,
            authority='native_evidence_only_not_task_close',**extra)

    def dispatch_once(self, context, deadline_ms):
        c,d=self._admit('dispatch_exact_task',context,deadline_ms)
        before=self.native.snapshot(d['native_task_id'])
        task=before['task']
        marker=self.native.claim_marker(digest(c))
        if task.get('claim_lock')==marker or self.native.has_claim(before,marker):
            return self._receipt(c,before,'retained_existing_attempt')
        if task_digest(task)!=d.get('native_task_sha256') or task.get('assignee')!=d.get('profile'):
            raise Refused('native_task_scope_changed')
        # One failure must park the card, not cause an automatic second attempt.
        if task.get('max_retries')!=1 or type(task.get('max_runtime_seconds')) is not int or not 1<=task['max_runtime_seconds']<=120:
            raise Refused('bounded_nonretry_native_task_required')
        if task.get('workspace_kind')!='scratch':raise Refused('scratch_workspace_required')
        if task.get('status')!='ready' or task.get('claim_lock'):
            raise Refused('native_task_not_exclusively_ready')
        if not self.clock()<deadline_ms:raise Refused('dispatch_deadline_expired')
        # Native CAS is durable before workspace resolution/spawn. After this
        # point any exception or missing PID is unknown, not permission to retry.
        claimed=self.native.claim(d['native_task_id'],marker, min(120,task['max_runtime_seconds']))
        if not claimed:
            return self._receipt(c,self.native.snapshot(d['native_task_id']),'claim_lost_no_spawn')
        run_id=claimed['current_run_id']
        try:
            if task_digest(claimed)!=d['native_task_sha256']:
                parked=self.native.park(d['native_task_id'],run_id,'Approved native task changed before exact spawn; no process started')
                return self._receipt(c,self.native.snapshot(d['native_task_id']),'not_started_scope_changed',parked=parked)
            if not self.clock()<deadline_ms:raise TimeoutError('deadline_after_claim')
            spawned=self.native.spawn_exact(claimed, deadline_ms)
            after=self.native.snapshot(d['native_task_id'])
            if not spawned or not self.native.has_spawn(after,run_id,marker):
                raise RuntimeError('native_spawn_receipt_unverified')
            return self._receipt(c,after,'spawned_reported')
        except Exception as error:
            # Uses native run-CAS block; never force complete/reclaim/reassign.
            parked=self.native.park(d['native_task_id'],run_id,'Chief exact-task spawn outcome uncertain; do not retry')
            return self._receipt(c,self.native.snapshot(d['native_task_id']),'unknown_execution',parked=parked,
                                 error_class=type(error).__name__,uncertain_source=getattr(error,'native_evidence',None))

    def observe(self, context, deadline_ms):
        c,d=self._admit('observe_exact_task',context,deadline_ms)
        s=self.native.snapshot(d['native_task_id'])
        expected=d.get('native_run_id')
        if expected is not None and not any(r.get('id')==expected for r in s['runs']):
            raise Refused('native_run_mapping_unverified')
        # A done row/run is reported evidence, never independent acceptance.
        return self._receipt(c,s,'observed_native_state',completion_verified=False)

    def cancel_once(self, context, deadline_ms):
        c,d=self._admit('cancel_exact_task',context,deadline_ms)
        s=self.native.snapshot(d['native_task_id']);task=s['task']
        run_id=d.get('native_run_id')
        if type(run_id) is not int or task.get('current_run_id')!=run_id or task.get('status')!='running':
            return self._receipt(c,s,'cancellation_unverified_no_signal')
        if not self.native.process_identity_verified(s,run_id):
            return self._receipt(c,s,'cancellation_unverified_no_signal')
        # Park before signal so a gateway tick cannot restart the cancelled work.
        if not self.native.park(d['native_task_id'],run_id,'Chief controlled cancellation; no automatic retry'):
            return self._receipt(c,self.native.snapshot(d['native_task_id']),'cancellation_raced_no_signal')
        result=self.native.terminate_exact(s,deadline_ms)
        outcome='cancellation_confirmed' if result.get('terminated') is True else 'cancellation_uncertain'
        return self._receipt(c,self.native.snapshot(d['native_task_id']),outcome,termination=result,
                             termination_confirmed=result.get('terminated') is True)


class NativeHermes:
    """New qualified wrapper over installed source-pinned native primitives.

    Not an assertion that private helpers are already a public provider API.
    Source changes require review/requalification. Does not create/migrate DBs.
    """
    def __init__(self, *, board='fleet-coordination', expected_source_hashes):
        raise Refused('owner_codex_only_hermes_execution_prohibited')
        if board!='fleet-coordination':raise Refused('board_refused')
        from hermes_cli import kanban_db as kb,kanban_db_dispatch as kd,kanban_db_workspace as kw,kanban_db_connect as kc
        from pathlib import Path
        for module in (kb,kd,kw,kc):
            name=module.__name__
            if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()!=expected_source_hashes.get(name):
                raise Refused('native_source_changed')
        self.kb,self.kd,self.kw,self.kc,self.board=kb,kd,kw,kc,board

    def _dict(self,value):
        return asdict(value) if is_dataclass(value) else dict(value)

    def snapshot(self,task_id):
        with self.kc.connect_closing(board=self.board) as conn:
            task=self.kb.get_task(conn,task_id)
            if task is None:raise Refused('native_task_missing')
            runs=[self._dict(r) for r in self.kb.list_runs(conn,task_id)]
            events=[self._dict(e) for e in self.kb.list_events(conn,task_id)]
            spawned=[e for e in events if e.get('kind')=='spawned' and e.get('run_id')==task.current_run_id
                     and isinstance(e.get('payload'),dict) and e['payload'].get('pid')==task.worker_pid]
            event=spawned[-1] if spawned else None
            process=(dict(pid=event['payload']['pid'],fingerprint=event['payload'].get('started_at'),
                          run_id=event['run_id'],source_event_id=event['id']) if event else None)
            return dict(task=self._dict(task),runs=runs,events=events,process=process)

    def claim_marker(self,hash_value):return self.kb._host_prefix()+'chief-exact-'+hash_value

    def has_claim(self,snapshot,marker):
        return any(r.get('claim_lock')==marker for r in snapshot['runs'])

    def has_spawn(self,snapshot,run_id,marker):
        return any(r.get('id')==run_id and r.get('claim_lock')==marker and r.get('worker_pid')
                   and any(e.get('kind')=='spawned' and e.get('run_id')==run_id
                           and isinstance(e.get('payload'),dict) and e['payload'].get('pid')==r['worker_pid']
                           and e['payload'].get('started_at') not in (None,self.kd.UNVERIFIED_WORKER_FINGERPRINT)
                           for e in snapshot['events']) for r in snapshot['runs'])

    def claim(self,task_id,marker,ttl):
        with self.kc.connect_closing(board=self.board) as conn:
            value=self.kb.claim_task(conn,task_id,ttl_seconds=ttl,claimer=marker)
            return self._dict(value) if value else None

    def spawn_exact(self,claimed,deadline_ms):
        with self.kc.connect_closing(board=self.board) as conn:
            current=self.kb.get_task(conn,claimed['id'])
            if (current.current_run_id!=claimed['current_run_id'] or current.claim_lock!=claimed['claim_lock']
                or current.status!='running'):raise Refused('native_claim_changed')
            if task_digest(self._dict(current))!=task_digest(claimed):raise Refused('native_task_changed_after_claim')
            workspace=self.kw.resolve_workspace(current,board=self.board)
            self.kw.set_workspace_path(conn,current.id,str(workspace))
            if time.time_ns()//1_000_000>=deadline_ms:raise TimeoutError()
            pid=self.kd._default_spawn(current,str(workspace),board=self.board)
            if pid:
                after=self.kb.get_task(conn,current.id)
                if after.current_run_id!=claimed['current_run_id'] or after.claim_lock!=claimed['claim_lock']:
                    raise SpawnUncertain(dict(native_task_id=current.id,native_run_id=claimed['current_run_id'],
                        pid=int(pid),fingerprint=self.kd._process_fingerprint(int(pid)),
                        observed_at_ms=time.time_ns()//1_000_000))
                self.kd._set_worker_pid(conn,current.id,int(pid))
            return pid

    def park(self,task_id,run_id,reason):
        with self.kc.connect_closing(board=self.board) as conn:
            return self.kb.block_task(conn,task_id,reason=reason,kind='needs_input',expected_run_id=run_id)

    def process_identity_verified(self,snapshot,run_id):
        task=snapshot['task'];process=snapshot.get('process') or {};pid=process.get('pid');fp=process.get('fingerprint')
        return (task.get('current_run_id')==run_id and pid and fp not in (None,self.kd.UNVERIFIED_WORKER_FINGERPRINT)
                and str(task.get('claim_lock','')).startswith(self.kb._host_prefix())
                and self.kd._process_fingerprint(pid)==fp)

    def terminate_exact(self,snapshot,deadline_ms):
        task=snapshot['task']
        if time.time_ns()//1_000_000>=deadline_ms:return {'terminated':False,'reason':'deadline_expired'}
        def term_only(pid,sig):
            if time.time_ns()//1_000_000>=deadline_ms:raise TimeoutError('cancel_deadline_expired')
            if sig!=signal.SIGTERM:raise PermissionError('force_kill_not_permitted')
            import os
            os.kill(pid,sig)
        process=snapshot['process']
        return self.kd._terminate_reclaimed_worker(process['pid'],task['claim_lock'],
            signal_fn=term_only,started_at=process['fingerprint'])
