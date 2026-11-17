"""Exact authenticated Smedley saved-answer output on the shared audio journal.

This retains Smedley's existing reply policy; it does not assert a Biggy/Core
receipt or select a new provider. No component is installed automatically.
"""
import hashlib,re,secrets,threading,time,uuid
from api.managed_speech import digest
from api.voice_managed_authority import AuthorityRefused
from api.voice_native_binding import NativeSpeechBindings
from api.voice_native_principal import NativePrincipalRegistry,NativeVoicePrincipal

class SmedleyOutputRefused(ValueError):pass

class SmedleyOutput:
 def __init__(self,owner,*,session_current_fast,profile_current_fast,visible,writer_for,request,destination,notify_failure,thread_factory=None,selection_registry=None,require_selection=True):
  if not all(callable(x) for x in (session_current_fast,profile_current_fast,visible,writer_for,request,notify_failure)):raise SmedleyOutputRefused('smedley_output_configuration')
  self.owner=owner;self.current=session_current_fast;self.profile_current=profile_current_fast;self.visible=visible;self.writer_for=writer_for;self.request=request;self.destination=destination;self.notify=notify_failure;self.selection_registry=selection_registry;self.require_selection=require_selection
  self.principals=NativePrincipalRegistry(profile='smedley');self.bindings=NativeSpeechBindings(session_current_fast=self.principals.verify,profile='smedley');self.lock=threading.Lock();self.writers={}
  self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True,name='smedley-managed-output'))
 def check(self,operation):
  if not self.lock.acquire(blocking=False):return None
  try:writer=self.writers.get(operation.get('binding_id'))
  finally:self.lock.release()
  return self.bindings.check_for_authority(operation,writer) if writer else False
 def submit(self,handler,session,*,request_id,correlation_id,home_generation,content,spoken):
  if not isinstance(spoken,str) or not spoken.strip() or len(spoken)>24000:raise SmedleyOutputRefused('smedley_output_text_invalid')
  segments=[(offset,min(offset+800,len(spoken)),spoken[offset:offset+800]) for offset in range(0,len(spoken),800)]
  if any(not part.strip() for _,_,part in segments):raise SmedleyOutputRefused('smedley_output_segment_invalid')
  from api.voice_native_composition import make_selection_guard
  guard=make_selection_guard(handler,session,self.selection_registry,self.visible,required=self.require_selection)
  principal=NativeVoicePrincipal(handler,session,visible=self.visible,session_current_fast=self.current,profile_current_fast=self.profile_current,profile='smedley',selection_guard=guard)
  self.principals.bind(session,request_id,principal);writer=self.writer_for(session.session_id)
  if writer is None or not writer.acquire(timeout=2):self.principals.retire(session,request_id);raise SmedleyOutputRefused('smedley_writer_unavailable')
  try:key=self.bindings.register(session,request_id,correlation_id,content,spoken,home_generation)
  except Exception:self.principals.retire(session,request_id);raise
  finally:writer.release()
  with self.lock:self.writers[key]=writer
  def worker():
   operation=None
   try:
    full_hash=hashlib.sha256(spoken.encode()).hexdigest()
    for offset,end,part in segments:
     cap=self.request(self.destination,'/speak/managed-admission');epoch=cap.get('admission_epoch') if isinstance(cap,dict) else None
     if not isinstance(cap,dict) or cap.get('protocol')!='managed_speech_v1' or cap.get('read_only') is not True or cap.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise SmedleyOutputRefused('managed_admission_unavailable')
     operation={'origin':'smedley_saved','session_id':session.session_id,'request_id':request_id,'stream_id':correlation_id,'purpose':'final','binding_id':key,'spoken_sha256':full_hash,'output_sha256':full_hash,'offset':str(offset),'next_offset':str(end),'total_chars':str(len(spoken)),'operation_id':str(uuid.uuid4()),'request_digest':digest(part,None),'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
     def pre_dispatch(action):
      limit=time.monotonic()+2
      while True:
       try:return action(operation)
       except AuthorityRefused as exc:
        if str(exc)!='native_audio_busy' or time.monotonic()>=limit:raise
        threading.Event().wait(.01)
     pre_dispatch(self.owner.managed_audio.reserve);pre_dispatch(self.owner.managed_audio.dispatch);pre_dispatch(self.owner.managed_audio.validate_dispatch)
     payload={k:operation[k] for k in ('operation_id','request_digest','cancel_token')};payload.update(expected_epoch=epoch,text=part,voice_id=None,wait=True)
     done=threading.Event();box={}
     def send():
      try:box['receipt']=self.request(self.destination,'/speak/managed',body=payload,timeout=180)
      except Exception:pass
      finally:done.set()
     threading.Thread(target=send,daemon=True,name='smedley-managed-sidecar').start();invalid=0
     while not done.wait(.25):
      if not self.owner.lock.acquire(blocking=False):continue
      try:
       pending=set(getattr(self.owner,'native_pending',set()))
       if (self.owner.lease or getattr(self.owner,'physical_intent',None) or getattr(self.owner,'handoffs',set()) or self.owner.device_output.busy() or (pending and pending!={session.session_id})):valid=False
       else:valid=self.check(operation)
      finally:self.owner.lock.release()
      if valid is None:continue
      invalid=0 if valid else invalid+1
      if invalid>=2:
       stop={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')};receipt=self.request(self.destination,'/speak/operation-stop',body=stop,timeout=4);self.owner.managed_audio.settle(operation,receipt)
       raise SmedleyOutputRefused('smedley_output_cancelled')
     receipt=box.get('receipt')
     if receipt is None:raise SmedleyOutputRefused('smedley_output_unknown')
     self.owner.managed_audio.settle(operation,receipt)
     if receipt.get('state')!='completed':raise SmedleyOutputRefused('smedley_output_interrupted')
   except Exception:
    if operation is not None:
     try:
      with self.owner.lock,self.owner.managed_audio.store.transaction():self.owner.managed_audio.store.interrupt_idle_output(operation)
     except Exception:pass
    try:self.notify(session,request_id,'smedley_output_unconfirmed')
    except Exception:pass
   finally:
    self.bindings.retire(key);self.principals.retire(session,request_id)
    with self.lock:self.writers.pop(key,None)
  try:self.thread_factory(worker).start()
  except Exception:
   self.bindings.retire(key);self.principals.retire(session,request_id)
   with self.lock:self.writers.pop(key,None)
   raise SmedleyOutputRefused('smedley_output_start_failed') from None
  return {'queued':True,'state':'pending','request_id':request_id,'playback_complete':False,'acoustic_delivery_verified':False}
