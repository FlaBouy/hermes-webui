"""Bounded Android device adapter. No shell commands supplied by clients."""
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path


_ENDPOINT = re.compile(r'^(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})$')
_reconnect_lock = threading.Lock()
_last_reconnect_at = float("-inf")
_last_endpoints = []
_RECONNECT_INTERVAL = 10

_PAIR_CODE = re.compile(r'^\d{6}$')
_MDNS_REACHED = re.compile(
    r'can be reached at ([A-Za-z0-9._-]+)\.:(\d{2,5})',
    re.I,
)


def adb_path():
    candidate = Path.home()/'Library/Android/sdk/platform-tools/adb'
    return shutil.which('adb') or (str(candidate) if candidate.is_file() else None)


def run(args, *, check: bool = True):
    """Run a fixed adb argv list. Soft mode (check=False) is for cleanup only."""
    binary = adb_path()
    if not binary:
        raise ValueError('Android Platform Tools are not installed. Device pairing is required before phone control.')
    result = subprocess.run([binary, *args], capture_output=True, timeout=4 if args[:1] == ["connect"] or args[:1] == ["mdns"] else 15, check=False, env={**os.environ, "ADB_LIBUSB": "1"})
    if check and result.returncode:
        raise ValueError('Phone command failed. Check that the phone is connected, unlocked and authorized.')
    return result.stdout.decode('utf-8', errors='replace')


