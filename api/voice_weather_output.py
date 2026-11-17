"""Managed ACK and ordered final for one admitted weather UI turn."""
import hashlib,re,secrets,threading,time,uuid
from api.managed_speech import digest
from api.voice_managed_authority import AuthorityRefused

class WeatherOutputRefused(ValueError):pass

class WeatherOutput:
 def __init__(self,owner,turns,*,request,destination,notify_failure,thread_factory=None):
  if not callable(request) or not callable(notify_failure):raise WeatherOutputRefused('weather_output_configuration')
  self.owner=owner;self.turns=turns;self.request=request;self.destination=destination;self.notify=notify_failure
  self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True,name='weather-managed-output'))
  self.lock=threading.Lock();self.acks={}
 def ack_check(self,operation,reserved):
  return self.turns.ack_current(operation['session_id'],operation['request_id'],operation['correlation_id'],reserved)
 def output_check(self,operation,reserved):
  return self.turns.saved_output_current(operation['session_id'],operation['request_id'],operation['correlation_id'],operation['output_sha256'])
 def _reserve(self,operation):
  deadline=time.monotonic()+2
  for action in (self.owner.managed_audio.reserve,self.owner.managed_audio.dispatch,self.owner.managed_audio.validate_dispatch):
   while True:
    try:action(operation);break
    except AuthorityRefused as exc:
     if str(exc)!='weather_audio_busy' or time.monotonic()>=deadline:raise
     threading.Event().wait(.01)
 def _send(self,operation,text,voice_id):
  payload={k:operation[k] for k in ('operation_id','request_digest','cancel_token')};payload.update(expected_epoch=operation['reservation_epoch'],text=text,voice_id=voice_id or None,wait=True)
  done=threading.Event();box={}
  def send():
   try:box['receipt']=self.request(self.destination,'/speak/managed',body=payload,timeout=180)
   except Exception:pass
   finally:done.set()
  threading.Thread(target=send,daemon=True,name='weather-managed-sidecar').start();invalid=0
  while not done.wait(.25):
   if not self.owner.lock.acquire(blocking=False):continue
   try:
    pending=set(getattr(self.owner,'native_pending',set()))
    if (self.owner.lease or getattr(self.owner,'physical_intent',None) or getattr(self.owner,'handoffs',set()) or self.owner.device_output.busy() or (pending and pending!={operation['session_id']})):valid=False
    else:valid=(self.ack_check(operation,True) if operation['origin']=='ui_weather_ack' else self.output_check(operation,True))
   finally:self.owner.lock.release()
   if valid is None:continue
   invalid=0 if valid else invalid+1
   if invalid>=2:
    stop={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
    receipt=self.request(self.destination,'/speak/operation-stop',body=stop,timeout=4);self.owner.managed_audio.settle(operation,receipt)
    raise WeatherOutputRefused('weather_output_cancelled')
  receipt=box.get('receipt')
  if receipt is None:raise WeatherOutputRefused('weather_output_unknown')
  self.owner.managed_audio.settle(operation,receipt)
  if receipt.get('state')!='completed':raise WeatherOutputRefused('weather_output_interrupted')
 def _operation(self,origin,sid,rid,corr,text,voice_id,**fields):
  cap=self.request(self.destination,'/speak/managed-admission');epoch=cap.get('admission_epoch') if isinstance(cap,dict) else None
  if not isinstance(cap,dict) or cap.get('protocol')!='managed_speech_v1' or cap.get('read_only') is not True or cap.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise WeatherOutputRefused('managed_admission_unavailable')
  return {'origin':origin,'session_id':sid,'request_id':rid,'correlation_id':corr,'operation_id':str(uuid.uuid4()),'request_digest':digest(text,voice_id),'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32),**fields}
 def queue_ack(self,sid,rid,corr,text,voice_id):
  if not isinstance(text,str) or not text.strip() or len(text)>800:raise WeatherOutputRefused('weather_ack_invalid')
  turn=(sid,rid)
  with self.lock:
   if turn in self.acks:raise WeatherOutputRefused('weather_ack_already_owned')
   self.turns.schedule_ack(sid,rid,corr)
   self.acks[turn]={'state':'pending','operation_id':None}
  def worker():
   operation=None;reserved=False
   try:
    operation=self._operation('ui_weather_ack',sid,rid,corr,text,voice_id);self._reserve(operation);reserved=True
    with self.lock:self.acks[turn].update(state='reserved',operation_id=operation['operation_id'])
    self._send(operation,text,voice_id)
    with self.lock:self.acks[turn]['state']='terminal'
   except Exception as exc:
    with self.lock:self.acks[turn]['state']='unknown' if reserved else 'not_started'
    try:self.notify(sid,rid,'weather_ack_unconfirmed:'+type(exc).__name__)
    except Exception:pass
  try:self.thread_factory(worker).start()
  except Exception:
   with self.lock:self.acks[turn]['state']='not_started'
   raise WeatherOutputRefused('weather_ack_start_failed') from None
  return {'queued':True,'request_id':rid,'playback_complete':False,'acoustic_delivery_verified':False}
 def wait_ack(self,sid,rid,corr,timeout=20):
  deadline=time.monotonic()+timeout
  while time.monotonic()<deadline:
   with self.lock:row=dict(self.acks.get((sid,rid)) or {})
   if not row or row.get('state')=='unknown':break
   if row.get('state')=='not_started':return {'terminal':True,'state':'not_started','request_id':rid}
   op=row.get('operation_id')
   if op:
    with self.owner.lock,self.owner.managed_audio.store.transaction():receipt=self.owner.managed_audio.store.read().get('settled',{}).get(op)
    identity=(receipt or {}).get('identity') or {}
    if (identity.get('origin'),identity.get('session_id'),identity.get('request_id'),identity.get('correlation_id'),identity.get('operation_id'))==('ui_weather_ack',sid,rid,corr,op) and receipt.get('terminal') is True:return {'terminal':True,'state':receipt.get('state'),'request_id':rid,'operation_id':op}
   threading.Event().wait(.05)
  return {'terminal':False,'state':'unknown','request_id':rid}
 def queue_final(self,sid,rid,corr,text,voice_id):
  if not isinstance(text,str) or not text.strip() or len(text)>24000:raise WeatherOutputRefused('weather_output_text_invalid')
  segments=[(start,min(start+800,len(text)),text[start:start+800]) for start in range(0,len(text),800)]
  if any(not part.strip() for _,_,part in segments):raise WeatherOutputRefused('weather_output_segment_invalid')
  def worker():
   operation=None
   try:
    ack=self.wait_ack(sid,rid,corr)
    if ack.get('terminal') is not True or ack.get('state') not in {'completed','not_started'}:raise WeatherOutputRefused('weather_ack_unconfirmed')
    full_hash=hashlib.sha256(text.encode()).hexdigest()
    for offset,end,part in segments:
     operation=self._operation('ui_weather_output',sid,rid,corr,part,voice_id,output_sha256=full_hash,offset=str(offset),next_offset=str(end),total_chars=str(len(text)))
     self._reserve(operation);self._send(operation,part,voice_id)
   except Exception:
    if operation is not None:
     try:
      with self.owner.lock,self.owner.managed_audio.store.transaction():self.owner.managed_audio.store.interrupt_idle_output(operation)
     except Exception:pass
    try:self.notify(sid,rid,'weather_output_unconfirmed')
    except Exception:pass
  try:self.thread_factory(worker).start()
  except Exception:raise WeatherOutputRefused('weather_output_start_failed') from None
  return {'queued':True,'request_id':rid,'playback_complete':False,'acoustic_delivery_verified':False}
