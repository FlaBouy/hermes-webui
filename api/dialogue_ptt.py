"""On-screen push-to-talk for the YOU <> BIGGY dialogue pane.

Speech -> text only. The browser records while the button is held and posts one WAV on release;
this returns the transcript for the pane to put in its editable draft. Nothing is sent to Biggy or
a worker, nothing is spoken back. Uses VoiceModule's existing Whisper read-only; VoiceModule's own
client, glue, pedal and voice turns are not involved.
"""
import io
import threading
import wave

PATH = '/api/biggy/dialogue-ptt/transcribe'
MAX_BYTES = 2_000_000          # 16 kHz mono 16-bit: ~62 s
_LOCK = threading.Lock()
_RECOGNIZER = None


def _recognizer():
    global _RECOGNIZER
    with _LOCK:
        if _RECOGNIZER is None:
            import sys
            if '/Users/rick/Projects/voicemodule' not in sys.path:
                sys.path.insert(0, '/Users/rick/Projects/voicemodule')
            from voicemodule.config import load
            from voicemodule.stt import Whisper, hearing_hint
            cfg = load('/Users/rick/Projects/voicemodule/cutover/main.json')
            _RECOGNIZER = Whisper(cfg['whisper']['url'], timeout_s=25, hint=hearing_hint(cfg))
        return _RECOGNIZER


def check_wav(raw):
    """Return seconds of audio, or raise ValueError with a short reason."""
    try:
        with wave.open(io.BytesIO(raw), 'rb') as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != 16000:
                raise ValueError('audio must be 16 kHz mono 16-bit WAV')
            seconds = w.getnframes() / 16000
    except wave.Error:
        raise ValueError('not a WAV file')
    if seconds < 0.3:
        raise ValueError('too short - hold the button while you speak')
    if seconds > 60:
        raise ValueError('too long (60 s max)')
    return seconds


def transcribe(raw, recognizer=None):
    seconds = check_wav(raw)
    text = str((recognizer or _recognizer()).transcribe(raw) or '').strip()
    if not text:
        return {'ok': False, 'error': 'no speech heard', 'seconds': round(seconds, 2)}
    return {'ok': True, 'text': text[:8000], 'seconds': round(seconds, 2), 'sent': False}


def handle_post(handler, *, respond, same_origin, csrf, read_body):
    if not same_origin(handler, require_provenance=True) or not csrf(handler):
        return respond(handler, {'ok': False, 'error': 'same_origin_required'}, status=403)
    if (handler.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower() != 'audio/wav':
        return respond(handler, {'ok': False, 'error': 'audio/wav required'}, status=400)
    try:
        raw = read_body(handler, MAX_BYTES)
        return respond(handler, transcribe(raw), status=200)
    except ValueError as e:
        return respond(handler, {'ok': False, 'error': str(e)}, status=400)
    except Exception as e:  # recognizer down/timeouts: report, never fall back to a model turn
        return respond(handler, {'ok': False, 'error': 'speech recognizer unavailable: ' + type(e).__name__}, status=503)
