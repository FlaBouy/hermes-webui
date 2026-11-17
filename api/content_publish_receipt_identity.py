"""Trusted pre-Post evidence and same-attempt result-only continuity.

No browser, network, store access or permission issuance. Capture is called only
after the existing live final-check guard; Jobs persists it with the Post fence.
"""
import hashlib
import json
import math


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def capture(execution, *, session, page_token, identity, target, now, fresh_guard):
    check = execution.get('check', {})
    required = [execution.get('id'), execution.get('dispatch_id'), execution.get('execution_id'),
                execution.get('package', {}).get('package_sha256'), session, page_token]
    observed = check.get('observed_at')
    if (fresh_guard is not True or not all(isinstance(v, str) and v for v in required)
            or type(observed) not in (int, float) or not math.isfinite(observed)
            or not 0 <= now - observed <= 60 or check.get('session_binding') != session
            or check.get('read_only') is not True
            or check.get('authenticated_account_id') != target['account_id']
            or check.get('group_url') != target['group_url']
            or check.get('category_id') != target['category_id']
            or not check.get('evidence_reference') or check.get('account_identity') != identity
            or identity.get('kind') not in {'avatar', 'qualified_profile_link'}
            or not isinstance(identity.get('sha256'), str) or len(identity['sha256']) != 64
            or any(c not in '0123456789abcdef' for c in identity['sha256'])):
        raise ValueError('Fresh exact pre-Post account witness required')
    value = {'scope': 'existing_attempt_result_read_only', 'attempt_id': execution['id'],
             'dispatch_id': execution['dispatch_id'], 'execution_id': execution['execution_id'],
             'package_sha256': execution['package']['package_sha256'], 'session_binding': session,
             'page_token': page_token, 'target': dict(target), 'identity': dict(identity),
             'verified_at': observed, 'evidence_reference': check['evidence_reference']}
    return {**value, 'sha256': digest(value)}


def valid_at_fence(execution, witness, target, now):
    if not isinstance(witness, dict): return False
    try:
        expected = capture(execution, session=execution['check']['session_binding'],
            page_token=witness['page_token'], identity=execution['check']['account_identity'],
            target=target, now=now, fresh_guard=True)
        return witness == expected
    except (KeyError, TypeError, ValueError):
        return False


def result_read_allowed(value, *, session, page_token, identity, target,
                        readonly_grant_valid, operation='reconcile_readonly'):
    witness = value.get('submission_witness')
    fenced = value.get('post_fenced_at')
    if (operation != 'reconcile_readonly' or readonly_grant_valid is not True
            or value.get('state') not in {'post_intent', 'unknown', 'published'}
            or type(fenced) not in (int, float) or not math.isfinite(fenced)
            or not isinstance(witness, dict)):
        return False
    # Check capture against the original fence time, never rewrite its age or
    # borrow that historical evidence for another interactive action.
    return (valid_at_fence(value, witness, target, fenced)
            and witness['session_binding'] == session
            and witness['page_token'] == page_token
            and witness['identity'] == identity
            and value.get('approval', {}).get('session_binding') == session)
