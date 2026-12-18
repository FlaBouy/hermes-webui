"""VULCAN Lockout (Rick 2026-12-15 04:43, 04:53).

Rick's own enable/disable for VULCAN's machine controls, on top of commissioning (HEPH_ENDER_CONTROLS). Commissioning
is a one-time sign-off, redone whenever the machine controls change; Lockout is the everyday switch. Machine controls
run only when commissioned AND Lockout is off.

  Lock out   no PIN needed (anyone may make VULCAN safer)
  Enable     Rick's PIN, which he sets himself on Smedley:  /Users/rick/bin/vulcan-lockout-pin
             (the PIN is never stored, only a scrypt hash in an owner-only file)

Fails closed: a missing, unreadable or loosened state file means locked out. Five wrong PINs block Enable for 15
minutes (kept on disk, so a GUI restart does not reset it). While locked out, a running print can still be paused or
cancelled; it cannot be resumed and nothing new can start.
"""
import hashlib
import hmac
import json
import os
import stat
import threading
import time

DIR = os.path.expanduser('~/.config/biggy')
STATE_FILE = os.path.join(DIR, 'vulcan-lockout.json')
PIN_FILE = os.path.join(DIR, 'vulcan-lockout.pin')
MAX_TRIES = 5
BLOCK_S = 15 * 60
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}
_LOCK = threading.Lock()


def _read_private(path, limit=4096):
    """JSON from an owner-only regular file, or None (missing, loosened, malformed)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            return None
        raw = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    if len(raw) > limit:
        return None
    try:
        v = json.loads(raw.decode('utf-8'))
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _write_private(path, data):
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, json.dumps(data).encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _state():
    s = _read_private(STATE_FILE)
    ok = (s is not None and s.get('engaged') in (True, False) and type(s.get('fails')) is int and s['fails'] >= 0
          and type(s.get('blockedUntil')) in (int, float))
    if not ok:                           # missing, loosened or incomplete: locked out (review 79)
        fails = s.get('fails') if s is not None and type(s.get('fails')) is int and s['fails'] >= 0 else 0
        until = s.get('blockedUntil') if s is not None and type(s.get('blockedUntil')) in (int, float) else 0
        return {'engaged': True, 'fails': fails, 'blockedUntil': until, 'readable': s is not None}
    if s['engaged'] is False and (s['fails'] != 0 or s['blockedUntil'] != 0):   # review 86/87: enabled means fails 0, no block
        # review 83: enabled while blocked cannot happen through set_engaged: an inconsistent record is locked out
        return {'engaged': True, 'fails': s['fails'], 'blockedUntil': s['blockedUntil'], 'at': s.get('at'), 'readable': True}
    return {'engaged': s['engaged'], 'fails': s['fails'], 'blockedUntil': s['blockedUntil'], 'at': s.get('at'), 'readable': True}


def engaged():
    """True unless Rick has enabled VULCAN with his PIN (fails closed)."""
    return _state()['engaged'] is not False


def pin_set():
    p = _read_private(PIN_FILE)
    return bool(p and isinstance(p.get('salt'), str) and isinstance(p.get('hash'), str))


def make_pin_record(pin):
    salt = os.urandom(16)
    h = hashlib.scrypt(pin.encode(), salt=salt, dklen=32, **SCRYPT)
    return {'v': 1, 'salt': salt.hex(), 'hash': h.hex(), **SCRYPT}


def check_pin(pin):
    p = _read_private(PIN_FILE)
    if not p or not isinstance(pin, str) or not 4 <= len(pin) <= 32:
        return False
    try:
        h = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(p['salt']), dklen=32,
                           n=int(p['n']), r=int(p['r']), p=int(p['p']))
        return hmac.compare_digest(h.hex(), p['hash'])
    except (KeyError, ValueError, TypeError):
        return False


def view():
    s = _state()
    left = max(0, int(s['blockedUntil'] - time.time())) if s['fails'] >= MAX_TRIES else 0
    return {'engaged': s['engaged'] is not False, 'pinSet': pin_set(), 'blockedFor': left, 'at': s.get('at')}


def set_engaged(on, pin=None, arrived=None):
    """Lock out (no PIN) or enable (PIN). Returns (status, payload). arrived: when an Enable request arrived; one
    older than the latest Lockout is refused (review 94: a queued Enable never undoes a newer Lockout)."""
    with _LOCK:
        s = _state()
        now = time.time()
        if not on and arrived is not None and s['engaged'] is not False and (s.get('at') or 0) > arrived:
            return 409, {'error': 'VULCAN was locked out after this request. Enter the PIN again.'}
        if on:
            _write_private(STATE_FILE, {'engaged': True, 'fails': s['fails'], 'blockedUntil': s['blockedUntil'], 'at': now})
            return 200, {'accepted': True, 'lockout': view()}
        if not pin_set():
            return 409, {'error': 'No Lockout PIN yet. Set it on Smedley first.'}
        if s['fails'] >= MAX_TRIES and now < s['blockedUntil']:
            return 429, {'error': 'Too many wrong PINs. Try again in %d min.' % (1 + int(s['blockedUntil'] - now) // 60)}
        fails = 0 if s['fails'] >= MAX_TRIES else s['fails']
        if not check_pin(pin):
            fails += 1
            _write_private(STATE_FILE, {'engaged': True, 'fails': fails,
                                        'blockedUntil': now + BLOCK_S if fails >= MAX_TRIES else 0, 'at': s.get('at') or now})
            return 403, {'error': 'Wrong PIN.' if fails < MAX_TRIES else 'Wrong PIN. Enable is blocked for 15 min.'}
        _write_private(STATE_FILE, {'engaged': False, 'fails': 0, 'blockedUntil': 0, 'at': now})
        return 200, {'accepted': True, 'lockout': view()}
