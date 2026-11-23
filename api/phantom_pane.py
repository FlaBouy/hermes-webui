"""Phantom pane (Watch Phone menu -> PHANTOM): one read-only status snapshot for the GUI pane.

GET /api/biggy/pa/phantom -> phone link, Phantom app, screen reader, battery, stay-awake, watch/voice enrolment,
tap lock and the capability catalog. Reads only: no tap, no setting is changed, nothing on the phone moves. Each
part answers on its own; one failed read does not hide the others. The live screen in the pane uses the existing
/api/biggy/pa/phone-device actions (screen, home, back, recents, tap/swipe by Rick's own hand).
"""
import json
import re
import urllib.request

PACKAGE = 'local.biggy.phantom'
VOICE_STATUS = 'http://127.0.0.1:8820/v1/status'


def _adb(device, *args):
    from api import pa_phone_device
    return pa_phone_device.run(['-s', device, *args], check=False).strip()


def _part(fn):
    try:
        return fn()
    except Exception as exc:          # each part is independent; say what failed, keep the rest
        return {'error': type(exc).__name__}


def _battery(device):
    raw = _adb(device, 'shell', 'dumpsys', 'battery')
    level = re.search(r'^\s*level:\s*(\d+)', raw, re.M)
    status = re.search(r'^\s*status:\s*(\d+)', raw, re.M)
    plugged = [k for k in ('AC', 'USB', 'Wireless') if re.search(r'^\s*%s powered:\s*true' % k, raw, re.M)]
    states = {'1': 'unknown', '2': 'charging', '3': 'discharging', '4': 'not charging', '5': 'full'}
    return {'level': int(level.group(1)) if level else None,
            'state': states.get(status.group(1), 'unknown') if status else 'unknown',
            'plugged': plugged}


def _stay_awake(device):
    raw = _adb(device, 'shell', 'settings', 'get', 'global', 'stay_on_while_plugged_in')
    value = int(raw) if raw.isdigit() else None
    # bit 1 AC, bit 2 USB, bit 4 wireless (Android's own setting)
    on = [name for bit, name in ((1, 'AC'), (2, 'USB'), (4, 'Wireless')) if value is not None and value & bit]
    return {'value': value, 'while_plugged': on}


def _app(device):
    raw = _adb(device, 'shell', 'dumpsys', 'package', PACKAGE)
    version = re.search(r'versionName=(\S+)', raw)
    return {'installed': bool(version), 'version': version.group(1) if version else ''}


def _reader(device):
    from api import pa_phone_reader
    services = _adb(device, 'shell', 'settings', 'get', 'secure', 'enabled_accessibility_services')
    return {'enabled_on_phone': pa_phone_reader.COMPONENT in services, **pa_phone_reader.status()}


def _voice():
    with urllib.request.urlopen(VOICE_STATUS, timeout=3) as response:
        watch = (json.loads(response.read(65536)) or {}).get('watch') or {}
    return {'enrolled_device': watch.get('device') or '', 'phone_reachable': watch.get('reachable'),
            'last_request_s': watch.get('seen_ago_s')}


def status() -> dict:
    from api import pa_phone_agent, pa_phone_link, pa_phone_look, pa_phone_use
    out = {'schema': 'biggy.phantom.pane.v1', 'link': _part(pa_phone_link.status),
           'tap': {'owner_locked': True, 'unlocked': _part(pa_phone_look.tap_unlocked)},
           'capabilities': _part(pa_phone_use.catalog), 'voice': _part(_voice)}
    try:
        device = pa_phone_agent._device()
    except Exception:
        out.update(device='', connected=False)
        return out
    from api.pa_phone_device import device_name
    out.update(device=device, device_name=device_name(device), connected=True, app=_part(lambda: _app(device)), reader=_part(lambda: _reader(device)),
               battery=_part(lambda: _battery(device)), stay_awake=_part(lambda: _stay_awake(device)))
    return out


def handle(handler, parsed, post=False):
    from api.helpers import j
    if post:
        return j(handler, {'error': 'read only'}, status=405)
    return j(handler, status(), extra_headers={'Cache-Control': 'no-store'})


def control(stop=None) -> dict:
    """Biggy's hold on the phone: what he last did (the pane opens on it) and Rick's Stop/Resume."""
    from api import pa_phone_agent, phantom_stream
    state = pa_phone_agent.stop(stop) if stop is not None else pa_phone_agent.control_state()
    return {**state, 'now': __import__('time').time(), 'stream': phantom_stream.RELAY.status()}


def handle_control(handler, parsed, post=False):
    from api.helpers import j
    if not post:
        value = control()
        from urllib.parse import parse_qs
        if parse_qs(parsed.query).get('view_protocol') != ['1']:
            value['recent'] = [s for s in value.get('recent',[]) if not s.get('visual_managed')]
        return j(handler, value, extra_headers={'Cache-Control': 'no-store'}, pretty=False)
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        body = json.loads(handler.rfile.read(length)) if 0 < length <= 256 else None
        if not isinstance(body, dict) or not isinstance(body.get('stop'), bool):
            raise ValueError('shape')
    except (ValueError, TypeError):
        return j(handler, {'error': 'send {"stop": true} or {"stop": false}'}, status=400)
    return j(handler, control(body['stop']))
