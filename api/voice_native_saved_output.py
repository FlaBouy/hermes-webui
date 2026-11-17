"""Staged saved-turn output adapter. Explicit dependencies; no auto-install.

The caller must own the session writer when submit() registers its saved row.
The ACK waiter must return terminal proof from the shared managed journal, not
a browser event or a legacy queue flag. All sidecar calls occur off that writer.
"""
import hashlib,re,secrets,threading,time,uuid
from api.managed_speech import digest
from api.voice_native_binding import NativeSpeechBindings
from api.voice_managed_authority import AuthorityRefused

class SavedOutputRefused(ValueError):pass
_ACK_WAIT_SLOTS=threading.BoundedSemaphore(2)
_CORE_WAIT_SLOTS=threading.BoundedSemaphore(2)

class SavedOutput:
 def __init__(self,owner,*,session_current_fast,writer_for,wait_exact_ack,verify_core_final,notify_failure,request,destination,thread_factory=None):
  if not all(callable(x) for x in (session_current_fast,writer_for,wait_exact_ack,verify_core_final,notify_failure,request)):raise SavedOutputRefused('saved_output_dependencies_unavailable')
  self.owner=owner;self.registry=NativeSpeechBindings(session_current_fast=session_current_fast);self.writer_for=writer_for
  self.wait_ack=wait_exact_ack;self.verify_core_final=verify_core_final;self.notify=notify_failure;self.request=request;self.destination=destination
  self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True,name='voice-saved-native-output'))
  self.lock=threading.Lock();self.writers={}

 def check(self,operation):
  # Called by authority with OWNER held. Neither this mapping nor writer may
  # block under OWNER, since an active session writer may itself need OWNER.
  if not self.lock.acquire(blocking=False):return None
  try:writer=self.writers.get(operation.get('binding_id'))
  finally:self.lock.release()
  return self.registry.check_for_authority(operation,writer) if writer else False

 def submit(self,*,session,request_id,correlation_id,home_generation,assistant_content,spoken_text,voice_id):
  if not isinstance(spoken_text,str) or not spoken_text.strip() or len(spoken_text)>24000:raise SavedOutputRefused('saved_output_text_invalid')
  segments=[(start,min(start+800,len(spoken_text)),spoken_text[start:start+800]) for start in range(0,len(spoken_text),800)]
  if any(not part.strip() for _,_,part in segments):raise SavedOutputRefused('saved_output_segment_unrepresentable')
  writer=self.writer_for(session.session_id)
  if writer is None:raise SavedOutputRefused('saved_output_writer_unavailable')
  key=self.registry.register(session,request_id,correlation_id,assistant_content,spoken_text,home_generation)
  with self.lock:self.writers[key]=writer
  def worker():
   record=None
   try:
    def core_proof():
     if not _CORE_WAIT_SLOTS.acquire(blocking=False):raise SavedOutputRefused('saved_output_core_busy')
     done=threading.Event();box={}
     def read():
      try:box['proof']=self.verify_core_final(session,request_id,correlation_id,assistant_content,spoken_text)
      except Exception:pass
      finally:_CORE_WAIT_SLOTS.release();done.set()
     try:threading.Thread(target=read,daemon=True,name='voice-saved-core-proof').start()
     except Exception:
      _CORE_WAIT_SLOTS.release();raise SavedOutputRefused('saved_output_core_unavailable') from None
     if not done.wait(2):raise SavedOutputRefused('saved_output_core_timeout')
     proof=box.get('proof');expected={'session_id':session.session_id,'request_id':request_id,'correlation_id':correlation_id,'content_sha256':hashlib.sha256(assistant_content.encode()).hexdigest(),'spoken_sha256':hashlib.sha256(spoken_text.encode()).hexdigest()}
     if (not isinstance(proof,dict) or proof.get('source')!='native_core_disposition' or proof.get('permitted') is not True or proof.get('final_answer') is not True or proof.get('status')!='COMPLETED'
         or not isinstance(proof.get('operation_id'),str) or not proof['operation_id'] or any(proof.get(k)!=v for k,v in expected.items())):raise SavedOutputRefused('saved_output_core_unconfirmed')
    core_proof()
    if not _ACK_WAIT_SLOTS.acquire(blocking=False):raise SavedOutputRefused('saved_output_ack_busy')
    done=threading.Event();box={}
    def wait_ack():
     try:box['proof']=self.wait_ack(session.session_id,request_id)
     except Exception:pass
     finally:_ACK_WAIT_SLOTS.release();done.set()
    try:threading.Thread(target=wait_ack,daemon=True,name='voice-saved-native-ack').start()
    except Exception:
     _ACK_WAIT_SLOTS.release();raise SavedOutputRefused('saved_output_ack_unavailable') from None
    deadline=time.monotonic()+20
    while not done.wait(.25):
     if time.monotonic()>=deadline:raise SavedOutputRefused('saved_output_ack_timeout')
     identity={'binding_id':key,'session_id':session.session_id,'request_id':request_id,'stream_id':correlation_id,'spoken_sha256':hashlib.sha256(spoken_text.encode()).hexdigest()}
     if self.owner.lock.acquire(blocking=False):
      try:valid=self.check(identity)
      finally:self.owner.lock.release()
      if valid is False:raise SavedOutputRefused('saved_output_changed')
    proof=box.get('proof')
    if not isinstance(proof,dict) or proof.get('terminal') is not True or proof.get('state')!='completed' or proof.get('session_id')!=session.session_id or proof.get('request_id')!=request_id or not isinstance(proof.get('operation_id'),str) or not proof['operation_id']:
     raise SavedOutputRefused('saved_output_ack_unconfirmed')
    full_hash=hashlib.sha256(spoken_text.encode()).hexdigest()
    for offset,end,part in segments:
     core_proof()
     cap=self.request(self.destination,'/speak/managed-admission');epoch=cap.get('admission_epoch') if isinstance(cap,dict) else None
     if cap.get('protocol')!='managed_speech_v1' or cap.get('read_only') is not True or cap.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise SavedOutputRefused('managed_admission_unavailable')
     record={'origin':'native_saved','session_id':session.session_id,'request_id':request_id,'stream_id':correlation_id,'purpose':'final','binding_id':key,'spoken_sha256':full_hash,'output_sha256':full_hash,'offset':str(offset),'next_offset':str(end),'total_chars':str(len(spoken_text)),'operation_id':str(uuid.uuid4()),'request_digest':digest(part,voice_id),'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
     # Reservation cannot have committed when the nonblocking writer check
     # reports busy. Retry only that pre-dispatch condition, with no lock held.
     def pre_dispatch(action):
      limit=time.monotonic()+2
      while True:
       try:return action(record)
       except AuthorityRefused as exc:
        if str(exc)!='native_audio_busy' or time.monotonic()>=limit:raise
        threading.Event().wait(.01)
     pre_dispatch(self.owner.managed_audio.reserve)
     pre_dispatch(self.owner.managed_audio.dispatch)
     pre_dispatch(self.owner.managed_audio.validate_dispatch)
     payload={k:record[k] for k in ('operation_id','request_digest','cancel_token')};payload.update(expected_epoch=epoch,text=part,voice_id=voice_id or None,wait=True)
     done=threading.Event();box={}
     def send():
      try:box['receipt']=self.request(self.destination,'/speak/managed',body=payload,timeout=180)
      except Exception:pass
      finally:done.set()
     threading.Thread(target=send,daemon=True,name='voice-saved-native-sidecar').start()
     invalid=0
     while not done.wait(.25):
      # A busy lock is transient; a repeatedly invalid saved turn triggers
      # an exact-operation Stop, never a blanket stop or automatic replay.
      if not self.owner.lock.acquire(blocking=False):continue
      try:
       pending=set(getattr(self.owner,'native_pending',set()))
       if (self.owner.lease or getattr(self.owner,'physical_intent',None) or getattr(self.owner,'handoffs',set())
           or self.owner.device_output.busy() or (pending and pending!={session.session_id})):valid=False
       else:valid=self.check(record)
      finally:self.owner.lock.release()
      if valid is None:continue
      invalid=0 if valid else invalid+1
      if invalid>=2:
       stop_body={k:record[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
       receipt=self.request(self.destination,'/speak/operation-stop',body=stop_body,timeout=4)
       self.owner.managed_audio.settle(record,receipt)
       raise SavedOutputRefused('saved_output_cancelled')
     receipt=box.get('receipt')
     if receipt is None:raise SavedOutputRefused('saved_output_receipt_unknown')
     self.owner.managed_audio.settle(record,receipt)
     if receipt.get('state')!='completed':raise SavedOutputRefused('saved_output_interrupted')
   except Exception:
    # A prepared or submitted unknown operation remains fenced; never retry.
    if record is not None:
     try:
      with self.owner.lock,self.owner.managed_audio.store.transaction():self.owner.managed_audio.store.interrupt_idle_output(record)
     except Exception:pass
    try:self.notify(session,request_id,'saved_output_unconfirmed')
    except Exception:pass
   finally:
    self.registry.retire(key)
    with self.lock:self.writers.pop(key,None)
  try:self.thread_factory(worker).start()
  except Exception:
   self.registry.retire(key)
   with self.lock:self.writers.pop(key,None)
   raise SavedOutputRefused('saved_output_start_failed') from None
  return {'queued':True,'state':'pending','request_id':request_id,'playback_complete':False,'acoustic_delivery_verified':False}
