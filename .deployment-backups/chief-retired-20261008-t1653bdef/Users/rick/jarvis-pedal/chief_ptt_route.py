"""Existing pedal STT -> authenticated Biggy Chief queue -> existing pedal TTS."""
import time
from urllib.parse import urlsplit


def ask(text, turn_id, timeout=240, *, http, base):
    endpoint = urlsplit(base)
    if endpoint.scheme not in ('http','https') or endpoint.hostname not in ('127.0.0.1','localhost','::1') or endpoint.username or endpoint.path or endpoint.query or endpoint.fragment:
        raise ValueError('Chief pedal requires the existing direct local Biggy endpoint.')
    # No session/auth copies or fallback to Biggy chat. One POST; polling is GET only.
    response = http.post(base + '/api/chief/ptt', json={'id':turn_id,'text':text}, timeout=8)
    response.raise_for_status()
    job = response.json()
    deadline = time.monotonic() + timeout
    while True:
        if job.get('voice_turn_id') != turn_id or job.get('origin') != 'chief_left_pedal' or job.get('auto_resend') is not False:
            raise ValueError('Unverified Chief voice receipt; do not resend.')
        if job.get('status') == 'completed':
            if not job.get('native_turn_id') or not job.get('response_id') or not isinstance(job.get('reply'),str) or not job['reply']:
                raise ValueError('Chief final reply is missing genuine correlation.')
            return job['reply']
        if job.get('status') in ('failed','ambiguous'):
            raise RuntimeError('Chief voice delivery needs review; it was not resent.')
        if time.monotonic() >= deadline:
            raise TimeoutError('Chief reply is pending; the prompt was not resent.')
        time.sleep(.25)
        response = http.get(base+'/api/chief/ptt',params={'id':turn_id},timeout=5)
        response.raise_for_status()
        job = response.json()
