"""The old watch pipes are retired (2026-11-17): their routes answer "retired" and drive nothing."""
import io
import json
from types import SimpleNamespace

from api import retired_watch_pipe as retired


class _Handler:
    def __init__(self):
        self.status = None
        self.headers = {}
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.headers[key] = value

    def end_headers(self):
        pass


def _call(path, method):
    handler = _Handler()
    assert retired.handle(handler, SimpleNamespace(path=path, query=''), method) is True
    return handler.status, json.loads(handler.wfile.getvalue()), handler.headers


def test_presentation_poll_gets_no_turn_so_the_old_watch_panel_never_opens():
    status, body, headers = _call('/api/phone-watch/ptt/presentation', 'GET')
    assert status == 200
    assert body == {'turn': None, 'retired': True}
    assert headers['Cache-Control'] == 'no-store'


def test_every_other_old_route_is_gone():
    for path, method in [
        ('/api/phone-watch/ptt/presentation', 'POST'),
        ('/api/phone-watch/ptt/output', 'POST'),
        ('/api/phone-watch/ptt/ingress', 'POST'),
        ('/api/phone-watch/ptt/audio/abc', 'GET'),
        ('/api/biggy/voicegate/feed', 'GET'),
        ('/api/biggy/voicegate/destination', 'POST'),
    ]:
        status, body, _ = _call(path, method)
        assert status == 410, (path, method)
        assert body['retired'] is True and 'VoiceModule' in body['error']

