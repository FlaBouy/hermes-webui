"""Durable admission hold for native OpenCode work."""
from __future__ import annotations
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from contextlib import contextmanager

_LIVE = set()
_LIVE_LOCK = threading.Lock()


def _directory(profile):
    from api.profiles import _resolve_profile_home_for_name
    path = _resolve_profile_home_for_name(profile or 'default') / 'webui' / 'opencode-recovery'
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


@contextmanager
def _locked(profile, session_id):
    if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
        raise ValueError('A bounded conversation identity is required')
    root = _directory(profile)
    # Hold the legacy lock only while choosing the directory. A legacy record
    # uses that lock throughout so older code cannot race its reconciliation.
    with open(root / 'lock', 'a+') as legacy_lock:
        fcntl.flock(legacy_lock, fcntl.LOCK_EX)
        try:
            legacy = _read(root)
            if legacy and not legacy.get('session_id'):
                raise ValueError('Unscoped legacy hold requires reconciliation')
            if legacy and legacy['session_id'] == session_id:
                yield root
                return
            key = hashlib.sha256(session_id.encode()).hexdigest()
            parent = root / 'sessions'
            if parent.is_symlink(): raise ValueError('Invalid recovery directory')
            parent.mkdir(mode=0o700, exist_ok=True)
            directory = parent / key
            if directory.is_symlink(): raise ValueError('Invalid recovery directory')
            directory.mkdir(mode=0o700, exist_ok=True)
        finally:
            fcntl.flock(legacy_lock, fcntl.LOCK_UN)
    # Native verification may be slow; it must not block other conversations.
    with open(directory / 'lock', 'a+') as session_lock:
        fcntl.flock(session_lock, fcntl.LOCK_EX)
        try:
            yield directory
        finally:
            fcntl.flock(session_lock, fcntl.LOCK_UN)


def _read(directory):
    path = directory / 'active.json'
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not data.get('stream_id'):
        raise ValueError('Invalid OpenCode recovery record')
    return data


def _write(directory, name, record):
    fd, tmp = tempfile.mkstemp(prefix='.recovery-', dir=directory)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(record, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, directory / name)
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def status(profile, session_id):
    with _locked(profile, session_id) as directory:
        row = _read(directory)
    if not row:
        return {'held': False}
    phase = row.get('phase', 'unknown') if _worker_live(row) else 'unresolved'
    return {'held': True, 'session_id': row.get('session_id'),
            'stream_id': row['stream_id'], 'request_id': row.get('request_id'), 'phase': phase}


def reserve(profile, session_id, stream_id, workspace, request_id=None):
    with _locked(profile, session_id) as directory:
        if _read(directory):
            return False
        _write(directory, 'active.json', {'stream_id': stream_id, 'session_id': session_id,
               'workspace': workspace, 'request_id': request_id, 'phase': 'starting', 'pid': os.getpid(), 'created_at': time.time()})
        with _LIVE_LOCK:
            _LIVE.add(stream_id)
        return True


def update(profile, stream_id, *, session_id, **fields):
    with _locked(profile, session_id) as directory:
        row = _read(directory)
        if not row or row['stream_id'] != stream_id:
            raise RuntimeError('OpenCode recovery reservation is missing')
        row.update(fields)
        _write(directory, 'active.json', row)


def worker_finished(stream_id):
    with _LIVE_LOCK:
        _LIVE.discard(stream_id)


def _worker_live(row):
    with _LIVE_LOCK:
        if row['stream_id'] in _LIVE:
            return True
    pid = row.get('pid')
    if not pid or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _snapshot(client, native_id, *, before=(), stop=False):
    """Inspect the parent and every descendant; fail closed on incomplete data."""
    pending = [native_id]
    seen = set()
    evidence = {}
    while pending:
        sid = pending.pop()
        if sid in seen or len(seen) >= 1000:
            raise RuntimeError('Invalid native session tree')
        seen.add(sid)
        children = client.request('GET', '/session/' + sid + '/children')
        if not isinstance(children, list):
            raise RuntimeError('Native children could not be verified')
        for child in children:
            if not isinstance(child, dict) or not child.get('id'):
                raise RuntimeError('Invalid native child session')
            pending.append(child['id'])
        if stop:
            client.request('POST', '/session/' + sid + '/abort')
        messages = client.request('GET', '/session/' + sid + '/message')
        if not isinstance(messages, list):
            raise RuntimeError('Native messages could not be verified')
        evidence[sid] = messages
    statuses = client.request('GET', '/session/status')
    if not isinstance(statuses, dict):
        raise RuntimeError('Native status could not be verified')
    busy = any((statuses.get(sid) or {}).get('type') not in (None, 'idle') for sid in seen)
    for messages in evidence.values():
        for message in messages:
            if not isinstance(message, dict) or not isinstance(message.get('parts'), list):
                raise RuntimeError('Invalid native message')
            for part in message['parts']:
                if part.get('type') == 'tool' and (part.get('state') or {}).get('status') not in ('completed', 'error'):
                    busy = True
    # A POST can fail after reaching the server but before returning. An absent
    # status is not enough: require the submitted turn and a terminal reply.
    fresh = [m for m in evidence[native_id] if m.get('info', {}).get('id') not in set(before)]
    submitted = next((m.get('info', {}).get('id') for m in fresh
                      if m.get('info', {}).get('role') == 'user'
                      and not any(p.get('type') == 'compaction' for p in m.get('parts', []))), None)
    replies = [m.get('info', {}) for m in fresh
               if m.get('info', {}).get('role') == 'assistant'
               and m.get('info', {}).get('parentID') == submitted
               and m.get('info', {}).get('agent') != 'compaction']
    has_terminal = bool(replies and (replies[-1].get('time') or {}).get('completed'))
    if not submitted or not has_terminal:
        busy = True
    return busy, evidence, statuses


