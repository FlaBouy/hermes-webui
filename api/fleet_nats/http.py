"""Optional existing-backend GET registration; default off, no network/async loop.

The route owner supplies its verified principal/profile and existing JSON writer.
Only a server-owned binding may install a projection. No browser inputs select
credentials, journal paths, sender, recipients, activation or callback functions.
"""
import copy
import hashlib
import math
import re
import json
from pathlib import Path
import threading
import time

from .adapter import ID
from .catalog import ROLES

PATH = '/api/biggy/fleet-nats/status'
EVENTS = '/api/biggy/fleet-nats/events'
REFRESH = '/api/biggy/fleet-nats/refresh'
CONFIG = Path.home()/'.hermes/webui/fleet-nats-status/runtime.json'
_lock = threading.Lock()
_binding = None
_runtime = None
_runtime_config = None


class StatusProjection:
    def __init__(self, *, principal, profile='biggy', clock=time.monotonic):
        if not isinstance(principal,str) or not principal or profile != 'biggy':
            raise ValueError('verified_backend_binding_required')
        self.principal, self.profile, self.clock = principal, profile, clock
        self.lock, self.rows = threading.Lock(), {}

    def emit(self, event):
        if (not isinstance(event,dict) or event.get('type')!='fleet_transport_observation'
                or event.get('profile')!=self.profile or event.get('role') not in ROLES
                or event.get('authority')!='transport_observation_only'
                or event.get('state') not in {'completed','failed','unknown','consumed_trace_only'}
                or not isinstance(event.get('correlation_id'),str) or not ID.fullmatch(event['correlation_id'])):
            raise ValueError('projection_event_invalid')
        elapsed=event.get('elapsed_ms')
        if elapsed is not None and (type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<0):
            raise ValueError('projection_timing_invalid')
        if not isinstance(event.get('source_sha256'),str) or not re.fullmatch('[a-f0-9]{64}',event['source_sha256']):
            raise ValueError('projection_source_hash_invalid')
        # Finite public fields only; no receipt body or secret survives storage.
        row={key:copy.deepcopy(event.get(key)) for key in ('role','correlation_id','state','elapsed_ms','source_sha256')}
        with self.lock:
            self.rows[row['role']] = (self.clock(),row)

    def snapshot(self, *, principal, profile):
        if principal != self.principal or profile != self.profile:
            raise PermissionError('existing_backend_scope_required')
        now = self.clock()
        with self.lock:
            rows=[dict(copy.deepcopy(row),age_ms=max(0,(now-stamp)*1000),
                       freshness='recent' if 0<=now-stamp<=30 else 'stale')
                  for stamp,row in self.rows.values()]
        return dict(schema='biggy.fleet-nats.status.v1', authority='transport_observation_only',
                    observations=rows, dispatch=False, automatic_retry=False,
                    gui_activation_qualified=False)


def install_status_binding(projection):
    """Server bootstrap seam only; never call from a request/model action."""
    global _binding
    if projection is not None and not isinstance(projection,StatusProjection):
        raise ValueError('finite_status_projection_required')
    with _lock:
        _binding=projection


def handle_get(handler, parsed, respond, *, principal, profile):
    if parsed.path != PATH:
        return False
    if getattr(handler,'command',None)!='GET' or parsed.query:
        return respond(handler,{'error':'finite_get_only'},status=405)
    if not principal or profile!='biggy':
        return respond(handler,{'error':'existing_backend_authentication_required'},status=403)
    with _lock:
        binding=_binding
    if binding is None:
        runtime=current_runtime()
        if runtime is not None:
            try:return respond(handler,runtime.snapshot(principal),status=200)
            except (ValueError,OSError):return respond(handler,{'state':'unknown','error':'retained_transport_hold','dispatch':False},status=503)
        return respond(handler,disabled(),status=503)
    try:
        value=binding.snapshot(principal=principal,profile=profile)
    except PermissionError:
        return respond(handler,{'error':'existing_backend_scope_required'},status=403)
    return respond(handler,value,status=200)


def disabled():
    return dict(schema='biggy.fleet-nats.status.v1',state='disabled',
                authority='transport_observation_only',dispatch=False,automatic_retry=False)


def current_runtime():
    global _runtime, _runtime_config
    from .runtime import StatusRuntime, load_config
    try:config=load_config(CONFIG)
    except (ValueError,OSError,TypeError,KeyError):return None
    if config is None:return None
    with _lock:
        if _runtime is None or config!=_runtime_config:
            # A changed binding cannot replace an uncertain/running boundary.
            if _runtime is not None and _runtime.running is not None:return None
            _runtime=StatusRuntime(config);_runtime_config=config
        return _runtime


