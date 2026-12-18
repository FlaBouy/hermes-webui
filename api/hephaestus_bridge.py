"""
HEPHAESTUS > ROSPIDER pane server side (2026-12-05).

  GET /api/hephaestus/bridge            same-origin WebSocket relay to rosbridge on the Jetson (:9090).
                                         The GUI's CSP only allows connect-src self, so the pane talks to
                                         this route and the bytes are piped through unchanged.
  GET /api/hephaestus/model/<file>       robot model: rospider.urdf + meshes/** (generated from Hiwonder's
                                         rospider_description xacro, stored in ~/.hephaestus/model/rospider)
  GET /api/hephaestus/camera?topic=...   MJPEG relay from web_video_server on the Jetson (:8080)
  GET /api/hephaestus/status             which Jetson address answers and whether the bridge port is open
  GET /api/hephaestus/sim/...            SIMULATIONS view, handled in hephaestus_sim.py (HEPHAESTUS VM, not the robot)

The Jetson is tried on Ethernet first, then Wi-Fi (same order as the Lab SSH route).
Commands are not interpreted here: authority, limits and STOP live in hep_supervisor on the robot.
"""
import mimetypes
import os
import select
import socket
import threading
import time
from urllib.parse import parse_qs, quote

JETSON_ADDRS = ('192.168.0.39', '192.168.0.90')
BRIDGE_PORT, CAMERA_PORT = 9090, 8080
MODEL_DIR = os.path.expanduser('~/.hephaestus/model/rospider')
CONNECT_TIMEOUT = 1.5
LAN_PROBE = 0.4
CAMERA_TOPIC_ALLOW = ('/depth_cam/rgb/image_raw', '/depth_cam/rgb0/image_raw', '/image_raw', '/usb_cam/image_raw')

_last_good = {'addr': None, 't': 0.0}
_lock = threading.Lock()


def _connect(port):
    """Open a TCP connection to the Jetson: Ethernet whenever it answers, Wi-Fi otherwise.
    LAN is probed with a short timeout so a pulled cable costs at most LAN_PROBE seconds."""
    err = None
    for addr in JETSON_ADDRS:
        try:
            t = LAN_PROBE if addr == JETSON_ADDRS[0] else CONNECT_TIMEOUT
            s = socket.create_connection((addr, port), timeout=t)
            with _lock:
                _last_good.update(addr=addr, t=time.time())
            return s, addr
        except OSError as e:
            err = e
    raise OSError(f'Jetson not reachable on {", ".join(JETSON_ADDRS)} port {port}: {err}')


def _plain(handler, code, text):
    body = text.encode()
    handler.send_response(code)
    handler.send_header('Content-Type', 'text/plain; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body)


def _pipe(a, b):
    """Copy bytes both ways until either side closes."""
    socks = [a, b]
    try:
        while True:
            r, _, x = select.select(socks, [], socks, 30)
            if x:
                return
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except OSError:
        return


def _bridge(handler):
    h = handler.headers
    if (h.get('Upgrade', '').lower() != 'websocket') or not h.get('Sec-WebSocket-Key'):
        return _plain(handler, 400, 'WebSocket upgrade required')
    try:
        up, addr = _connect(BRIDGE_PORT)
    except OSError as e:
        return _plain(handler, 502, str(e))
    # Forward the browser's handshake to rosbridge; rosbridge answers with the 101 and the accept key.
    lines = [f'GET / HTTP/1.1', f'Host: {addr}:{BRIDGE_PORT}', 'Upgrade: websocket', 'Connection: Upgrade',
             f'Sec-WebSocket-Key: {h.get("Sec-WebSocket-Key")}',
             f'Sec-WebSocket-Version: {h.get("Sec-WebSocket-Version", "13")}']
    if h.get('Sec-WebSocket-Protocol'):
        lines.append(f'Sec-WebSocket-Protocol: {h.get("Sec-WebSocket-Protocol")}')
    try:
        up.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode())
        up.settimeout(CONNECT_TIMEOUT * 2)
        resp = b''
        while b'\r\n\r\n' not in resp and len(resp) < 8192:
            chunk = up.recv(4096)
            if not chunk:
                break
            resp += chunk
        if not resp.startswith(b'HTTP/1.1 101'):
            up.close()
            return _plain(handler, 502, 'rosbridge refused the WebSocket: ' + resp.split(b'\r\n', 1)[0].decode(errors='replace'))
        up.settimeout(None)
        handler.close_connection = True
        handler.wfile.flush()
        client = handler.connection
        client.sendall(resp)                 # 101 + any first frames that arrived with it
        client.settimeout(None)
        # A browser sends no frames before it has the 101, so nothing is left in handler.rfile.
        _pipe(client, up)
    finally:
        try:
            up.close()
        except OSError:
            pass
    return True


