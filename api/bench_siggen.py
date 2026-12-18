"""TOOLS > INSTRUMENTS > SIGNAL GENERATOR, live (Rick 2026-12-15).

The UNI-T UTG962E is on TD's USB hub. TD runs the SIGGY bridge (C:\\Biggy\\siggen_bridge.py, NI-VISA USBTMC, port 8795,
answering only Smedley). This module is the GUI's side of it.

GET  /api/biggy/bench/siggen?part=status -> {online, idn}
GET  /api/biggy/bench/siggen?part=state  -> the face's settings read back from the instrument
GET  /api/biggy/bench/siggen?part=seqs   -> saved command sequences (Smedley file)
POST /api/biggy/bench/siggen {"cmd": "..."} -> {reply} | {sent: true};  {"seqs": {...}} -> saves sequences
"""
import json
import os
import re
import urllib.request

BRIDGE = 'http://thunderdome.tail061f03.ts.net:8795'
_LINE = re.compile(r'^[\x20-\x7e]{1,200}$')
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
SEQ_FILE = os.path.expanduser('~/.config/biggy/siggen-sequences.json')
STATE_QUERIES = [(f'c{n}{k}', f':CHANnel{n}:{q}?') for n in (1, 2) for k, q in (
    ('out', 'OUTPut'), ('wave', 'BASE:WAVe'), ('freq', 'BASE:FREQuency'), ('amp', 'BASE:AMPLitude'),
    ('offset', 'BASE:OFFSet'), ('phase', 'BASE:PHASe'), ('duty', 'BASE:DUTY'), ('mode', 'MODe'), ('load', 'LOAD'))]


def _call(path, body=None, timeout=6):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BRIDGE + path, data=data, headers={'Content-Type': 'application/json'} if data else {})
    try:
        with _open(req, timeout=timeout) as r:
            return json.loads(r.read(100_000) or b'{}')
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read(10_000) or b'{}') | {'_status': e.code}
        except Exception:
            return {'error': 'Bridge error %s' % e.code, '_status': e.code}


def scpi(cmd):
    return _call('/scpi', {'cmd': cmd})


def status():
    try:
        d = _call('/status', timeout=4)
        return {'online': bool(d.get('online')), 'idn': d.get('idn'), 'error': d.get('error')}
    except Exception as e:  # noqa: BLE001
        return {'online': False, 'idn': None, 'error': 'SIGGY bridge on TD did not answer (%s)' % str(e)[:80]}


def read_state():
    out = {}
    for key, q in STATE_QUERIES:
        d = scpi(q)
        if 'reply' not in d:
            raise OSError(d.get('error') or 'no reply')
        out[key] = d['reply']
    return out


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
        return respond(handler, {'error': 'Unknown part.'}, status=404)
    if method != 'POST':
        return respond(handler, {'error': 'Unsupported method.'}, status=405)
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if not 1 <= size <= 400_000:
            return respond(handler, {'error': 'Invalid request.'}, status=400)
        body = json.loads(handler.rfile.read(size))
    except Exception:  # noqa: BLE001
        return respond(handler, {'error': 'Invalid request.'}, status=400)
    if 'seqs' in body:
        return respond(handler, {'saved': True}) if seqs_save(body['seqs']) else respond(handler, {'error': 'Invalid sequences.'}, status=400)
    cmd = body.get('cmd')
    if not isinstance(cmd, str) or not _LINE.match(cmd):
        return respond(handler, {'error': 'One line of SCPI text.'}, status=400)
    try:
        d = scpi(cmd)
    except Exception as e:  # noqa: BLE001
        return respond(handler, {'error': 'SIGGY bridge on TD did not answer (%s)' % str(e)[:80]}, status=503)
    st = d.pop('_status', 200)
    return respond(handler, d, status=st)
