"""Same-origin owner gateway, independent of the GUI client's computer."""
import hashlib
import uuid
import ipaddress
if __package__:
    from .local_runtime import ROOM, ORIGIN
else:
    from local_runtime import ROOM, ORIGIN
LOCAL_ORIGINS = {'http://127.0.0.1:8790', 'http://localhost:8790'}

def dispatch(runtime, method, payload, *, principal, origin, csrf_verified):
    if origin not in {ORIGIN, *LOCAL_ORIGINS} or not principal or csrf_verified is not True:
        raise PermissionError('Verified GUI owner and same-origin CSRF required')
    expected = {'schema','room'} if method != 'submit' else {'schema','room','request_id','text','session_id'}
    if method not in ('ensure','read','submit') or not isinstance(payload,dict) or set(payload) != expected:
        raise ValueError('Invalid scoped request')
    if payload['schema'] != 'chief.gui-relay.v1' or payload['room'] != ROOM:
        raise ValueError('Wrong Chief room')
    if method == 'submit':
        if not isinstance(payload['session_id'],str) or not payload['session_id'] or len(payload['session_id'])>128:
            raise ValueError('Invalid parent session')
        if not isinstance(payload['request_id'],str) or str(uuid.UUID(payload['request_id'])) != payload['request_id']:
            raise ValueError('Invalid request ID')
        if not isinstance(payload['text'],str) or not payload['text'].strip() or len(payload['text'])>8000:
            raise ValueError('Invalid prompt')
    owner_scope = hashlib.sha256(principal.encode('utf-8')).hexdigest()
    return runtime.call(method, payload, owner_scope)

def owner_context(handler):
    """Use supported existing authentication functions; never send cookies to browser helper."""
    from api.auth import parse_cookie, verify_session, verify_csrf_token, get_session_info
    origin=handler.headers.get('Origin','')
    if origin not in {ORIGIN,*LOCAL_ORIGINS} or handler.headers.get_content_type()!='application/json':
        raise PermissionError('Same-origin JSON required')
    cookie = parse_cookie(handler) or getattr(handler, '_trusted_auth_session_cookie_value', None)
    if cookie and verify_session(cookie):
        if not get_session_info(cookie): raise PermissionError('Authenticated session unavailable')
        if not verify_csrf_token(cookie,handler.headers.get('X-Hermes-CSRF-Token','')): raise PermissionError('Invalid CSRF')
        return hashlib.sha256(cookie.encode('utf-8')).hexdigest()
    # Inherit only already configured owner-device Serve admission or direct
    # Smedley loopback, not the broader office-LAN trust policy.
    from api.local_trust import classify_tailscale_serve, classify_local_trust
    serve=classify_tailscale_serve(handler)
    if serve['trusted'] and origin==ORIGIN:
        return hashlib.sha256(('serve-owner:'+serve['user']).encode()).hexdigest()
    direct=classify_local_trust(handler)
    try: loopback=ipaddress.ip_address(direct['peer']).is_loopback
    except ValueError: loopback=False
    if direct['trusted'] and loopback and origin in LOCAL_ORIGINS:
        return 'smedley-direct-loopback-owner'
    raise PermissionError('Existing owner admission unavailable')
