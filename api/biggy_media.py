"""Fixed local media service bridge, behind the existing Biggy authentication."""
import json
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

BASE = 'http://127.0.0.1:8797'
TOKEN_FILE = Path('/Users/rick/Library/Application Support/BiggyMediaControl/service.token')
PATHS = {'/', '/app.js', '/style.css', '/api/snapshot', '/api/pandora', '/api/avr', '/denon-avr-s970h.webp', '/api/shields', '/shield-artwork.webp', '/pandora-panel.js', '/pandora-panel.css'}


def service_request(path, body=None, token=None, actor=None):
    if path not in PATHS and not (path in {'/api/control', '/api/shield/control'} and body is not None):
        raise ValueError('Unsupported media endpoint')
    headers = {}
    if body is not None:
        headers = {'Content-Type': 'application/json', 'Origin': BASE,
                   'X-Media-Token': token if token is not None else TOKEN_FILE.read_text().strip()}
    if actor is not None:
        headers['X-Biggy-Media-Actor'] = actor
    req = Request(BASE + path, data=body, headers=headers)
    try:
        response = urlopen(req, timeout=45)
    except HTTPError as exc:
        response = exc
    with response:
        payload = response.read(524289)
        if len(payload) > 524288:
            raise ValueError('Media response exceeds limit')
        return response.status, response.headers.get('Content-Type', 'application/json'), payload


def snapshot():
    status, _, body = service_request('/api/snapshot')
    result = json.loads(body)
    if status != 200:
        raise RuntimeError(result.get('error', 'Media unavailable'))
    return result


def control(target, action, value=None):
    target = str(target or '').strip().casefold()
    if not target:
        raise ValueError('Name the speaker to control')
    players = snapshot()['players']
    matches = [p for p in players if str(p['pid']) == target or str(p['name']).casefold() == target]
    if len(matches) != 1:
        raise ValueError('Choose one exact available speaker name or ID: ' + ', '.join(p['name'] for p in players))
    player = matches[0]
    status, _, body = service_request('/api/control', json.dumps(
        {'pid': player['pid'], 'action': action, 'value': value}).encode())
    result = json.loads(body)
    if status != 200:
        raise RuntimeError(result.get('error', 'Control outcome unknown; do not retry automatically'))
    return {'ok': True, 'speaker': player['name'], **result}


def handle_http(handler, parsed, method):
    from api.routes import j
    path = parsed.path.removeprefix('/biggy-media')
    if method == 'GET' and path not in PATHS:
        return j(handler, {'error': 'Not found'}, status=404)
    body = None
    token = None
    actor = None
    if handler.headers.get('X-Biggy-Media-Panel') == '1':
        try:
            from api.biggy_media_actor import resolve_actor
            actor = resolve_actor(handler)
        except PermissionError:
            return j(handler, {'error': 'Authenticated media owner scope required'}, status=403)
    if method == 'POST':
        origin = urlparse(handler.headers.get('Origin', ''))
        if (origin.scheme not in {'http', 'https'} or origin.netloc != handler.headers.get('Host')
                or origin.path not in {'', '/'} or path not in {'/api/control', '/api/shield/control'}):
            return j(handler, {'error': 'Same-origin media request required'}, status=403)
        try:
            size = int(handler.headers.get('Content-Length', '0'))
            if not 0 < size <= 4096 or handler.headers.get('Content-Type') != 'application/json':
                raise ValueError('Invalid media request')
            body = handler.rfile.read(size)
            token = handler.headers.get('X-Media-Token', '')
        except ValueError as exc:
            return j(handler, {'error': str(exc)}, status=400)
    try:
        status, content_type, payload = service_request(path, body, token, actor=actor)
    except (OSError, ValueError):
        return j(handler, {'error': 'Media controller unavailable; no automatic retry'}, status=503)
    handler.send_response(status)
    handler.send_header('Content-Type', content_type)
    handler.send_header('Content-Length', str(len(payload)))
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
    handler.end_headers()
    handler.wfile.write(payload)
    return True


_MEDIA = re.compile(
    r"(?i)\b(?:play|pause|stop|mute|unmute|volume|turn.{0,15}(?:up|down)|what['’]?s\s+playing)\b"
    r".{0,70}\b(?:music|audio|speaker|heos|denon|bedroom|porch|living\s+room)\b"
    r"|\b(?:speaker|heos|denon|bedroom|porch|living\s+room)\b.{0,60}\b(?:volume|mute|unmute|pause|stop|play)\b"
    r"|\bturn\b.{0,40}\b(?:music|audio|speaker|bedroom|porch|living\s+room)\b.{0,25}\b(?:up|down)\b"
)


def is_media_request(text):
    return bool(re.search(r"(?i)\b(?:navidrome|music library)\b", text) or _MEDIA.search(text))