def _private_ipv4(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.version == 4 and addr.is_private and not addr.is_loopback


def _parse_endpoint(value) -> str:
    text = str(value or '').strip()
    match = _ENDPOINT.fullmatch(text)
    if not match or not _private_ipv4(match.group(1)):
        raise ValueError('Use a private LAN IPv4 and port from Wireless debugging, for example 192.168.0.189:42827.')
    port = int(match.group(2))
    if not 1 <= port <= 65535:
        raise ValueError('Wireless debugging port is invalid.')
    return f'{match.group(1)}:{port}'


def _resolve_private_host(host: str) -> str | None:
    if _private_ipv4(host):
        return host
    if not host.lower().endswith('.local'):
        return None
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return None
    for info in infos:
        ip = info[4][0]
        if _private_ipv4(ip):
            return ip
    return None


def _bonjour_wireless_endpoints() -> list[str]:
    """macOS Bonjour lookup. adb's own mdns daemon is often empty on Darwin."""
    if shutil.which('dns-sd') is None:
        return []
    proc = subprocess.Popen(
        ['dns-sd', '-B', '_adb-tls-connect._tcp', 'local.'],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        browse, _ = proc.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        browse, _ = proc.communicate()
    names = []
    for line in (browse or '').splitlines():
        if '_adb-tls-connect._tcp' not in line or 'Add' not in line:
            continue
        name = line.rsplit('_tcp.', 1)[-1].strip()
        if name and name not in names:
            names.append(name)
    endpoints: list[str] = []
    for name in names[:4]:
        lookup = subprocess.Popen(
            ['dns-sd', '-L', name, '_adb-tls-connect._tcp', 'local.'],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            out, _ = lookup.communicate(timeout=4)
        except subprocess.TimeoutExpired:
            lookup.kill()
            out, _ = lookup.communicate()
        for match in _MDNS_REACHED.finditer(out or ''):
            ip = _resolve_private_host(match.group(1))
            if ip:
                endpoint = f'{ip}:{match.group(2)}'
                if endpoint not in endpoints:
                    endpoints.append(endpoint)
    return endpoints


def _connect_endpoint(endpoint: str) -> str:
    return run(['connect', endpoint], check=False)


def _restart_adb_server() -> None:
    run(['kill-server'], check=False)
    run(['start-server'], check=False)


def _parse_device_rows(listing: str) -> list[dict[str, str]]:
    rows = []
    for line in listing.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            rows.append({'id': parts[0], 'state': parts[1]})
    return rows


def _adb_wireless_endpoints() -> list[str]:
    """Discover changing TLS connection ports; never use pairing advertisements."""
    try:
        listing = run(['mdns', 'services'], check=False)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return []
    endpoints = []
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[1].rstrip('.') != '_adb-tls-connect._tcp':
            continue
        try:
            endpoint = _parse_endpoint(parts[2])
        except ValueError:
            continue
        if endpoint not in endpoints:
            endpoints.append(endpoint)
    return endpoints[:4]


def _try_wireless_reconnect() -> list[str]:
    """One bounded recovery at a time. Never restart the shared ADB server."""
    global _last_reconnect_at, _last_endpoints
    if not _reconnect_lock.acquire(blocking=False):
        return list(_last_endpoints)
    try:
        if time.monotonic() - _last_reconnect_at < _RECONNECT_INTERVAL:
            return list(_last_endpoints)
        endpoints = _adb_wireless_endpoints() or _bonjour_wireless_endpoints()
        _last_endpoints = endpoints[:4]
        for item in _last_endpoints:
            try:
                _connect_endpoint(item)
            except (ValueError, OSError, subprocess.TimeoutExpired):
                continue
        return list(_last_endpoints)
    finally:
        _last_reconnect_at = time.monotonic()
        _reconnect_lock.release()


# Rick 2026-11-21: meaningful names instead of raw adb ids, the same on every screen and browser.
# Matched by hardware serial, which appears in the USB id and in the wireless-debugging id (adb-<serial>-...).
DEVICE_NAMES = {'R3GL90K2ZZV': 'S26 phone', 'RFAT807PHHD': 'Watch5 Pro'}


def device_name(ident: str) -> str:
    ident = str(ident or '')
    for serial, name in DEVICE_NAMES.items():
        if serial in ident:
            return name
    try:                                    # the S26 on its fixed Wi-Fi port (ip:5555) has no serial in its id
        from api import pa_phone_link
        saved = pa_phone_link._load() or {}
        if saved.get('ip') and ident.startswith(saved['ip'] + ':'):
            return device_name(saved.get('serial', ''))
    except Exception:
        pass
    return ''


def devices():
    """List adb devices. Never raises — always returns a structured connection status."""
    if not adb_path():
        return {'devices': [], 'ready': False, 'detail': 'Install Android Platform Tools and authorize this Mac on the phone. Existing SMS and calling remain available.'}
    try:
        listing = run(['devices'])
        rows = _parse_device_rows(listing)
        discovered = []
        if not any(r['state'] in ('device', 'unauthorized') for r in rows):
            discovered = _try_wireless_reconnect() or []
            listing = run(['devices'])
            rows = _parse_device_rows(listing)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return {
            'devices': [],
            'ready': False,
            'detail': (
                'Phone command failed. On the Galaxy open Developer options → Wireless debugging, '
                'keep that screen available, then Refresh devices. A USB data cable still works.'
            ),
        }
    ready = any(r['state'] == 'device' for r in rows)
    if ready:
        detail = 'Choose a device. Reading the screen requires an unlocked phone; no screen is read automatically.'
    elif discovered:
        detail = (
            'Phone discovered, but no authorized connection is ready. On the phone check Wireless debugging → '
            'Paired devices for this Mac. If its authorization is missing or rejected, pair again using '
            'the pairing IP:port and code. Refresh discovers the current connection port automatically.'
        )
    elif not rows:
        detail = (
            'No phone detected. On the Galaxy open Wireless debugging and Refresh devices. '
            'If this is the first pairing, enter the pairing IP:port and 6-digit code. A USB data cable still works.'
        )
    elif any(r['state'] == 'unauthorized' for r in rows):
        detail = 'Unlock the phone and approve this Mac in the debugging prompt, then refresh devices.'
    elif any(r['state'] == 'offline' for r in rows):
        detail = 'The phone is offline. Toggle Wireless debugging off/on or reconnect USB, unlock the phone, then refresh devices.'
    else:
        detail = 'No authorized phone is ready. Check Wireless debugging or USB authorization, then refresh devices.'
    from api import pa_phone_link
    link = pa_phone_link.status()
    if link.get('checked_at'):
        detail = f"{detail} {link['detail']}" if ready else link['detail'] if link.get('endpoint') or link.get('mode') != 'none' else detail
    rows = [{**row, 'name': device_name(row.get('id'))} for row in rows]
    return {'devices': rows, 'ready': ready, 'detail': detail,
            'link': {'mode': link.get('mode'), 'armed': bool(link.get('armed')), 'endpoint': link.get('endpoint') or ''}}


def wireless_connect(body: dict) -> dict:
    """Connect or first-pair an already-authorized Galaxy over wireless debugging."""
    action = body.get('action')
    if action == 'reconnect':
        _try_wireless_reconnect()
        status = devices()
        if status['ready']:
            status['detail'] = 'Wireless phone connected. Choose it in the list.'
        return status
    endpoint = _parse_endpoint(body.get('endpoint'))
    code = str(body.get('pair_code') or '').strip()
    if action == 'pair' or code:
        if not _PAIR_CODE.fullmatch(code):
            raise ValueError('Enter the 6-digit pairing code shown on Wireless debugging.')
        pair_host = str(body.get('pair_endpoint') or endpoint).strip()
        pair_endpoint = _parse_endpoint(pair_host)
        result = run(['pair', pair_endpoint, code], check=False)
        if 'successfully paired' not in result.lower() and 'already paired' not in result.lower():
            raise ValueError('Wireless pairing failed. Use the pairing IP:port and code from the phone, then connect.')
    result = _connect_endpoint(endpoint)
    if 'connected to' not in result.lower() and 'already connected' not in result.lower():
        if 'connected to' not in result.lower() and 'already connected' not in result.lower():
            raise ValueError(
                'Wireless connection was not accepted. Check Wireless debugging and this Mac in Paired devices. '
                'Use the current connection port; a pairing port is only for pairing.'
            )
    status = devices()
    if status['ready']:
        status['detail'] = 'Wireless phone connected. Choose it in the list.'
    return status


def _cleanup_window_dump(ident: str) -> bool:
    """Remove the accessibility dump. True if cleanup succeeded; False if residual capture may remain.

    Soft path only — must never raise into a successful read.
    """
    binary = adb_path()
    if not binary:
        return False
    try:
        result = subprocess.run(
            [binary, '-s', ident, 'shell', 'rm', '-f', '/sdcard/argus-window.xml'],
            capture_output=True,
            timeout=15,
            check=False,
            env={**os.environ, 'ADB_LIBUSB': '1'},
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def operate(body):
    if not isinstance(body, dict):
        raise ValueError('Invalid phone request')
    action = body.get('action')
    if action in ('connect', 'pair', 'reconnect'):
        return wireless_connect(body)
    ident = body.get('device')
    connected = [d['id'] for d in devices()['devices'] if d['state'] == 'device']
    if isinstance(ident, str):
        from api import pa_phone_link
        ident = pa_phone_link.resolve(ident, connected)
    if not isinstance(ident, str) or ident not in connected:
        raise ValueError('Choose a connected, authorized device')
    action = body.get('action')
    if action in ('screen', 'tap', 'swipe', 'close_app') or (body.get('visual') is True and action in ('home', 'back', 'recents')):
        from api.pa_phone_screen import operate as screen_operate
        return screen_operate(ident, body)
    if action in ('home', 'back', 'recents'):
        run(['-s', ident, 'shell', 'input', 'keyevent', {'home':'3','back':'4','recents':'187'}[action]])
        return {'detail': 'Navigation command sent. Read the screen to verify the result.'}
    if action == 'apps':
        packages = run(['-s', ident, 'shell', 'pm', 'list', 'packages', '-3'])
        return {'apps': sorted(p[8:] for p in packages.splitlines() if p.startswith('package:') and re.fullmatch(r'[A-Za-z0-9_.]+', p[8:])), 'detail': 'Installed user apps. Choose one to open.'}
    if action == 'launch':
        package = body.get('package', '')
        if not isinstance(package, str) or not re.fullmatch(r'[A-Za-z0-9_.]{1,240}', package):
            raise ValueError('Choose an installed application')
        installed = run(['-s', ident, 'shell', 'pm', 'list', 'packages', '-3']).splitlines()
        if 'package:' + package not in installed:
            raise ValueError('Application is not installed')
        run(['-s', ident, 'shell', 'monkey', '-p', package, '-c', 'android.intent.category.LAUNCHER', '1'])
        return {'detail': 'App launch requested. Read the current screen to verify.'}
    if action == 'read':
        cleaned = False
        try:
            run(['-s', ident, 'shell', 'uiautomator', 'dump', '/sdcard/argus-window.xml'])
            content = run(['-s', ident, 'shell', 'cat', '/sdcard/argus-window.xml'])
        finally:
            # A failed dump/read can still leave a partial accessibility capture.
            # Cleanup must not turn a successful read into a false connection failure.
            cleaned = _cleanup_window_dump(ident)
        root = ET.fromstring(content)
        items = []
        for item in root.iter('node'):
            if item.get('password') == 'true':
                continue
            text = item.get('text') or item.get('content-desc')
            if text:
                items.append(text[:1000])
        # Additive optional warning only — existing keys/contracts unchanged.
        payload = {
            'text': '\n'.join(dict.fromkeys(items))[:16000],
            'detail': 'Current screen only. Text stays in this pane unless you choose to create a task.',
            'source': 'Android accessibility tree',
        }
        if not cleaned:
            payload['warning'] = (
                'Temporary on-device accessibility dump may still remain at '
                '/sdcard/argus-window.xml after this read. Cleanup failed; remove it on the phone if needed.'
            )
            payload['detail'] = (
                payload['detail']
                + ' Warning: temporary on-device capture cleanup failed; residual dump may remain.'
            )
        return payload
    raise ValueError('Unsupported phone action')

def handle(handler, parsed, post=False):
    from api.helpers import j
    try:
        from api import pa_phone_link
        pa_phone_link.ensure_started()
        if not post:
            if 'view=1' in (getattr(parsed, 'query', '') or '').split('&'):
                from api import pa_phone_agent
                from api import pa_audio_agent
                return j(handler, {**pa_phone_agent.view_state(), 'audio': pa_audio_agent.state()}, extra_headers={'Cache-Control': 'no-store'})
            return j(handler, devices())
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 < length <= 4096:
            raise ValueError('Invalid request size')
        return j(handler, operate(json.loads(handler.rfile.read(length))), extra_headers={'Cache-Control': 'no-store'})
    except (ValueError, TypeError, OSError, ET.ParseError, subprocess.TimeoutExpired):
        return j(handler, {'error': 'Device unavailable or action failed. Unlock the phone and refresh its screen or device connection before retrying.'}, status=400)
