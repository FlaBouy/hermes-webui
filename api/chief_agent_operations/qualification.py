"""Server-owned qualification for this exact owner-approved Codex acceptance."""
import copy
import hashlib
import json
from pathlib import Path
import time
from .canonical_fence import read_existing_request
from .exact_task_adapter import digest, Refused
from .journal_bridge import JournalBridge
from .source_attestation import sign_journal_call, sign_policy

ROOT = Path('/Users/rick/hermes-webui')
EVIDENCE = ROOT/'work/agent-operations-production-20261025'
PACKAGE_SHA = 'f67a0f105f46ec02df8cebc0cb793fb2d3a1984a1905ecd9101aa22f59f578e8'
VISIBILITY_SHA = 'e6e3805ea3ebe07c77fe238d7df13145d554cfdcfced4151a46a6018e30643b8'
ASSIGNMENT_FIELDS = frozenset({'provider','worker_id','card_id','prompt','prompt_sha256','output_schema',
    'workspace_path','account_binding_sha256','max_runtime_seconds','execution_policy','supplied_source_sha256'})


def pinned_json(path, expected):
    raw = path.read_bytes()
    if len(raw)>65536 or hashlib.sha256(raw).hexdigest()!=expected: raise Refused('qualification_source_changed')
    return json.loads(raw)


def qualified_package():
    from api.profiles import get_active_profile_name
    if get_active_profile_name() != 'biggy': raise Refused('biggy_source_profile_required')
    package = pinned_json(EVIDENCE/'codex-qualified-package.json', PACKAGE_SHA)
    visible = pinned_json(EVIDENCE/'codex-card-visibility.json', VISIBILITY_SHA)
    if (package['provider']!='codex' or package['card_id']!='t_683c5aff' or
            visible.get('card_id')!=package['card_id'] or visible.get('confirmation')!='I confirm this exact card is visible'):
        raise Refused('exact_owner_card_confirmation_required')
    source = ROOT/'api/chief_agent_operations/codex_adapter.py'
    if hashlib.sha256(source.read_bytes()).hexdigest()!=package['supplied_source_sha256']:
        raise Refused('installed_codex_source_changed')
    if hashlib.sha256(package['prompt'].encode('utf-8')).hexdigest()!=package['prompt_sha256']:
        raise Refused('approved_prompt_changed')
    return package


def approved_assignment(state, package):
    plan=state.get('plan') or {}
    expected={key:copy.deepcopy(package[key]) for key in ASSIGNMENT_FIELDS}
    if (plan.get('assignment_ref')!=assignment_ref(package) or plan.get('execution_policy')!=package['execution_policy'] or
            state.get('plan_hash')!=digest(plan)):
        raise Refused('exact_codex_plan_required')
    return {**expected,'plan_hash':state['plan_hash']}


def assignment_ref(package):
    return dict(schema='chief.codex.assignment-ref.v1',provider='codex',
                card_id=package['card_id'],package_sha256=PACKAGE_SHA)


def _current_call(call, state):
    if (not isinstance(call,dict) or set(call)!={'request_id','revision','action','data'} or
            call.get('request_id')!=state.get('id') or call.get('revision')!=state.get('revision')):
        raise Refused('current_canonical_call_required')


