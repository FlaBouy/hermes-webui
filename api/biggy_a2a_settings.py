"""A2A agent network settings for the Biggy GUI (Biggy A2A build, step 7; Rick 2026-11-19).

Serves the A2A pane: every node and what it allows, this machine's toggles, the
seat inboxes on this machine and the node's recent calls.

It talks to the local node only through the biggy-a2a command line, the same way
VoiceModule does. The node refuses browser calls, so the page cannot reach it
directly; this module is the only path.

Boundaries:
- Reads are for the Biggy profile on the owner host. Toggle changes also need
  the admitted owner and a same-origin request.
- Only this machine's toggles can be changed. A node's toggles can only be
  changed on that machine (build doc 4.4).
- exec and headless are shown but cannot be changed here. They stay off until
  Rick says (build step 8).
"""
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

PREFIX = '/api/biggy-a2a/'
SCHEMA = 'biggy.a2a.settings.v1'
CLI = os.environ.get('BIGGY_A2A_CLI', '/Users/rick/.local/bin/biggy-a2a')
TOGGLES = ('ask', 'status', 'seats', 'exec', 'headless')
LOCKED = ('exec', 'headless')
SEATS = ('claude', 'gpt')
LOOPBACK = ('127.0.0.1', 'localhost', '::1')
NODE_NAME = re.compile(r'^[a-z0-9][a-z0-9_-]{0,31}$')
MAX_BODY = 1024
CACHE_SECONDS = 5

_cache = {'at': 0.0, 'data': None}
_cache_lock = threading.Lock()


def _run(args, timeout=10):
    """One biggy-a2a command. Returns the parsed JSON, or {'error': reason}."""
    try:
        done = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'error': 'no answer in %d seconds' % timeout}
    except OSError:
        return {'error': 'the biggy-a2a command is not available'}
    try:
        return json.loads(done.stdout)
    except ValueError:
        return {'error': 'the node did not give a readable answer'}


def _clean(value, limit=400):
    return str(value)[:limit] if value is not None else ''


def _why(res, default):
    """The reason a command gave for failing, or the default wording."""
    reason = res.get('error') if isinstance(res, dict) else ''
    return _clean(reason or default, 200)


def _node(name, url, this):
    out = {'name': name, 'url': _clean(url, 120), 'this': this, 'up': False}
    res = _run(['call', name, '', '--skill', 'status'], timeout=8)
    if isinstance(res, dict) and res.get('state') == 'rejected':
        # The node answered and refused: it is up, with Status report switched off.
        out.update(up=True, status_off=True, error=_clean(res.get('note') or 'status is switched off', 200))
        return out
    if not isinstance(res, dict) or res.get('error') or res.get('state') != 'completed':
        note = res.get('error') or res.get('note') or res.get('state') if isinstance(res, dict) else ''
        out['error'] = _clean(note or 'no status report', 200)
        return out
    try:
        status = json.loads((res.get('artifacts') or {}).get('status.json') or '{}')
    except ValueError:
        status = {}
    toggles = status.get('toggles') if isinstance(status.get('toggles'), dict) else {}
    lm = status.get('lm_studio') if isinstance(status.get('lm_studio'), dict) else {}
    out.update({
        'up': True,
        'host': _clean(status.get('host'), 80),
        'platform': _clean(status.get('platform'), 80),
        'time': _clean(status.get('time'), 80),
        'toggles': {key: bool(toggles.get(key)) for key in TOGGLES if key in toggles},
        'disk_free_gb': status.get('disk_home_free_gb') if isinstance(status.get('disk_home_free_gb'), (int, float)) else None,
        'disk_total_gb': status.get('disk_home_total_gb') if isinstance(status.get('disk_home_total_gb'), (int, float)) else None,
        'lm_reachable': bool(lm.get('reachable')),
    })
    return out


def _inbox(seat):
    res = _run(['inbox', seat])
    waiting = res.get('waiting') if isinstance(res, dict) else None
    if not isinstance(waiting, list):
        return {'seat': seat, 'waiting': [], 'error': _why(res, 'inbox unavailable')}
    items = [{'task_id': _clean(item.get('task_id'), 64), 'from': _clean(item.get('from'), 64),
              'text': _clean(item.get('text'), 600)} for item in waiting[:50] if isinstance(item, dict)]
    return {'seat': seat, 'waiting': items}


def _calls():
    res = _run(['audit', '-n', '40'])
    calls = res.get('calls') if isinstance(res, dict) else None
    if not isinstance(calls, list):
        return []
    out = []
    for call in reversed(calls[-40:]):
        if not isinstance(call, dict):
            continue
        out.append({'ts': _clean(call.get('ts'), 40), 'peer': _clean(call.get('peer'), 64),
                    'skill': _clean(call.get('skill'), 32), 'result': _clean(call.get('result'), 32),
                    'note': _clean(call.get('note'), 200),
                    'secs': call.get('secs') if isinstance(call.get('secs'), (int, float)) else None})
    return out


