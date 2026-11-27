"""Mail-only exact review capability from the existing signed owner principal.

Matches native Voice's non-trusted signed-session semantics, including legacy
password sessions whose auth_type is None. Local-network trust alone grants none.
"""
import hashlib,hmac,json,math,os,time
from dataclasses import dataclass
_KEY=os.urandom(32)
def _hash(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def principal(handler):
    from api import auth
    cookie=auth.parse_cookie(handler);initial=auth.get_session_info(cookie) if cookie else None
    if not isinstance(initial,dict) or initial.get('auth_type') not in (None,'password','passkey','oidc') or not auth.verify_session(cookie):raise PermissionError('Sign in normally before confirming email')
    info=auth.ensure_trusted_auth_session(handler)
    if not isinstance(info,dict) or info.get('token')!=initial.get('token') or not auth.trusted_session_allows_active_profile(info) or info.get('bound_profile') not in (None,'biggy'):raise PermissionError('Signed Biggy owner session required')
    token=info.get('token');expiry=info.get('expiry')
    if not isinstance(token,str) or not token or type(expiry) not in (int,float) or not math.isfinite(expiry) or expiry<=time.time():raise PermissionError('Owner sign-in expired')
    captured={k:info.get(k) for k in ('token','auth_type','bound_profile')}
    def live():
        current=auth.get_session_info(cookie)
        if (not isinstance(current,dict) or any(current.get(k)!=v for k,v in captured.items()) or type(current.get('expiry')) not in (int,float)
            or not math.isfinite(current['expiry']) or min(expiry,current['expiry'])<=time.time() or not auth.trusted_session_allows_active_profile(current)):
            raise PermissionError('Owner sign-in changed; review after normal sign-in')
    return cookie,live
@dataclass
class _Review:
    action:str
    payload_hash:str
    expires:float
    signature:bytes
    live:object
    used:bool=False

def status(handler):
    try:principal(handler);can=True
    except PermissionError:can=False
    return {'schema':'biggy.mail.owner-status.v1','can_confirm':can,'message':'Review the exact draft before confirming.' if can else 'Sign in normally once to confirm sending or discarding. Drafting remains separate.','sign_in_url':'/login?next=%2F'}

def authorize(handler,payload,action):
    from api.auth import verify_csrf_token,CSRF_HEADER_NAME
    from api.routes import _check_same_origin_browser_request
    cookie,live=principal(handler)
    if action not in ('send','discard') or not _check_same_origin_browser_request(handler,require_provenance=True) or not verify_csrf_token(cookie,handler.headers.get(CSRF_HEADER_NAME) or handler.headers.get('X-CSRF-Token') or ''):raise PermissionError('Signed-in owner review and CSRF verification required')
    digest=_hash(payload);expiry=time.monotonic()+60;msg=repr((action,digest,expiry)).encode()
    return _Review(action,digest,expiry,hmac.digest(_KEY,msg,'sha256'),live)

def check(proof,action,payload):
    if not isinstance(proof,_Review) or proof.used or proof.action!=action or proof.payload_hash!=_hash(payload) or time.monotonic()>proof.expires:raise PermissionError('Exact owner review is required')
    msg=repr((proof.action,proof.payload_hash,proof.expires)).encode()
    if not hmac.compare_digest(proof.signature,hmac.digest(_KEY,msg,'sha256')):raise PermissionError('Invalid owner review')
    proof.live()

def consume(proof,action,payload):
    check(proof,action,payload);proof.used=True
