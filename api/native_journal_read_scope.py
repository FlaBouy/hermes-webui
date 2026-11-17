"""Request-lifetime read projections; every use revalidates the locked disk inode.

Call read_scoped_journal only while holding the existing conversation.lock.
No writer uses this cache. It neither grants authority nor changes journal schema.
Returned trees are independent copies; no cached object escapes to a caller.
"""
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
import copy
import hashlib
import json
import os
import stat
from api.native_journal_store import active as journal_active, load as load_journal

_CURRENT = ContextVar('native_journal_read_projection', default=None)
_MAX_CACHE_BYTES = 64 * 1024 * 1024


def journal_read_scope(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        scope = kwargs.get('conversation_scope')
        if not isinstance(scope, str) or not scope.startswith('biggy:'):
            return function(*args, **kwargs)
        current = _CURRENT.get()
        if current is not None and current['scope'] == scope:
            return function(*args, **kwargs)
        token = _CURRENT.set({'scope': scope, 'path': None, 'fingerprint': None, 'projection': None})
        try:
            return function(*args, **kwargs)
        finally:
            _CURRENT.reset(token)
    return wrapped


def _fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_uid, info.st_mode, info.st_nlink)


def _read_document(fd):
    # dup keeps ownership of the original fd with the caller for final fstat.
    with os.fdopen(os.dup(fd), 'r', encoding='utf-8') as stream:
        return json.load(stream)


def read_scoped_journal(path, conversation_scope):
    """Fresh locked read, or same-inode snapshot projected to this exact scope."""
    if journal_active(path):
        return load_journal(path, conversation_scope)
    current = _CURRENT.get()
    if current is None or current['scope'] != conversation_scope:
        return json.loads(Path(path).read_text())
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError('native_journal_read_path_alias')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError('native_journal_read_file_identity')
        fingerprint = _fingerprint(info)
        if current['path'] == str(path) and current['fingerprint'] == fingerprint:
            projection = current['projection']
        else:
            store = _read_document(fd)
            if (not isinstance(store, dict) or not isinstance(store.get('requests'), dict)
                    or not isinstance(store.get('admissions', {}), dict)):
                raise ValueError('native_journal_read_shape')
            scope_hash = hashlib.sha256(conversation_scope.encode()).hexdigest()
            requests = {key: value for key, value in store['requests'].items()
                        if isinstance(value, dict) and value.get('scope_hash') == scope_hash}
            projection = copy.deepcopy({'receiver': store.get('receiver'), 'requests': requests,
                'admissions': {key: value for key, value in store.get('admissions', {}).items() if key in requests}})
        if _fingerprint(os.fstat(fd)) != fingerprint or _fingerprint(path.lstat()) != fingerprint:
            raise ValueError('native_journal_changed_during_read')
        if info.st_size <= _MAX_CACHE_BYTES:
            current.update(path=str(path), fingerprint=fingerprint, projection=projection)
        else:
            current.update(path=None, fingerprint=None, projection=None)
        return copy.deepcopy(projection)
    finally:
        os.close(fd)
