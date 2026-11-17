"""Fixed, same-user FleetComms helper boundary and persistent transport evidence."""
import hashlib
import json
import math
import os
import re
from pathlib import Path
import subprocess
import threading
import time
import uuid
from datetime import datetime

from .adapter import ID
from .journal import TransportJournal, canonical

from .inventory import NATS_RECIPIENTS, registered_machines, machine_descriptor
from .machine_checks import public_plato_report

ROLES = tuple(NATS_RECIPIENTS)

# One prior owner-directed clearance, pinned to its exact immutable records.
# This is not a general mechanism for inventing a terminal result.
_OWNER_CLEARANCE_INTENT_SHA256 = '41b221312d13bb6df3d0a9a017b41c624c165e09998148d38dd6e21445580e56'
_OWNER_CLEARANCE_OUTCOME_SHA256 = '980c8eeb19cff8f9327b11356bf02bd3b4f1a19c09f0c611940cbcb5aac6c989'

def _trace_outcome(intent, outcome):
    if isinstance(outcome, dict) and outcome.get('state') in {'completed', 'failed', 'unknown'}:
        return outcome
    if (isinstance(outcome, dict) and outcome.get('state') == 'unknown_hold_cleared_by_owner'
            and hashlib.sha256(canonical(intent)).hexdigest() == _OWNER_CLEARANCE_INTENT_SHA256
            and hashlib.sha256(canonical(outcome)).hexdigest() == _OWNER_CLEARANCE_OUTCOME_SHA256):
        return outcome
    return {'state': 'unknown', 'observations': [], 'reason': 'unresolved_or_invalid_trace'}

def _unresolved(outcome):
    return not isinstance(outcome, dict) or outcome.get('state') not in {'completed', 'failed', 'unknown_hold_cleared_by_owner', 'abandoned_unknown'}


def source_digest():
    root=Path(__file__).parent
    return hashlib.sha256(b''.join(p.name.encode()+b'\0'+hashlib.sha256(p.read_bytes()).digest()
                                  for p in sorted(root.glob('*.py')))).hexdigest()


def private_json(path, limit=8192):
    path=Path(path)
    info=path.stat()
    if path.is_symlink() or info.st_size>limit or os.name!='nt' and info.st_mode & 0o077:
        raise ValueError('private_runtime_file_required')
    if hasattr(os,'getuid') and info.st_uid != os.getuid():
        raise ValueError('same_user_runtime_file_required')
    value=json.loads(path.read_text())
    if not isinstance(value,dict):raise ValueError('runtime_object_required')
    return value


def load_config(path):
    path=Path(path)
    if not path.exists():return None
    value=private_json(path)
    if value.get('enabled') is not True:return None
    fields={'enabled','helper_python','fleet_config','expected_node','source_sha256'}
    if set(value)!=fields or value['expected_node']!='SMEDLEY' or value['source_sha256']!=source_digest():
        raise ValueError('runtime_binding_unqualified')
    config=Path(value['fleet_config']);python=Path(value['helper_python'])
    # Both paths are supplied by the private server configuration, never a URL,
    # prompt or model field. Pin the existing same-root interpreter/config seam.
    if (not config.is_absolute() or config.name!='fleet.toml' or config.parent.name!='config'
            or not python.is_absolute() or python!=config.parents[1]/'.venv/bin/python'
            or config.is_symlink() or config.stat().st_mode & 0o077
            or not os.access(python,os.X_OK) or python.stat().st_mode & 0o022):
        raise ValueError('existing_fleet_runtime_required')
    if hasattr(os,'getuid') and config.stat().st_uid!=os.getuid():
        raise ValueError('same_user_fleet_configuration_required')
    return dict(value,receipt_root=str(path.parent/'receipts'))