def _model(handler, rel):
    rel = rel.lstrip('/')
    base = os.path.realpath(MODEL_DIR)
    path = os.path.realpath(os.path.join(base, rel))
    if not path.startswith(base + os.sep) or not os.path.isfile(path):
        return _plain(handler, 404, 'not found')
    if not (rel == 'rospider.urdf' or rel.startswith('meshes/')):
        return _plain(handler, 404, 'not found')
    ctype = 'application/xml' if path.endswith('.urdf') else (
        'model/stl' if path.lower().endswith('.stl') else mimetypes.guess_type(path)[0] or 'application/octet-stream')
    st = os.stat(path)
    etag = f'"{int(st.st_mtime)}-{st.st_size}"'
    if handler.headers.get('If-None-Match') == etag:
        handler.send_response(304)
        handler.send_header('ETag', etag)
        handler.end_headers()
        return True
    handler.send_response(200)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Content-Length', str(st.st_size))
    handler.send_header('ETag', etag)
    handler.send_header('Cache-Control', 'private, max-age=3600')
    handler.end_headers()
    with open(path, 'rb') as f:
        while True:
            b = f.read(262144)
            if not b:
                break
            handler.wfile.write(b)
    return True


def _camera(handler, parsed):
    topic = (parse_qs(parsed.query).get('topic') or [CAMERA_TOPIC_ALLOW[0]])[0]
    if topic not in CAMERA_TOPIC_ALLOW:
        return _plain(handler, 400, 'topic not allowed')
    try:
        up, addr = _connect(CAMERA_PORT)
    except OSError as e:
        return _plain(handler, 502, str(e))
    try:
        up.sendall((f'GET /stream?topic={quote(topic)}&type=mjpeg&quality=60 HTTP/1.1\r\n'
                    f'Host: {addr}:{CAMERA_PORT}\r\nConnection: close\r\n\r\n').encode())
        handler.close_connection = True
        handler.wfile.flush()
        _pipe(handler.connection, up)
    finally:
        up.close()
    return True


def _status(handler, respond):
    out = {'bridge': False, 'addr': None, 'camera': False}
    try:
        s, addr = _connect(BRIDGE_PORT)
        s.close()
        out.update(bridge=True, addr=addr, via='LAN' if addr == JETSON_ADDRS[0] else 'Wi-Fi')
    except OSError as e:
        out['error'] = str(e)
    if out['addr']:
        try:
            socket.create_connection((out['addr'], CAMERA_PORT), timeout=CONNECT_TIMEOUT).close()
            out['camera'] = True
        except OSError:
            pass
    out['model'] = os.path.isfile(os.path.join(MODEL_DIR, 'rospider.urdf'))
    return respond(handler, out)


def handle(handler, parsed, respond):
    p = parsed.path
    if p.startswith('/api/hephaestus/sim/'):             # SIMULATIONS view: simulator on the HEPHAESTUS VM (2026-12-06)
        from api.hephaestus_sim import handle_get as _sim
        return _sim(handler, parsed, respond) or True
    if p == '/api/hephaestus/map/status':             # LIDAR tab mapping controls (2026-12-11)
        from api.hephaestus_map import handle_get as _map
        return _map(handler, parsed, respond) or True
    if p == '/api/hephaestus/bridge':
        return _bridge(handler) or True
    if p.startswith('/api/hephaestus/model/'):
        return _model(handler, p[len('/api/hephaestus/model/'):]) or True
    if p == '/api/hephaestus/camera':
        return _camera(handler, parsed) or True
    if p == '/api/hephaestus/status':
        return _status(handler, respond)
    return _plain(handler, 404, 'not found') or True
