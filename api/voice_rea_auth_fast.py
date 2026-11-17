"""Bounded in-memory recheck for a previously verified session cookie.

The cookie must already have passed the existing authenticated HTTP boundary;
this helper does not verify a signature or create/renew a session. Busy auth
state fails closed. No disk, network, session refresh or cleanup is performed.
"""
from api import auth

def current_info(cookie):
 token=auth._session_token_from_cookie_value(cookie)
 if not token or not auth._SESSIONS_LOCK.acquire(blocking=False):return None
 try:
  record=auth._sessions.get(token);expiry=auth._session_expiry(record)
  if expiry is None:return None
  info={'token':token,'expiry':expiry}
  if isinstance(record,dict):info.update({k:v for k,v in record.items() if k!='expiry'})
  if 'bound_profile' not in info and isinstance(info.get('profile'),str):info['bound_profile']=info['profile']
  info.setdefault('auth_type',None);info.setdefault('bound_profile',None)
  return info
 finally:auth._SESSIONS_LOCK.release()
