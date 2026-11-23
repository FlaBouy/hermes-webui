"""Phantom's fast screen reader: Biggy's client for the reader service in the Phantom phone app.

The phone app reads the active window from Android's accessibility cache and answers over an abstract
local socket that only the debugging link (adb) can reach. A read takes a few milliseconds instead of the
two seconds a `uiautomator dump` costs. No model is involved here and nothing is written to the phone.

The reader is switched on by adding Phantom's entry to the phone's accessibility list and switched off,
after a minute without use, by removing only that entry. Every other entry is left exactly as it was.
Callers treat any error from this module as "reader not available" and fall back to the adb dump.
"""
from __future__ import annotations

import json
import socket
import threading
import time

PACKAGE = 'local.biggy.phantom'
COMPONENT = PACKAGE + '/' + PACKAGE + '.PhantomReaderService'
SOCKET = 'phantom_reader'
IDLE_OFF_SECONDS = 60.0
RETRY_AFTER_SECONDS = 120.0
_KEY = 'enabled_accessibility_services'

_lock = threading.RLock()
_conn = {'device': '', 'port': 0, 'sock': None, 'file': None, 'last': 0.0, 'timer': None}
_down = {'device': '', 'until': 0.0, 'why': ''}


class ReaderUnavailable(RuntimeError):
    pass


def _phone():
    from api import pa_phone_device as phone
    return phone


def _run(device: str, *args: str, check: bool = True) -> str:
    return _phone().run(['-s', device, *args], check=check).strip()


def _services(device: str) -> list[str]:
    raw = _run(device, 'shell', 'settings', 'get', 'secure', _KEY)
    return [] if raw in ('', 'null') else [part for part in raw.split(':') if part]


def _mark_down(device: str, why: str) -> None:
    _down.update(device=device, until=time.time() + RETRY_AFTER_SECONDS, why=why)


def _drop_socket() -> None:
    for key in ('file', 'sock'):
        item = _conn[key]
        _conn[key] = None
        try:
            if item:
                item.close()
        except Exception:
            pass


def _exchange(request: dict, timeout: float) -> dict:
    _conn['sock'].settimeout(timeout)
    _conn['file'].write((json.dumps(request) + '\n').encode('utf-8'))
    _conn['file'].flush()
    line = _conn['file'].readline()
    if not line:
        raise ConnectionError('reader closed the connection')
    reply = json.loads(line)
    if not isinstance(reply, dict):
        raise ValueError('reader sent something that is not a reply')
    return reply


def _open(device: str) -> None:
    if _conn['sock'] and _conn['device'] == device:
        return
    if _down['device'] == device and time.time() < _down['until']:
        raise ReaderUnavailable(_down['why'])
    _release_locked()
    if not _run(device, 'shell', 'pm', 'path', PACKAGE, check=False):
        _mark_down(device, 'Phantom is not installed on the phone.')
        raise ReaderUnavailable(_down['why'])
    current = _services(device)
    if COMPONENT not in current:
        _run(device, 'shell', 'settings', 'put', 'secure', _KEY, ':'.join(current + [COMPONENT]))
        if COMPONENT not in _services(device):
            _mark_down(device, 'The phone ignored the setting that turns the Phantom reader on.')
            raise ReaderUnavailable(_down['why'])
    port = int(_run(device, 'forward', 'tcp:0', 'localabstract:' + SOCKET))
    _conn.update(device=device, port=port)
    deadline = time.time() + 4.0
    while time.time() < deadline:
        try:
            _conn['sock'] = socket.create_connection(('127.0.0.1', port), timeout=2)
            _conn['file'] = _conn['sock'].makefile('rwb')
            if _exchange({'op': 'ping'}, 2).get('ok') is True:
                return
        except Exception:
            pass
        _drop_socket()
        time.sleep(0.1)
    _release_locked()
    _mark_down(device, 'The Phantom reader did not answer.')
    raise ReaderUnavailable(_down['why'])


def _ask(device: str, request: dict, timeout: float = 5.0) -> dict:
    with _lock:
        _open(device)
        try:
            reply = _exchange(request, timeout)
        except Exception:
            _drop_socket()
            _open(device)            # one reconnect: the service may have been restarted by Android
            reply = _exchange(request, timeout)
        _conn['last'] = time.time()
        _arm_idle_timer()
        return reply


def nodes(device: str) -> list[dict]:
    """Rows in the same shape pa_phone_agent builds from a uiautomator dump."""
    reply = _ask(device, {'op': 'tree'})
    if reply.get('ok') is not True or not isinstance(reply.get('nodes'), list):
        raise ReaderUnavailable('The Phantom reader could not read the screen.')
    rows = []
    for item in reply['nodes']:
        if not isinstance(item, dict):
            continue
        password = item.get('password') is True
        try:
            x, y, area = int(item['x']), int(item['y']), int(item['area'])
        except (KeyError, TypeError, ValueError):
            continue
        if area <= 0:
            continue
        rows.append({'label': '' if password else str(item.get('label') or '')[:200],
                     'clickable': item.get('clickable') is True, 'password': password,
                     'focused': item.get('focused') is True, 'editable': item.get('editable') is True,
                     'x': x, 'y': y, 'area': area})
    return rows


def settle(device: str, quiet_ms: int = 250, timeout_ms: int = 1500, lead_ms: int = 150) -> bool:
    """Wait until the screen has stopped changing after an action. True if it went quiet in time."""
    with _lock:
        _open(device)                    # fail fast, before any waiting, when the reader is not there
    time.sleep(max(0, lead_ms) / 1000)   # the first change events take a moment to arrive
    reply = _ask(device, {'op': 'wait_idle', 'quiet_ms': int(quiet_ms), 'timeout_ms': int(timeout_ms)},
                 timeout=timeout_ms / 1000 + 3)
    if reply.get('ok') is not True:
        raise ReaderUnavailable('The Phantom reader could not watch the screen settle.')
    return reply.get('settled') is True


def status() -> dict:
    with _lock:
        return {'connected': bool(_conn['sock']), 'device': _conn['device'],
                'idle': round(time.time() - _conn['last'], 1) if _conn['last'] else None,
                'unavailable': _down['why'] if time.time() < _down['until'] else ''}


def _arm_idle_timer() -> None:
    old = _conn['timer']
    if old:
        old.cancel()
    timer = threading.Timer(IDLE_OFF_SECONDS, _idle_check)
    timer.daemon = True
    _conn['timer'] = timer
    timer.start()


def _idle_check() -> None:
    with _lock:
        if _conn['sock'] and time.time() - _conn['last'] >= IDLE_OFF_SECONDS - 1:
            _release_locked()


def _release_locked() -> None:
    device, port = _conn['device'], _conn['port']
    _drop_socket()
    timer = _conn['timer']
    if timer:
        timer.cancel()
    _conn.update(device='', port=0, timer=None)
    if not device:
        return
    try:
        if port:
            _run(device, 'forward', '--remove', f'tcp:{port}', check=False)
        current = _services(device)
        if COMPONENT in current:
            rest = [part for part in current if part != COMPONENT]
            if rest:
                _run(device, 'shell', 'settings', 'put', 'secure', _KEY, ':'.join(rest), check=False)
            else:
                _run(device, 'shell', 'settings', 'delete', 'secure', _KEY, check=False)
    except Exception:
        pass


def release() -> None:
    """Close the link and switch the reader off on the phone."""
    with _lock:
        _release_locked()
