"""Immutable transport fences, not a task database or lifecycle authority.

A partial reservation remains consumed. Never delete/reuse a key after timeout,
crash, cancellation or unconfirmed publish. A retry means trace, never republish.
"""
import hashlib
import json
import os
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


class TransportJournal:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise ValueError('transport_journal_symlink')

    def _path(self, key, suffix):
        return self.root / (hashlib.sha256(key.encode()).hexdigest() + suffix)

    def _create(self, path, value):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
        try:
            fd = os.open(path, flags, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, 'wb') as stream:
            stream.write(canonical(value)); stream.flush(); os.fsync(stream.fileno())
        # Directory fsync is supported on Unix; Windows retains the exclusive
        # file fence. Storage loss is never permission to replay from this SDK.
        if os.name != 'nt':
            directory = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return True

    def reserve(self, key, intent):
        return self._create(self._path(key, '.intent.json'), intent)

    def finish(self, key, outcome):
        return self._create(self._path(key, '.outcome.json'), outcome)

    def read(self, key):
        out = {}
        for name, suffix in [('intent', '.intent.json'), ('outcome', '.outcome.json')]:
            path = self._path(key, suffix)
            if path.exists() or path.is_symlink():
                try:
                    if path.is_symlink() or path.stat().st_size > 32768:
                        raise ValueError('invalid_transport_record')
                    value = json.loads(path.read_text())
                    if not isinstance(value,dict):
                        raise ValueError('invalid_transport_record')
                    out[name] = value
                except (OSError, ValueError):
                    out[name] = {'state': 'unknown', 'reason': 'unreadable_consumed_fence'}
        return out