def qualify_existing_call(call, witness):
    """witness is the host's private fresh lookup function, never caller JSON."""
    from .paperclip_current_service import is_current_state
    state=read_existing_request(call['request_id'])
    if is_current_state(state):
        from .paperclip_current_qualification import qualify_existing_call as qualify_current
        return qualify_current(call,witness)
    if not callable(witness): raise Refused('private_source_witness_function_required')
    actual = witness()
    now=time.time_ns()//1_000_000
    command=(actual.get('command') or {}) if isinstance(actual,dict) else {}
    if (not isinstance(actual,dict) or actual.get('schema')!='chief.coordination.command-observation.v1' or
            actual.get('room')!='212320ea54408196a7cdc61cb03f148a' or
            actual.get('command_sha256')!=digest(command) or
            {k:command.get(k) for k in ('request_id','revision','action','data')}!=call or
            type(command.get('revision')) is not int or
            not actual.get('reply_message_id') or not actual.get('owner_message_id') or not actual.get('paired_identity_hash') or
            type(actual.get('fresh_checked_at_ms')) is not int or not 0<=now-actual['fresh_checked_at_ms']<=5000):
        raise Refused('fresh_exact_chief_command_required')
    package=qualified_package();state=read_existing_request(call['request_id'])
    _current_call(call,state); assignment=approved_assignment(state,package)
    action,data=call['action'],call['data']
    if action=='authority_check':
        if state['phase']!='planned' or data!={'plan_hash':state['plan_hash']}: raise Refused('exact_authority_check_required')
        purpose='authority'
    elif action=='dispatch':
        if (state['phase']!='approved' or (state.get('approval') or {}).get('plan_hash')!=state['plan_hash'] or
                set(data)!={'operation_id','assignment_ref','timeout_ms'} or data['assignment_ref']!=assignment_ref(package) or
                type(data['timeout_ms']) is not int or not 1<=data['timeout_ms']<=30000):
            raise Refused('exact_approved_dispatch_required')
        purpose='dispatch_authority'
    elif action=='cancel':
        if set(data)!={'operation_id','dispatch_operation_id','native_task_id','native_run_id','timeout_ms'}:
            raise Refused('exact_cancel_scope_required')
        dispatch=state['operations'].get(data['dispatch_operation_id'])
        if not dispatch or dispatch.get('kind')!='dispatch' or dispatch['envelope']['data']!=assignment:
            raise Refused('approved_dispatch_mapping_required')
        journal=JournalBridge(state['id'],sign_journal_call).get(data['dispatch_operation_id'])
        if (not journal or journal['latest'].get('thread_id')!=data['native_task_id'] or
                journal['latest'].get('turn_id')!=data['native_run_id']): raise Refused('exact_native_turn_required')
        purpose='cancel_authority'
    else: raise Refused('qualified_policy_action_unavailable')
    return sign_policy(purpose,call,dict(provider='codex',qualification_sha256=digest([PACKAGE_SHA,VISIBILITY_SHA]),
        package_sha256=PACKAGE_SHA,visibility_sha256=VISIBILITY_SHA,
        resolved_assignment=assignment,assignment_sha256=digest(assignment),
        installed_source_sha256=package['supplied_source_sha256'],card_id=package['card_id'],
        chief_witness_sha256=digest(actual)))


class RetainedQualification:
    def verify(self,purpose,context,state,now_ms):
        try:
            package=qualified_package();assignment=approved_assignment(state,package)
            expected=context['data']
            if purpose=='cancel_exact_task':
                expected={k:v for k,v in expected.items() if k not in {'dispatch_operation_id','native_task_id','native_run_id'}}
            if expected!=assignment: return False
            proof=state['operations'][context['operation_id']]['request_receipt']
            if proof.get('context_hash')!=digest(context) or proof.get('result')!='accepted': return False
            timeout_source=proof.get('source') or {}
            if purpose=='cancel_exact_task' and timeout_source.get('authority')=='owner_approved_chief_runtime_policy':
                journal=JournalBridge(state['id'],sign_journal_call).get(context['data']['dispatch_operation_id'])
                starts=[e for e in journal['events'] if e['kind']=='turn_start_fenced'] if journal else []
                return (timeout_source.get('plan_hash')==state['plan_hash'] and
                    timeout_source.get('policy')==package['execution_policy'] and len(starts)==1 and
                    timeout_source.get('turn_start_event_id')==starts[0]['event_id'] and
                    now_ms>=starts[0]['observed_at_ms']+package['max_runtime_seconds']*1000 and
                    journal['latest'].get('thread_id')==context['data']['native_task_id'] and
                    journal['latest'].get('turn_id')==context['data']['native_run_id'])
            policy=(proof.get('source') or {}).get('policy_receipt') or {}
            source=policy.get('source') or {}
            return (source.get('provider')=='codex' and source.get('card_id')==package['card_id'] and
                source.get('qualification_sha256')==digest([PACKAGE_SHA,VISIBILITY_SHA]) and
                source.get('installed_source_sha256')==package['supplied_source_sha256'])
        except (KeyError,TypeError,ValueError,OSError): return False
