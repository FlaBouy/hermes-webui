"""Read-only native scope preflight. Never creates journals or returns payloads."""
import fcntl
import hashlib
import json
from pathlib import Path


def scope_readiness(conversation_scope, request_id, *, state_dir):
    if (not isinstance(conversation_scope, str) or not conversation_scope.startswith('biggy:')
            or not 0 < len(conversation_scope[6:]) <= 128
            or not isinstance(request_id, str) or not 0 < len(request_id) <= 200):
        raise ValueError('native_readiness_scope_invalid')
    scope = hashlib.sha256(conversation_scope.encode()).hexdigest()
    result = {'scope_hash': scope, 'request_id': request_id, 'clean': False,
              'reason': 'journal_unavailable', 'request_absent': False}
    root = Path(state_dir)
    path, lock = root/'conversation.json', root/'conversation.lock'
    if any(p.is_symlink() for p in (path, lock, *path.parents)):
        return result
    try:
        with lock.open('rb') as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            if path.stat().st_size > 64*1024*1024:
                return result
            with path.open('rb') as source:
                store = json.load(source)
        if not isinstance(store, dict) or any(not isinstance(store.get(k), dict) for k in ('requests','admissions','scopes')):
            return result
        from api.biggy_gpt import _validate_journal_ownership
        _validate_journal_ownership(store)
        rows, admissions = store['requests'], store['admissions']
        if any(not isinstance(v, dict) for v in admissions.values()):
            return result
        result['request_absent'] = request_id not in rows and request_id not in admissions
        if not result['request_absent']:
            result['reason'] = 'request_already_reserved'; return result
        scoped = [r for r in rows.values() if r.get('scope_hash') == scope]
        if any(r.get('state') == 'completed' and not r.get('history_acknowledged') for r in scoped):
            result['reason'] = 'history_reconciliation_required'; return result
        if any(r.get('state') not in {'completed','interrupted','failed'} for r in scoped):
            result['reason'] = 'scope_unresolved'; return result
        if any(a.get('scope_hash') == scope and (a.get('state') != 'rejected')
               and rid not in rows for rid,a in admissions.items()):
            result['reason'] = 'scope_unresolved'; return result
        binding = store['scopes'].get(scope)
        if binding is not None and binding.get('state') != 'ready':
            result['reason'] = 'scope_unresolved'; return result
        result.update(clean=True, reason='ready')
        return result
    except (OSError, ValueError, TypeError, KeyError):
        return result
