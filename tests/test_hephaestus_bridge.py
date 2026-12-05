"""HEPHAESTUS > ROSPIDER pane server side: model serving, path safety, upgrade checks (no Jetson needed)."""
import base64
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from urllib.request import urlopen
from urllib.error import HTTPError

import pytest

from api import hephaestus_bridge as hb


def _respond(handler, obj, status=200):
    body = json.dumps(obj).encode()
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
    return True


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        hb.handle(self, urlparse(self.path), _respond)

    def log_message(self, *a):
        pass


@pytest.fixture()
def server(tmp_path, monkeypatch):
    model = tmp_path / 'model'
    (model / 'meshes' / 'body').mkdir(parents=True)
    (model / 'rospider.urdf').write_text('<robot name="rospider"/>')
    (model / 'meshes' / 'body' / 'base_link.STL').write_bytes(b'solid x\nendsolid x\n')
    (tmp_path / 'secret.txt').write_text('nope')
    monkeypatch.setattr(hb, 'MODEL_DIR', str(model))
    monkeypatch.setattr(hb, 'JETSON_ADDRS', ('127.0.0.1',))
    monkeypatch.setattr(hb, 'BRIDGE_PORT', _free_port())
    monkeypatch.setattr(hb, 'CAMERA_PORT', _free_port())
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}'
    srv.shutdown()


def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _code(url):
    try:
        return urlopen(url, timeout=5).status
    except HTTPError as e:
        return e.code


def test_model_files_served(server):
    r = urlopen(server + '/api/hephaestus/model/rospider.urdf', timeout=5)
    assert r.status == 200 and b'rospider' in r.read()
    r = urlopen(server + '/api/hephaestus/model/meshes/body/base_link.STL', timeout=5)
    assert r.headers['Content-Type'] == 'model/stl'


def test_model_path_escape_refused(server):
    assert _code(server + '/api/hephaestus/model/../secret.txt') == 404
    assert _code(server + '/api/hephaestus/model/meshes/../../secret.txt') == 404
    assert _code(server + '/api/hephaestus/model/%2e%2e/secret.txt') == 404


def test_bridge_requires_upgrade(server):
    assert _code(server + '/api/hephaestus/bridge') == 400


def test_bridge_reports_unreachable_jetson(server):
    host, port = urlparse(server).hostname, urlparse(server).port
    s = socket.create_connection((host, port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f'GET /api/hephaestus/bridge HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n'
               f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
    assert b' 502 ' in s.recv(200).split(b'\r\n', 1)[0]
    s.close()


def test_camera_topic_allow_list(server):
    assert _code(server + '/api/hephaestus/camera?topic=/etc/passwd') == 400


def test_status_reports_model_and_no_bridge(server):
    d = json.loads(urlopen(server + '/api/hephaestus/status', timeout=10).read())
    assert d['model'] is True and d['bridge'] is False