def _settle_saved_request(profile, row):
    request_id = row.get('request_id')
    if request_id:
        from api.opencode_start_gate import store
        store(profile or 'default').settle(profile or 'default', request_id, row['stream_id'], True)


def finish(profile, stream_id, client, *, session_id):
    """Only release after terminal save and an authoritative native snapshot."""
    with _locked(profile, session_id) as directory:
        row = _read(directory)
        if not row or row['stream_id'] != stream_id:
            raise RuntimeError('OpenCode recovery reservation is missing')
        busy, evidence, statuses = _snapshot(client, row['native_id'], before=row.get('before', []))
        if busy:
            row['phase'] = 'unresolved'
            _write(directory, 'active.json', row)
            return False
        _write(directory, 'resolved-' + stream_id + '.json', {'record': row, 'messages': evidence, 'statuses': statuses, 'resolved_at': time.time()})
        _settle_saved_request(profile, row)
        (directory / 'active.json').unlink()
        return True


def _restore_history(row, evidence):
    """Attach recovered native output to the original GUI conversation once."""
    from api import config as config
    from api.models import get_session, _append_recovered_pending_turn, _message_matches_pending_checkpoint
    from api.helpers import _redact_text
    with config._get_session_agent_lock(row['session_id']):
        session = get_session(row['session_id'])
        if any(m.get('opencode_recovered_stream_id') == row['stream_id'] for m in session.messages):
            return
        pending = getattr(session, 'pending_user_message', None)
        active = getattr(session, 'active_stream_id', None)
        if pending:
            if active != row['stream_id']:
                raise RuntimeError('A different pending turn needs reconciliation')
            started = getattr(session, 'pending_started_at', None) or time.time()
            last = session.messages[-1] if session.messages else None
            if not _message_matches_pending_checkpoint(last, pending, started,
                    getattr(session, 'pending_user_source', None), getattr(session, 'pending_attachments', None)):
                _append_recovered_pending_turn(session, timestamp=started)
        sections = []
        before = set(row.get('before', []))
        parent_messages = evidence.get(row['native_id'], [])
        submitted = next((m.get('info', {}).get('id') for m in parent_messages
                          if m.get('info', {}).get('id') not in before
                          and m.get('info', {}).get('role') == 'user'
                          and not any(p.get('type') == 'compaction' for p in m.get('parts', []))), None)
        for sid, messages in evidence.items():
            for message in messages:
                info = message.get('info') or {}
                if info.get('role') != 'assistant' or (sid == row['native_id'] and info.get('id') in before):
                    continue
                if info.get('agent') == 'compaction' or info.get('mode') == 'compaction':
                    continue
                if sid == row['native_id'] and (not submitted or info.get('parentID') != submitted):
                    continue
                for part in message.get('parts', []):
                    if part.get('type') == 'text' and part.get('text'):
                        sections.append(part['text'])
                    elif part.get('type') == 'tool':
                        state = part.get('state') or {}
                        result = state.get('output') or state.get('error') or ''
                        sections.append('Tool ' + str(part.get('tool', 'unknown')) + ' (' + str(state.get('status', 'unknown')) + ')' + (':\n' + str(result)[:4000] if result else ''))
        content = 'Recovered OpenCode work after the connection was interrupted.'
        if sections:
            content += '\n\n' + '\n\n'.join(_redact_text(str(part)) for part in sections)
        else:
            content += ' Native history was preserved; no assistant text or tool output was returned.'
        session.messages.append({'role': 'assistant', 'content': content, 'timestamp': time.time(),
                                 'opencode_recovered_stream_id': row['stream_id']})
        if pending:
            session.active_stream_id = None
            session.pending_user_message = None
            session.pending_attachments = []
            session.pending_started_at = None
            session.pending_user_source = None
        session.save()


def reconcile(profile, *, session_id, stop=False):
    with _locked(profile, session_id) as directory:
        row = _read(directory)
        if not row:
            return {'held': False, 'message': 'No OpenCode work is held.'}
        if _worker_live(row):
            return {'held': True, 'message': 'The OpenCode turn is still connected. Use its normal Stop control first.'}
        native_id = row.get('native_id')
        if not native_id:
            _write(directory, 'resolved-' + row['stream_id'] + '.json', {'record': row, 'resolved_at': time.time(), 'reason': 'No native prompt was submitted'})
            _settle_saved_request(profile, row)
            (directory / 'active.json').unlink()
            return {'held': False, 'message': 'No native prompt was submitted. The hold is cleared.'}
        from api.opencode_transport import OpenCodeProcess
        client = OpenCodeProcess(workspace=row['workspace'], settings=row['settings'], profile_home=row['settings']['profile_home'])
        try:
            busy, evidence, statuses = _snapshot(client, native_id, before=row.get('before', []), stop=stop)
            if busy:
                row['phase'] = 'unresolved'
                _write(directory, 'active.json', row)
                return {'held': True, 'message': 'OpenCode work is still active or awaiting a tool. Check again after it settles.'}
            _write(directory, 'resolved-' + row['stream_id'] + '.json', {'record': row, 'messages': evidence, 'statuses': statuses, 'resolved_at': time.time()})
            _restore_history(row, evidence)
            _settle_saved_request(profile, row)
            (directory / 'active.json').unlink()
            message = ('Native work was stopped and verified. Reopen the original conversation to see the recovered result.'
                       if stop else 'Native work is settled. Reopen the original conversation to see the recovered result.')
            return {'held': False, 'message': message}
        finally:
            client.close()
