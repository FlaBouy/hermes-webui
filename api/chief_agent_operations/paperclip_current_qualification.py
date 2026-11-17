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
EVIDENCE = Path('/Users/rick/Documents/Codex/2026-10-29/task/outputs/binding-current-card/activation')
from .paperclip_current_pins import PACKAGE_SHA
VERIFICATION_SCOPE = "canonical-paperclip-records-and-gui-monitor.v1"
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
    if (package['provider']!='codex' or package['card_id']!='t_e87709d4' or
            package['worker_id']!='01a1876f-b579-71f6-837e-44aafeebe0dc' or
            package['workspace_path']!='/Users/rick/Documents/Codex/2026-10-29/task' or
            package['max_runtime_seconds']!=60):
        raise Refused('exact_current_paperclip_package_required')
    if package.get('prompt')!='Return only JSON {"paperclip_binding":"acknowledged","card_id":"t_e87709d4","issue_identifier":"BIGGY-1"}. Do not use tools, access files or network, delegate, or request permissions.' or package.get('output_schema')!={'type': 'object', 'properties': {'paperclip_binding': {'const': 'acknowledged'}, 'card_id': {'const': 't_e87709d4'}, 'issue_identifier': {'const': 'BIGGY-1'}}, 'required': ['paperclip_binding', 'card_id', 'issue_identifier'], 'additionalProperties': False}:raise Refused('exact_acknowledgement_scope_required')
    if package.get('execution_policy')!={'provider':'codex','max_runtime_seconds':60,'on_timeout':'cancel_exact_turn'}:raise Refused('exact_bounded_timeout_policy_required')
    if package.get('paperclip_mapping')!={'company_id':'954cb6d4-49db-48c6-bb7d-070786c607d3','project_id':'10323fca-096c-4040-86fd-ff9e86b2fcb0','issue_id':'ca446cb6-19f5-4d4f-a5e8-8ec34b18becb','agent_id':None}:
        raise Refused('exact_issue_only_mapping_required')
    if not isinstance(package.get('model'),str) or not package['model']:
        raise Refused('fresh_configured_default_model_required')
    hashes=package.get('source_hashes')
    if not isinstance(hashes,dict) or not hashes:raise Refused('composition_source_hashes_required')
    for relative,expected in hashes.items():
        path=(ROOT/relative).resolve()
        if not path.is_relative_to(ROOT/'api') or path.suffix!='.py' or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise Refused('current_composition_source_changed')
    import re
    for key in ('request_id','operation_id'):
        if not isinstance(package.get(key),str) or not re.fullmatch('[A-Za-z0-9_-]{1,100}',package[key]):raise Refused('exact_current_selectors_required')
    source = ROOT/'api/chief_agent_operations/codex_adapter.py'
    if hashlib.sha256(source.read_bytes()).hexdigest()!=package['supplied_source_sha256']:
        raise Refused('installed_codex_source_changed')
    if hashlib.sha256(package['prompt'].encode('utf-8')).hexdigest()!=package['prompt_sha256']:
        raise Refused('approved_prompt_changed')
    return package



