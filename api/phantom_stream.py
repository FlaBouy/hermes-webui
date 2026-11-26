"""Phantom live mirror (Rick 2026-11-21: "I want to see everything immediately in the GUI").

The phone streams its screen as H.264 video; this relays it to the Phantom pane, which decodes it in the browser.
Engine: scrcpy's device-side server (scrcpy 5.0.1, Homebrew, Apache-2.0), chosen for the lowest latency. It runs on
the phone as the shell user over adb, so Android shows no screen-recording prompt. Video only: no audio, no control
socket, nothing typed. Started when the first viewer connects; stopped 15 s after the last one leaves.

Wire format to the browser (one frame after another, big-endian):  type u8 | size u32 | payload
  1 session (payload: width u32, height u32)   2 codec config (SPS/PPS)   3 key frame   4 delta frame

Routes (GUI session auth, see api/routes.py):
  GET  /api/biggy/pa/phantom/stream    the live video
  POST /api/biggy/pa/phantom/input     Rick's own tap/swipe/key on the mirror (normalised 0..1 coordinates)
"""
import json
import os
import queue
import random
import socket
import struct
import subprocess
import threading
import time

SERVER_JAR = '/opt/homebrew/share/scrcpy/scrcpy-server'
SERVER_VERSION = '5.0.1'                # must match the jar exactly (the server refuses otherwise)
REMOTE_JAR = '/data/local/tmp/biggy-phantom-stream.jar'
MAX_SIZE, MAX_FPS, BIT_RATE = 1280, 60, 6_000_000
IDLE_STOP_S = 15.0
LOCK_WATCH_S = 600.0                    # how long an open pane keeps checking whether the lock screen cleared
CODEC_H264 = 0x68323634

SESSION, CONFIG, KEY, DELTA = 1, 2, 3, 4


def _adb():
    from api import pa_phone_device
    path = pa_phone_device.adb_path()
    if not path:
        raise RuntimeError('adb is not installed')
    return path


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _read(sock, n):
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise EOFError('stream ended')
        data += chunk
    return bytes(data)


def frame(kind, payload=b''):
    return struct.pack('>BI', kind, len(payload)) + payload


def parse_packet(header):
    """12-byte scrcpy packet header -> (kind, size, session_size). session_size is (w, h) for a session packet."""
    if header[0] & 0x80:
        width, height = struct.unpack('>II', header[4:12])
        return SESSION, 0, (width, height)
    flags = struct.unpack('>Q', header[:8])[0]
    size = struct.unpack('>I', header[8:12])[0]
    kind = CONFIG if flags & (1 << 62) else KEY if flags & (1 << 61) else DELTA
    return kind, size, None


