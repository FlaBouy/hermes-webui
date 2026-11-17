"""Scoped read outcomes; no dispatch, replay, native-history mutation or time-based failure."""
from __future__ import annotations
import hashlib
import fcntl
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from api.native_journal_store import snapshot


def _root(state_dir=None):
    if state_dir is None:
        from api.config import STATE_DIR
        state_dir = STATE_DIR / 'biggy-gpt'
    return Path(state_dir)


def _path(root, request_id):
    return root / 'read-outcomes' / (hashlib.sha256(request_id.encode()).hexdigest() + '.json')


def _validate_execution_evidence(request_id, scope, status, native, evidence):
    if status not in {'pending', 'completed'}:
        return
    required = {'request_id': request_id, 'scope_hash': hashlib.sha256(scope.encode()).hexdigest(),
                'native_thread_id': native.get('native_thread_id'), 'native_turn_id': native.get('native_turn_id')}
    expected_session = scope.partition(':')[2]
    if (not isinstance(evidence, dict) or any(not v or evidence.get(k) != v for k, v in required.items())
            or not expected_session or evidence.get('session_id') != expected_session
            or not evidence.get('correlation_id') or not evidence.get('core_execution_id')):
        raise ValueError('Accepted Core execution and exact native/session correlation required')
    if status == 'completed' and (evidence.get('terminal_node') != 'Return PA Response'
                                  or not evidence.get('response_status')
                                  or str(evidence['response_status']).upper() in {'PENDING', 'RUNNING', 'ACCEPTED'}):
        raise ValueError('Designated Core terminal result required')


def _record_outcome(request_id, scope, status, *, evidence, state_dir=None):
    if status not in {'pending', 'failed', 'completed'} or not request_id or not scope or not evidence:
        raise ValueError('Exact identity, outcome and evidence required')
    root = _root(state_dir)
    native = snapshot(root / 'conversation.json',request_ids=[request_id]).get('requests', {}).get(request_id, {})
    scope_hash = hashlib.sha256(scope.encode()).hexdigest()
    if native.get('scope_hash') != scope_hash or not native.get('input_hash'):
        raise ValueError('Native request scope mismatch')
    _validate_execution_evidence(request_id, scope, status, native, evidence)
    dest = _path(root, request_id)
    if dest.exists():
        old = json.loads(dest.read_text())
        if old.get('status') in {'pending', 'completed'} and status in {'pending', 'completed'}:
            for key in ('session_id', 'correlation_id', 'core_execution_id', 'native_thread_id', 'native_turn_id'):
                if (old.get('evidence') or {}).get(key) != evidence.get(key):
                    raise ValueError('Accepted read execution identity is immutable')
        if old.get('status') == 'completed':
            if status == 'completed' and old.get('evidence') != evidence:
                raise ValueError('Completed read evidence is immutable')
            return old  # A late failure cannot downgrade a confirmed completion.
        if old.get('status') == 'failed' and status == 'pending':
            return old
    row = dict(request_id=request_id, scope_hash=scope_hash, input_hash=native['input_hash'],
               status=status, observed_at=datetime.now(timezone.utc).isoformat(), evidence=evidence,
               replayed=False, final_answer_recorded=False)
    dest.parent.mkdir(mode=0o700, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.', dir=dest.parent)
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(row, out); out.flush(); os.fsync(out.fileno())
        os.chmod(name, 0o600)
        os.replace(name, dest)
    finally:
        if os.path.exists(name): os.unlink(name)
    return row


def scoped_outcome(request_id, scope, native, *, state_dir=None):
    try:
        row = json.loads(_path(_root(state_dir), request_id).read_text())
    except (OSError, ValueError, TypeError):
        return None
    expected = hashlib.sha256(scope.encode()).hexdigest()
    if (row.get('request_id') != request_id or row.get('scope_hash') != expected
            or native.get('scope_hash') != expected or row.get('input_hash') != native.get('input_hash')
            or row.get('status') not in {'pending', 'failed', 'completed'} or not row.get('evidence')):
        return None
    try:
        _validate_execution_evidence(request_id, scope, row['status'], native, row['evidence'])
    except (ValueError, TypeError):
        return None
    return row


def record_outcome(request_id, scope, status, *, evidence, state_dir=None):
    root = _root(state_dir)
    directory = root / 'read-outcomes'
    directory.mkdir(mode=0o700, exist_ok=True)
    with (directory / '.lock').open('a') as lock:
        os.chmod(directory / '.lock', 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _record_outcome(request_id, scope, status, evidence=evidence, state_dir=root)


def restore_outcome_if_current(request_id, scope, expected, previous_bytes, *, state_dir=None):
    """Rollback only our exact version under the writer lock; keep concurrent outcomes."""
    root = _root(state_dir)
    directory = root / 'read-outcomes'
    directory.mkdir(mode=0o700, exist_ok=True)
    with (directory / '.lock').open('a') as lock:
        os.chmod(directory / '.lock', 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        dest = _path(root, request_id)
        try:
            current = json.loads(dest.read_text())
            native = snapshot(root / 'conversation.json',request_ids=[request_id]).get('requests', {}).get(request_id, {})
        except (OSError, ValueError, TypeError):
            return False
        scope_hash = hashlib.sha256(scope.encode()).hexdigest()
        if (current != expected or expected.get('request_id') != request_id
                or expected.get('scope_hash') != scope_hash or native.get('scope_hash') != scope_hash
                or expected.get('input_hash') != native.get('input_hash')):
            return False
        if previous_bytes is None:
            dest.unlink()
            return True
        previous = json.loads(previous_bytes)
        if (previous.get('request_id') != request_id or previous.get('scope_hash') != scope_hash
                or previous.get('input_hash') != expected.get('input_hash')):
            raise ValueError('Rollback preimage identity mismatch')
        fd, name = tempfile.mkstemp(prefix='.', dir=directory)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(previous_bytes); out.flush(); os.fsync(out.fileno())
            os.chmod(name, 0o600)
            os.replace(name, dest)
        finally:
            if os.path.exists(name): os.unlink(name)
        return True
