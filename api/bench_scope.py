"""TOOLS > INSTRUMENTS > OSCILLOSCOPE, live (Rick 2026-12-15 03:55: "get both the Oscope and Signal Generator online").

The Siglent SDS814X HD on the bench LAN, reached by SCPI over its raw socket (port 5025). The scope's address is not
reserved in the router (it moved from .57 to .58 on Dec 15), so it is found by the name it announces,
SDS814XHD.local, each time the cached address stops answering.

GET  /api/biggy/bench/scope?part=status   -> {online, host, idn}
GET  /api/biggy/bench/scope?part=screen   -> the scope's screen as PNG (:PRINt? PNG)
POST /api/biggy/bench/scope {"cmd": "..."} -> {reply} for a query, {sent: true} otherwise

One request at a time goes to the instrument. Commands are plain single-line SCPI; binary transfers (screen dumps,
waveform data) only through part=screen.
"""
import json
import os
import re
import socket
import threading
import time

NAME = 'SDS814XHD.local'
PORT = 5025
_lock = threading.Lock()
_write_lock = threading.Lock()   # review 81: one write's drain, send and error read happen together; error-queue reads wait
_host = {'ip': None, 'at': 0.0}
_LINE = re.compile(r'^[\x20-\x7e]{1,200}$')
_BINARY = re.compile(r'(^|[;:])\s*(PRIN|SCDP|WAV(EFORM)?:DATA|WF\?|MSAV|STOR)', re.I)