class Relay:
    def __init__(self):
        self._lock = threading.Lock()
        self._viewers = []
        self._thread = None
        self._proc = None
        self._device = ''
        self._port = 0
        self._last_viewer_left = 0.0
        self._session = b''          # cached so a new viewer starts at once
        self._config = b''
        self._gop = []               # key frame and the deltas after it
        self.started_at = 0.0
        self.error = ''
        self.screen = ''             # 'locked' while the phone sits at its lock screen, else ''
        self._waking = False

    # ---- viewers
    def attach(self, device):
        q = queue.Queue(maxsize=240)
        with self._lock:
            running = self._thread is not None and self._thread.is_alive()
            if running and self._device != device:
                raise RuntimeError('current stream belongs to a different phone')
            if not running:
                self._session, self._config, self._gop = b'', b'', []
            for item in ([self._session] if self._session else []) + ([self._config] if self._config else []) + self._gop:
                q.put_nowait(item)
            self._viewers.append(q)
            running = self._thread is not None and self._thread.is_alive()
            if not running:
                self._device = device
                self._session, self._config, self._gop = b'', b'', []
                self._thread = threading.Thread(target=self._run, name='phantom-stream', daemon=True)
                self._thread.start()
        return q

    def detach(self, q):
        with self._lock:
            if q in self._viewers:
                self._viewers.remove(q)
            if not self._viewers:
                self._last_viewer_left = time.monotonic()

    def _broadcast(self, item, kind):
        with self._lock:
            if kind == SESSION:
                self._session = item
            elif kind == CONFIG:
                self._config, self._gop = item, []
            elif kind == KEY:
                self._gop = [item]
            elif self._gop and len(self._gop) < 600:
                self._gop.append(item)
            for q in list(self._viewers):
                try:
                    q.put_nowait(item)
                except queue.Full:            # a viewer that cannot keep up is dropped; its page reconnects
                    self._viewers.remove(q)
                    q.put(None)

    def status(self):
        with self._lock:
            return {'running': bool(self._thread and self._thread.is_alive()), 'viewers': len(self._viewers),
                    'device': self._device, 'error': self.error, 'screen': self.screen}

    # ---- sleeping phone (Rick 2026-11-26: untethered, the pane sat on its loading screen until he woke the phone)
    def wake(self, device):
        """A sleeping screen sends no video. Wake it when a viewer arrives, then report the lock screen until it clears.

        Wakes only: never unlocks. Off USB the phone's stay-awake setting does not apply, so this is the normal case."""
        with self._lock:
            if self._waking:
                return
            self._waking = True
        try:
            from api import pa_phone_screen
            pa_phone_screen.wake(device)
            deadline = time.monotonic() + LOCK_WATCH_S
            while True:
                self.screen = 'locked' if pa_phone_screen.locked(device) else ''
                with self._lock:
                    watching = bool(self._viewers) and self._device == device
                if not self.screen or not watching or time.monotonic() > deadline:
                    break
                time.sleep(3.0)
        except Exception:                       # noqa: BLE001 - best effort; the stream itself reports a lost phone
            pass
        finally:
            self.screen = '' if not self._viewers else self.screen
            with self._lock:
                self._waking = False

    # ---- the stream
    def _start_server(self):
        adb, device = _adb(), self._device
        scid = '%08x' % random.randrange(1, 0x7FFFFFFF)
        self._port = _free_port()
        subprocess.run([adb, '-s', device, 'push', SERVER_JAR, REMOTE_JAR], capture_output=True, timeout=30, check=True)
        subprocess.run([adb, '-s', device, 'forward', 'tcp:%d' % self._port, 'localabstract:scrcpy_' + scid],
                       capture_output=True, timeout=10, check=True)
        args = ['scid=' + scid, 'tunnel_forward=true', 'audio=false', 'control=false', 'cleanup=true',
                'video_codec=h264', 'max_size=%d' % MAX_SIZE, 'max_fps=%d' % MAX_FPS, 'video_bit_rate=%d' % BIT_RATE,
                'video_codec_options=i-frame-interval:int=2', 'send_device_meta=false', 'log_level=warn']
        self._proc = subprocess.Popen([adb, '-s', device, 'shell', 'CLASSPATH=' + REMOTE_JAR, 'app_process', '/',
                                       'com.genymobile.scrcpy.Server', SERVER_VERSION, *args],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _connect(self):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            sock = socket.create_connection(('127.0.0.1', self._port), timeout=5)
            try:
                _read(sock, 1)                  # dummy byte: the server is really there (a forward alone accepts)
                return sock
            except (EOFError, OSError):
                sock.close()
                time.sleep(0.15)
        raise RuntimeError('the phone did not start its video stream')

    def _stop_server(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
        if self._port:
            subprocess.run([_adb(), '-s', self._device, 'forward', '--remove', 'tcp:%d' % self._port],
                           capture_output=True, timeout=10, check=False)
            self._port = 0

    def _run(self):
        sock = None
        try:
            self.error = ''
            self._start_server()
            sock = self._connect()
            sock.settimeout(None)               # a still screen sends nothing for a long time; that is fine
            if struct.unpack('>I', _read(sock, 4))[0] != CODEC_H264:
                raise RuntimeError('unexpected video codec')
            self.started_at = time.time()
            stopping = threading.Event()

            def watchdog():                     # no viewers for IDLE_STOP_S: close the socket to end the read loop
                while not stopping.wait(1.0):
                    with self._lock:
                        idle = not self._viewers and time.monotonic() - self._last_viewer_left > IDLE_STOP_S
                    if idle:
                        stopping.set()
                        try:
                            sock.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
            threading.Thread(target=watchdog, name='phantom-stream-idle', daemon=True).start()
            try:
                while True:
                    kind, size, session = parse_packet(_read(sock, 12))
                    if kind == SESSION:
                        self._broadcast(frame(SESSION, struct.pack('>II', *session)), SESSION)
                    else:
                        payload = _read(sock, size)
                        # Source-observed wall time follows the original packet even through cached GOP replay.
                        timed = frame(5, struct.pack('>d', time.time()*1000)) if kind in (KEY, DELTA) else b''
                        self._broadcast(timed + frame(kind, payload), kind)
            except (EOFError, OSError):
                if not stopping.is_set():
                    raise
            finally:
                stopping.set()
        except Exception as exc:                # noqa: BLE001 - reported to the pane, never raised into a request
            self.error = '%s: %s' % (type(exc).__name__, str(exc)[:160])
        finally:
            if sock:
                sock.close()
            self._stop_server()
            with self._lock:
                for q in self._viewers:
                    q.put(None)
                self._viewers.clear()
                self._thread = None


RELAY = Relay()


def _device():
    from api import pa_phone_agent
    return pa_phone_agent._device()


def stream(handler):
    """Hold the response open and write video frames as they arrive. Ends when the page goes away."""
    try:
        device = _device()
        q = RELAY.attach(device)
    except Exception:
        handler.send_response(503)
        handler.send_header('Content-Length', '0')
        handler.end_headers()
        return
    threading.Thread(target=RELAY.wake, args=(device,), name='phantom-wake', daemon=True).start()
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/octet-stream')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Connection', 'close')
    handler.send_header('X-Accel-Buffering', 'no')
    handler.send_header('X-Biggy-Phone-Device', device)
    handler.send_header('X-Biggy-Phone-Stream', __import__('uuid').uuid4().hex)
    handler.end_headers()
    try:
        while True:
            try:
                item = q.get(timeout=20)
            except queue.Empty:
                continue
            if item is None:
                break
            handler.wfile.write(item)
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    finally:
        RELAY.detach(q)


_size = {'device': '', 'wh': (0, 0), 'at': 0.0}


def _dimensions(device):
    if _size['device'] != device or time.monotonic() - _size['at'] > 5:
        from api.pa_phone_screen import dimensions
        _size.update(device=device, wh=dimensions(device), at=time.monotonic())
    return _size['wh']


def _coord(value, span):
    value = float(value)
    if not 0.0 <= value <= 1.0:
        raise ValueError('coordinate out of range')
    return str(round(value * (span - 1)))


def owner_input(body):
    """Rick's own hand on the mirror. Not Biggy: Stop does not apply, and the tap lock is Biggy's, not Rick's."""
    from api import pa_phone_device
    device = _device()
    kind = body.get('kind')
    if kind == 'key':
        code = {'back': '4', 'home': '3', 'recents': '187'}.get(body.get('key'))
        if not code:
            raise ValueError('unknown key')
        pa_phone_device.run(['-s', device, 'shell', 'input', 'keyevent', code])
        return {'ok': True}
    width, height = _dimensions(device)
    if kind == 'tap':
        pa_phone_device.run(['-s', device, 'shell', 'input', 'tap', _coord(body.get('x'), width), _coord(body.get('y'), height)])
        return {'ok': True}
    if kind == 'swipe':
        ms = str(max(60, min(1500, int(body.get('ms') or 220))))
        pa_phone_device.run(['-s', device, 'shell', 'input', 'swipe', _coord(body.get('x'), width), _coord(body.get('y'), height),
                             _coord(body.get('end_x'), width), _coord(body.get('end_y'), height), ms])
        return {'ok': True}
    raise ValueError('unknown input')


def handle_input(handler):
    from api.helpers import j
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 < length <= 1024:
            raise ValueError('size')
        body = json.loads(handler.rfile.read(length))
        if not isinstance(body, dict):
            raise ValueError('shape')
        return j(handler, owner_input(body))
    except Exception:                           # noqa: BLE001
        return j(handler, {'error': 'Phone input failed. Check the phone is connected and unlocked.'}, status=400)
