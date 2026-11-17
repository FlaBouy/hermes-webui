"""Private exact saved-turn binding for legacy server speech migration.

Registration must be called only by the already-authenticated owning route
while its session writer is held. Validation must run with OWNER and the same
session writer held; the injected session-cache check must be nonblocking.
This registry grants no output and is not installed automatically.
"""
import hashlib,hmac,re,secrets,threading,time

class NativeBindingRefused(ValueError):pass
def _hash(text):return hashlib.sha256(text.encode()).hexdigest()
def _id(value):return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value) is not None

class NativeSpeechBindings:
 def __init__(self,*,session_current_fast,clock=time.monotonic,profile='biggy'):
  if not callable(session_current_fast) or not callable(clock) or profile not in {'biggy','smedley'}:raise NativeBindingRefused('binding_configuration_unavailable')
  self.current=session_current_fast;self.clock=clock;self.profile=profile;self.lock=threading.Lock();self.rows={}
 def register(self,session,request_id,correlation,content,spoken,home_generation):
  sid=getattr(session,'session_id',None)
  if (not _id(sid) or not _id(request_id) or not _id(correlation) or getattr(session,'profile',None)!=self.profile or getattr(session,'read_only',False)
      or not isinstance(content,str) or not content.strip() or not isinstance(spoken,str) or not spoken.strip() or not isinstance(home_generation,int) or isinstance(home_generation,bool)):raise NativeBindingRefused('binding_identity_invalid')
  row=self._last(session)
  self._check_row(row,request_id,correlation,content,spoken)
  if int(getattr(session,'_home_generation',0) or 0)!=home_generation or self.current(session,request_id) is not True:raise NativeBindingRefused('binding_session_changed')
  key=secrets.token_urlsafe(32)
  with self.lock:
   now=self.clock()
   for old,row in list(self.rows.items()):
    if now>=row['deadline']:self.rows.pop(old,None)
   if len(self.rows)>=256:raise NativeBindingRefused('binding_capacity_exhausted')
   # Long spoken replies may take minutes; a fixed 30-second binding would
   # cut off later segments. This remains an upper bound, not a replay lease.
   ttl=min(3600,120+len(spoken)*.12)
   self.rows[key]={'session':session,'session_id':sid,'request_id':request_id,'correlation':correlation,'content_sha256':_hash(content),'spoken_sha256':_hash(spoken),'home_generation':home_generation,'deadline':now+ttl}
  return key
 @staticmethod
 def _last(session):
  rows=getattr(session,'messages',None)
  if not isinstance(rows,list) or not rows or not isinstance(rows[-1],dict):raise NativeBindingRefused('binding_row_unavailable')
  return rows[-1]
 @staticmethod
 def _check_row(row,request_id,correlation,content,spoken):
  timing=row.get('voice_timing') if isinstance(row.get('voice_timing'),dict) else {}
  if (row.get('role')!='assistant' or (row.get('_correlation_id') or row.get('correlation_id'))!=correlation
      or timing.get('request_id')!=request_id or row.get('content')!=content or (row.get('spoken_text') or row.get('spoken_reply'))!=spoken):raise NativeBindingRefused('binding_row_changed')
 def verify(self,key,session_id,request_id,correlation,spoken_hash):
  if not self.lock.acquire(blocking=False):raise NativeBindingRefused('binding_busy')
  try:row=self.rows.get(key)
  finally:self.lock.release()
  if not row or self.clock()>=row['deadline'] or (row['session_id'],row['request_id'],row['correlation'])!=(session_id,request_id,correlation) or not hmac.compare_digest(row['spoken_sha256'],spoken_hash):raise NativeBindingRefused('binding_unavailable')
  session=row['session']
  current=self.current(session,request_id)
  if current is None:raise NativeBindingRefused('binding_busy')
  if current is not True or getattr(session,'profile',None)!=self.profile or getattr(session,'read_only',False) or int(getattr(session,'_home_generation',0) or 0)!=row['home_generation']:raise NativeBindingRefused('binding_session_changed')
  item=self._last(session);content=item.get('content');spoken=item.get('spoken_text') or item.get('spoken_reply')
  if not isinstance(content,str) or not isinstance(spoken,str) or not hmac.compare_digest(_hash(content),row['content_sha256']) or not hmac.compare_digest(_hash(spoken),row['spoken_sha256']):raise NativeBindingRefused('binding_row_changed')
  self._check_row(item,request_id,correlation,content,spoken)
  return True
 def retire(self,key):
  with self.lock:self.rows.pop(key,None)

 def check_for_authority(self,request,writer):
  """Called with OWNER held; never wait for an existing session writer."""
  if not writer.acquire(blocking=False):return None
  try:
   try:return self.verify(request['binding_id'],request['session_id'],request['request_id'],request['stream_id'],request['spoken_sha256']) is True
   except NativeBindingRefused as exc:return None if str(exc)=='binding_busy' else False
   except KeyError:return False
  finally:writer.release()
