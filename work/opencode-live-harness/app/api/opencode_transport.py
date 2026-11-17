"""Native OpenCode client for Biggy's persistent authenticated loopback engine."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import queue
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request


class OpenCodeProcess:
    """A conversation connection, not an additional agent execution loop.

    The existing launchd service owns the native engine. Closing this connection
    never terminates background sessions or changes native tool permissions.
    """
    def __init__(self, *, workspace, settings, profile_home):
        self.session_id = None
        self.native_session_id = None
        self.events = queue.Queue()
        self._response = None
        self._closed = False
        self.submit_lock = threading.Lock()
        self.process = None  # Compatibility with existing cancellation observers.
        self.workspace = str(Path(workspace).resolve())
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        cfg = json.loads((Path.home()/'.config/opencode/biggy-runtime.json').read_text())
        self.base = cfg['base_url']
        if self.base != 'http://127.0.0.1:4096':
            raise ValueError('OpenCode management endpoint does not match its installed loopback service')
        self._auth = 'Basic ' + base64.b64encode(('opencode:' + cfg['password']).encode()).decode()
        if not self.request('GET', '/global/health').get('healthy'):
            raise RuntimeError('The native OpenCode service is unavailable')
        native = self.request('GET', '/config')
        provider = native.get('provider', {}).get('lmstudio', {})
        if provider.get('options', {}).get('baseURL') != settings['base_url']:
            raise ValueError('The selected model endpoint differs from the installed OpenCode provider; update its connection first')
        if settings['model'] not in provider.get('models', {}):
            raise ValueError('The selected model is not yet configured in OpenCode')

    def request(self, method, path, body=None):
        url = self.base + path + ('&' if '?' in path else '?') + urllib.parse.urlencode({'directory': self.workspace})
        req = urllib.request.Request(url, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Content-Type': 'application/json', 'Authorization': self._auth})
        try:
            with self._opener.open(req, timeout=15) as response:
                data = response.read()
                return json.loads(data) if data else None
        except urllib.error.HTTPError as exc:
            raise RuntimeError('OpenCode ' + method + ' ' + path + ' returned HTTP ' + str(exc.code)) from None

    def subscribe(self):
        req = urllib.request.Request(self.base + '/event?' + urllib.parse.urlencode({'directory': self.workspace}),
            headers={'Authorization': self._auth, 'Accept': 'text/event-stream'})
        self._response = self._opener.open(req, timeout=30)

        def read():
            data = []
            try:
                for raw in self._response:
                    line = raw.decode('utf-8').rstrip('\r\n')
                    if line.startswith('data:'):
                        data.append(line[5:].lstrip())
                    elif not line and data:
                        self.events.put(json.loads('\n'.join(data)))
                        data = []
            except Exception as exc:
                if not self._closed:
                    self.events.put({'type': 'transport.error', 'error': type(exc).__name__})
            finally:
                self.events.put({'type': 'transport.closed'})
        threading.Thread(target=read, daemon=True).start()

    def interrupt(self, reason=None):
        with self.submit_lock:
            try:
                if self.native_session_id and not self._closed:
                    self.request('POST', '/session/' + self.native_session_id + '/abort')
            finally:
                self.close()

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._response:
            # Unblock only this SSE reader. The native engine and its other
            # sessions stay alive; no per-turn process kill or hidden work cap.
            try:
                self._response.fp.raw._sock.shutdown(socket.SHUT_RDWR)
            except (AttributeError, OSError):
                pass
            self._response.close()
