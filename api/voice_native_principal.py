"""Original authenticated HTTP principal for one native voice request.

Capture is synchronous at the authenticated request boundary. The handler is
never retained; the actual native request ID is bound exactly once after the
existing native function assigns it. No implicit proxy/local-only identity.
"""
import hashlib,hmac,math,re,threading,time
from api.voice_rea_auth_fast import current_info

class NativePrincipalRefused(ValueError):pass

class NativeVoicePrincipal:
 def __init__(self,handler,session,*,visible,session_current_fast,profile_current_fast,clock=time.time,profile='biggy',selection_guard=None):
  from api import auth
  if not all(callable(x) for x in (visible,session_current_fast,profile_current_fast,clock)):raise NativePrincipalRefused('native_principal_configuration')
  if profile not in {'biggy','smedley'} or getattr(session,'profile',None)!=profile or getattr(session,'read_only',False) or not visible(profile,handler):raise NativePrincipalRefused('native_principal_profile')
  cookie=auth.parse_cookie(handler);initial=auth.get_session_info(cookie) if cookie else None
  if not isinstance(initial,dict) or initial.get('auth_type')=='trusted':raise NativePrincipalRefused('native_principal_auth_unavailable')
  info=auth.ensure_trusted_auth_session(handler)
  if not isinstance(info,dict) or info.get('token')!=initial.get('token') or not auth.trusted_session_allows_active_profile(info):raise NativePrincipalRefused('native_principal_auth_unavailable')
  if not isinstance(info.get('token'),str) or type(info.get('expiry')) not in (int,float) or not math.isfinite(info['expiry']) or info['expiry']<=clock():raise NativePrincipalRefused('native_principal_auth_expired')
  self.__cookie=cookie;self.__token_hash=hashlib.sha256(info['token'].encode()).hexdigest();self.__expiry=info['expiry'];self.__auth_type=info.get('auth_type');self.__profile=info.get('bound_profile')
  if selection_guard is not None and (not callable(getattr(selection_guard,'bind',None)) or not callable(getattr(selection_guard,'verify',None))):raise NativePrincipalRefused('native_principal_selection_invalid')
  self.__session=session;self.__target_profile=profile;self.__current=session_current_fast;self.__active_profile=profile_current_fast;self.__selection=selection_guard;self.__clock=clock;self.__lock=threading.Lock();self.__request=None;self.__closed=False

 def bind(self,request_id):
  if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',request_id):raise NativePrincipalRefused('native_principal_request_invalid')
  with self.__lock:
   if self.__closed or (self.__request is not None and self.__request!=request_id):raise NativePrincipalRefused('native_principal_already_bound')
   if self.__request is None and self.__selection is not None:self.__selection.bind(self.__session,request_id)
   self.__request=request_id

 def verify(self,session,request_id):
  # OWNER/session-writer safe: all injected callbacks must be nonblocking.
  if not self.__lock.acquire(blocking=False):return None
  try:
   if self.__closed or session is not self.__session or getattr(session,'profile',None)!=self.__target_profile or self.__request!=request_id:return False
   info=current_info(self.__cookie)
   if not isinstance(info,dict):return False
   expiry=info.get('expiry');token=info.get('token')
   if (not isinstance(token,str) or type(expiry) not in (int,float) or not math.isfinite(expiry)
       or min(expiry,self.__expiry)<=self.__clock() or info.get('auth_type')!=self.__auth_type or info.get('bound_profile')!=self.__profile
       or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),self.__token_hash)
       or getattr(session,'read_only',False)):return False
   current=self.__current(session);profile=self.__active_profile();selected=self.__selection.verify(session,request_id) if self.__selection is not None else True
   if current is None or profile is None or selected is None:return None
   return current is True and profile is True and selected is True
  finally:self.__lock.release()

 def close(self):
  with self.__lock:
   self.__closed=True;self.__cookie=None;self.__request=None
   if self.__selection is not None and callable(getattr(self.__selection,'close',None)):self.__selection.close()

 def owns_selection(self,session,request_id,client_id,capability,epoch):
  """Compare immutable original page binding, including after invalidation."""
  if not self.__lock.acquire(blocking=False):return None
  try:
   if self.__closed or session is not self.__session or request_id!=self.__request or self.__selection is None:return False
   matches=getattr(self.__selection,'matches',None)
   return bool(callable(matches) and matches(client_id,capability,epoch))
  finally:self.__lock.release()

 def owns_selection_hash(self,session,request_id,client_id,capability_hash,epoch):
  if not self.__lock.acquire(blocking=False):return None
  try:
   if self.__closed or session is not self.__session or request_id!=self.__request or self.__selection is None:return False
   matches=getattr(self.__selection,'matches_hash',None)
   return bool(callable(matches) and matches(client_id,capability_hash,epoch))
  finally:self.__lock.release()

class NativePrincipalRegistry:
 """Private per-process binding; a caller cannot replace an existing turn."""
 def __init__(self,clock=time.monotonic,profile='biggy'):
  if profile not in {'biggy','smedley'}:raise NativePrincipalRefused('native_principal_profile')
  self.lock=threading.Lock();self.rows={};self.clock=clock;self.profile=profile
 def bind(self,session,request_id,principal):
  if not isinstance(principal,NativeVoicePrincipal) or getattr(session,'profile',None)!=self.profile:raise NativePrincipalRefused('native_principal_invalid')
  sid=getattr(session,'session_id',None)
  if not isinstance(sid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',sid):raise NativePrincipalRefused('native_principal_session_invalid')
  principal.bind(request_id);key=(sid,request_id)
  with self.lock:
   now=self.clock()
   for old,row in list(self.rows.items()):
    if now>=row['deadline']:
     row['principal'].close();self.rows.pop(old,None)
   if key in self.rows and self.rows[key]['principal'] is not principal:raise NativePrincipalRefused('native_principal_turn_owned')
   if key not in self.rows and len(self.rows)>=256:raise NativePrincipalRefused('native_principal_capacity')
   self.rows[key]={'principal':principal,'session':session,'deadline':now+3600}
 def verify(self,session,request_id):
  if not self.lock.acquire(blocking=False):return None
  try:row=self.rows.get((getattr(session,'session_id',None),request_id))
  finally:self.lock.release()
  if not row or row['session'] is not session or self.clock()>=row['deadline']:return False
  return row['principal'].verify(session,request_id)
 def retire(self,session,request_id):
  with self.lock:row=self.rows.pop((getattr(session,'session_id',None),request_id),None)
  if row:row['principal'].close()
 def owns_selection(self,session,request_id,client_id,capability,epoch):
  if not self.lock.acquire(blocking=False):return None
  try:row=self.rows.get((getattr(session,'session_id',None),request_id))
  finally:self.lock.release()
  if not row or row['session'] is not session or self.clock()>=row['deadline']:return False
  return row['principal'].owns_selection(session,request_id,client_id,capability,epoch)
 def owns_selection_hash(self,session,request_id,client_id,capability_hash,epoch):
  if not self.lock.acquire(blocking=False):return None
  try:row=self.rows.get((getattr(session,'session_id',None),request_id))
  finally:self.lock.release()
  if not row or row['session'] is not session or self.clock()>=row['deadline']:return False
  return row['principal'].owns_selection_hash(session,request_id,client_id,capability_hash,epoch)
