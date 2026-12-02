"""Send to Worker for the YOU <> BIGGY dialogue pane: Claude or GPT on HEPHAESTUS (Rick 2026-12-01, Option 2).

One lane: the pane hands a job to the same HEPHAESTUS worker seats Biggy uses (A2A node "hephaestus", through the
same biggy-a2a command Biggy's message_session tool runs). The jobs list is the seats' own record (jobs.jsonl,
written by the seat runner), so the pane shows every worker job, whether Rick or Biggy handed it over.
"""
import base64
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path

SEND_PATH = '/api/biggy/heph-worker/send'
JOBS_PATH = '/api/biggy/heph-worker/jobs'
SPEAK_PATH = '/api/biggy/heph-worker/speak'
# Rick 2026-12-02 06:53: each worker has its own ElevenLabs voice (ids from his API Keys / ElevenLabs document):
# Claude is Cornelius, GPT is Jacob. Same ElevenLabs account and model as Biggy's voice; the key stays in its file.
VOICES = {'claude': ('Cornelius', '6sFKzaJr574YWVu4UuJF'), 'gpt': ('Jacob', 'ClJgKDmNG7k80szipMzi')}
ELEVEN_KEY = Path(os.path.expanduser('~/.jarvis-ptt/elevenlabs.key'))
ELEVEN_MODEL = 'eleven_turbo_v2_5'
SPEAK_MAX = 2500
CLI = '/Users/rick/.local/bin/biggy-a2a'
JOBS = Path(os.path.expanduser('~/Library/Application Support/biggy-a2a-hephaestus/jobs.jsonl'))
SEATS = ('claude', 'gpt')
MAX_TEXT = 4000


def running_job(seat, path=JOBS):
    rows = [j for j in jobs(100, path)['jobs'] if j['state'] != 'done']
    return next((j for j in reversed(rows) if j.get('seat') == seat), None)


def send(seat, text, run=subprocess.run, path=JOBS):
    seat = str(seat or '').strip().lower()
    text = str(text or '').strip()
    if seat not in SEATS:
        raise ValueError('worker must be claude or gpt')
    if not text:
        raise ValueError('empty message')
    if len(text) > MAX_TEXT:
        raise ValueError('message too long')
    job = running_job(seat, path)
    if job:
        # Rick 2026-12-02 07:01: a message to a worker that is on a job goes to that job, not into the queue behind
        # it. The worker's desktop tools hand it over before the worker's next action (hands_mcp.rick_notes).
        note = {'event': 'note', 'task_id': job['task_id'], 'seat': seat, 'note_id': uuid.uuid4().hex,
                'text': text, 'at': time.time()}
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(note, ensure_ascii=False) + '\n')
        return {'ok': True, 'task_id': job['task_id'], 'seat': seat, 'state': 'note', 'note_id': note['note_id']}
    done = run([CLI, 'call', 'hephaestus', text, '--skill', 'seat.' + seat],
               capture_output=True, text=True, timeout=30, check=False)
    try:
        res = json.loads(done.stdout or '{}')
    except ValueError:
        res = {}
    if res.get('state') not in ('working', 'submitted', 'completed') or not res.get('task_id'):
        raise RuntimeError('not delivered: ' + str(res.get('note') or (done.stderr or '').strip()[-200:] or 'no answer'))
    return {'ok': True, 'task_id': res['task_id'], 'seat': seat, 'state': res['state']}


def jobs(limit=30, path=JOBS):
    rows = {}
    try:
        lines = path.read_text(encoding='utf-8').splitlines()[-400:]
    except OSError:
        lines = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        tid = str(ev.get('task_id') or '')
        if not tid:
            continue
        row = rows.setdefault(tid, {'task_id': tid, 'seat': ev.get('seat'), 'text': '', 'reply': '', 'state': 'working',
                                     'started': None, 'finished': None, 'notes': []})
        if ev.get('event') == 'started':
            row.update(text=str(ev.get('text') or '')[:4000], started=ev.get('at'))
        elif ev.get('event') == 'note':
            row['notes'].append({'id': ev.get('note_id'), 'text': str(ev.get('text') or '')[:4000], 'at': ev.get('at'),
                                 'read': False})
        elif ev.get('event') == 'note_read':
            for n in row['notes']:
                if n['id'] == ev.get('note_id'):
                    n['read'] = True
        elif ev.get('event') == 'finished':
            row.update(reply=str(ev.get('reply') or '')[:12000], finished=ev.get('at'), state='done')
    out = sorted((r for r in rows.values() if r['started'] or r['finished']), key=lambda r: r['started'] or r['finished'] or 0)
    return {'ok': True, 'jobs': out[-max(1, min(int(limit), 100)):]}


def spoken(reply):
    """The report as the worker's voice says it: no seat prefix, markdown, code marks or links."""
    text = re.sub(r'^(Claude|GPT) on HEPHAESTUS:\s*', '', str(reply or '').strip())
    text = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'[*_`#>]+', '', text)
    text = re.sub(r'(?m)^\s*-\s+', '', text)
    text = ' '.join(text.split())
    if len(text) > SPEAK_MAX:
        cut = text[:SPEAK_MAX]
        text = cut[:cut.rfind('. ') + 1] if '. ' in cut else cut
    return text


