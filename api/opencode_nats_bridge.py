"""Bind an active native turn to the existing signed-owner fleet-status boundary.

Only the existing status runtime can send; no worker dispatch is available.
Owner session material is retained in memory only and revalidated at use.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import re
from pathlib import Path
import threading
import time
import uuid

_BINDINGS = {}
_STREAM_TURNS = {}
_LOCK = threading.Lock()


def capture_owner_result(handler):
    from api.fleet_nats.http import auth_context
    from api.routes import _check_same_origin_browser_request, _check_csrf
    from api.auth import verify_session, get_session_info
    principal, profile, cookie = auth_context(handler)
    if not principal:
        return None, 'principal_unavailable'
    if profile != 'biggy':
        return None, 'profile_mismatch'
    if not cookie:
        return None, 'missing_signed_cookie'
    if not _check_same_origin_browser_request(handler, require_provenance=True):
        return None, 'origin_provenance_rejected'
    if not _check_csrf(handler):
        return None, 'csrf_rejected'
    if not verify_session(cookie) or not get_session_info(cookie):
        return None, 'signed_session_invalid'
    if not hmac.compare_digest(principal, hashlib.sha256(cookie.encode()).hexdigest()):
        return None, 'signed_principal_mismatch'
    return (principal, cookie), 'signed_owner_bound'


def capture_owner(handler):
    return capture_owner_result(handler)[0]


_DIAGNOSTIC_REASONS = {}


def note_owner_diagnostic(session_id, request_id, method, reason):
    import logging
    import re
    sid = session_id if isinstance(session_id, str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', session_id) else 'invalid'
    rid = request_id if isinstance(request_id, str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', request_id) else 'unavailable'
    key = (sid, method)
    now = time.monotonic()
    with _LOCK:
        prior = _DIAGNOSTIC_REASONS.get(key)
        if prior and prior[0] == reason and now-prior[1] < 60:
            return
        _DIAGNOSTIC_REASONS[key] = (reason, now)
    logging.getLogger(__name__).warning('ARGUS owner capture method=%s session=%s request=%s reason=%s', method, sid, rid, reason)


_ARGUS_TRANSPORT_PROOF = object()


@dataclass(frozen=True)
class _ArgusTransportOwner:
    principal: str
    session_id: str
    request_id: str
    client_address: tuple
    headers: tuple
    actor: str
    user: str
    peer: str
    reason: str
    proof: object = field(repr=False, compare=False)


def _transport_handler(binding):
    from email.message import Message
    from types import SimpleNamespace
    headers = Message()
    for name, values in binding.headers:
        for value in values:
            headers[name] = value
    return SimpleNamespace(headers=headers, client_address=binding.client_address,
        command='POST', path='/api/chat/start', _local_trust_actor=binding.actor,
        _local_trust_user=binding.user, _local_trust_peer=binding.peer,
        _local_trust_reason=binding.reason)


def _matching_serve(handler):
    from api.local_trust import classify_tailscale_serve
    serve = classify_tailscale_serve(handler)
    if not (serve.get('trusted') is True and serve.get('actor') == 'tailscale-serve'
            and serve.get('reason') == 'tailscale-serve-owner-device'
            and all(getattr(handler, '_local_trust_' + key, None) == serve.get(key)
                    for key in ('actor', 'user', 'peer', 'reason'))):
        return None
    return serve


def capture_argus_transport_owner(handler, session_id, request_id):
    """ARGUS only: propagate existing middleware admission, never raw headers."""
    import re
    from api.fleet_nats.http import auth_context
    from api.routes import _check_same_origin_browser_request, _check_csrf
    # Do not use transport admission to rescue an invalid/expired signed cookie,
    # wrong profile, missing principal or failed signed-owner browser checks.
    _signed, reason = capture_owner_result(handler)
    if reason != 'missing_signed_cookie' or getattr(handler, 'command', None) != 'POST':
        return None
    if not all(isinstance(v, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', v)
               for v in (session_id, request_id)):
        return None
    principal, profile, cookie = auth_context(handler)
    serve = _matching_serve(handler)
    if not serve or not principal or profile != 'biggy' or cookie:
        return None
    if not _check_same_origin_browser_request(handler, require_provenance=True) or not _check_csrf(handler):
        return None
    names = ('Host', 'X-Forwarded-Proto', 'Tailscale-User-Login', 'X-Forwarded-For',
             'Forwarded', 'X-Real-IP', 'Origin', 'Referer', 'Sec-Fetch-Site')
    headers = tuple((name, tuple(handler.headers.get_all(name) or ())) for name in names)
    return _ArgusTransportOwner(principal, session_id, request_id,
        tuple(handler.client_address), headers, serve['actor'], serve['user'],
        serve['peer'], serve['reason'], _ARGUS_TRANSPORT_PROOF)


def current_owner_binding(stream_id, *, capability=None, gui_id=None):
    from api.auth import verify_session, get_session_info, is_auth_enabled
    with _LOCK:
        binding = _BINDINGS.get(stream_id)
    if isinstance(binding, _ArgusTransportOwner):
        if (capability != 'argus_travel_read' or binding.proof is not _ARGUS_TRANSPORT_PROOF
                or (gui_id is not None and gui_id != binding.session_id) or not is_auth_enabled()):
            return None
        from api.opencode_recovery import status
        native = status('biggy', binding.session_id)
        if native.get('stream_id') != stream_id or native.get('request_id') != binding.request_id:
            return None
        request = _transport_handler(binding)
        serve = _matching_serve(request)
        if not serve:
            return None
        expected = hashlib.sha256(json.dumps({'actor': serve['actor'], 'user': serve['user'],
            'device': serve['peer']}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if not hmac.compare_digest(expected, binding.principal):
            return None
        from api.routes import _check_same_origin_browser_request, _check_csrf
        if not _check_same_origin_browser_request(request, require_provenance=True) or not _check_csrf(request):
            return None
        return binding.principal, None
    if not isinstance(binding, tuple) or len(binding) != 2:
        return None
    principal, cookie = binding
    if (not verify_session(cookie) or not get_session_info(cookie)
            or not hmac.compare_digest(principal, hashlib.sha256(cookie.encode()).hexdigest())):
        return None
    return principal, cookie


def register(stream_id, binding, *, start_identity=None):
    if binding:
        with _LOCK:
            _BINDINGS[stream_id] = binding
            if (isinstance(start_identity,tuple) and len(start_identity)==3
                and all(isinstance(v,str) for v in start_identity)
                and all(re.fullmatch(r'[A-Za-z0-9_-]{1,128}',v) for v in start_identity[:2])
                and re.fullmatch(r'[a-f0-9]{64}',start_identity[2])):
                _STREAM_TURNS[stream_id]=start_identity
            else:
                _STREAM_TURNS.pop(stream_id,None)


def verified_stream_turn(stream_id,session_id,request_id):
    """Fresh authenticated stream + exact GUI turn identity, never correlation inference."""
    with _LOCK:
        identity=_STREAM_TURNS.get(stream_id)
    if not identity or identity[:2]!=(session_id,request_id):return False
    if current_owner_binding(stream_id,capability='argus_travel_read',gui_id=session_id) is None:return False
    from api import config
    with config.STREAMS_LOCK:
        cancel=config.CANCEL_FLAGS.get(stream_id)
        if cancel is None or cancel.is_set():return False
    from api.opencode_recovery import status
    native=status('biggy',session_id)
    return native.get('stream_id')==stream_id and native.get('request_id')==request_id


def stream_turn_registered(stream_id,session_id,request_id):
    """Fast in-memory scope check; caller separately verifies auth/status outside audio lock."""
    with _LOCK:
        identity=_STREAM_TURNS.get(stream_id)
        return bool(_BINDINGS.get(stream_id) and identity and identity[:2]==(session_id,request_id))


def stream_turn_identity(stream_id):
    with _LOCK:identity=_STREAM_TURNS.get(stream_id)
    if not identity or not verified_stream_turn(stream_id,identity[0],identity[1]):return None
    return identity[:2]


def release(stream_id):
    with _LOCK:
        _BINDINGS.pop(stream_id, None)
        _STREAM_TURNS.pop(stream_id, None)


def _verify_engine_secret(secret):
    if not isinstance(secret, str) or not secret:
        return False
    try:
        cfg = json.loads((Path.home()/'.config/opencode/biggy-runtime.json').read_text())
        return hmac.compare_digest(secret, cfg['password'])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _active_owner(native_id, secret, handler, *, capability=None):
    from api import config
    from api.models import get_session
    from api.opencode_transport import OpenCodeProcess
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
    binding = current_owner_binding(stream_id, capability=capability, gui_id=gui_id)
    if not binding:
        raise PermissionError('authorized owner binding required for this turn')
    principal, cookie = binding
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