def overview(fresh=False):
    with _cache_lock:
        if not fresh and _cache['data'] is not None and time.time() - _cache['at'] < CACHE_SECONDS:
            return _cache['data']
    directory = _run(['nodes'])
    if not isinstance(directory, dict) or directory.get('error'):
        return {'schema': SCHEMA, 'ok': False, 'error': _why(directory, 'node directory unavailable')}
    names = [name for name in directory if NODE_NAME.match(str(name)) and isinstance(directory[name], dict)][:16]
    this = next((name for name in names
                 if urlsplit(str(directory[name].get('url', ''))).hostname in LOOPBACK), '')
    with ThreadPoolExecutor(max_workers=8) as pool:
        node_jobs = [pool.submit(_node, name, directory[name].get('url', ''), name == this) for name in names]
        inbox_jobs = [pool.submit(_inbox, seat) for seat in SEATS]
        toggles_job = pool.submit(_run, ['toggles'])
        nodes = [job.result() for job in node_jobs]
        inboxes = [job.result() for job in inbox_jobs]
        toggles = toggles_job.result()
    # Read the call log last so this refresh's own status reads are in it.
    calls = _calls()
    local = {key: bool(toggles.get(key)) for key in TOGGLES if key in toggles} if isinstance(toggles, dict) and not toggles.get('error') else None
    data = {'schema': SCHEMA, 'ok': True, 'this_node': this, 'generated': time.strftime('%Y-%m-%d %H:%M:%S %Z'),
            'nodes': nodes, 'toggles': local, 'locked': list(LOCKED), 'inboxes': inboxes, 'calls': calls}
    with _cache_lock:
        _cache.update(at=time.time(), data=data)
    return data


def set_toggle(name, value):
    if name not in TOGGLES or not isinstance(value, bool):
        return 400, {'schema': SCHEMA, 'ok': False, 'error': 'unknown toggle'}
    if name in LOCKED:
        return 403, {'schema': SCHEMA, 'ok': False,
                     'error': name + ' cannot be changed from this page; it stays off until Rick says'}
    res = _run(['toggles', name, 'on' if value else 'off'])
    if not isinstance(res, dict) or res.get('error') or res.get(name) is not value:
        return 502, {'schema': SCHEMA, 'ok': False, 'error': _why(res, 'the node did not confirm the change')}
    with _cache_lock:
        _cache.update(at=0.0, data=None)
    return 200, {'schema': SCHEMA, 'ok': True, 'toggles': {key: bool(res.get(key)) for key in TOGGLES if key in res}}


def _reply(h, status, payload):
    body = json.dumps(payload).encode()
    h.send_response(status)
    h.send_header('Content-Type', 'application/json')
    h.send_header('Cache-Control', 'no-store')
    h.send_header('X-Content-Type-Options', 'nosniff')
    h.send_header('Content-Length', str(len(body)))
    h.end_headers()
    h.wfile.write(body)
    return True


def _mount_ok(h):
    """Same host and profile boundary the Temporal pane uses."""
    from api import temporal_gateway as legacy
    from api.auth import is_auth_enabled
    from api.profiles import get_active_profile_name
    return (is_auth_enabled() and get_active_profile_name() == 'biggy'
            and h.headers.get('Host') == urlsplit(legacy.ORIGIN).netloc
            and h.server.server_port == legacy.HOST_PORT)


def _owner(h):
    from api.paperclip_attention_notifications import account_scope
    return bool(account_scope(h))


def _origin():
    from api import temporal_gateway as legacy
    return legacy.ORIGIN


def handle(h, parsed):
    path = parsed.path
    if not path.startswith(PREFIX):
        return False
    if not _mount_ok(h):
        return _reply(h, 403, {'schema': SCHEMA, 'ok': False, 'error': 'A2A settings are unavailable for this host or profile'})
    origin = h.headers.get('Origin')
    if origin not in (None, _origin()):
        return _reply(h, 403, {'schema': SCHEMA, 'ok': False, 'error': 'origin rejected'})
    if h.headers.get('Transfer-Encoding'):
        return _reply(h, 400, {'schema': SCHEMA, 'ok': False, 'error': 'invalid request framing'})
    route = path[len(PREFIX):]
    if h.command == 'GET' and route == 'overview':
        return _reply(h, 200, overview(fresh='fresh=1' in (parsed.query or '').split('&')))
    if h.command == 'POST' and route == 'toggle':
        if origin != _origin() or h.headers.get('Sec-Fetch-Site') not in (None, 'same-origin'):
            return _reply(h, 403, {'schema': SCHEMA, 'ok': False, 'error': 'changes must come from the Biggy page'})
        if not _owner(h):
            return _reply(h, 403, {'schema': SCHEMA, 'ok': False, 'error': 'Biggy owner sign-in is required to change a toggle'})
        length = h.headers.get('Content-Length', '0')
        if not re.fullmatch(r'[0-9]{1,4}', length) or not 0 < int(length) <= MAX_BODY:
            return _reply(h, 400, {'schema': SCHEMA, 'ok': False, 'error': 'invalid body size'})
        try:
            body = json.loads(h.rfile.read(int(length)))
        except (ValueError, UnicodeError):
            return _reply(h, 400, {'schema': SCHEMA, 'ok': False, 'error': 'invalid body'})
        if not isinstance(body, dict):
            return _reply(h, 400, {'schema': SCHEMA, 'ok': False, 'error': 'invalid body'})
        status, payload = set_toggle(body.get('name'), body.get('value'))
        return _reply(h, status, payload)
    return _reply(h, 404, {'schema': SCHEMA, 'ok': False, 'error': 'unknown A2A settings route'})
