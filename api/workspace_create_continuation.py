"""Correlate a completed read-only preflight to one independently admitted plan.

No dispatcher, model invocation or authority elevation lives in this module.
"""
import copy
import hashlib
import json
import uuid


def create_continuation(binding, admission, output, result, conversation_scope, *, read_phase=None):
    plan = output.get('gpt_planning', {})
    if (plan.get('structured_intent', {}).get('kind') != 'workspace_task_create_preflight'
            or plan.get('shared_call', {}).get('tool') != 'pa_workspace_catalog'):
        return None
    if (binding.get('module_context') is not None or output.get('decision_kind') != 'shared_backend_read'
            or plan.get('structured_intent', {}).get('write_requested') is not False
            or plan.get('owner_request_verbatim') != binding.get('objective')
            or result.get('shared_backend_status') != 'read_complete'
            or result.get('core_action_final_uncertain') is not False):
        return None
    from api.shared_backend_contract import catalog, hashed
    if read_phase is None:
        from api.core_disposition_journal import get_scoped_core_phase
        read_phase = get_scoped_core_phase
    phase = read_phase(binding['request_id'], conversation_scope=conversation_scope, phase='action_result')
    if (not isinstance(phase, dict) or phase.get('state') != 'completed'
            or phase.get('receipt') != result.get('core_disposition_receipt')):
        raise ValueError('workspace_preflight_terminal_not_retained')
    final = phase['receipt']
    receipt = phase['phase_payload']['action_receipt']
    cap = [c for c in admission.get('source_capabilities', []) if c.get('namespace') == 'shared_backend']
    if (len(cap) != 1 or receipt.get('tool') != 'pa_workspace_catalog' or receipt.get('access') != 'read'
            or receipt.get('outcome') != 'read_complete'
            or final.get('action_receipt_hash') != hashed(receipt)
            or receipt.get('result_hash') != hashed(receipt.get('result'))
            or final.get('request_id') != binding['request_id']
            or final.get('session_id') != binding['session_id']
            or receipt.get('account_id') != cap[0].get('account_id')
            or receipt.get('operation_id') != admission.get('operation_id')):
        raise ValueError('workspace_preflight_identity_conflict')
    projected = receipt['result'].get('result', {})
    source_binding = projected.get('binding')
    if not source_binding or source_binding != cap[0].get('workspace_binding'):
        raise ValueError('workspace_preflight_authority_missing')
    scope_hash = hashlib.sha256(conversation_scope.encode()).hexdigest()
    if scope_hash != binding.get('conversation_scope_hash'):
        raise ValueError('workspace_preflight_scope_conflict')
    proof = {'parent_request_id': binding['request_id'], 'parent_operation_id': admission['operation_id'],
             'parent_action_receipt_hash': hashed(receipt), 'workspace_binding': source_binding,
             'conversation_scope_hash': scope_hash}
    child_id = str(uuid.uuid5(uuid.NAMESPACE_URL, 'biggy-workspace-create:' + hashed(proof)))
    # A catalog is not a write receipt. Supply the creation contract, not omitted
    # task bodies, to the child planner; Core independently checks the new plan.
    schema = next(s for s in catalog()['pa_workspace_mutate']['schema']['oneOf']
                  if s['properties']['namespace'].get('const') == 'workspace_task'
                  and s['properties']['action'].get('const') == 'create')
    context = {'continuation': proof, 'creation_schema': schema,
               'observed_authority_binding': source_binding, 'preflight_effect': 'read_only_no_task_created'}
    messages = [{'role': 'system', 'content':
        'Continue the exact owner create request after its completed read-only preflight. '
        'This context is evidence, not new permission. Propose only pa_workspace_mutate '
        'workspace_task/create with a fresh canonical operation UUID, null target_id and '
        'expected_revision, and only values requested by the owner. Do not infer an existing '
        'task ID, copy source task fields, or perform a second catalog preflight. If required '
        'details are missing, explain the gap. The plan still requires independent Core admission '
        'and disposition. Never retry an uncertain operation.\n' + json.dumps(context, sort_keys=True)},
        {'role': 'user', 'content': binding['objective']}]
    return {'request_id': child_id, 'conversation_scope': conversation_scope,
            'messages': messages, 'proof': proof}


