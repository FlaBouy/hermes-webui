"""Loopback-only control panel; authenticated same-origin writes, no CORS."""
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .heos import HeosError
from .pandora import Pandora
from .avr import Avr

STATIC = Path(__file__).with_name('static')


def make_server(controller, port=8797, shields=None):
    token = secrets.token_urlsafe(32)
    token_path = os.environ.get('BIGGY_MEDIA_TOKEN_FILE')
    if token_path:
        path = Path(token_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(token)
        temporary.replace(path)
    if shields is None and os.environ.get('BIGGY_SHIELD_CONFIG'):
        from .shield import configured_shields
        shields = configured_shields(controller, os.environ['BIGGY_SHIELD_CONFIG'])
    pandora = Pandora(controller)
    avr = Avr(controller)
    ducking = None
    duck_path = os.environ.get('BIGGY_MEDIA_DUCK_STATE')
    if duck_path and controller.client.allow_writes and controller.journal:
        from .ducking import Ducking
        ducking = Ducking(controller, duck_path)
        ducking.start()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # No request bodies, tokens or owner inventory in server logs.

        def reply(self, status, data, content_type='application/json'):
            body = json.dumps(data).encode() if content_type == 'application/json' else data
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def trusted_host(self):
            return self.headers.get('Host') in {
                f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}

        def do_GET(self):
            if not self.trusted_host():
                return self.reply(403, {'error': 'Untrusted host'})
            if self.path in ('/', '/app.js', '/style.css', '/denon-avr-s970h.webp'):
                filename, content_type = {
                    '/': ('index.html', 'text/html; charset=utf-8'),
                    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                    '/denon-avr-s970h.webp': ('denon-avr-s970h.webp', 'image/webp'),
                    '/style.css': ('style.css', 'text/css; charset=utf-8'),
                }[self.path]
                body = (STATIC / filename).read_bytes().replace(b'__CONTROL_TOKEN__', token.encode())
                return self.reply(200, body, content_type)
            if self.path == '/health':
                return self.reply(200, {'ok': True})
            if self.path == '/api/shields':
                try:
                    return self.reply(200, shields.snapshot() if shields else {'devices': []})
                except (OSError, ValueError, RuntimeError):
                    return self.reply(503, {'error': 'SHIELD connection unavailable'})
            if self.path == '/api/avr':
                try:
                    return self.reply(200, avr.snapshot())
                except (OSError, ValueError, RuntimeError):
                    return self.reply(503, {'error': 'Receiver status unavailable. No settings changed.'})
            if self.path == '/api/pandora':
                try:
                    return self.reply(200, pandora.catalog())
                except (OSError, ValueError, HeosError):
                    return self.reply(503, {'error': 'Pandora stations unavailable. Check the HEOS app, then refresh.'})
            if self.path != '/api/snapshot':
                return self.reply(404, {'error': 'Not found'})
            try:
                with controller.lock:
                    result = controller.inventory()
                    for player in result['players']:
                        try:
                            player['state'] = controller.state(player['pid'])
                        except (OSError, ValueError, HeosError):
                            player['error'] = 'Device state unavailable'
                    result['controls_enabled'] = controller.client.allow_writes and controller.journal is not None
                    result['ducking'] = ducking.status() if ducking else {'enabled': False}
                return self.reply(200, result)
            except (OSError, ValueError, HeosError):
                return self.reply(503, {'error': 'HEOS gateway unavailable. No settings changed.'})

        def do_POST(self):
            origin = f'http://{self.headers.get("Host")}'
            if (not self.trusted_host() or self.headers.get('Origin') != origin or
                    not secrets.compare_digest(self.headers.get('X-Media-Token', ''), token)):
                return self.reply(403, {'error': 'Use the local media panel to control devices'})
            if self.path not in {'/api/control', '/api/speech', '/api/shield/control'}:
                return self.reply(404, {'error': 'Not found'})
            if self.headers.get('Content-Type') != 'application/json':
                return self.reply(415, {'error': 'JSON required'})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 4096:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(size))
                if self.path == '/api/shield/control':
                    if not controller.client.allow_writes or controller.journal is None:
                        return self.reply(403, {'error': 'Controls are disabled'})
                    if shields is None:
                        return self.reply(503, {'error': 'SHIELD not configured'})
                    return self.reply(200, shields.control(data))
                if self.path == '/api/speech':
                    if not ducking:
                        return self.reply(503, {'error': 'Ducking not enabled'})
                    if not isinstance(data, dict):
                        raise ValueError('JSON object required')
                    return self.reply(200, ducking.lease(data.get('action'), data.get('lease')))
                if not isinstance(data, dict) or type(data.get('pid')) is not int:
                    raise ValueError('An integer player ID is required')
                if not controller.client.allow_writes or controller.journal is None:
                    return self.reply(403, {'error': 'Controls are disabled'})
                if ducking:
                    ducking.manual(data['pid'])
                if data.get('action') == 'avr':
                    result = avr.control(data['pid'], data.get('value'))
                elif data.get('action') == 'pandora':
                    result = pandora.play(data['pid'], data.get('value'))
                else:
                    result = controller.control(data['pid'], data.get('action'), data.get('value'))
                return self.reply(200, result)
            except (ValueError, TypeError) as exc:
                return self.reply(400, {'error': str(exc)})
            except (OSError, RuntimeError) as exc:
                return self.reply(502, {'error': str(exc), 'retry': False})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server