def speak(task_id, path=JOBS, opener=urllib.request.urlopen, key_file=None):
    task_id = str(task_id or '').strip()
    job = next((j for j in jobs(100, path)['jobs'] if j['task_id'] == task_id), None)
    if not job or job['state'] != 'done':
        raise ValueError('no finished report for that job')
    if job.get('seat') not in VOICES:
        raise ValueError('that seat has no voice')
    text = spoken(job.get('reply'))
    if not text:
        raise ValueError('empty report')
    name, voice_id = VOICES[job['seat']]
    key = Path(key_file or ELEVEN_KEY).read_text(encoding='utf-8').strip()
    if not key:
        raise RuntimeError('ElevenLabs credential is not available')
    request = urllib.request.Request('https://api.elevenlabs.io/v1/text-to-speech/' + voice_id, method='POST',
                                     data=json.dumps({'text': text, 'model_id': ELEVEN_MODEL}).encode('utf-8'),
                                     headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
    with opener(request, timeout=45) as response:
        audio = response.read(8_000_001)
    if not audio or len(audio) > 8_000_000:
        raise RuntimeError('%s voice came back empty' % name)
    return {'ok': True, 'voice': name, 'mime': 'audio/mpeg', 'audio': base64.b64encode(audio).decode('ascii')}


# Rick 2026-12-02 06:40: he watches the worker on HEPHAESTUS from the GUI, beside the dialogue pane, without logging
# in to HEPHAESTUS (a Remote Desktop login takes the session the workers use and covers the whole window). The picture
# comes from the hands agent's own screenshot, view only: nothing here clicks or types. One fetch serves every viewer,
# at most once a second, so watching does not slow the worker's hands.
SCREEN_PATH = '/api/biggy/heph-worker/screen'
HANDS = 'http://192.168.0.160:9910'
HANDS_TOKEN = Path(os.path.expanduser('~/.config/heph-hands/token'))
SCREEN_EVERY_S = 1.0
SCREEN_SCALE = 0.8
_screen = {'at': -1e9, 'png': b'', 'error': ''}
_screen_lock = threading.Lock()


def screen(opener=urllib.request.urlopen, now=time.monotonic):
    with _screen_lock:
        if now() - _screen['at'] < SCREEN_EVERY_S and (_screen['png'] or _screen['error']):
            return _screen['png'], _screen['error']
        try:
            token = HANDS_TOKEN.read_text(encoding='utf-8').strip()
            request = urllib.request.Request('%s/screenshot?scale=%s' % (HANDS, SCREEN_SCALE),
                                             headers={'X-Heph-Token': token})
            with opener(request, timeout=8) as response:
                png = response.read(6_000_001)
            if not png.startswith(b'\x89PNG') or len(png) > 6_000_000:
                raise RuntimeError('HEPHAESTUS sent no picture')
            _screen.update(png=png, error='')
        except Exception as e:  # noqa: BLE001  the pane shows why and keeps the last picture
            _screen.update(error='HEPHAESTUS screen unavailable: %s' % str(e)[:160])
        _screen['at'] = now()
        return _screen['png'], _screen['error']


def handle_screen(handler):
    png, error = screen()
    if not png:
        body = json.dumps({'ok': False, 'error': error or 'no picture yet'}).encode('utf-8')
        handler.send_response(503)
        handler.send_header('Content-Type', 'application/json')
        handler.send_header('Content-Length', str(len(body)))
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        handler.wfile.write(body)
        return True
    handler.send_response(200)
    handler.send_header('Content-Type', 'image/png')
    handler.send_header('Content-Length', str(len(png)))
    handler.send_header('Cache-Control', 'no-store')
    if error:
        handler.send_header('X-Heph-Screen-Stale', '1')
    handler.end_headers()
    handler.wfile.write(png)
    return True


def handle_get(handler, parsed, *, respond):
    from urllib.parse import parse_qs
    q = parse_qs(parsed.query or '')
    try:
        limit = int((q.get('limit') or ['30'])[0])
    except ValueError:
        limit = 30
    return respond(handler, jobs(limit), status=200)


def handle_post(handler, *, respond, same_origin, csrf, read_json):
    if not same_origin(handler, require_provenance=True) or not csrf(handler):
        return respond(handler, {'ok': False, 'error': 'same_origin_required'}, status=403)
    try:
        body = read_json(handler) or {}
        if getattr(handler, 'path', '').split('?')[0] == SPEAK_PATH:
            return respond(handler, speak(body.get('task_id')), status=200)
        return respond(handler, send(body.get('seat'), body.get('text')), status=200)
    except ValueError as e:
        return respond(handler, {'ok': False, 'error': str(e)}, status=400)
    except Exception as e:  # noqa: BLE001  the pane shows why; nothing is retried
        return respond(handler, {'ok': False, 'error': str(e)[:300]}, status=502)