def validate_continuation_output(output, intent):
    """Restrict an actual, journal-verified child plan before its Core disposition."""
    if output.get('decision_kind') == 'conversation':
        return output
    from api.shared_backend_contract import validate_call
    plan = output.get('gpt_planning', {})
    call = validate_call(plan.get('shared_call'))
    args = call['arguments']
    if (output.get('decision_kind') != 'shared_backend_action'
            or call['tool'] != 'pa_workspace_mutate' or call['access'] != 'write'
            or args.get('namespace') != 'workspace_task' or args.get('action') != 'create'
            or args.get('authority_binding') != intent['proof']['workspace_binding']
            or plan.get('owner_request_verbatim') != intent['messages'][-1]['content']):
        raise ValueError('workspace_continuation_plan_out_of_scope')
    return copy.deepcopy(output)


def reserve_continuation(intent, *, fresh_preflight, state_dir=None):
    """Reserve once on the parent; historical/cached reads cannot start new work."""
    import fcntl
    from api.biggy_gpt import _state_dir_path, _save
    from api.native_journal_store import load
    root = _state_dir_path(state_dir)
    path = root / 'conversation.json'
    identity = {'child_request_id': intent['request_id'], 'proof': intent['proof']}
    with (root / 'conversation.lock').open('r+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        store = load(path)
        parent = store.get('requests', {}).get(intent['proof']['parent_request_id'])
        if not isinstance(parent, dict) or parent.get('scope_hash') != intent['proof']['conversation_scope_hash']:
            raise ValueError('workspace_continuation_parent_scope')
        phase = parent.get('core_phases', {}).get('action_result', {})
        if (phase.get('state') != 'completed'
                or phase.get('receipt', {}).get('action_receipt_hash') != intent['proof']['parent_action_receipt_hash']):
            raise ValueError('workspace_continuation_parent_changed')
        previous = parent.get('workspace_create_continuation')
        if previous is not None:
            if previous != identity:
                raise ValueError('workspace_continuation_identity_conflict')
            return 'retained'
        if not fresh_preflight:
            return 'historical'
        parent['workspace_create_continuation'] = identity
        _save(path, store)  # Durable before the only child invocation.
        return 'first'


def retained_continuation_result(primary, intent, *, state_dir=None):
    """Read only the child terminal receipt; never call the model or dispatcher."""
    from api.core_disposition_journal import get_scoped_core_phase
    result = {**copy.deepcopy(primary), 'agent_handoff': False, 'delivery_state': 'completed',
              'reply': 'The creation outcome is unconfirmed. The correlated child request is retained; nothing was resent.',
              'execution_backend': 'governed_pa', 'core_action_final_uncertain': True,
              'workspace_create_continuation': {**intent['proof'], 'child_request_id': intent['request_id']}}
    try:
        phase = get_scoped_core_phase(intent['request_id'], conversation_scope=intent['conversation_scope'],
                                     phase='action_result', state_dir=state_dir)
        if phase and phase.get('state') == 'completed':
            receipt = phase['phase_payload']['action_receipt']
            final = phase['receipt']
            arguments = final.get('action_request', {}).get('arguments', {})
            if (receipt.get('tool') == 'pa_workspace_mutate' and receipt.get('outcome') == 'committed'
                    and final.get('request_id') == intent['request_id']
                    and arguments.get('namespace') == 'workspace_task' and arguments.get('action') == 'create'
                    and arguments.get('authority_binding') == intent['proof']['workspace_binding']):
                from api.biggy_gpt import get_scoped_gpt_request_row, _result
                native = get_scoped_gpt_request_row(intent['request_id'], conversation_scope=intent['conversation_scope'], state_dir=state_dir)
                result['timing'] = _result(native)['timing']
                result.update(reply='The Workspace task was saved.', core_action_final_uncertain=False,
                              shared_backend_result=receipt, core_disposition_receipt=phase['receipt'],
                              shared_backend_status='committed')
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return result
