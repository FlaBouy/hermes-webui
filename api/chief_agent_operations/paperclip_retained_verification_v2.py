"""Verify the existing completed turn against its frozen execution package.
No generation, canonical approval/closure, HAL or mutable execution-package update.
"""
from pathlib import Path
import hashlib,json,time
from .exact_task_adapter import Refused,digest
from .canonical_fence import read_existing_request
from .journal_bridge import JournalBridge
from .source_attestation import sign_journal_call,sign_source
ARCHIVE=Path('/Users/rick/Documents/Codex/2026-10-29/task/outputs/dispatch-acceptance-20261030/verification-v2')
EXECUTED_PACKAGE_SHA='3699b9d7328313c24afcf1b9de1fd86284b0188c86505a4dd65ae567cda65248'
PARSER_SHA='e8a458b8ab49cadb9c7a16d5987e276751975d481f3eb5f8e3bd66b49525a359'
REQUEST='paperclip-binding-t_e87709d4-20261029';OPERATION='paperclip-binding-once-20261029'
VERIFIER='smedley.paperclip-current-card-output-verifier.v2'

def frozen_package():
 raw=(ARCHIVE/'executed-package.json').read_bytes()
 if hashlib.sha256(raw).hexdigest()!=EXECUTED_PACKAGE_SHA:raise Refused('executed_package_hash_required')
 p=json.loads(raw)
 if (p['request_id']!=REQUEST or p['operation_id']!=OPERATION or p['card_id']!='t_e87709d4' or
     p['worker_id']!='01a1876f-b579-71f6-837e-44aafeebe0dc' or p['provider']!='codex' or p['max_runtime_seconds']!=60):raise Refused('exact_executed_identity_required')
 for rel,expected in p['source_hashes'].items():
  path=(ARCHIVE/'execution-source'/rel).resolve()
  if not path.is_relative_to(ARCHIVE/'execution-source') or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise Refused('frozen_execution_source_hash_required')
 parser=Path(__file__).with_name('paperclip_binding_output_v2.py')
 if hashlib.sha256(parser.read_bytes()).hexdigest()!=PARSER_SHA:raise Refused('pinned_independent_parser_required')
 return p

def checked_result(request_id,operation_id):
 from api.profiles import get_active_profile_name
 if get_active_profile_name()!='biggy':raise Refused('biggy_source_profile_required')
 if request_id!=REQUEST or operation_id!=OPERATION:raise Refused('exact_existing_operation_required')
 p=frozen_package();s=read_existing_request(REQUEST);plan=s.get('plan')or{};operation=(s.get('operations')or{}).get(OPERATION)
 if (s.get('id')!=REQUEST or set(s.get('operations')or{})!={OPERATION} or not operation or
     operation.get('kind')!='dispatch' or operation.get('status')!='receipted' or
     s.get('phase')not in {'dispatched','progress','verified'} or
     plan.get('assignment_ref')!={'schema':'chief.codex.assignment-ref.v1','provider':'codex','card_id':p['card_id'],'package_sha256':EXECUTED_PACKAGE_SHA} or
     plan.get('paperclip_mapping')!=p['paperclip_mapping'] or plan.get('execution_policy')!=p['execution_policy'] or
     s.get('plan_hash')!=digest(plan) or (s.get('approval')or{}).get('plan_hash')!=s['plan_hash']):raise Refused('approved_original_execution_required')
 fields={'provider','worker_id','card_id','prompt','prompt_sha256','output_schema','workspace_path','account_binding_sha256','max_runtime_seconds','execution_policy','supplied_source_sha256'}
 expected={k:p[k]for k in fields};expected['plan_hash']=s['plan_hash'];context=operation['envelope']
 if context.get('data')!=expected or context.get('plan_hash')!=s['plan_hash'] or context.get('operation_id')!=OPERATION or context.get('request_id')!=REQUEST:raise Refused('original_execution_context_required')
 journal=JournalBridge(REQUEST,sign_journal_call).get(OPERATION)
 if not journal or journal.get('context_hash')!=digest(context):raise Refused('original_canonical_source_journal_required')
 from .paperclip_binding_output_v2 import verify_binding_ack,PinnedBinding
 accepted=verify_binding_ack(journal,PinnedBinding(REQUEST,OPERATION,digest(context),EXECUTED_PACKAGE_SHA,p['model'],prompt_sha256=p['prompt_sha256']))
 starts=[e['observed_at_ms']for e in journal['events']if e['kind']=='turn_started'];ends=[e['observed_at_ms']for e in journal['events']if e['kind']=='terminal']
 if len(starts)!=1 or len(ends)!=1 or not 0<=ends[0]-starts[0]<=60000:raise Refused('actual_bounded_completed_turn_required')
 native=(operation.get('receipt')or{}).get('source')or{}
 if native.get('native_task_id')!=accepted['native_task_id']or native.get('native_run_id')!=accepted['native_run_id']:raise Refused('receipted_native_identity_required')
 evidence=[{'source':'workspace.activity.chief_coordination_v1/'+REQUEST+'/execution-journal/'+OPERATION,'sha256':digest(journal)},{'source':VERIFIER,'sha256':digest(accepted)}]
 return s,accepted,evidence

def prepare_verification_data(request_id,operation_id):
 _,_,evidence=checked_result(request_id,operation_id)
 return {'dispatch_operation_id':OPERATION,'verifier':VERIFIER,'evidence':evidence}

def qualify_verification(call,witness):
 if not callable(witness):raise Refused('fresh_witness_required')
 actual=witness();command=(actual or{}).get('command')or{};now=time.time_ns()//1000000
 if (not isinstance(actual,dict)or actual.get('schema')!='chief.coordination.command-observation.v1' or
     actual.get('room')!='212320ea54408196a7cdc61cb03f148a' or actual.get('command_sha256')!=digest(command) or
     type(actual.get('fresh_checked_at_ms'))is not int or not 0<=now-actual['fresh_checked_at_ms']<=5000 or
     {k:command.get(k)for k in ('request_id','revision','action','data')}!=call or call.get('action')!='verify'):raise Refused('fresh_exact_verification_command_required')
 data=call.get('data')
 if not isinstance(data,dict)or set(data)!={'dispatch_operation_id','verifier','evidence'}or data.get('dispatch_operation_id')!=OPERATION or data.get('verifier')!=VERIFIER:raise Refused('exact_v2_verifier_required')
 s,accepted,evidence=checked_result(call['request_id'],OPERATION)
 if call.get('revision')!=s['revision']or data['evidence']!=evidence:raise Refused('current_revision_and_source_evidence_required')
 return sign_source('verification',call,{'provider':'codex','verifier':VERIFIER,'accepted_output':accepted,'evidence':evidence,'chief_witness_sha256':digest(actual),'executed_package_sha256':EXECUTED_PACKAGE_SHA,'parser_sha256':PARSER_SHA,'verifier_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