def verify_live_issue(package):
    """Read existing owner-authenticated application scope before generation only.
    Retained observation/cancellation must survive later task edits or deletion.
    """
    from urllib.request import Request, urlopen
    mapping=package['paperclip_mapping']
    def read(path):
        request=Request('http://127.0.0.1:8790/paperclip/api/'+path,headers={'Accept':'application/json'})
        with urlopen(request,timeout=8) as response:
            raw=response.read(1000001)
            if response.status!=200 or len(raw)>1000000:raise Refused('bounded_live_paperclip_read_required')
        return json.loads(raw)
    request=Request('http://127.0.0.1:8790/api/biggy/agent-operations/snapshot',headers={'Accept':'application/json'})
    with urlopen(request,timeout=8) as response:
        raw=response.read(1000001)
        if response.status!=200 or len(raw)>1000000:raise Refused('bounded_monitor_identity_read_required')
    monitor=json.loads(raw)
    rows=[w for w in monitor.get('workers',[]) if w.get('worker_id')==package['worker_id'] and w.get('card_id')==package['card_id']]
    if (monitor.get('schema')!='agent-operations.live.v1' or len(rows)!=1 or
            rows[0].get('provider')!='codex_local' or rows[0].get('host')!='SMEDLEY' or
            rows[0].get('identity_source_verified') is not True):
        raise Refused('exact_monitor_worker_card_identity_required')
    canonical=read_existing_request(package['request_id'])
    if canonical.get('id')!=package['request_id']:raise Refused('exact_canonical_request_required')
    # Monitor lifecycle remains observation only; never infer native execution.
    issue=read('issues/'+mapping['issue_id'])
    project=read('projects/'+mapping['project_id'])
    if (issue.get('id')!=mapping['issue_id'] or issue.get('companyId')!=mapping['company_id'] or
            issue.get('projectId')!=mapping['project_id'] or issue.get('assigneeAgentId') is not None or
            issue.get('executionRunId') is not None or issue.get('archivedAt') is not None or
            issue.get('status') not in {'backlog','todo','in_progress','in_review'} or
            project.get('id')!=mapping['project_id'] or project.get('companyId')!=mapping['company_id'] or
            project.get('archivedAt') is not None or project.get('status') in {'paused','blocked','completed','cancelled'}):
        raise Refused('current_unheld_issue_project_mapping_required')


def approved_assignment(state, package):
    if state.get('id')!=package['request_id']:raise Refused('current_request_required')
    plan=state.get('plan') or {}
    expected={key:copy.deepcopy(package[key]) for key in ASSIGNMENT_FIELDS}
    if plan.get('paperclip_mapping')!=package['paperclip_mapping']:raise Refused('canonical_issue_mapping_required')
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
    if call['action'] in {'authority_check','dispatch'}:
        verify_live_issue(package)
    _current_call(call,state); assignment=approved_assignment(state,package)
    action,data=call['action'],call['data']
    if action=='authority_check':
        if state['phase']!='planned' or data!={'plan_hash':state['plan_hash']}: raise Refused('exact_authority_check_required')
        purpose='authority'
    elif action=='dispatch':
        if data.get('operation_id')!=package['operation_id']:raise Refused('one_current_operation_required')
        if (state['phase']!='approved' or (state.get('approval') or {}).get('plan_hash')!=state['plan_hash'] or
                set(data)!={'operation_id','assignment_ref','timeout_ms'} or data['assignment_ref']!=assignment_ref(package) or
                type(data['timeout_ms']) is not int or not 1<=data['timeout_ms']<=30000):
            raise Refused('exact_approved_dispatch_required')
        purpose='dispatch_authority'
    elif action=='cancel':
        if data.get('dispatch_operation_id')!=package['operation_id']:raise Refused('current_dispatch_cancel_only')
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
    return sign_policy(purpose,call,dict(provider='codex',qualification_sha256=digest([PACKAGE_SHA,VERIFICATION_SCOPE]),
        package_sha256=PACKAGE_SHA,verification_source=VERIFICATION_SCOPE,
        resolved_assignment=assignment,assignment_sha256=digest(assignment),
        installed_source_sha256=package['supplied_source_sha256'],card_id=package['card_id'],
        chief_witness_sha256=digest(actual)))


class RetainedQualification:
    def verify(self,purpose,context,state,now_ms):
        try:
            package=qualified_package();assignment=approved_assignment(state,package)
            if purpose=='dispatch_exact_task':verify_live_issue(package)
            if purpose in {'dispatch_exact_task','observe_exact_task'} and context['operation_id']!=package['operation_id']:return False
            if purpose=='cancel_exact_task' and context['data'].get('dispatch_operation_id')!=package['operation_id']:return False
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
                source.get('qualification_sha256')==digest([PACKAGE_SHA,VERIFICATION_SCOPE]) and
                source.get('installed_source_sha256')==package['supplied_source_sha256'])
        except (KeyError,TypeError,ValueError,OSError): return False
