"""HEPHAESTUS > ROSPIDER pane, SIMULATIONS view (owner 2026-12-06 08:06).

The simulator lives on the HEPHAESTUS VM on Plato (192.168.0.160): WSL2 Ubuntu 24.04, ROS 2 Jazzy, Gazebo Harmonic and
ENTECH's ROSpider simulation workspace, with a small manager (simd.py, port 8765 inside the VM) that starts and stops
catalog simulations. This module is the same-origin door to it (the GUI's CSP only allows connect-src self). The manager
is reached through an SSH tunnel to Smedley's loopback; nothing is opened on the VM's LAN address.

  GET  /api/hephaestus/sim/status     manager status, or host state when the manager is not running
  GET  /api/hephaestus/sim/snapshot   latest simulated camera frame (JPEG)
  POST /api/hephaestus/sim/power      {"on": true|false}   start the manager over SSH / shut WSL down to free the VM's memory
  POST /api/hephaestus/sim/start      {"id": "<catalog id>"}
  POST /api/hephaestus/sim/stop
  POST /api/hephaestus/sim/drive      {"vx", "vy", "wz"}    simulated robot only

Nothing here talks to the real robot: the Jetson and hep_supervisor are a different route (hephaestus_bridge).
"""
import json
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

VM_ADDR = '192.168.0.160'
VM_SSH = f'Flabouy@{VM_ADDR}'
SIMD_PORT = 8765                       # the manager's port inside the VM (never opened on the LAN)
TUNNEL_PORT = 28765                    # Smedley loopback end of the SSH tunnel to it (18765 is the Workspace tunnel)
SIMD = f'http://127.0.0.1:{TUNNEL_PORT}'
SSH_OPTS = ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=6', '-o', 'LogLevel=ERROR', '-o', 'ServerAliveInterval=30',
            '-o', 'ExitOnForwardFailure=yes', '-L', f'127.0.0.1:{TUNNEL_PORT}:127.0.0.1:{SIMD_PORT}']
START_CMD = 'wsl.exe -d Ubuntu-24.04 -u heph -- bash -lc "exec ~/hephaestus_sim/run_simd.sh"'

_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open     # LAN: never through a proxy
_lock = threading.Lock()
_power = {'proc': None, 't': 0.0}


def _simd(path, body=None, timeout=4):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(SIMD + path, data=data, headers={'Content-Type': 'application/json'} if data else {})
    with _open(req, timeout=timeout) as r:
        return r.status, r.headers.get('Content-Type', ''), r.read()


def _vm_up():
    try:
        socket.create_connection((VM_ADDR, 22), timeout=1.5).close()
        return True
    except OSError:
        return False


def _status(handler, respond):
    try:
        _, _, raw = _simd('/status', timeout=3)
        out = json.loads(raw)
        out['manager'] = True
        return respond(handler, out)
    except (OSError, ValueError):
        pass
    with _lock:
        starting = _power['proc'] is not None and _power['proc'].poll() is None and time.time() - _power['t'] < 90
    return respond(handler, {'ok': True, 'manager': False, 'vm': _vm_up(), 'starting': starting, 'running': None, 'catalog': []})


def _snapshot(handler):
    try:
        code, ctype, raw = _simd('/snapshot', timeout=4)
    except urllib.error.HTTPError as e:
        code, ctype, raw = e.code, 'application/json', e.read()
    except OSError:
        code, ctype, raw = 502, 'application/json', b'{"ok": false, "error": "simulation host not answering"}'
    handler.send_response(code)
    handler.send_header('Content-Type', ctype or 'application/octet-stream')
    handler.send_header('Content-Length', str(len(raw)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(raw)
    return True


def _power_set(on):
    if on:
        with _lock:
            p = _power['proc']
            if p is not None and p.poll() is None:
                return {'ok': True, 'reason': 'already starting'}
            # One SSH session does two jobs: it keeps WSL (and the manager) alive, and it carries the manager's port to
            # Smedley's loopback, so no port is opened on the VM. It outlives this request and a GUI restart.
            _power['proc'] = subprocess.Popen(['ssh', *SSH_OPTS, VM_SSH, START_CMD], stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            _power['t'] = time.time()
        return {'ok': True, 'reason': 'starting'}
    try:
        _simd('/stop', {}, timeout=20)
    except OSError:
        pass
    r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=6', '-o', 'LogLevel=ERROR', VM_SSH, 'wsl.exe --shutdown'],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=40)
    with _lock:
        _power['proc'] = None
    return {'ok': r.returncode == 0, 'reason': 'simulation host shut down' if r.returncode == 0 else 'shutdown failed'}


def handle_get(handler, parsed, respond):
    p = parsed.path
    if p == '/api/hephaestus/sim/status':
        return _status(handler, respond)
    if p == '/api/hephaestus/sim/snapshot':
        return _snapshot(handler)
    return respond(handler, {'ok': False, 'error': 'not found'}, status=404)


def handle_post(handler, parsed, body, respond):
    p = parsed.path
    body = body if isinstance(body, dict) else {}
    try:
        if p == '/api/hephaestus/sim/power':
            return respond(handler, _power_set(bool(body.get('on'))))
        if p == '/api/hephaestus/sim/start':
            fwd, t = ('/start', {'id': str(body.get('id') or '')[:40]}), 60
        elif p == '/api/hephaestus/sim/stop':
            fwd, t = ('/stop', {}), 30
        elif p == '/api/hephaestus/sim/drive':
            num = lambda k: float(body.get(k) or 0)
            fwd, t = ('/drive', {'vx': num('vx'), 'vy': num('vy'), 'wz': num('wz')}), 3
        else:
            return respond(handler, {'ok': False, 'error': 'not found'}, status=404)
    except (TypeError, ValueError, subprocess.SubprocessError, OSError) as e:
        return respond(handler, {'ok': False, 'reason': str(e)}, status=400)
    try:
        _, _, raw = _simd(fwd[0], fwd[1], timeout=t)
        return respond(handler, json.loads(raw))
    except urllib.error.HTTPError as e:
        try:
            return respond(handler, json.loads(e.read()), status=e.code)
        except ValueError:
            return respond(handler, {'ok': False, 'reason': f'manager error {e.code}'}, status=502)
    except (OSError, ValueError):
        return respond(handler, {'ok': False, 'reason': 'simulation host not answering'}, status=502)
