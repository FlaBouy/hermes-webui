"""Actor binding for the guarded panel, reusing existing Biggy authentication."""
import hashlib
import json


def resolve_actor(handler, auth=None, profile=None):
    if auth is None:
        from api import auth
    if profile is None:
        from api.profiles import get_active_profile_name
        profile = get_active_profile_name()
    if not auth.is_auth_enabled() or not isinstance(profile, str) or not profile:
        raise PermissionError('Guarded media panel requires existing authenticated owner scope')
    cookie = auth.parse_cookie(handler)
    info = auth.get_session_info(cookie) if cookie else None
    if info:
        bound = info.get('bound_profile')
        if bound and bound != profile:
            raise PermissionError('Media profile binding mismatch')
        if not info.get('token'):
            raise PermissionError('Media session identity unavailable')
        source = {'kind':'existing-auth-session','session':info['token'],'profile':profile}
    else:
        # Attributes are set by the parent authentication gate, never accepted
        # from incoming X-Forwarded or X-Biggy-Media-Actor headers.
        actor = getattr(handler, '_local_trust_actor', None)
        peer = getattr(handler, '_local_trust_peer', None)
        if actor not in {'local-socket','tailscale-serve'} or not peer:
            raise PermissionError('Authenticated media actor unavailable')
        source = {'kind':actor,'peer':peer,'user':getattr(handler,'_local_trust_user',None),'profile':profile}
    return hashlib.sha256(json.dumps(source,sort_keys=True,separators=(',',':')).encode()).hexdigest()
