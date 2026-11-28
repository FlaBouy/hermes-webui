"""Full Temporal Web UI mount for the Biggy owner (Rick, 2026-11-17).

Runs before api.temporal_gateway. It serves every native Temporal Web UI page,
asset and API read, and forwards the UI's write actions (start, signal, cancel,
terminate, reset, schedules, batch, Nexus) for the admitted Biggy owner.

The older gateway keeps its own routes (owner decisions, task observations,
native table labels, brain artifacts) and is not modified by this module.
"""
import http.client
import json
import re
import secrets
from urllib.parse import unquote, urlsplit

PREFIX = '/temporal/'
UPSTREAM_HOST = '127.0.0.1'
UPSTREAM_PORT = 18833
MAX_RESPONSE = 64 * 1024 * 1024
MAX_BODY = 8 * 1024 * 1024
LEGACY_ROUTES = ('/temporal/brain-artifacts', '/temporal/owner-actions',
                 '/temporal/task-observations', '/temporal/native-table-labels')
WRITE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')
PASS_HEADERS = ('Content-Range', 'Accept-Ranges', 'Content-Disposition', 'Last-Modified', 'ETag')
FRAME_CSP = "frame-src 'self'; frame-ancestors 'self'; object-src 'none'"


def adapt_html(data):
    """Trust only the verified rewritten bootstrap.

    Chrome enforces strict-dynamic for modulepreload fetches. A fresh document
    nonce preserves that policy without allowing arbitrary same-origin scripts.
    The legacy adapter still validates the upstream bootstrap hash and labels.
    """
    from api import temporal_gateway as legacy
    text = legacy.adapt_html(data).decode('utf-8')
    nonce = secrets.token_urlsafe(24)
    policy = re.search(r'<meta http-equiv="content-security-policy" content="([^"]+)">', text)
    if not policy or not policy.group(1).startswith("script-src 'strict-dynamic' 'sha256-"):
        raise ValueError('Unrecognized Temporal script policy')
    if len(re.findall(r'<script>', text)) != 1:
        raise ValueError('Unrecognized Temporal bootstrap count')
    text = text.replace(policy.group(0), policy.group(0).replace(policy.group(1),
                        policy.group(1) + " 'nonce-" + nonce + "'"), 1)
    text = text.replace('<script>', '<script nonce="' + nonce + '">', 1)
    return text.encode('utf-8')


def _legacy(path):
    return any(path == route or path.startswith(route + '/') for route in LEGACY_ROUTES)


def _reply(h, status, message):
    body = json.dumps({'message': message, 'error': message}).encode()
    h.close_connection = True
    h.send_response(status)
    h.send_header('Content-Type', 'application/json')
    h.send_header('Cache-Control', 'no-store')
    h.send_header('Connection', 'close')
    h.send_header('Content-Length', str(len(body)))
    h.end_headers()
    if h.command != 'HEAD':
        h.wfile.write(body)
    return True


def _mount_ok(h):
    """Same host/profile boundary the original mount uses."""
    from api import temporal_gateway as legacy
    from api.auth import is_auth_enabled
    from api.profiles import get_active_profile_name
    return (is_auth_enabled() and get_active_profile_name() == 'biggy'
            and h.headers.get('Host') == urlsplit(legacy.ORIGIN).netloc
            and h.server.server_port == legacy.HOST_PORT)


def _owner(h):
    """Admitted Biggy owner identity (signed session or trusted owner route)."""
    from api.paperclip_attention_notifications import account_scope
    return bool(account_scope(h))


def _upstream_csrf(connection, host):
    """The native UI server wants its own CSRF pair on writes; obtain it server-side."""
    connection.request('GET', '/api/v1/settings', headers={'Host': host, 'Accept-Encoding': 'identity'})
    response = connection.getresponse()
    response.read()
    for key, value in response.getheaders():
        if key.lower() == 'set-cookie':
            match = re.match(r'_csrf=([A-Za-z0-9_-]+)', value)
            if match:
                return match.group(1)
    raise ValueError('Temporal CSRF token unavailable')