def _resolve(fresh=False):
    if not fresh and _host['ip'] and time.monotonic() - _host['at'] < 300:
        return _host['ip']
    try:
        ip = socket.getaddrinfo(NAME, PORT, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except OSError:
        return None
    _host.update(ip=ip, at=time.monotonic())
    return ip


def _connect():
    for fresh in (False, True):                     # the cached address first; on failure look the name up again
        ip = _resolve(fresh)
        if not ip:
            continue
        try:
            return socket.create_connection((ip, PORT), timeout=3), ip
        except OSError:
            _host['ip'] = None
    raise OSError('Oscilloscope not found on the network (%s)' % NAME)


def _query(cmd, read, timeout=4.0):
    with _lock:
        s, ip = _connect()
        try:
            s.sendall(cmd.encode('ascii') + b'\n')
            if not read:
                return None
            s.settimeout(timeout)
            buf = b''
            while not buf.endswith(b'\n') and len(buf) < 65536:
                c = s.recv(4096)
                if not c:
                    break
                buf += c
            return buf.decode('ascii', 'replace').strip()
        finally:
            s.close()


def _screen(timeout=8.0):
    """The screen as PNG: read until the PNG's IEND chunk (the reply has no length header)."""
    with _lock:
        s, ip = _connect()
        try:
            s.sendall(b':PRINt? PNG\n')
            s.settimeout(timeout)
            buf = b''
            t0 = time.monotonic()
            while time.monotonic() - t0 < timeout and len(buf) < 8_000_000:
                c = s.recv(1 << 16)
                if not c:
                    break
                buf += c
                k = buf.find(b'IEND')
                if k >= 0 and len(buf) >= k + 8:        # IEND + its CRC
                    break
        finally:
            s.close()
    i, k = buf.find(b'\x89PNG'), buf.find(b'IEND')
    if i < 0 or k < 0:
        raise OSError('incomplete screen image')
    return buf[i:k + 8]


# What the face shows, read back from the instrument (one request, queries in turn).
STATE_QUERIES = [('run', ':TRIGger:STATus?'), ('tmode', ':TRIGger:MODE?'), ('tsrc', ':TRIGger:EDGE:SOURce?'),
                 ('tslope', ':TRIGger:EDGE:SLOPe?'), ('tlevel', ':TRIGger:EDGE:LEVel?'), ('tb', ':TIMebase:SCALe?'),
                 ('tdelay', ':TIMebase:DELay?'), ('acq', ':ACQuire:TYPE?'), ('meas', ':MEASure?'),
                 ('msrc', ':MEASure:SIMPle:SOURce?')] + [
    (f'c{n}{k}', f':CHANnel{n}:{q}?') for n in (1, 2, 3, 4)
    for k, q in (('on', 'SWITch'), ('scale', 'SCALe'), ('offset', 'OFFSet'), ('coup', 'COUPling'), ('probe', 'PROBe'))]


def read_state():
    out = {}
    with _lock:
        s, ip = _connect()
        try:
            s.settimeout(3)
            f = s.makefile('rb')
            for key, q in STATE_QUERIES:
                s.sendall(q.encode() + b'\n')
                out[key] = f.readline(4096).decode('ascii', 'replace').strip()
        finally:
            s.close()
    return out


SEQ_FILE = os.path.expanduser('~/.config/biggy/scope-sequences.json')


def seqs_load():
    try:
        with open(SEQ_FILE, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def seqs_save(d):
    if not isinstance(d, dict) or len(d) > 200 or any(
            not isinstance(k, str) or not re.fullmatch(r'[A-Za-z0-9 _.-]{1,40}', k) or not isinstance(v, list) or len(v) > 200
            or any(not isinstance(x, str) or not _LINE.match(x) for x in v) for k, v in d.items()):
        return False
    os.makedirs(os.path.dirname(SEQ_FILE), exist_ok=True)
    tmp = SEQ_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(d, fh, indent=1)
    os.replace(tmp, SEQ_FILE)
    return True


def status():
    try:
        idn = _query('*IDN?', True)
        return {'online': bool(idn and 'SDS8' in idn), 'host': _host['ip'], 'idn': idn}
    except Exception as e:  # noqa: BLE001 - shown on the pane
        return {'online': False, 'host': None, 'idn': None, 'error': str(e)[:120]}


def handle(handler, parsed, method, respond):
    from urllib.parse import parse_qs
    if method == 'GET':
        part = (parse_qs(parsed.query).get('part') or [''])[0]
        if part == 'status':
            return respond(handler, status())
        if part == 'state':
            try:
                return respond(handler, read_state())
            except Exception as e:  # noqa: BLE001
                return respond(handler, {'error': str(e)[:120]}, status=503)
        if part == 'seqs':
            return respond(handler, {'seqs': seqs_load()})
        if part == 'screen':
            try:
                png = _screen()
            except Exception as e:  # noqa: BLE001
                return respond(handler, {'error': str(e)[:120]}, status=503)
            handler.send_response(200)
            handler.send_header('Content-Type', 'image/png')
            handler.send_header('Content-Length', str(len(png)))
            handler.send_header('Cache-Control', 'no-store')
            handler.end_headers()
            handler.wfile.write(png)
            return True
        return respond(handler, {'error': 'Unknown part.'}, status=404)
    if method != 'POST':
        return respond(handler, {'error': 'Unsupported method.'}, status=405)
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if not 1 <= size <= 400_000:
            return respond(handler, {'error': 'Invalid request.'}, status=400)
        body = json.loads(handler.rfile.read(size))
        cmd = body.get('cmd')
    except Exception:  # noqa: BLE001
        return respond(handler, {'error': 'Invalid request.'}, status=400)
    if 'seqs' in body:                                   # saved command sequences (Smedley file)
        return respond(handler, {'saved': True}) if seqs_save(body['seqs']) else respond(handler, {'error': 'Invalid sequences.'}, status=400)
    if not isinstance(cmd, str) or not _LINE.match(cmd) or _BINARY.search(cmd):
        return respond(handler, {'error': 'One line of SCPI text (no screen or waveform transfers here).'}, status=400)
    try:
        parts = [x for x in cmd.split(';') if x.strip()]
        if '?' in cmd and any('?' not in x for x in parts):     # review 83: a write hidden beside a query is never unchecked
            return respond(handler, {'error': 'Send writes and queries as separate lines.'}, status=400)
        if '?' in cmd:
            if re.search(r'SYST(em)?:ERR', cmd, re.I):
                with _write_lock:                    # never reads another write's error off the queue
                    return respond(handler, {'reply': _query(cmd, True)})
            return respond(handler, {'reply': _query(cmd, True)})
        # review 80: a write has no reply, so the scope's own error queue says whether it took it. Old errors (from the
        # face or an earlier line) are read off first, then the write, then the queue again.
        # review 109: a write never outlives its caller: the lock is waited for at most 6 s (the page gives up at 12 s)
        t_in = time.monotonic()
        if not _write_lock.acquire(timeout=6):
            return respond(handler, {'error': 'The scope is busy with another write; nothing was sent.'}, status=503)
        try:
            clear = False
            for _ in range(32):
                if str(_query(':SYSTem:ERRor?', True) or '').strip().startswith('0'):
                    clear = True
                    break
            if not clear:                        # review 82: never blame the new line for an old error
                return respond(handler, {'error': 'The scope still holds old errors; nothing was sent.'}, status=503)
            if time.monotonic() - t_in > 8:      # review 110: the page gives up at 12 s; a late write is never sent
                return respond(handler, {'error': 'The scope was too slow to take it; nothing was sent.'}, status=503)
            _query(cmd, False)
            err = str(_query(':SYSTem:ERRor?', True) or '').strip()
        finally:
            _write_lock.release()
        if not err:
            return respond(handler, {'error': 'Sent, but the scope gave no error status back; it may not have taken it.'}, status=502)
        if not err.startswith('0'):
            return respond(handler, {'error': 'The scope refused it: %s' % err[:100]}, status=409)
        return respond(handler, {'sent': True})
    except Exception as e:  # noqa: BLE001
        return respond(handler, {'error': str(e)[:120]}, status=503)
