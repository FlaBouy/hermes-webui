"""Paperclip tool for the existing Core-admitted native Biggy planner."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

from api.paperclip_gateway import UnixConnection

_PREFIX = '/api/biggy-coordinator'
_ID = {'type': 'string', 'format': 'uuid'}
_TASK_PATH = {'type':'string','maxLength':100,
              'pattern':r'^[A-Za-z0-9][A-Za-z0-9_-]*(?:/[A-Za-z0-9][A-Za-z0-9_-]*){0,2}\.[a-z]{2,5}$'}
_TASK_DEFINITION = {'type':'object','additionalProperties':False,'required':['files'],'properties':{
    'files':{'type':'array','minItems':1,'maxItems':6,'items':{'oneOf':[
        {'type':'object','additionalProperties':False,'required':['path','contains'],'properties':{
            'path':_TASK_PATH,'contains':{'type':'array','minItems':1,'maxItems':8,'uniqueItems':True,
                'items':{'type':'string','minLength':2,'maxLength':160}}}},
        {'type':'object','additionalProperties':False,'required':['path','python'],'properties':{
            'path':_TASK_PATH,'python':{'type':'object','additionalProperties':False,'required':['function','cases'],
                'properties':{'function':{'type':'string','pattern':r'^[A-Za-z][A-Za-z0-9_]{0,79}$'},
                    'cases':{'type':'array','minItems':2,'maxItems':8,'items':{
                        'type':'object','additionalProperties':False,'required':['args','expected'],'properties':{
                            'args':{'type':'array','maxItems':8},'expected':{}}}}}}}},
    ]}}}}
_SELECT = {
    'title': {'type': 'string', 'minLength': 1, 'maxLength': 200},
    'role': {'type': 'string', 'pattern': '^(hermes-gui|hermes-docs|cursor-implementation|cursor-tools|gpt-functions|gpt-integration|claude-functions|claude-integration)$'},
    'taskKind': {'enum': ['gui_maintenance', 'document_creation', 'medium_implementation',
                          'established_tool_workflow', 'new_function', 'heavy_integration']},
    'model': {'type': 'string', 'minLength': 1, 'maxLength': 120},
    'workspace': {'type': 'string', 'minLength': 1, 'maxLength': 80},
    'docs': {'type': 'array', 'minItems': 1, 'maxItems': 5, 'uniqueItems': True,
             'items': {'type': 'string', 'minLength': 1, 'maxLength': 350}},
    'parentId': {'type': ['string', 'null']},
    'taskDefinition': _TASK_DEFINITION,
}
_ACTIONS = {'prepare', 'assign', 'status', 'cancel', 'close'}
# Rick 2026-11-20: "Get Hermes locked down until after we can do focused training." No prepare or assign for these
# roles, whatever the binding's training metadata says. Status, cancel and close of existing tasks are unaffected.
HELD_ROLES = frozenset({'hermes-gui', 'hermes-docs'})
HELD_REASON = 'Rick has Hermes locked until focused training. Refuse; do not substitute another worker.'
_ACTION_WORDS = {
    'prepare': r'prepare|draft|stage|plan',
    'assign': r'assign|run|start|delegate|have|dispatch',
    'status': r'show|check|status|review|what(?: is|\x27s)',
    'cancel': r'cancel|stop',
    'close': r'close|accept|finish',
}
INSTRUCTION = (
    'Only for a current explicit Paperclip direction, choose paperclip_plan exclusively. '
    'Use prepare when asked for a draft and assign when told to execute. Copy one exact eligible binding '
    'from paperclip_plan_choices. Keep its role, taskKind, model, workspace and docs fields unchanged. '
    'Add the requested title. For a real task on an eligible task_definition_roles binding, include taskDefinition '
    'with files using paths relative to its role output directory. Use the owner’s requested names or choose clear names. '
    'Freeze verification from the objective before dispatch: each text artifact needs contains checks for real requested '
    'content; each .py artifact needs python with function and at least two distinct test cases, each with args and expected. '
    'Python functions use pure built-ins without imports. Include checks for edge cases the owner requests. '
    'Task outputs stay in the private staged workspace; no release or deployment comes from taskDefinition. '
    'Every Hermes GUI request must declare taskDefinition; for read-only checks create a useful .md report, not a dummy edit. '
    'Use only available staged sources; identify those sources and state when the real target or physical display was not inspected. '
    'Hermes GUI has read-only inputs/gui snapshots of actual index.html, biggy-brand.css and biggy-brand.js. '
    'A source-check report uses .md with # Source review, ## Verified source excerpts and ## Unverified findings. '
    'Citations use strict JSON objects with source and 1-based line only; omit text to avoid escaping source markup. '
    'The broker resolves exact text from the immutable snapshot into the report pane; optional text must match exactly. '
    'Review relevant requested selectors/rules rather than unrelated startup lines; interpretations remain unverified. '
    'Never invent visual measurements or claim product edits from a staged report. Other legacy fixture requests may omit taskDefinition. '
    'Keep the original owner wording in owner_request_verbatim. '
    'Use allowed_read_tools:[], delivery_presentation:text_only and structured_intent.write_requested:true for changes. '
    'Status, cancellation and close require the exact task UUID. Never claim a start or completion '
    'from a prepared task or an unconfirmed receipt. If the existing dynamic schema is old, emit the '
    'same validated JSON plan before AGENT_TURN. For this explicit assignment, submit the bound '
    'biggy_governed_read_plan with the full argument object. A tool result with success:false is a '
    'rejection. Correct the named field and call the tool again before any final AGENT_TURN. '
    'A bare AGENT_TURN without an accepted tool call is a failed plan, never a task.'
)


def plan_schema():
    variants = []
    for action in sorted(_ACTIONS):
        fields = {'action': {'const': action}, **(_SELECT if action in {'prepare', 'assign'} else {'taskId': _ID})}
        variants.append({'type': 'object', 'additionalProperties': False, 'properties': fields,
                         'required': [name for name in fields if name not in {'parentId','taskDefinition'}]})
    return {'oneOf': variants}


def validate_selection(value, *, require_contract=True):
    from api.shared_backend_contract import validate_schema
    if (not isinstance(value, dict) or not isinstance(value.get('action'), str)
            or value['action'] not in _ACTIONS):
        raise ValueError('paperclip_selection_action')
    fields = _SELECT if value['action'] in {'prepare', 'assign'} else {'taskId': _ID}
    if set(value) - {'action', *fields}:
        raise ValueError('paperclip_selection_fields')
    for name, schema in fields.items():
        if name in {'parentId','taskDefinition'} and name not in value:
            continue
        try:
            validate_schema(value.get(name), schema)
        except (ValueError, TypeError) as exc:
            raise ValueError(f'paperclip_selection_{name}') from exc
    if value['action'] in {'prepare','assign'} and value.get('role') in HELD_ROLES:
        raise ValueError('paperclip_selection_role_held')
    definition = value.get('taskDefinition')
    if require_contract and value['action'] in {'prepare','assign'} and value.get('role') == 'hermes-gui' and not definition:
        raise ValueError('paperclip_selection_taskDefinition_required')
    if definition:
        paths=[item['path'] for item in definition['files']]
        if len(set(paths))!=len(paths) or len(json.dumps(definition,ensure_ascii=False,separators=(',',':')).encode())>12*1024:
            raise ValueError('paperclip_selection_taskDefinition')
    if value.get('parentId'):
        try:
            if str(uuid.UUID(value['parentId'])) != value['parentId']:
                raise ValueError
        except ValueError as exc:
            raise ValueError('paperclip_selection_parentId') from exc
    return dict(value)


def unquoted(text):
    return re.sub(r'"[^"\n]*"|“[^”\n]*”|`[^`\n]*`', ' ', text).strip()


def cross_system_request(text):
    return bool(re.search(r'\bpaperclip\b', text, re.I) and re.search(r'\btemporal\b', text, re.I)
                and re.search(
                    r'\b(?:from|existing|original|continue|move|transfer|hand[ -]?off|mirror|copy|duplicate|recreate)\b|-[A-Z]+-\d{2}\b',
                    text, re.I))


# paperclip01: the whole request is about the Paperclip pane itself (show it, put it away) and names no task, card or issue.
_PANE_ONLY = re.compile(
    r'^\s*(?:(?:hey\s+|ok(?:ay)?\s+)?biggy[,!:.]?\s+)?(?:(?:please|can you|could you|would you|go ahead and)\s+)*'
    r'(?:open(?:\s+up)?|show(?:\s+me)?|bring\s+up|pull\s+up|display|close(?:\s+out)?|hide|dismiss|shut|put\s+away|get\s+rid\s+of)\s+'
    r'(?:(?:the|my|that|your)\s+)?paperclip(?:\s+(?:pane|panel|window|view|board|workspace|screen|app|monitor))?'
    r'(?:\s+(?:away|up|please|now|for\s+me|again))*\s*[.!?]*\s*$', re.I)


def explicit_action(text):
    # Quoted/quoted-code instructions and hypothetical questions carry no dispatch authority.
    plain = unquoted(text)
    if _PANE_ONLY.match(plain):
        return None
    if (not re.search(r'\bpaperclip\b', plain, re.I) or
            cross_system_request(plain) or
            re.search(r"\b(?:don't|do not|never|suppose|hypothetically|instead of)\b", plain, re.I)):
        return None
    prefix = r'^\s*(?:(?:hey\s+)?biggy[,!:]?\s+)?(?:paperclip[,!:]?\s+)?(?:please\s+)?'
    if re.search(prefix + r'create\b', plain, re.I):
        # Create refers to a coordination task, not a paperclip-themed artifact.
        first = re.split(r'[.?!;]', plain, maxsplit=1)[0]
        if not re.search(r'\b(?:task|card|issue)\b', first, re.I):
            return None
        return 'assign' if re.search(r'\band\s+assign\b', first, re.I) else 'prepare'
    for action, verbs in _ACTION_WORDS.items():
        if re.search(prefix + '(?:' + verbs + r')\b', plain, re.I):
            return action
    return None


def request(method, route, value=None, *, model=None, native_request=None, native_turn=None, timeout=9):
    # Private socket headers are fixed here; the browser gateway never forwards these names.
    conn = UnixConnection('localhost', timeout=timeout)
    headers = {'X-Biggy-Existing-Owner': 'biggy-owner', 'Connection': 'close'}
    if model:
        headers.update({'X-Biggy-Coordinator-Principal': 'model',
                        'X-Biggy-Coordinator-Model': model,
                        'X-Biggy-Coordinator-Request': native_request,
                        'X-Biggy-Coordinator-Turn': native_turn})
    try:
        if value is not None:
            headers['Content-Type'] = 'application/json'
        conn.request(method, _PREFIX + route, body=json.dumps(value) if value is not None else None, headers=headers)
        response = conn.getresponse()
        data = response.read(131073)
        if len(data) > 131072:
            raise ValueError('paperclip_receipt_oversized')
        parsed = json.loads(data)
        return response.status, parsed
    finally:
        conn.close()


def planner_context(owner_text):
    action = explicit_action(owner_text)
    if not action:
        return None
    if action not in {'prepare', 'assign'}:
        return INSTRUCTION + f'\nCurrent exact action: {action}. Use only action and the exact owner-selected taskId.'
    try:
        status, result = request('GET', '')
        if status != 200 or result.get('broker', {}).get('status') != 'ready':
            return None
        roles = {row['key']: row for row in result['roles'] if row.get('readiness') in {'qualified_ready','capability-qualified'}}
        workspaces = {row['id']: row for row in result['workspaces']}
        choices = []
        contracts = {}
        task_definition_roles = {}
        for binding in result['bindings']:
            role = roles.get(binding['role'])
            if not role or binding.get('brokerBindingObserved') is not True or binding['scope'] != 'workspace':
                continue
            if binding['role'] in HELD_ROLES:
                continue
            if binding['role'].startswith('hermes-'):
                training_state = binding.get('hermesTraining')
                if training_state is None:
                    if binding.get('optionalTrainingPolicy') != 'owner-released-20261117-bounded-staging':
                        continue
                elif not isinstance(training_state, dict) or training_state.get('ownerWorkAllowed') is not True:
                    continue
            workspace = binding['workspace']
            workspace_policy = workspaces[workspace]
            choice = {'action': action, 'role': role['key'], 'taskKind': role['taskKind'],
                      'model': binding['model'], 'workspace': workspace,
                      'docs': workspace_policy['required']}
            validate_selection({**choice, 'title': 'Exact owner task title'}, require_contract=False)
            choices.append(choice)
            if binding.get('taskDefinitionV1') is True:
                task_definition_roles[role['key']] = {'workspace':workspace,'role_output_directory':binding['outputDirectory'],
                    **({'assignment_contract':binding['assignmentContract']} if binding.get('assignmentContract') else {})}
            contract = workspace_policy.get('taskContracts', {}).get(role['key'])
            if contract:
                contracts[role['key']] = contract
    except (OSError, KeyError, ValueError, TypeError):
        return None
    held = {key: HELD_REASON for key in sorted(HELD_ROLES)}
    if not choices:
        return INSTRUCTION + '\nNo qualified Paperclip assignment choices are currently available. Refuse or decompose unsupported owner work; configured bindings are not qualification.\nHeld roles: ' + json.dumps(held)
    guidance = {'held_roles': held,
        'worker_capability_map':[{key:row.get(key) for key in ('role','model','workerCapability','hermesTraining','toolSurface')} for row in result['bindings'] if row.get('role') not in HELD_ROLES],
        'paperclip_plan_choices': choices,
        'role_names': {key: role['name'] for key, role in roles.items()},
        'task_contracts': contracts, 'task_definition_roles': task_definition_roles}
    # Show the complete outer envelope so the native provider need not infer
    # field names from a catalogue containing unrelated read-plan variants.
    envelope = {'read_objective': 'Describe the requested Paperclip task briefly',
        'structured_intent': {'kind': 'paperclip_assignment','needs_evidence': True,'write_requested': True},
        'allowed_read_tools': [], 'delivery_presentation': 'text_only',
        'owner_request_verbatim': owner_text,
        'paperclip_plan': 'Replace this string with one exact eligible choice plus title and taskDefinition as applicable'}
    example = {'files': [
        {'path': 'example.py', 'python': {'function': 'classify',
            'cases': [{'args': [False], 'expected': 'quiet'}, {'args': [True], 'expected': 'active'}]}},
        {'path': 'example.md', 'contains': ['Example heading']},
    ]}
    return (INSTRUCTION + '\nThe exact observed November 17 owner-released bounded staging bindings may have optionalTrainingPolicy=owner-released-20261117-bounded-staging; this removes the retired training hold and confers no capability certification. Without that marker, absent Hermes training metadata is unavailable, not cleared. Present hermesTraining.qualifiedCapabilities and ownerWorkAllowed remain binding. Historical workerCapability training-locked text does not override the owner release. Use only current requested sources, tools and staged output contracts; require independent checks and Docs/ECC; no role substitution, production effects or procedure promotion.\nCurrent Paperclip selection data:\n' + json.dumps(guidance,ensure_ascii=False)
        + '\nComplete tool argument envelope (replace paperclip_plan with an object):\n'
        + json.dumps(envelope,ensure_ascii=False)
        + '\nIllustrative taskDefinition shape only. Derive actual files, names and checks from the owner request:\n'
        + json.dumps(example,ensure_ascii=False))


def _retained(root, request_id, scope):
    from api.biggy_gpt import get_scoped_gpt_request_row
    return get_scoped_gpt_request_row(request_id, conversation_scope=scope, state_dir=root)


def execute_plan(primary, binding, core_admission, *, requester=request, state_root=None, voice_dispatch=None):
    """Execute one exact retained planner selection inside the existing Biggy Core admission."""
    from api.biggy_gpt import _state_dir_path, begin_governed_handoff, consume_governed_handoff
    from api.biggy_gpt_native_plan import is_governed_handoff_reply

    scope = 'biggy:' + binding['session_id']
    timing = primary.get('timing', {})
    rid = binding['request_id']
    if not explicit_action(binding['objective']) or timing.get('request_id') != rid:
        return None
    root = _state_dir_path(state_root)
    row = _retained(root, rid, scope)
    plan = row.get('governed_plan')
    if not isinstance(plan, dict) or not plan.get('paperclip_plan'):
        return None
    selection = validate_selection(plan['paperclip_plan'])
    if (row.get('state') != 'completed' or row.get('core_admission') != core_admission
            or row.get('native_turn_id') != timing.get('native_turn_id')
            or not is_governed_handoff_reply(primary.get('reply', ''), governed_plan=plan)
            or plan.get('owner_request_verbatim') != binding['objective']
            or selection['action'] != explicit_action(binding['objective'])):
        raise ValueError('paperclip_native_plan_authority_mismatch')
    action = selection.pop('action')
    if voice_dispatch is not None and action != 'assign':
        raise ValueError('paperclip_voice_assignment_only')
    if action in {'prepare','assign'}:
        owner = unquoted(binding['objective'])
        exact_claude = re.search(r'\bclaude-(?:functions|integration)\b', owner, re.I)
        asks_claude = exact_claude or re.search(r'\b(?:using|with|to|by)\s+(?:the\s+)?claude\b', owner, re.I)
        if asks_claude and not selection['role'].startswith('claude-'):
            raise ValueError('paperclip_explicit_claude_selection_required')
        if exact_claude and selection['role'] != exact_claude.group().lower():
            raise ValueError('paperclip_explicit_claude_role_mismatch')
    task_id = selection.get('taskId')
    if task_id and task_id not in binding['objective']:
        raise ValueError('paperclip_task_id_must_be_owner_selected')
    model = row.get('model')
    turn = timing.get('native_turn_id')
    if not isinstance(model, str) or not model or not isinstance(turn, str) or not turn:
        raise ValueError('paperclip_coordinator_model_unverified')
    try:
        request_id = str(uuid.UUID(rid))
    except ValueError:
        request_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'biggy-paperclip:{scope}:{rid}'))
    identity = {'model': model, 'native_request': request_id, 'native_turn': turn}
    area = Path(root) / 'paperclip-coordination'
    area.mkdir(mode=0o700, exist_ok=True)
    key = hashlib.sha256((scope + ':' + rid).encode()).hexdigest()
    lock_path = area / (key + '.lock')
    state_path = area / (key + '.json')
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if state_path.exists():
            saved = json.loads(state_path.read_text())
            receipt = saved.get('receipt')
            if receipt is None and action in {'prepare', 'assign'}:
                try:
                    status, result = requester('GET', f'/requests/{request_id}', **identity)
                    if status == 200 and result.get('state', {}).get('requestId') == request_id:
                        receipt = {'status': status, 'result': result}
                except (OSError, ValueError):
                    pass
        else:
            with state_path.open('x') as reserved:
                json.dump({'state': 'reserved_uncertain'}, reserved)
                reserved.flush()
                os.fsync(reserved.fileno())
            receipt = None
            if voice_dispatch is not None:
                voice_dispatch('submit')
            try:
                if action in {'prepare', 'assign'}:
                    # The model chooses the role/model and description title. The worker
                    # scope comes from the actual owner's current request, verbatim.
                    body = {**selection, 'requestId': request_id, 'prompt': binding['objective']}
                    status, result = requester('POST', '/tasks', body, **identity)
                    if status == 200 and action == 'assign':
                        task = result['state']['issueId']
                        if voice_dispatch is not None:
                            try:
                                voice_dispatch('coordinate')
                            except (ValueError, PermissionError):
                                # Keep the already created task and its original receipt.
                                result = {**result, 'held': 'voice_custody_changed'}
                            else:
                                prepared = result
                                try:
                                    status, result = requester('POST', f'/tasks/{task}/coordinate',
                                                               {'revision': result['revision']}, **identity)
                                except (OSError, ValueError):
                                    result = {**prepared, 'held': 'coordinate_unconfirmed'}
                                else:
                                    if not result.get('state'):
                                        result = {**prepared, 'held': 'coordinate_unconfirmed'}
                        else:
                            status, result = requester('POST', f'/tasks/{task}/coordinate',
                                                       {'revision': result['revision']}, **identity)
                else:
                    status, result = requester('GET', f'/tasks/{task_id}', **identity)
                    if status == 200 and action in {'cancel', 'close'}:
                        status, result = requester('POST', f'/tasks/{task_id}/{action}',
                                                   {'revision': result['revision']}, **identity)
                receipt = {'status': status, 'result': result}
                temporary = state_path.with_suffix('.tmp')
                with temporary.open('x') as output:
                    json.dump({'state': 'observed', 'receipt': receipt}, output)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, state_path)
            except (OSError, ValueError):
                pass
    if receipt is None:
        reply = 'Paperclip did not confirm this request. Its original operation is retained for observation.'
    elif receipt['status'] != 200:
        reason = str(receipt['result'].get('error', 'unavailable')).replace('_', ' ')
        state = receipt['result'].get('state', {})
        detail = (f" Task {state.get('identifier')} remains prepared. "
                  f"[Review in Paperclip](/paperclip/biggy-coordination?task={state['issueId']})"
                  if state.get('issueId') else '')
        reply = f'Paperclip returned {reason}.{detail}'
    else:
        state = receipt['result']['state']
        reply = (f"Paperclip {state['identifier']} · {state['phase'].replace('_', ' ')}. "
                 f"Worker role {state['role']}, model {state['model']}. "
                 f"[Review in Paperclip](/paperclip/biggy-coordination?task={state['issueId']})")
        if receipt['result'].get('held'):
            reply += ' Execution is held: ' + receipt['result']['held'].replace('_', ' ') + '.'
    if not row.get('handoff_consumed'):
        begin_governed_handoff(rid, conversation_scope=scope, state_dir=root)
        consume_governed_handoff(rid, conversation_scope=scope, state_dir=root)
    return {**primary, 'reply': reply, 'agent_handoff': False, 'paperclip_coordination': receipt,
            'execution_backend': 'paperclip_coordinator'}
