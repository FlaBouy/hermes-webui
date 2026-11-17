"""Biggy owner-authenticated pedal text route; no capture, TTS or native resend."""
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs
from biggy_workspace.chief_outbox import CHIEF_TARGET_ID, _validate_freeze

TURN = re.compile(r'^ptt-[0-9]{8}T[0-9]{6}-[a-f0-9]{8}$')
_lock = threading.RLock()

class VoiceJournal:
    def __init__(self, directory, request):
        self.root = Path(directory)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_uid != os.getuid() or self.root.stat().st_mode & 0o077:
            raise ValueError('voice_journal_not_private')
        self.request = request

    def path(self, turn):
        if not isinstance(turn, str) or not TURN.fullmatch(turn):
            raise ValueError('invalid_voice_turn')
        return self.root / (turn + '.json')

    def load(self, turn):
        path = self.path(turn)
        if path.is_symlink(): raise ValueError('unsafe_voice_receipt')
        if not path.exists(): return None
        if path.stat().st_size > 32768 or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
            raise ValueError('unsafe_voice_receipt')
        with path.open() as stream: return json.load(stream)

    def save(self, turn, job):
        path = self.path(turn)
        temp = path.with_suffix('.tmp')
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, 'w') as stream:
                json.dump(job, stream); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, path)
            dfd = os.open(self.root, os.O_RDONLY)
            try: os.fsync(dfd)
            finally: os.close(dfd)
        finally:
            if temp.exists(): temp.unlink()

    def submit(self, turn, text):
        self.path(turn)
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > 2000:
            raise ValueError('invalid_voice_text')
        text = text.strip()
        with _lock:
            job = self.load(turn)
            if job is not None:
                if job['question'] != text or job['target'] != CHIEF_TARGET_ID:
                    raise ValueError('voice_turn_conflict')
                return self.refresh(job)
            # Never make a later recording silently bypass an uncertain prior submission.
            paths = list(self.root.glob('ptt-*.json'))
            if len(paths) >= 4096: raise ValueError('voice_journal_capacity_requires_review')
            for path in paths:
                prior = self.load(path.stem)
                if prior['status'] not in ('completed', 'failed'):
                    prior = self.refresh(prior)
                    if prior['status'] not in ('completed', 'failed'):
                        raise ValueError('previous_voice_delivery_unresolved')
            metadata = self.request('GET', '/api/v1/chief-outbox/connection')
            if metadata.get('execution_target_id') != CHIEF_TARGET_ID:
                raise ValueError('voice_target_mismatch')
            lease = metadata.get('worker_lease') or {}
            if lease.get('state') != 'reported_active' or lease.get('verification') != 'authenticated_product_report' or not isinstance(lease.get('remaining_ms'),(int,float)) or lease['remaining_ms'] <= 0:
                raise ValueError('chief_voice_not_ready')
            history = self.request('GET', '/api/v1/chief-outbox?task_id=chief_general')
            parents = [r for r in history.get('turns', []) if r.get('target_chief_id') == CHIEF_TARGET_ID]
            parent = None
            if parents:
                result = self.request('GET','/api/v1/chief-outbox/'+parents[-1]['request_id'])
                parent = result.get('request', result)
                if parent.get('target_chief_id') != CHIEF_TARGET_ID:
                    raise ValueError('voice_parent_target_mismatch')
            body = {'task_id':'chief_general','revision':1,'kind':'general','question':text,
                    'request_id':'cobx_' + hashlib.sha256(turn.encode()).hexdigest()[:32]}
            if parent: body['parent_request_id'] = parent['request_id']
            frozen = _validate_freeze(body, parent_row=parent)
            job = {'voice_turn_id':turn,'question':text,'target':CHIEF_TARGET_ID,
                   'request_id':frozen['request_id'],'payload_hash':frozen['payload_hash'],
                   'body':body,'status':'submitting','origin':'chief_left_pedal',
                   'received_at':time.time(),'auto_resend':False}
            # Durable reservation precedes the ONLY POST. Retry/restart performs GET only.
            self.save(turn, job)
            try:
                response = self.request('POST','/api/v1/chief-outbox',body)
                return self.accept(job, response.get('request'))
            except Exception:
                job['status'] = 'uncertain'; self.save(turn, job)
                return job

    def accept(self, job, row):
        if not isinstance(row, dict) or row.get('request_id') != job['request_id'] or row.get('payload_hash') != job['payload_hash'] or row.get('target_chief_id') != job['target'] or (row.get('payload') or {}).get('question') != job['question']:
            raise ValueError('voice_receipt_mismatch')
        job['queue_state'] = row['state']
        job.setdefault('queued_observed_at', time.time())
        job['status'] = 'pending'
        if row.get('assistant_reply_recorded') is True and row.get('assistant_reply_status') == 'recorded':
            if not row.get('native_turn_id') or not row.get('response_id') or not row.get('assistant_reply_text'):
                raise ValueError('voice_final_identity_missing')
            job.update(status='completed', reply=row['assistant_reply_text'],
                       native_turn_id=row['native_turn_id'],response_id=row['response_id'])
            job.setdefault('reply_observed_at',time.time())
        elif row['state'] in ('failed','ambiguous'):
            job['status'] = row['state']
        self.save(job['voice_turn_id'], job)
        return job

    def refresh(self, job):
        if job['target'] != CHIEF_TARGET_ID: raise ValueError('retired_voice_target')
        if job['status'] in ('completed','failed'): return job
        try: row = self.request('GET','/api/v1/chief-outbox/'+job['request_id'])
        except Exception: return job # Unknown/not-found is NEVER permission to resend.
        return self.accept(job, row.get('request', row))

    def get(self, turn):
        with _lock:
            job = self.load(turn)
            if job is None: raise ValueError('voice_turn_not_found')
            return self.refresh(job)


def journal():
    from api.chief_product import _bridge
    if _bridge is None: raise ValueError('chief_transport_unavailable')
    return VoiceJournal(_bridge.root / 'ptt', _bridge.request)


def handle_http(handler, parsed, method, read_json, respond):
    try:
        if method == 'POST':
            if handler.headers.get('Transfer-Encoding'):
                handler.close_connection = True
                raise ValueError('voice_transfer_encoding_not_allowed')
            body = read_json(handler)
            if not isinstance(body,dict) or set(body) != {'id','text'}: raise ValueError('invalid_voice_body')
            job = journal().submit(body['id'],body['text'])
        else:
            values = parse_qs(parsed.query)
            if set(values) != {'id'} or len(values['id']) != 1: raise ValueError('invalid_voice_query')
            job = journal().get(values['id'][0])
        public = {k:v for k,v in job.items() if k not in ('body','question')}
        return respond(public, 200)
    except ValueError as exc:
        handler.close_connection = True # Malformed input cannot leave unread HTTP/1.1 bytes.
        return respond({'error':str(exc),'auto_resend':False},409)
    except Exception:
        return respond({'error':'chief_voice_unavailable','auto_resend':False},503)
