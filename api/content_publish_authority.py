"""Per-attempt consent issued only by the authenticated Content approve route.

Deployment readiness is not permission. This record authorizes one immutable
package in one existing dedicated session; it never edits browser hold files.
"""
import math
import time
import uuid
from api import content_poc as core
from api.content_publication import Publication

ACTIONS = ['open_composer', 'upload', 'fill', 'post']

def issue(item, operation, session_binding, browser_consent, hold, now=None):
    now = time.time() if now is None else now
    if str(uuid.UUID(operation)) != operation or browser_consent is not True:
        raise PermissionError('Approve this exact package and dedicated browser use')
    plan = item['plan']
    Publication.validate_target({k: plan['selection'][k] for k in Publication.TARGET})
    if not item.get('profile_binding') or not session_binding or not item.get('package_sha256'):
        raise core.Conflict('Exact profile, session and package are required')
    return {'purpose': 'external_publication', 'scope': 'owner_clicked_exact_package',
            'operation_id': operation, 'package_sha256': item['package_sha256'],
            'profile_binding': item['profile_binding'], 'session_binding': session_binding,
            'target': dict(Publication.TARGET), 'allowed_actions': list(ACTIONS),
            'browser_consent': True, 'browser_hold_sha256': core.digest(hold),
            'approved_at': now, 'expires_at': now + 900,
            'source_reference': 'authenticated-content-owner/publish/' + operation}

def valid(grant, item, operation, session_binding, hold, *, readonly=False, now=None):
    now = time.time() if now is None else now
    if not isinstance(grant, dict): return False
    approved, expiry = grant.get('approved_at'), grant.get('expires_at')
    if (type(approved) not in (int, float) or type(expiry) not in (int, float)
            or not math.isfinite(approved) or not math.isfinite(expiry)
            or not 0 < expiry - approved <= 900 or approved > now
            or not readonly and expiry <= now): return False
    return (grant.get('purpose') == 'external_publication'
            and grant.get('scope') == 'owner_clicked_exact_package'
            and grant.get('operation_id') == operation
            and grant.get('package_sha256') == item['package_sha256']
            and grant.get('profile_binding') == item['profile_binding']
            and grant.get('session_binding') == session_binding
            and grant.get('target') == Publication.TARGET
            and grant.get('allowed_actions') == ACTIONS
            and grant.get('browser_consent') is True
            and grant.get('browser_hold_sha256') == core.digest(hold)
            and grant.get('source_reference') == 'authenticated-content-owner/publish/' + operation)
