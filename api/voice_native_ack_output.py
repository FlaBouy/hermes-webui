"""Staged managed native GPT acknowledgment; no automatic installation."""
import copy,json,secrets,threading,time,uuid
from api.managed_speech import digest
from api.voice_managed_authority import AuthorityRefused
from api.voice_native_ack_binding import qualify,revalidate_bounded

class NativeAckUnavailable(ValueError):pass

class NativeAckOutput:
 def __init__(self,owner,*,session_getter,session_current_fast,writer_for,read_scoped,request,destination,notify_failure,thread_factory=None):
  if not all(callable(x) for x in (session_getter,session_current_fast,writer_for,read_scoped,request,notify_failure)):raise NativeAckUnavailable('native_ack_dependencies_unavailable')
  self.owner=owner;self.session_getter=session_getter;self.current=session_current_fast;self.writer_for=writer_for;self.read=read_scoped
  self.request=request;self.destination=destination;self.notify=notify_failure;self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True,name='native-managed-ack'))
  self.lock=threading.Lock();self.bindings={};self.turns={}

 def check(self,operation,reserved):
  if not self.lock.acquire(blocking=False):return None
  try:entry=self.bindings.get(operation.get('binding_id'))
  finally:self.lock.release()
  if not entry or (entry['binding']['session_id'],entry['binding']['request_id'])!=(operation['session_id'],operation['request_id']):return False
  writer=entry['writer']
  if not writer.acquire(blocking=False):return None
  try:
   current=self.current(entry['session'],operation['request_id'])
   if current is None:return None
   if current is not True:return False
   try:current=qualify(session_id=operation['session_id'],request_id=operation['request_id'],scope='biggy:'+operation['session_id'],row=entry['row'],allow_completed=reserved)
   except Exception:return False
   original=entry['binding']
   if current==original:return True
   # A fixed ACK reserved at the real conversation-first acceptance may
   # finish after that same native turn receives its later Core admission.
   # Never turn this transition into proof authorizing a substantive reply.
   stable=('session_id','request_id','scope_hash','input_hash','native_thread_id','native_turn_id')
   return bool(reserved and original['admission_kind']=='conversation_first_pending_core' and current['admission_kind']=='core_admitted' and all(current[k]==original[k] for k in stable))
  finally:writer.release()

 def submit(self,*,session_id,request_id,conversation_scope,row,spoken_text,voice_id):
  binding=qualify(session_id=session_id,request_id=request_id,scope=conversation_scope,row=row)
  session=self.session_getter(session_id);writer=self.writer_for(session_id)
  if session is None or writer is None or getattr(session,'session_id',None)!=session_id or getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False):raise NativeAckUnavailable('native_ack_session_unavailable')
  if not isinstance(spoken_text,str) or not spoken_text.strip() or len(spoken_text)>800:raise NativeAckUnavailable('native_ack_text_invalid')
  key=secrets.token_urlsafe(32);turn=(session_id,request_id)
  with self.lock:
   now=time.monotonic()
   for old,value in list(self.turns.items()):
    if value.get('state') in {'terminal','failed'} and now>=value.get('deadline',0):self.turns.pop(old,None)
   if len(self.turns)>=256:raise NativeAckUnavailable('native_ack_capacity_exhausted')
   if turn in self.turns:raise NativeAckUnavailable('native_ack_already_owned')
   self.bindings[key]={'binding':binding,'session':session,'writer':writer,'row':row};self.turns[turn]={'state':'pending','operation_id':None,'deadline':now+3600}
  def worker():
   try:
    revalidate_bounded(binding,read_scoped=self.read)
    cap=self.request(self.destination,'/speak/managed-admission');epoch=cap.get('admission_epoch') if isinstance(cap,dict) else None
    if cap.get('protocol')!='managed_speech_v1' or cap.get('read_only') is not True or cap.get('max_text_chars')!=800 or not isinstance(epoch,str) or len(epoch)!=32 or any(c not in '0123456789abcdef' for c in epoch):raise NativeAckUnavailable('managed_admission_unavailable')
    operation={'origin':'native_journal_ack','session_id':session_id,'request_id':request_id,'binding_id':key,'operation_id':str(uuid.uuid4()),'request_digest':digest(spoken_text,voice_id),'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
    def pre_dispatch(action):
     until=time.monotonic()+2
     while True:
      try:return action(operation)
      except AuthorityRefused as exc:
       if str(exc)!='native_audio_busy' or time.monotonic()>=until:raise
       threading.Event().wait(.01)
    pre_dispatch(self.owner.managed_audio.reserve)
    with self.lock:self.turns[turn].update(state='reserved',operation_id=operation['operation_id'])
    pre_dispatch(self.owner.managed_audio.dispatch);pre_dispatch(self.owner.managed_audio.validate_dispatch)
    payload={k:operation[k] for k in ('operation_id','request_digest','cancel_token')};payload.update(expected_epoch=epoch,text=spoken_text,voice_id=voice_id or None,wait=True)
    done=threading.Event();box={}
    def send():
     try:box['receipt']=self.request(self.destination,'/speak/managed',body=payload,timeout=180)
     except Exception:pass
     finally:done.set()
    threading.Thread(target=send,daemon=True,name='native-managed-ack-sidecar').start();invalid=0
    while not done.wait(.25):
     if not self.owner.lock.acquire(blocking=False):continue
     try:
      pending=set(getattr(self.owner,'native_pending',set()))
      if (self.owner.lease or getattr(self.owner,'physical_intent',None) or getattr(self.owner,'handoffs',set())
          or self.owner.device_output.busy() or (pending and pending!={session_id})):valid=False
      else:valid=self.check(operation,True)
     finally:self.owner.lock.release()
     if valid is None:continue
     invalid=0 if valid else invalid+1
     if invalid>=2:
      stop_body={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
      receipt=self.request(self.destination,'/speak/operation-stop',body=stop_body,timeout=4)
      self.owner.managed_audio.settle(operation,receipt)
      raise NativeAckUnavailable('native_ack_cancelled')
    receipt=box.get('receipt')
    if receipt is None:raise NativeAckUnavailable('native_ack_receipt_unknown')
    self.owner.managed_audio.settle(operation,receipt)
    if receipt.get('state')!='completed':raise NativeAckUnavailable('native_ack_interrupted')
    with self.lock:self.turns[turn]['state']='terminal'
   except Exception:
    with self.lock:self.turns[turn]['state']='failed'
    try:self.notify(session,request_id,'native_ack_unconfirmed')
    except Exception:pass
   finally:
    with self.lock:self.bindings.pop(key,None)
  try:self.thread_factory(worker).start()
  except Exception:
   with self.lock:self.bindings.pop(key,None);self.turns[turn]['state']='failed'
   raise NativeAckUnavailable('native_ack_start_failed') from None
  return {'queued':True,'request_id':request_id,'delivery_lane':'managed_smedley','playback_complete':False,'acoustic_delivery_verified':False}

 def wait_exact(self,session_id,request_id,timeout=20):
  deadline=time.monotonic()+timeout;turn=(session_id,request_id)
  while time.monotonic()<deadline:
   with self.lock:entry=copy.copy(self.turns.get(turn) or {})
   op=entry.get('operation_id')
   if entry.get('state')=='failed' or not entry:break
   if op:
    with self.owner.lock,self.owner.managed_audio.store.transaction():
     receipt=self.owner.managed_audio.store.read().get('settled',{}).get(op)
    if isinstance(receipt,dict):
     identity=receipt.get('identity') or {}
     if (identity.get('origin'),identity.get('session_id'),identity.get('request_id'),identity.get('operation_id'))==('native_journal_ack',session_id,request_id,op) and receipt.get('terminal') is True:
      return {'session_id':session_id,'request_id':request_id,'operation_id':op,'terminal':True,'state':receipt.get('state')}
   threading.Event().wait(.05)
  return {'session_id':session_id,'request_id':request_id,'terminal':False,'state':'unknown'}
