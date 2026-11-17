"""Local writer identity; an unknown/remote process is never declared dead."""
import os
import socket
import subprocess
import sys
import re
from functools import lru_cache


def _boot_key(value):
    """Compare kernel identities, never locale/timezone-dependent display text."""
    value = str(value or '')
    match = re.search(r'\bsec\s*=\s*(\d+)\s*,\s*usec\s*=\s*(\d+)', value)
    if match:
        return ('darwin', int(match[1]), int(match[2]))
    match = re.fullmatch(r'darwin:(\d+):(\d+)', value)
    if match:
        return ('darwin', int(match[1]), int(match[2]))
    if value.startswith('darwin-session:'):
        session = value.removeprefix('darwin-session:')
        if re.fullmatch(r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}', session):
            return ('darwin-session', session.lower())
    if re.fullmatch(r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}', value):
        return ('linux', value.lower())
    return None


@lru_cache(maxsize=1)
def boot_identity():
    try:
        if sys.platform.startswith('linux'):
            from pathlib import Path
            return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        # kern.boottime is a wall-clock projection: clock corrections can
        # change its microseconds without a reboot. Use the kernel session ID.
        value = subprocess.check_output(['sysctl','-n','kern.bootsessionuuid'], text=True, stderr=subprocess.DEVNULL).strip()
        key = _boot_key('darwin-session:' + value)
        return ':'.join(key) if key else None
    except (OSError, subprocess.CalledProcessError):
        return None


def process_start(pid):
    try:
        if sys.platform.startswith('linux'):
            # field 22, after the parenthesized process name (which may contain spaces).
            from pathlib import Path
            return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
        value = subprocess.check_output(['ps', '-p', str(int(pid)), '-o', 'lstart='], text=True, stderr=subprocess.DEVNULL, env={**os.environ, 'TZ': 'UTC', 'LC_ALL': 'C'}).strip()
        return 'utc:' + value if value else None
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None


def identity():
    return {'host': socket.gethostname(), 'pid': os.getpid(), 'start': process_start(os.getpid()), 'boot':boot_identity()}


def demonstrably_dead(owner):
    if owner.get('host') != socket.gethostname() or not owner.get('start'):
        return False
    previous_boot, current_boot = _boot_key(owner.get('boot')), _boot_key(boot_identity())
    if (previous_boot and current_boot and previous_boot[0] == current_boot[0]
            and previous_boot[0] in {'linux', 'darwin-session'} and previous_boot != current_boot):
        return True
    try:
        os.kill(int(owner['pid']), 0)
    except ProcessLookupError:
        return True
    except (OSError, ValueError, KeyError):
        return False
    actual = process_start(owner['pid'])
    if actual is None:
        return False
    if not sys.platform.startswith('linux') and not (str(owner['start']).startswith('utc:') and actual.startswith('utc:')):
        # Legacy ps lstart values have no timezone. A different display is not
        # proof of PID reuse; the existing lease still expires a dead writer.
        return False
    return actual != owner['start']
