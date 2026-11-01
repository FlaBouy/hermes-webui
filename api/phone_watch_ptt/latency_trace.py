"""Bounded diagnostic timing only; never retain speech, credentials or exception text."""
from contextlib import contextmanager
import logging,time,uuid
_ALLOWED=frozenset({'ingress','asr','conversation_call','status_receipt','audio_authority','audio_render','audio_response_write'})
_LOG=logging.getLogger('api.phone_watch_ptt.latency')
_LOG.setLevel(logging.INFO)  # This metadata-only logger, never the global logging level.
@contextmanager
def span(request_id,stage):
    valid=False
    try:valid=stage in _ALLOWED and str(uuid.UUID(request_id))==request_id
    except (ValueError,TypeError,AttributeError):pass
    start=time.monotonic();wall=int(time.time()*1000);outcome='error'
    try:
        yield
        outcome='ok'
    finally:
        if valid:
            try:_LOG.info('watch_stage request=%s stage=%s start_ms=%d elapsed_ms=%.2f outcome=%s',request_id,stage,wall,max(0,time.monotonic()-start)*1000,outcome)
            except Exception:pass  # Diagnostics cannot alter delivery or exception semantics.
