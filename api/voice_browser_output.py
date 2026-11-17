"""Private candidate: exact browser audio custody in the shared voice journal.

No HTTP route or browser caller is installed here. Only the original page may
attest that its media element stopped. This journal never stores audio or text.
"""
import hashlib,hmac,os,re,time,uuid
from contextlib import contextmanager
from api.voice_session_lock import voice_session_locks

class BrowserOutputRefused(ValueError):pass

def digest(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()
def valid_id(text):return isinstance(text,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',text) is not None

class BrowserTurnOutput:
 def __init__(self,admission):
  self.admission=admission;self.owner=admission.owner
  with self.owner.lock:
   if not hasattr(self.owner,'_browser_output_senders'):self.owner._browser_output_senders=set()
 def require_shared(self,session,lease):
  store=self.owner.managed_audio.store
  if getattr(store,'schema',2)!=4:return
  shared=store.shared_turn();identity=(shared or {}).get('identity') or {}
  if (not shared or shared.get('state')!='active' or shared.get('exposure')!='published' or identity.get('transport')!='browser'
      or identity.get('session_id')!=session.session_id or identity.get('lease_sha256')!=digest(lease)
      or identity.get('owner_instance')!=getattr(self.owner,'shared_owner_instance',None)
      or getattr(self.owner,'shared_owner_pid',None)!=os.getpid()):
   raise BrowserOutputRefused('shared_browser_custody_changed')
 @contextmanager
 def custody(self,session,tid,rid,lease,text):
  a=self.admission
  # Only wait/retry for the pre-body locks; never repeat audio generation,
  # delivery, receipt, journal writes or any already-started operation.
  with a.lock:initial=a.pending.get(tid)
  if not initial:raise BrowserOutputRefused('browser_custody_changed')
  with a._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),a.lock:
   row=a.pending.get(tid)
   if (not row or row['session'] is not session or a.session_getter(session.session_id) is not session
       or row['stage']!='decided' or row['args'][:3]!=(session.session_id,tid,rid) or row['args'][4]!='browser_realtime'
       or not isinstance(lease,str) or not hmac.compare_digest(digest(lease),row['lease_hash'])
       or not isinstance(text,str) or not hmac.compare_digest(digest(text),row.get('output_sha256',''))
       or row.get('cancelled',lambda:False)()):raise BrowserOutputRefused('browser_custody_changed')
   try:user=a._check(session,tid,row['lease_hash'],row['press'],row['selection'],row['transport'])
   except Exception:raise BrowserOutputRefused('browser_custody_changed') from None
   if not hmac.compare_digest(digest(user),row['args'][3]):raise BrowserOutputRefused('input_changed')
   yield
 def reserve(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token):
  if not valid_id(client_id) or not isinstance(cleanup_token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',cleanup_token):raise BrowserOutputRefused('invalid_cleanup_identity')
  try:valid_uuid=str(uuid.UUID(playback_id))==playback_id
  except (ValueError,TypeError,AttributeError):valid_uuid=False
  if not valid_uuid or not isinstance(text,str) or not text.strip() or len(text)>24000:raise BrowserOutputRefused('invalid_output')
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   store=self.owner.managed_audio.store;self.require_shared(session,lease);db=store._db()
   if store.read().get('active') is not None or store.has_unsettled_output():raise BrowserOutputRefused('audio_unsettled')
   try:db.execute('INSERT INTO browser_output VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(playback_id,session.session_id,tid,rid,client_id,digest(cleanup_token),digest(lease),digest(text),len(text),0,None,'active'))
   except Exception as exc:raise BrowserOutputRefused('playback_already_consumed') from exc
  return {'reserved':True,'request_id':rid,'operation_id':playback_id,'playback_complete':False,'acoustic_delivery_verified':False}
 def segment(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token,offset):
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   self.require_shared(session,lease);db=self.owner.managed_audio.store._db();row=db.execute('SELECT client_id,cleanup_sha256,lease_sha256,output_sha256,total,offset,state FROM browser_output WHERE playback_id=? AND session_id=? AND turn_id=? AND request_id=?',(playback_id,session.session_id,tid,rid)).fetchone()
   if (not row or row[0]!=client_id or not isinstance(cleanup_token,str) or not hmac.compare_digest(row[1],digest(cleanup_token))
       or not hmac.compare_digest(row[2],digest(lease)) or row[3]!=digest(text) or row[4]!=len(text) or type(offset) is not int or row[5]!=offset or row[6]!='active'):raise BrowserOutputRefused('segment_identity_changed')
   from api.result_audio_chunks import segment as speech_segment
   part,end=speech_segment(text,offset,limit=800)
   if not part.strip():raise BrowserOutputRefused('segment_unrepresentable')
   if db.execute("UPDATE browser_output SET next_offset=?,state='segment_pending' WHERE playback_id=? AND state='active' AND offset=?",(end,playback_id,offset)).rowcount!=1:raise BrowserOutputRefused('segment_already_reserved')
   return {'playback_id':playback_id,'offset':offset,'next_offset':end,'total_chars':len(text),'text':part}
 def generation(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token,offset,next_offset,finish=False):
  """Fence one audio generation before I/O and never retry an unknown send."""
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   self.require_shared(session,lease);db=self.owner.managed_audio.store._db();row=db.execute('SELECT client_id,cleanup_sha256,lease_sha256,output_sha256,total,offset,next_offset,state FROM browser_output WHERE playback_id=? AND session_id=? AND turn_id=? AND request_id=?',(playback_id,session.session_id,tid,rid)).fetchone()
   expected='generating' if finish else 'segment_pending'
   if (not row or row[0]!=client_id or not isinstance(cleanup_token,str) or not hmac.compare_digest(row[1],digest(cleanup_token)) or row[2]!=digest(lease) or row[3]!=digest(text) or row[4]!=len(text) or type(offset) is not int or type(next_offset) is not int or row[5:8]!=(offset,next_offset,expected)):raise BrowserOutputRefused('generation_identity_changed')
   db.execute('UPDATE browser_output SET state=? WHERE playback_id=?',('media_ready' if finish else 'generating',playback_id))
   return text[offset:next_offset]
 def generation_guard(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token,offset,next_offset,ready=False):
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   self.require_shared(session,lease);db=self.owner.managed_audio.store._db();row=db.execute('SELECT client_id,cleanup_sha256,lease_sha256,output_sha256,total,offset,next_offset,state FROM browser_output WHERE playback_id=? AND session_id=? AND turn_id=? AND request_id=?',(playback_id,session.session_id,tid,rid)).fetchone()
   expected='media_ready' if ready else 'generating'
   if (not row or row[0]!=client_id or not isinstance(cleanup_token,str) or not hmac.compare_digest(row[1],digest(cleanup_token)) or row[2]!=digest(lease) or row[3]!=digest(text) or row[4]!=len(text) or row[5:8]!=(offset,next_offset,expected)):raise BrowserOutputRefused('generation_custody_changed')
 def render(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token,offset,next_offset,voice_personality,renderer=None,reader=None):
  """Use the existing configured renderer once, with checks around network I/O."""
  if renderer is None:
   from api.biggy_realtime import open_existing_speech_audio as renderer
  if reader is None:
   from api.complete_audio import read_complete as reader
  if voice_personality not in {'biggy','argus'}:raise BrowserOutputRefused('voice_speaker_unavailable')
  args=dict(client_id=client_id,playback_id=playback_id,cleanup_token=cleanup_token,offset=offset,next_offset=next_offset)
  started=time.monotonic();stage='generation_reserve'
  try:
   part=self.generation(session,tid,rid,lease,text,**args)
   def check():self.generation_guard(session,tid,rid,lease,text,**args)
   stage='renderer_open'
   with renderer(part,{'voice_personality':voice_personality},assert_custody=check) as stream:
    stage='read_complete';data=reader(stream,max_bytes=16*1024*1024,check=check,deadline=time.monotonic()+40)
   if not isinstance(data,bytes) or not data:raise BrowserOutputRefused('audio_unavailable')
   stage='generation_commit';check();self.generation(session,tid,rid,lease,text,finish=True,**args)
   return data
  except Exception as error:
   import logging
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   status=getattr(error,'status',None);status=status if type(status) is int and 100<=status<=599 else 0
   logging.getLogger('biggy.voice.diagnostic').warning('voice_audio operation=render stage=%s exception=%s status=%d elapsed_ms=%d',stage,kind,status,round((time.monotonic()-started)*1000))
   raise
 def send(self,session,tid,rid,lease,text,data,*,client_id,playback_id,cleanup_token,offset,next_offset,headers,write):
  """Register the sender before headers; Stop cannot retire while it exists."""
  args=dict(client_id=client_id,playback_id=playback_id,cleanup_token=cleanup_token,offset=offset,next_offset=next_offset)
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   self.require_shared(session,lease);db=self.owner.managed_audio.store._db();row=db.execute('SELECT client_id,cleanup_sha256,lease_sha256,output_sha256,total,offset,next_offset,state FROM browser_output WHERE playback_id=? AND session_id=? AND turn_id=? AND request_id=?',(playback_id,session.session_id,tid,rid)).fetchone()
   if (not row or row[0]!=client_id or not hmac.compare_digest(row[1],digest(cleanup_token)) or row[2]!=digest(lease) or row[3]!=digest(text) or row[4]!=len(text) or row[5:8]!=(offset,next_offset,'media_ready') or playback_id in self.owner._browser_output_senders):raise BrowserOutputRefused('output_send_unavailable')
   self.owner._browser_output_senders.add(playback_id)
  try:
   self.generation_guard(session,tid,rid,lease,text,ready=True,**args);headers(len(data))
   for i in range(0,len(data),8192):
    self.generation_guard(session,tid,rid,lease,text,ready=True,**args);write(data[i:i+8192])
  finally:
   with self.owner.lock:self.owner._browser_output_senders.discard(playback_id)
 def receipt(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token,offset,next_offset,state,stopped):
  if state not in {'completed','interrupted','unknown'} or stopped is not True:raise BrowserOutputRefused('element_stop_unconfirmed')
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   if playback_id in self.owner._browser_output_senders:raise BrowserOutputRefused('output_send_active')
   db=self.owner.managed_audio.store._db();row=db.execute('SELECT client_id,cleanup_sha256,lease_sha256,output_sha256,total,offset,next_offset,state FROM browser_output WHERE playback_id=? AND session_id=? AND turn_id=? AND request_id=?',(playback_id,session.session_id,tid,rid)).fetchone()
   if (not row or row[0]!=client_id or not isinstance(cleanup_token,str) or not hmac.compare_digest(row[1],digest(cleanup_token)) or row[2]!=digest(lease) or row[3]!=digest(text) or row[4]!=len(text) or type(offset) is not int or type(next_offset) is not int or row[5:8]!=(offset,next_offset,'media_ready')):raise BrowserOutputRefused('segment_identity_changed')
   newoffset=next_offset if state=='completed' else offset;newstate=('awaiting_finish' if newoffset==len(text) else 'active') if state=='completed' else 'unknown'
   db.execute('UPDATE browser_output SET offset=?,next_offset=NULL,state=? WHERE playback_id=?',(newoffset,newstate,playback_id))
   return {'state':newstate,'completed_chars':newoffset,'total_chars':len(text),'acoustic_delivery_verified':False}
 def complete(self,session,tid,rid,lease,text,*,client_id,playback_id,cleanup_token):
  with self.custody(session,tid,rid,lease,text),self.owner.managed_audio.store.transaction():
   if playback_id in self.owner._browser_output_senders:raise BrowserOutputRefused('output_send_active')
   db=self.owner.managed_audio.store._db();row=db.execute('SELECT client_id,cleanup_sha256,lease_sha256,output_sha256,total,offset,state FROM browser_output WHERE playback_id=? AND session_id=? AND turn_id=? AND request_id=?',(playback_id,session.session_id,tid,rid)).fetchone()
   if (not row or row[0]!=client_id or not isinstance(cleanup_token,str) or not hmac.compare_digest(row[1],digest(cleanup_token)) or row[2]!=digest(lease) or row[3]!=digest(text) or row[4:7]!=(len(text),len(text),'awaiting_finish')):raise BrowserOutputRefused('playback_unconfirmed')
   result=self.owner.action('finish',session,{'lease':lease,'turn_id':tid,'text':text,'heard':text,'state':'completed'},coordinator_permit=self.admission._begin_permission)
   if result.get('ok') is not True:raise BrowserOutputRefused('history_unconfirmed')
   db.execute("UPDATE browser_output SET state='completed' WHERE playback_id=?",(playback_id,));self.admission.pending[tid]['stage']='finished'
   return {'state':'completed','acoustic_delivery_verified':False}
 def stopped_status(self,*,session_id,client_id,playback_id,cleanup_token,lease):
  """Read only: prove an exact earlier stopped cleanup, never replay it."""
  try:valid_playback=str(uuid.UUID(playback_id))==playback_id
  except (ValueError,TypeError,AttributeError):valid_playback=False
  if (not isinstance(session_id,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',session_id)
      or not valid_id(client_id) or not valid_playback
      or not isinstance(cleanup_token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',cleanup_token)
      or not isinstance(lease,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',lease)):
   raise BrowserOutputRefused('cleanup_identity_invalid')
  with self.owner.lock,self.owner.managed_audio.store.transaction():
   db=self.owner.managed_audio.store._db()
   row=db.execute('SELECT session_id,client_id,cleanup_sha256,lease_sha256,state FROM browser_output WHERE playback_id=?',(playback_id,)).fetchone()
   if (not row or row[0]!=session_id or row[1]!=client_id
       or not hmac.compare_digest(row[2],digest(cleanup_token)) or not hmac.compare_digest(row[3],digest(lease))):
    raise BrowserOutputRefused('cleanup_identity_changed')
   stopped=row[4]=='interrupted' and playback_id not in self.owner._browser_output_senders
   return {'state':'stopped' if stopped else 'unknown','cleanup_acknowledged':stopped,'replayed':False,'acoustic_delivery_verified':False}
 def stopped_cleanup(self,*,session_id,client_id,playback_id,cleanup_token,stopped):
  # Authenticated original-page stopped proof only. Never clear a newer lease.
  if stopped is not True or not isinstance(cleanup_token,str):raise BrowserOutputRefused('element_stop_unconfirmed')
  with self.owner.lock,self.owner.managed_audio.store.transaction():
   if playback_id in self.owner._browser_output_senders:raise BrowserOutputRefused('output_send_active')
   db=self.owner.managed_audio.store._db();row=db.execute('SELECT session_id,client_id,cleanup_sha256,lease_sha256,state FROM browser_output WHERE playback_id=?',(playback_id,)).fetchone()
   if not row or row[0]!=session_id or row[1]!=client_id or not hmac.compare_digest(row[2],digest(cleanup_token)) or row[4] not in {'active','segment_pending','generating','media_ready','awaiting_finish','unknown'}:raise BrowserOutputRefused('cleanup_identity_changed')
   lease=self.owner.lease or {};token=lease.get('token')
   if lease and (lease.get('sid')!=session_id or not isinstance(token,str) or not hmac.compare_digest(row[3],digest(token))):raise BrowserOutputRefused('other_owner_active')
   db.execute("UPDATE browser_output SET state='interrupted' WHERE playback_id=?",(playback_id,))
   return {'cleanup_acknowledged':True,'acoustic_delivery_verified':False,'replayed':False}