def handle(h, parsed):
    path = parsed.path
    if not path.startswith(PREFIX) or _legacy(path):
        return False
    from api import temporal_gateway as legacy
    if not _mount_ok(h):
        return _reply(h, 403, 'Temporal is unavailable for this host/profile')
    origin = h.headers.get('Origin')
    if origin not in (None, legacy.ORIGIN):
        return _reply(h, 403, 'Temporal origin rejected')
    if parsed.scheme or parsed.netloc or '//' in path:
        return _reply(h, 400, 'Invalid Temporal path')
    try:
        segments = [unquote(segment, errors='strict') for segment in path.split('/')]
    except UnicodeError:
        return _reply(h, 400, 'Invalid Temporal path')
    if any(segment in ('.', '..') or any(c in segment for c in ('/', '\\', '%'))
           or any(ord(c) < 32 or ord(c) == 127 for c in segment) for segment in segments):
        return _reply(h, 400, 'Invalid Temporal path')
    sub = '/'.join(segments)[len(PREFIX) - 1:]
    upstream_path = path[len(PREFIX) - 1:]
    if len(parsed.query) > 16000 or any(ord(x) < 32 for x in parsed.query):
        return _reply(h, 400, 'Invalid Temporal query')

    method = h.command
    body = None
    if h.headers.get('Transfer-Encoding'):
        return _reply(h, 400, 'Invalid request framing')
    if method in ('GET', 'HEAD'):
        if h.headers.get('Content-Length', '0') != '0':
            return _reply(h, 400, 'Temporal read requests cannot contain a body')
    elif method in WRITE_METHODS:
        if not sub.startswith('/api/'):
            return _reply(h, 405, 'Only Temporal API routes accept actions')
        if origin != legacy.ORIGIN or h.headers.get('Sec-Fetch-Site') not in (None, 'same-origin'):
            return _reply(h, 403, 'Temporal actions must come from the Biggy Temporal page')
        if not _owner(h):
            return _reply(h, 403, 'Biggy owner sign-in is required for Temporal actions')
        length = h.headers.get('Content-Length', '0')
        if not re.fullmatch(r'[0-9]{1,8}', length) or int(length) > MAX_BODY:
            return _reply(h, 400, 'Invalid Temporal action body size')
        body = h.rfile.read(int(length)) if int(length) else b''
    else:
        return _reply(h, 405, 'Unsupported Temporal method')

    host = f'{UPSTREAM_HOST}:{UPSTREAM_PORT}'
    connection = http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=30)
    started = False
    try:
        headers = {'Host': host, 'Accept': h.headers.get('Accept', '*/*'), 'Accept-Encoding': 'identity'}
        for name in ('Range', 'Caller-Type'):
            if h.headers.get(name):
                headers[name] = h.headers.get(name)
        if body is not None:
            token = _upstream_csrf(connection, host)
            headers.update({'Cookie': '_csrf=' + token, 'X-CSRF-TOKEN': token,
                            'Content-Type': h.headers.get('Content-Type', 'application/json'),
                            'Content-Length': str(len(body))})
        connection.request('GET' if method == 'HEAD' else method,
                           upstream_path + ('?' + parsed.query if parsed.query else ''),
                           body=body, headers=headers)
        response = connection.getresponse()
        data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            return _reply(h, 502, 'Temporal response exceeds limit')
        if 300 <= response.status < 400:
            return _reply(h, 502, 'Temporal redirect not forwarded')
        content = response.getheader('Content-Type', 'application/octet-stream')
        is_page = response.status == 200 and content.startswith('text/html') and not sub.startswith('/render')
        if is_page:
            data = adapt_html(data)
        elif response.status == 200 and sub == '/api/v1/settings':
            settings = json.loads(data)
            settings.update({'DefaultNamespace': legacy.NAMESPACE, 'DisableNewsFetch': True,
                             'NotifyOnNewVersion': False})
            data = json.dumps(settings).encode()
        started = True
        h.send_response(response.status)
        h.send_header('Content-Type', content)
        immutable = sub.startswith('/_app/immutable/') and response.status in (200, 206)
        h.send_header('Cache-Control', 'public, max-age=31536000, immutable' if immutable else 'no-store')
        for name in PASS_HEADERS:
            value = response.getheader(name)
            if value:
                h.send_header(name, value)
        h.send_header('X-Content-Type-Options', 'nosniff')
        h.send_header('X-Frame-Options', 'SAMEORIGIN')
        if content.startswith('text/html'):
            h.send_header('Content-Security-Policy',
                          FRAME_CSP if is_page else (response.getheader('Content-Security-Policy') or FRAME_CSP))
            h._skip_default_csp_report_only_once = True
        h.send_header('Content-Length', str(len(data)))
        h.end_headers()
        if method != 'HEAD':
            h.wfile.write(data)
        return True
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        if started:
            h.close_connection = True
            return True
        return _reply(h, 503, 'Temporal dashboard unavailable; return to Biggy and retry')
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        if started:
            h.close_connection = True
            return True
        return _reply(h, 503, 'Temporal dashboard unavailable; return to Biggy and retry')
    finally:
        connection.close()
