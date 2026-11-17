"""Bind an active native turn to the existing signed-owner fleet-status boundary.

Only the existing status runtime can send; no worker dispatch is available.
Owner session material is retained in memory only and revalidated at use.
"""
from __future__ import annotations
import hashlib
import hmac
import json
from pathlib import Path
import threading
import time
import uuid

_BINDINGS = {}
_LOCK = threading.Lock()


def capture_owner(handler):
    from api.fleet_nats.http import auth_context
    from api.routes import _check_same_origin_browser_request, _check_csrf
    from api.auth import verify_session, get_session_info
    principal, profile, cookie = auth_context(handler)
    if not principal or profile != 'biggy' or not cookie:
        return None
    if not _check_same_origin_browser_request(handler, require_provenance=True) or not _check_csrf(handler):
        return None
    if not verify_session(cookie) or not get_session_info(cookie):
        return None
    if not hmac.compare_digest(principal, hashlib.sha256(cookie.encode()).hexdigest()):
        return None
    return (principal, cookie)


def register(stream_id, binding):
    if binding:
        with _LOCK:
            _BINDINGS[stream_id] = binding


def release(stream_id):
    with _LOCK:
        _BINDINGS.pop(stream_id, None)


def _verify_engine_secret(secret):
    if not isinstance(secret, str) or not secret:
        return False
    try:
        cfg = json.loads((Path.home()/'.config/opencode/biggy-runtime.json').read_text())
        return hmac.compare_digest(secret, cfg['password'])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _active_owner(native_id, secret, handler):
    from api import config
    from api.models import get_session
    from api.opencode_transport import OpenCodeProcess
    from api.auth import verify_session, get_session_info
    import ipaddress
    try:
        if not ipaddress.ip_address(handler.client_address[0]).is_loopback or not _verify_engine_secret(secret):
            raise PermissionError('authorized local native engine required')
    except (ValueError, IndexError, TypeError):
        raise PermissionError('authorized local native engine required') from None
    with config.STREAMS_LOCK:
        matches = [(sid, a.session_id) for sid, a in config.AGENT_INSTANCES.items()
                   if isinstance(a, OpenCodeProcess) and a.native_session_id == native_id]
    if len(matches) != 1:
        raise PermissionError('active Biggy OpenCode conversation required')
    stream_id, gui_id = matches[0]
    with _LOCK:
        binding = _BINDINGS.get(stream_id)
    if not binding:
        raise PermissionError('signed owner session required for this turn')
    principal, cookie = binding
    if (not verify_session(cookie) or not get_session_info(cookie)
            or not hmac.compare_digest(principal, hashlib.sha256(cookie.encode()).hexdigest())):
        raise PermissionError('signed owner session expired')
    with config._get_session_agent_lock(gui_id):
        session = get_session(gui_id)
        if session.profile != 'biggy' or session.agent_runtime != 'opencode' or session.active_stream_id != stream_id:
            raise PermissionError('active Biggy OpenCode conversation required')
    return principal, cookie


def fleet_status(native_id, secret, handler, *, timeout=24):
    from api.auth import verify_session, get_session_info
    from api.fleet_nats.http import current_runtime
    principal, cookie = _active_owner(native_id, secret, handler)
    runtime = current_runtime()
    if runtime is None:
        return {'state': 'unavailable', 'reason': 'existing_status_runtime_unavailable', 'dispatch': False}
    request_id = str(uuid.uuid4())
    status, result = runtime.request(principal, request_id, 'refresh')
    if status != 202:
        return {'state': 'held', 'request_id': request_id, 'status': result,
                'reason': 'existing_status_runtime_refused_refresh', 'dispatch': False}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not verify_session(cookie) or not get_session_info(cookie):
            return {'state': 'unknown', 'request_id': request_id,
                    'reason': 'owner_session_expired_after_submission', 'dispatch': False, 'automatic_retry': False}
        snapshot = runtime.snapshot(principal, request_id)
        if snapshot.get('state') != 'pending' and not snapshot.get('running'):
            return snapshot
        time.sleep(.15)
    return {'state': 'unknown', 'request_id': request_id,
            'reason': 'status_outcome_not_available_before_timeout', 'dispatch': False, 'automatic_retry': False}
