"""Tell a dead voice owner from a live one, so a turn orphaned by a server death does not lock voice for good.

The shared audio journal has one slot (shared_turn) naming the server instance that owns the current voice turn.
Only that instance can release it. If the server is killed or restarted in the middle of a turn, nothing is left
to release the slot and every later claim (pedal, PTT, browser voice) is refused until someone edits the journal
by hand. That happened on 2026-11-12 at 09:27.

Each server instance therefore holds an exclusive lock on its own small file beside the journal for as long as the
process lives. The operating system drops that lock when the process ends, however it ends. A slot whose owner
registered such a file and no longer holds the lock belongs to a process that is gone, and may be released, provided
no audio operation is active and no output is unsettled. An owner that never registered (older code, the pedal's and
sidecar's own legacy claims) is left alone: unknown is not treated as dead.
"""
from __future__ import annotations

import fcntl
import logging
import os
import re
import stat
from pathlib import Path

_HELD: dict[str, int] = {}
_LOG = logging.getLogger('biggy.voice.liveness')
_INSTANCE = re.compile(r'[a-f0-9]{32}\Z')
_SERVER_TRANSPORTS = ('browser', 'physical_pedal')


def _directory(journal_path) -> Path:
    return Path(journal_path).parent / 'owner-alive'


def hold(journal_path, instance) -> bool:
    """Register this process as a live owner. The lock is kept until the process ends."""
    if not isinstance(instance, str) or not _INSTANCE.match(instance):
        return False
    if instance in _HELD:
        return True
    directory = _directory(journal_path)
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return False
    fd = os.open(directory / (instance + '.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _HELD[instance] = fd
    return True


def owner_ended(journal_path, instance) -> bool:
    """True only when that instance registered here and its process no longer holds its lock."""
    if not isinstance(instance, str) or not _INSTANCE.match(instance) or instance in _HELD:
        return False
    try:
        fd = os.open(_directory(journal_path) / (instance + '.lock'), os.O_RDWR | os.O_NOFOLLOW)
    except OSError:
        return False                      # never registered: unknown, not dead
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False                  # still held: the owner is alive
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    finally:
        os.close(fd)


def release_orphaned_turn(owner) -> bool:
    """Release the shared voice slot if, and only if, its owner is a server instance whose process has ended.

    Returns True when a slot was released. Never raises: on any doubt the slot stays held.
    """
    store = getattr(getattr(owner, 'managed_audio', None), 'store', None)
    if getattr(store, 'schema', 2) != 4 or not hasattr(store, 'path'):
        return False
    mine = getattr(owner, 'shared_owner_instance', None)
    try:
        with store.transaction():
            current = store.shared_turn()
            if not current:
                return False
            identity = current['identity']
            other = identity.get('owner_instance')
            if (identity.get('transport') not in _SERVER_TRANSPORTS or other == mine
                    or not owner_ended(store.path, other)):
                return False
            if store.read().get('active') is not None or store.has_unsettled_output():
                return False              # real audio obligations keep their own recovery path
            store._db().execute('DELETE FROM shared_turn WHERE id=1')
    except Exception:
        return False
    _LOG.warning('released a voice turn orphaned by an ended server instance=%s transport=%s session=%s',
                 str(other)[:8], identity.get('transport'), identity.get('session_id'))
    return True


def sweep(journal_path, keep=()) -> int:
    """Remove the lock files of instances that have ended and own nothing. Returns how many were removed."""
    removed = 0
    try:
        names = [p for p in _directory(journal_path).iterdir() if p.suffix == '.lock']
    except OSError:
        return 0
    for path in names:
        instance = path.stem
        if instance in keep or instance in _HELD or not owner_ended(journal_path, instance):
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def start(owner) -> None:
    """Called once when the server's voice owner is created."""
    store = getattr(getattr(owner, 'managed_audio', None), 'store', None)
    if getattr(owner, '_shared_audio_startup_state', None) != 'ready' or not hasattr(store, 'path'):
        return
    if not hold(store.path, getattr(owner, 'shared_owner_instance', None)):
        _LOG.warning('voice owner liveness could not be registered; an interrupted turn will need manual recovery')
        return
    release_orphaned_turn(owner)
    keep = set()
    try:
        with store.transaction():
            current = store.shared_turn()
            if current:
                keep.add(current['identity'].get('owner_instance'))
    except Exception:
        return
    sweep(store.path, keep)