def auth_context(handler):
    """Exact route registration beneath existing auth, with signed owner scope.

    No new trust exception: unsigned/local-only requests cannot activate a
    projection. The normal server middleware still owns request admission.
    """
    from api.auth import is_auth_enabled, parse_cookie, verify_session, get_session_info
    from api.profiles import get_active_profile_name
    profile = get_active_profile_name()
    cookie = getattr(handler,'_trusted_auth_session_cookie_value',None) or parse_cookie(handler)
    principal = None
    if is_auth_enabled() and cookie and verify_session(cookie) and get_session_info(cookie):
        principal = hashlib.sha256(cookie.encode()).hexdigest()
    elif is_auth_enabled():
        # Reuse the already configured, authenticated owner-device boundary.
        # Fresh classification AND matching middleware admission are required;
        # generic LAN trust and raw identity headers never grant this interface.
        from api.local_trust import classify_tailscale_serve
        serve=classify_tailscale_serve(handler)
        if (serve.get('trusted') is True and serve.get('actor')=='tailscale-serve'
                and serve.get('reason')=='tailscale-serve-owner-device'
                and getattr(handler,'_local_trust_actor',None)==serve['actor']
                and getattr(handler,'_local_trust_user',None)==serve['user']
                and getattr(handler,'_local_trust_peer',None)==serve['peer']
                and getattr(handler,'_local_trust_reason',None)==serve['reason']):
            principal=hashlib.sha256(json.dumps({'actor':serve['actor'],'user':serve['user'],
                'device':serve['peer']},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return principal,profile,cookie


def handle_existing_get(handler, parsed, respond):
    if parsed.path not in {PATH,EVENTS}:return False
    principal,profile,_=auth_context(handler)
    if parsed.path==PATH:return handle_get(handler,parsed,respond,principal=principal,profile=profile)
    if not principal or profile!='biggy':return respond(handler,{'error':'existing_backend_authentication_required'},status=403)
    if parsed.query:return respond(handler,{'error':'finite_get_only'},status=405)
    runtime=current_runtime()
    if runtime is None:return respond(handler,disabled(),status=503)
    handler.send_response(200);handler.send_header('Content-Type','text/event-stream')
    handler.send_header('Cache-Control','no-store');handler.send_header('X-Accel-Buffering','no')
    handler.end_headers()
    # Bounded existing-backend SSE. Every reconnect is observation-only and
    # rechecks current signed owner admission; it never spawns a helper.
    deadline=time.monotonic()+20
    try:
        while time.monotonic()<deadline:
            current,current_profile,_=auth_context(handler)
            if current!=principal or current_profile!='biggy':break
            value=runtime.snapshot(principal)
            handler.wfile.write(('retry: 1500\nevent: fleet_status\ndata: '+json.dumps(value,allow_nan=False)+'\n\n').encode())
            handler.wfile.flush();time.sleep(1)
    except (BrokenPipeError,ConnectionError,OSError,ValueError):
        pass
    handler.close_connection=True
    return True


def handle_existing_post(handler,parsed,body,respond):
    if parsed.path!=REFRESH:return False
    def reject(error,status):
        request_id=body.get('request_id') if isinstance(body,dict) else None
        if not isinstance(request_id,str) or len(request_id)>36:request_id=None
        return respond(handler,dict(schema='biggy.fleet-nats.rejection.v1',error=error,
                                    request_id=request_id,admitted=False),status=status)
    principal,profile,cookie=auth_context(handler)
    if not principal or profile!='biggy':return reject('existing_backend_authentication_required',403)
    from api.routes import _check_same_origin_browser_request, _check_csrf
    if (not _check_same_origin_browser_request(handler,require_provenance=True)
            or not _check_csrf(handler)):
        return reject('existing_owner_csrf_required',403)
    recovery=isinstance(body,dict) and body.get('mode')=='abandon_unknown'
    fields={'request_id','mode','recovery_token'} if recovery else {'request_id','mode'}
    if (parsed.query or not isinstance(body,dict) or set(body)!=fields
            or body.get('mode') not in {'refresh','trace','abandon_unknown'}):
        return reject('finite_status_request_required',400)
    runtime=current_runtime()
    if runtime is None:return respond(handler,disabled(),status=503)
    try:
        if recovery:status,value=runtime.abandon_unknown(principal,body['request_id'],body['recovery_token'])
        else:status,value=runtime.request(principal,body['request_id'],body['mode'])
    except (ValueError,TypeError,KeyError,OSError):
        return respond(handler,{'error':'transport_identity_or_hold','dispatch':False},status=409)
    return respond(handler,value,status=status)