def run_helper(config, intent, mode):
    if config['source_sha256']!=source_digest():raise ValueError('source_changed_hold')
    helper=Path(__file__).with_name('helper.py')
    payload={'schema':'biggy.fleet-nats.helper.v1','mode':mode,'request_id':intent['request_id'],
             'correlations':intent['correlations'],'fleet_config':config['fleet_config'],
             'receipt_root':str(Path(config['receipt_root'])/'role-fences'),
             'expected_node':config['expected_node'],'source_sha256':config['source_sha256']}
    # No shell, inherited credentials, writable search path or arbitrary command.
    result=subprocess.run([config['helper_python'],'-I',str(helper)],input=json.dumps(payload),
                          capture_output=True,text=True,timeout=25,cwd=str(helper.parents[2]),
                          env={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'},start_new_session=True)
    if result.returncode or len(result.stdout)>32768:raise RuntimeError('helper_outcome_unknown')
    value=json.loads(result.stdout)
    if not isinstance(value,dict):raise ValueError('helper_result_invalid')
    return value


class StatusRuntime:
    def __init__(self,config,*,runner=run_helper,clock=time.time):
        self.config,self.runner,self.clock=config,runner,clock
        root=Path(config['receipt_root']);root.mkdir(parents=True,exist_ok=True,mode=0o700)
        if root.is_symlink() or os.name!='nt' and root.stat().st_mode & 0o077:raise ValueError('private_receipt_root_required')
        self.batches=TransportJournal(root/'batches');self.traces=TransportJournal(root/'traces')
        self.decisions=TransportJournal(root/'owner-decisions')
        self.lock=threading.RLock();self.running=None

    def _records(self,journal):
        paths=list(journal.root.glob('*.intent.json'))
        if len(paths)>1024:raise ValueError('receipt_index_bound_reached_hold')
        rows=[]
        for path in paths:
            try:
                intent=private_json(path,32768)
                if not isinstance(intent.get('key'),str):raise ValueError('missing_transport_identity')
                evidence=journal.read(intent['key'])
                rows.append((intent,evidence.get('outcome')))
            except (ValueError,OSError,TypeError):
                raise ValueError('unreadable_transport_fence_hold') from None
        return rows

    def _views(self):
        traced={}
        for intent,outcome in self._records(self.traces):
            stamp=intent.get('observed_at')
            if type(stamp) not in (int,float) or not math.isfinite(stamp):raise ValueError('trace_clock_unknown_hold')
            rank=(stamp,intent['key'])
            if intent['batch_key'] not in traced or rank>traced[intent['batch_key']][0]:
                traced[intent['batch_key']]=(rank,_trace_outcome(intent,outcome),
                    hashlib.sha256(canonical(dict(intent=intent,outcome=outcome))).hexdigest())
        views=[]
        for intent,outcome in self._records(self.batches):
            trace=traced.get(intent['key'])
            view=dict(trace[1] if trace else
                outcome if isinstance(outcome,dict) and outcome.get('state') in {'completed','failed','unknown'} else
                {'state':'unknown','observations':[],'reason':'unresolved_or_invalid_batch'})
            # Bind an explicit owner decision to both immutable batch identity and
            # the trace actually reviewed. Closing unknown is never completion.
            token=hashlib.sha256(canonical(dict(intent=intent,trace_sha256=trace[2]))).hexdigest() if trace else None
            view['recovery_token']=token
            decision_key='abandon:'+intent['key']
            evidence=self.decisions.read(decision_key)
            if evidence:
                d=evidence.get('intent',{})
                if (not isinstance(d,dict) or not _unresolved(view) or set(evidence)!={'intent'} or set(d)!={'schema','key','principal','request_id','recovery_token','decided_at','reason','outcome_known','replay'}
                        or d['schema']!='biggy.fleet-nats.owner-decision.v1' or d['key']!=decision_key
                        or d['principal']!=intent.get('principal') or d['request_id']!=intent.get('request_id')
                        or not token or d['recovery_token']!=token or d['reason']!='owner_closed_unknown_without_replay'
                        or d['outcome_known'] is not False or d['replay'] is not False
                        or type(d['decided_at']) not in (int,float) or not math.isfinite(d['decided_at'])
                        or d['decided_at']<intent['issued_at']):
                    raise ValueError('unreadable_owner_decision_hold')
                view.update(state='abandoned_unknown',outcome_known=False,
                    owner_decision={k:d[k] for k in ('reason','decided_at','outcome_known','replay')})
            views.append((intent,view))
        return views

    def snapshot(self,principal,request_id=None):
        with self.lock:
            views=[(i,o) for i,o in self._views() if i.get('principal')==principal]
            if request_id is not None:views=[(i,o) for i,o in views if i.get('request_id')==request_id]
            own_unknown=[pair for pair in views if _unresolved(pair[1])]
            latest=max(own_unknown or views,key=lambda pair:pair[0]['issued_at'],default=None)
            unknown=any(_unresolved(o) for i,o in self._views())
            try:
                machines, registry_hash = registered_machines()
                inventory_state = 'ready'
            except (OSError, ValueError, TypeError, AttributeError):
                machines, registry_hash, inventory_state = [], None, 'unavailable'
            result=dict(schema='biggy.fleet-nats.status.v1',authority='transport_observation_only',
                        snapshot_at=self.clock(),
                        source_sha256=self.config['source_sha256'],
                        machines=machines,registry_sha256=registry_hash,inventory_state=inventory_state,
                        enabled_roles=[m['id'] for m in machines if m['id'] in NATS_RECIPIENTS],
                        state='idle',observations=[],running=self.running is not None,
                        unknown_hold=unknown,owner_recovery_hold=unknown and not own_unknown,
                        can_refresh=not unknown and self.running is None and inventory_state=='ready',
                        can_trace=bool(own_unknown) and self.running is None,
                        can_abandon_unknown=False,
                        dispatch=False,automatic_retry=False,binding_enabled=True)
            if latest:
                intent,outcome=latest
                result.update(request_id=intent['request_id'],state=(outcome or {}).get('state','pending'),
                              request_roles=list(intent.get('correlations',{})),request_issued_at=intent.get('issued_at'),
                              recovery_token=outcome.get('recovery_token'),
                              can_abandon_unknown=_unresolved(outcome) and bool(outcome.get('recovery_token')) and self.running is None,
                              outcome_known=outcome.get('outcome_known'),owner_decision=outcome.get('owner_decision'))
                if not machines:
                    result['machines']=[machine_descriptor(row['role']) for row in (outcome or {}).get('observations',[])]
                result['observations']=[dict(row,age_ms=max(0,(self.clock()-row['observed_at'])*1000) if row.get('observed_at') is not None else None,
                    freshness='recent' if row.get('observed_at') is not None and 0<=self.clock()-row['observed_at']<=30 else 'stale' if row.get('observed_at') is not None else 'unknown')
                    for row in (outcome or {}).get('observations',[])]
            return result

    def abandon_unknown(self,principal,request_id,recovery_token):
        if not isinstance(principal,str) or not principal or len(principal)>128:raise PermissionError('owner_required')
        if not isinstance(request_id,str) or str(uuid.UUID(request_id))!=request_id:raise ValueError('request_uuid_required')
        if not isinstance(recovery_token,str) or not re.fullmatch('[a-f0-9]{64}',recovery_token):raise ValueError('reviewed_trace_required')
        with self.lock:
            if self.running is not None:return 409,self.snapshot(principal)
            pair=next(((i,o) for i,o in self._views() if i.get('principal')==principal and i.get('request_id')==request_id),None)
            if pair is None:raise ValueError('unknown_request_no_io')
            intent,outcome=pair
            if outcome.get('recovery_token')!=recovery_token:raise ValueError('reviewed_trace_changed')
            if outcome.get('state')=='abandoned_unknown':return 200,self.snapshot(principal,request_id)
            if not _unresolved(outcome):raise ValueError('request_already_terminal')
            key='abandon:'+intent['key']
            decision=dict(schema='biggy.fleet-nats.owner-decision.v1',key=key,principal=principal,
                request_id=request_id,recovery_token=recovery_token,decided_at=self.clock(),
                reason='owner_closed_unknown_without_replay',outcome_known=False,replay=False)
            self.decisions.reserve(key,decision)
            # Re-read and validate the exclusive record before releasing the hold.
            return 200,self.snapshot(principal,request_id)

    def request(self,principal,request_id,mode='refresh'):
        if not isinstance(principal,str) or not principal or len(principal)>128:raise PermissionError('owner_required')
        if not isinstance(request_id,str) or str(uuid.UUID(request_id))!=request_id:raise ValueError('request_uuid_required')
        if mode not in {'refresh','trace'}:raise ValueError('finite_mode_required')
        key='batch:'+principal+':'+request_id
        with self.lock:
            evidence=self.batches.read(key)
            if evidence:
                saved=next((o for i,o in self._views() if i.get('key')==key),None)
                if saved and saved.get('state')=='abandoned_unknown':return 200,self.snapshot(principal,request_id)
                if mode=='refresh':return 200,self.snapshot(principal,request_id)
                intent=evidence.get('intent')
                if not isinstance(intent,dict) or intent.get('principal')!=principal or intent.get('request_id')!=request_id:
                    raise ValueError('unreadable_transport_fence_hold')
            else:
                if mode=='trace':raise ValueError('unknown_request_no_io')
                if self.running is not None or any(_unresolved(o) for i,o in self._views()):
                    return 409,self.snapshot(principal)
                try:
                    machines, registry_hash = registered_machines()
                except (OSError, ValueError, TypeError, AttributeError) as error:
                    raise ValueError('fleet_registry_unavailable') from error
                intent={'schema':'biggy.fleet-nats.batch-intent.v1','key':key,'principal':principal,
                        'request_id':request_id,'issued_at':self.clock(),
                        'registry_sha256':registry_hash,
                        'correlations':{m['id']:'BIGGY-STATUS-'+str(uuid.uuid4()) for m in machines}}
                if not self.batches.reserve(key,intent):return 200,self.snapshot(principal)
            if self.running is not None:return 409,self.snapshot(principal)
            self.running=key
            thread=threading.Thread(target=self._execute,args=(intent,mode),daemon=True,name='fleet-status-read')
            thread.start()
            return 202,self.snapshot(principal)

    def _validate(self,value,intent):
        if (value.get('schema')!='biggy.fleet-nats.helper-result.v1' or value.get('sender')!=self.config['expected_node']
                or value.get('source_sha256')!=self.config['source_sha256']
                or not isinstance(value.get('observations'),list) or len(value['observations'])!=len(intent['correlations'])):
            raise ValueError('helper_identity_invalid')
        rows=[]
        for row in value['observations']:
            role=row.get('role')
            if (role not in intent['correlations'] or role in [r['role'] for r in rows]
                    or row.get('correlation_id')!=intent['correlations'][role]
                    or row.get('authority')!='transport_observation_only'
                    or row.get('state') not in {'completed','failed','unknown','consumed_trace_only','unsupported','unavailable'}):
                raise ValueError('helper_observation_invalid')
            receipt=row.get('receipt')or{}
            elapsed=row.get('elapsed_ms')
            if elapsed is not None and (type(elapsed) not in (int,float) or not math.isfinite(elapsed) or not 0<=elapsed<=60000):
                raise ValueError('helper_timing_invalid')
            if not isinstance(receipt,dict):raise ValueError('helper_receipt_invalid')
            if role in NATS_RECIPIENTS and row['state']=='completed' and (row.get('acknowledged') is not True
                    or receipt.get('status')!='COMPLETED'
                    or receipt.get('sender')!=NATS_RECIPIENTS[role]
                    or receipt.get('recipient')!=self.config['expected_node']
                    or receipt.get('task_id')!=intent['correlations'][role]):
                raise ValueError('helper_receipt_scope_invalid')
            for field in ('message_id','created_at'):
                if receipt.get(field) is not None and (not isinstance(receipt[field],str) or len(receipt[field])>128):
                    raise ValueError('helper_receipt_identity_invalid')
            if receipt.get('message_id') is not None and not ID.fullmatch(receipt['message_id']):
                raise ValueError('helper_receipt_identity_invalid')
            observed=None
            if receipt:
                stamp=datetime.fromisoformat(receipt['created_at'].replace('Z','+00:00'))
                if stamp.utcoffset() is None:raise ValueError('helper_receipt_clock_invalid')
                observed=stamp.timestamp()
                if not intent['issued_at']-5<=observed<=self.clock()+5:raise ValueError('helper_receipt_clock_invalid')
            elif row['state']=='completed' and role in NATS_RECIPIENTS:raise ValueError('helper_receipt_missing')
            report = None
            if role == 'PLATO' and row['state'] in {'completed','failed'}:
                report = public_plato_report(row)
                observed = row.get('observed_at')
                if (type(observed) not in (int,float) or not math.isfinite(observed)
                        or not intent['issued_at']-5<=observed<=self.clock()+5):
                    raise ValueError('ssh_report_clock_invalid')
                if row['state']=='completed' and (report['pools_online']!=report['pool_count'] or report['unhealthy_services']):
                    raise ValueError('ssh_unhealthy_report_cannot_complete')
            elif role not in NATS_RECIPIENTS and row['state']=='completed':
                raise ValueError('uncommissioned_role_cannot_complete')
            if receipt and role in NATS_RECIPIENTS and (receipt.get('sender')!=NATS_RECIPIENTS[role]
                    or receipt.get('recipient')!=self.config['expected_node']
                    or receipt.get('task_id')!=intent['correlations'][role]):
                raise ValueError('helper_receipt_scope_invalid')
            ack_at = row.get('ack_created_at')
            ack_id = row.get('ack_receipt_message_id')
            if ack_id is not None and (not isinstance(ack_id,str) or not ID.fullmatch(ack_id)):
                raise ValueError('helper_ack_identity_invalid')
            if ack_at is not None:
                stamp = datetime.fromisoformat(ack_at.replace('Z','+00:00'))
                if stamp.utcoffset() is None or not intent['issued_at']-5<=stamp.timestamp()<=self.clock()+5:
                    raise ValueError('helper_ack_clock_invalid')
            reason = row.get('reason') or (receipt.get('status') if row['state']=='failed' else None)
            if reason is not None and (not isinstance(reason,str) or len(reason)>128 or not ID.fullmatch(reason)):
                raise ValueError('helper_reason_invalid')
            rows.append(dict(role=role,correlation_id=row['correlation_id'],state=row['state'],
                elapsed_ms=elapsed,observed_at=observed,queried_at=self.clock(),sender=value['sender'],
                recipient=NATS_RECIPIENTS.get(role), transport='nats' if role in NATS_RECIPIENTS else 'ssh' if role=='PLATO' else 'unsupported',
                acknowledged=row.get('acknowledged') is True,reason=reason,
                ack_created_at=ack_at, ack_receipt_message_id=ack_id,receipt_status=receipt.get('status'),
                report=report,heartbeat_at=row.get('heartbeat_at'),
                checked_at=row.get('checked_at'),
                receipt_message_id=receipt.get('message_id'),receipt_created_at=receipt.get('created_at'),
                source_sha256=hashlib.sha256(canonical(row)).hexdigest()))
        return rows

    def _execute(self,intent,mode):
        outcome={'state':'unknown','observations':[],'observed_at':self.clock()}
        try:
            value=self.runner(self.config,intent,mode);rows=self._validate(value,intent)
            outcome.update(state='completed' if all(r['state']=='completed' for r in rows) else
                           'unknown' if any(r['state'] in {'unknown','consumed_trace_only'} for r in rows) else 'failed',
                           observations=rows,helper_result_sha256=hashlib.sha256(canonical(value)).hexdigest())
        except Exception as error:
            outcome['reason']=type(error).__name__
        finally:
            with self.lock:
                try:
                    if mode=='refresh':self.batches.finish(intent['key'],outcome)
                    else:
                        key='trace:'+str(uuid.uuid4())
                        self.traces.reserve(key,dict(key=key,batch_key=intent['key'],principal=intent['principal'],
                                                    request_id=intent['request_id'],observed_at=self.clock()))
                        self.traces.finish(key,outcome)
                finally:self.running=None
