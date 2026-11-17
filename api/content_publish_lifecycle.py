"""Process ownership for a deferred-browser publisher service.

Only the service process and private IPC are supervised. This module cannot open
Chrome, grant browser authority, issue publication grants or replay work.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import socket
import stat
import uuid


def private(path, mode, regular=False):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != mode
            or regular and not stat.S_ISREG(info.st_mode)):
        raise RuntimeError('Publisher lifecycle path ownership or type differs')
    return info


@contextmanager
def service_slot(runtime):
    runtime = Path(runtime)
    private(runtime, 0o700)
    lock = runtime / 'service-owner.lock'
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        private(lock, 0o600, regular=True)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        control = runtime / 'control.sock'
        observed = None
        if control.exists() or control.is_symlink():
            observed = private(control, 0o600)
            if not stat.S_ISSOCK(observed.st_mode):
                raise RuntimeError('Publisher control path is not a socket')
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
                channel.settimeout(2)
                try:
                    channel.connect(str(control))
                except ConnectionRefusedError:
                    pass
                else:
                    raise RuntimeError('Existing publisher listener preserved')
        ready = runtime / 'ready.json'
        old_metadata = None
        if ready.exists() or ready.is_symlink():
            info = private(ready, 0o600, regular=True)
            if info.st_size > 8192:
                raise RuntimeError('Publisher metadata exceeds bound')
            old_metadata = ready.read_bytes()
            record = json.loads(old_metadata)
            pid = record.get('pid')
            if type(pid) is not int or pid < 1:
                raise RuntimeError('Publisher process identity needs review')
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError('Existing publisher process preserved')
        if observed is not None and old_metadata is None:
            raise RuntimeError('Stale socket without process identity needs review')
        if old_metadata is not None:
            tag = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex
            backup = runtime / ('service-recovery-' + tag)
            backup.mkdir(mode=0o700)
            target = backup / 'ready.json'
            target.write_bytes(old_metadata)
            target.chmod(0o600)
            if observed is not None:
                current = private(control, 0o600)
                if (current.st_dev, current.st_ino) != (observed.st_dev, observed.st_ino):
                    raise RuntimeError('Publisher socket changed during reconciliation')
                control.rename(backup / 'control.sock.stale')
        yield
    finally:
        os.close(descriptor)
