"""Read-only Smedley loaded LLMs from host-aware LM Studio CLI, never inventory."""
import json
import subprocess
import threading
import time

_lock = threading.Lock()
_cached = None
_at = 0.0
LMS = '/Users/rick/.lmstudio/bin/lms'


def local_identifiers(data):
    if not isinstance(data, list):
        raise ValueError('invalid loaded model state')
    loaded = []
    for model in data:
        if not isinstance(model, dict) or 'deviceIdentifier' not in model:
            raise ValueError('missing host metadata')
        device = model['deviceIdentifier']
        if device is not None and (not isinstance(device, str) or not device.strip()):
            raise ValueError('invalid host metadata')
        if model.get('type') == 'llm' and device is None:
            identifier = model.get('identifier')
            if not isinstance(identifier, str) or not identifier.strip():
                raise ValueError('invalid model identifier')
            loaded.append(identifier)
    return list(dict.fromkeys(loaded))


def observe_loaded_models():
    global _cached, _at
    # Other health clients never queue behind a slow collection.
    if not _lock.acquire(blocking=False):
        if _cached is not None and time.monotonic()-_at < 3:
            return dict(_cached)
        return {'available': False, 'loaded_models': [], 'observed_at_ms': int(time.time()*1000), 'host': 'Smedley'}
    try:
        if _cached is not None and time.monotonic()-_at < 3:
            return dict(_cached)
        try:
            raw = subprocess.run([LMS, 'ps', '--json'], capture_output=True, timeout=1.5, check=True).stdout
            if len(raw) > 2*1024*1024:
                raise ValueError('oversized model state')
            loaded = local_identifiers(json.loads(raw))
            result = {'available': True, 'loaded_models': loaded}
        except (OSError, ValueError, subprocess.SubprocessError):
            result = {'available': False, 'loaded_models': []}
        result.update(observed_at_ms=int(time.time()*1000), host='Smedley', source='lms ps --json; explicit null deviceIdentifier is local')
        _cached = result
        _at = time.monotonic()
        return dict(result)
    finally:
        _lock.release()
