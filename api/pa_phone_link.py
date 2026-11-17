"""Keeps the Planner phone reachable without anyone tending it.

Plugged in by USB: the phone is used over USB, and its fixed Wi-Fi debugging
port is (re)armed in the background, because Android forgets that port every
time the phone restarts. Unplugged: the same phone is reached at its last
known address on that fixed port. No pairing codes and no changing ports.

Only fixed adb commands run here. Nothing is read from the phone except its
serial number, Wi-Fi address and the debugging-port setting.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

FIXED_PORT = 5555
_INTERVAL = 8.0            # seconds between background checks
_ARM_INTERVAL = 60.0       # do not re-arm the fixed port more often than this
_SERIAL = re.compile(r'^[A-Za-z0-9._-]{4,64}$')
_INET = re.compile(r'\binet (\d{1,3}(?:\.\d{1,3}){3})/')
_log = logging.getLogger(__name__)
_lock = threading.Lock()
_thread = None
_state = {'mode': 'none', 'serial': '', 'endpoint': '', 'armed': False, 'detail': 'Phone link has not run yet.', 'checked_at': 0.0}
_last_arm = float('-inf')
_saved = None


def _state_path() -> Path:
    from api.config import STATE_DIR
    return Path(STATE_DIR) / 'pa-phone-link.json'


def _load() -> dict:
    global _saved
    if _saved is None:
        try:
            data = json.loads(_state_path().read_text(encoding='utf-8'))
            _saved = data if isinstance(data, dict) and _valid(data.get('serial'), data.get('ip')) else {}
        except (OSError, ValueError):
            _saved = {}
    return _saved


def _valid(serial, ip) -> bool:
    if not isinstance(serial, str) or not _SERIAL.fullmatch(serial) or not isinstance(ip, str):
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return address.version == 4 and address.is_private and not address.is_loopback


def _save(serial: str, ip: str) -> None:
    global _saved
    if not _valid(serial, ip):
        return
    current = _load()
    if current.get('serial') == serial and current.get('ip') == ip:
        return
    _saved = {'serial': serial, 'ip': ip, 'port': FIXED_PORT, 'saved_at': int(time.time())}
    try:
        path = _state_path()
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(_saved), encoding='utf-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        _log.warning('phone link state could not be saved')


def parse_devices(listing: str) -> list[dict]:
    """Rows of `adb devices -l`: id, state and whether the transport is USB."""
    rows = []
    for line in listing.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            rows.append({'id': parts[0], 'state': parts[1], 'usb': any(p.startswith('usb:') for p in parts[2:])})
    return rows


def step(run, now=None) -> dict:
    """One check. `run(args, check=False)` is pa_phone_device.run. Returns the new status."""
    global _last_arm
    now = time.monotonic() if now is None else now
    saved = _load()
    endpoint = f"{saved['ip']}:{FIXED_PORT}" if saved else ''
    rows = parse_devices(run(['devices', '-l'], check=False))
    usb = [r for r in rows if r['usb'] and r['state'] == 'device' and _SERIAL.fullmatch(r['id'])]
    waiting = [r for r in rows if r['usb'] and r['state'] == 'unauthorized']
    if usb:
        serial = usb[0]['id']
        match = _INET.search(run(['-s', serial, 'shell', 'ip', '-f', 'inet', '-o', 'addr', 'show', 'wlan0'], check=False))
        ip = match.group(1) if match else ''
        armed = run(['-s', serial, 'shell', 'getprop', 'service.adb.tcp.port'], check=False).strip() == str(FIXED_PORT)
        if not armed and now - _last_arm >= _ARM_INTERVAL:
            _last_arm = now
            # Restarts the phone's debugging service listening on the fixed port as well as USB.
            run(['-s', serial, 'tcpip', str(FIXED_PORT)], check=False)
            armed = None  # confirmed on the next check, once the phone is back
        if _valid(serial, ip):
            _save(serial, ip)
            endpoint = f'{ip}:{FIXED_PORT}'
        # While the cable is in, one entry is enough: drop the Wi-Fi duplicate.
        if endpoint and any(r['id'] == endpoint for r in rows):
            run(['disconnect', endpoint], check=False)
        detail = ('Connected by USB. ' + (f'Wi-Fi fallback is armed at {endpoint}.' if armed and endpoint else
                  'Arming the Wi-Fi fallback.' if armed is None else
                  'Wi-Fi fallback is not armed yet (the phone needs Wi-Fi on).'))
        return {'mode': 'usb', 'serial': serial, 'endpoint': endpoint, 'armed': bool(armed), 'detail': detail}
    if waiting:
        return {'mode': 'none', 'serial': '', 'endpoint': endpoint, 'armed': False,
                'detail': 'Phone is plugged in. Unlock it and allow USB debugging for this Mac.'}
    if endpoint:
        row = next((r for r in rows if r['id'] == endpoint), None)
        if row and row['state'] == 'device':
            return {'mode': 'wifi', 'serial': saved['serial'], 'endpoint': endpoint, 'armed': True,
                    'detail': f'Connected over Wi-Fi at {endpoint}. Plugging in USB switches to the cable.'}
        if row:  # stale or offline entry: clear it before trying again
            run(['disconnect', endpoint], check=False)
        result = run(['connect', endpoint], check=False).lower()
        if 'connected to' in result or 'already connected' in result:
            return {'mode': 'wifi', 'serial': saved['serial'], 'endpoint': endpoint, 'armed': True,
                    'detail': f'Connected over Wi-Fi at {endpoint}. Plugging in USB switches to the cable.'}
        return {'mode': 'none', 'serial': saved['serial'], 'endpoint': endpoint, 'armed': False,
                'detail': 'Phone not reachable. If it was restarted or changed Wi-Fi, plug it in by USB once and it re-arms itself.'}
    return {'mode': 'none', 'serial': '', 'endpoint': '', 'armed': False,
            'detail': 'Plug the phone in by USB once to set up the automatic link.'}


def _loop() -> None:
    from api import pa_phone_device as phone
    while True:
        try:
            if phone.adb_path():
                new = step(phone.run)
            else:
                new = {'mode': 'none', 'serial': '', 'endpoint': '', 'armed': False, 'detail': 'Android Platform Tools are not installed.'}
        except (ValueError, OSError, subprocess.TimeoutExpired):
            new = {**status(), 'mode': 'none', 'detail': 'Phone check failed; trying again shortly.'}
        except Exception:  # noqa: BLE001 -- the keeper must never die
            _log.exception('phone link check failed')
            new = {**status(), 'mode': 'none', 'detail': 'Phone check failed; trying again shortly.'}
        with _lock:
            if new.get('mode') != _state.get('mode') or new.get('armed') != _state.get('armed'):
                _log.warning('phone_link mode=%s armed=%s', new.get('mode'), bool(new.get('armed')))
            _state.update(new, checked_at=time.time())
        time.sleep(_INTERVAL)


def ensure_started() -> bool:
    """Start the background keeper once per server process."""
    global _thread
    if os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('BIGGY_PHONE_LINK', '').strip().lower() in {'off', '0', 'false'}:
        return False
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False
        _thread = threading.Thread(target=_loop, daemon=True, name='pa-phone-link')
        _thread.start()
        return True


def status() -> dict:
    with _lock:
        return dict(_state)


def resolve(ident, connected_ids) -> object:
    """The same phone answers to its USB serial and its Wi-Fi address; use whichever is connected."""
    if ident in connected_ids:
        return ident
    saved = _load()
    if not saved:
        return ident
    names = [saved['serial'], f"{saved['ip']}:{FIXED_PORT}"]
    if ident in names:
        for name in names:
            if name in connected_ids:
                return name
    return ident
