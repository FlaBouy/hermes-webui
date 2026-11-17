"""Private durable ownership for an explicit weather UI → existing Core turn.

No Core call or audio is performed here. The authenticated original HTTP actor
and the actual server correlation are supplied by the existing caller. A
committed or unknown dispatch cannot be retried from this ledger.
"""
import hashlib,json,re,threading,time
from api.native_gpt_entry import is_explicit_deterministic_weather_ui_from_body

class WeatherTurnRefused(ValueError):pass
def _id(x):return isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',x) is not None
def _hash(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def _sha(text):return hashlib.sha256(text.encode()).hexdigest()

class WeatherTurns:
 def __init__(self,ledger,*,principal_current,session_current_fast,writer_for):
  if not all(callable(x) for x in (principal_current,session_current_fast,writer_for)):raise WeatherTurnRefused('weather_configuration_unavailable')
  self.ledger=ledger;self.actor=principal_current;self.session_current=session_current_fast;self.writer_for=writer_for;self.lock=threading.Lock();self.rows={}
 def begin(self,session,*,request_id,correlation_id,body,objective):
  sid=getattr(session,'session_id',None)
  if (getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False) or not all(_id(x) for x in (sid,request_id,correlation_id))
      or not is_explicit_deterministic_weather_ui_from_body(body) or not isinstance(objective,str) or not objective.strip() or len(objective)>8000):raise WeatherTurnRefused('weather_identity_invalid')
  action=str(body.get('deterministic_weather_ui_action') or body.get('explicit_pa_ui_action') or '').strip()
  if self.actor(session,request_id) is not True or self.session_current(session) is not True:raise WeatherTurnRefused('weather_actor_unavailable')
  input_hash=_hash({'action':action,'objective':objective,'correlation_id':correlation_id})
  receipt=self.ledger.reserve(sid,correlation_id,request_id,input_hash,'ui_weather')
  if receipt.get('new') is not True:raise WeatherTurnRefused('weather_already_reserved_no_retry')
  row={'session':session,'writer':self.writer_for(sid),'request_id':request_id,'correlation_id':correlation_id,'input_sha256':input_hash,'capability':receipt['capability'],'home_generation':getattr(session,'_home_generation',0),'ui_action':action,'objective':objective,'state':'reserved'}
  with self.lock:self.rows[(sid,request_id)]=row
  return {'session_id':sid,'request_id':request_id,'correlation_id':correlation_id,'state':'reserved','replay_allowed':False}
 def current(self,session_id,request_id,correlation_id,*,states):
  if not self.lock.acquire(blocking=False):return None
  try:row=self.rows.get((session_id,request_id))
  finally:self.lock.release()
  if not row or row['correlation_id']!=correlation_id or row['state'] not in states:return False
  session=row['session'];writer=row.get('writer')
  if writer is None or not writer.acquire(blocking=False):return None
  try:
   actor=self.actor(session,request_id);current=self.session_current(session)
   if actor is None or current is None:return None
   return bool(actor is True and current is True and not getattr(session,'read_only',False) and getattr(session,'_home_generation',0)==row['home_generation'])
  finally:writer.release()
 def schedule_ack(self,session_id,request_id,correlation_id):
  with self.lock:
   row=self.rows.get((session_id,request_id))
   if not row or row['correlation_id']!=correlation_id or row['state']!='reserved' or row.get('ack_deadline') is not None:raise WeatherTurnRefused('weather_ack_already_owned')
   # Match the existing weather ACK gate's bounded eight-second window.
   row['ack_deadline']=time.monotonic()+8
 def ack_current(self,session_id,request_id,correlation_id,reserved):
  if not self.lock.acquire(blocking=False):return None
  try:row=self.rows.get((session_id,request_id));deadline=row.get('ack_deadline') if row else None
  finally:self.lock.release()
  if deadline is None or (not reserved and time.monotonic()>=deadline):return False
  return self.current(session_id,request_id,correlation_id,states={'reserved','dispatch_committed','decided','decided_local'})
 def commit_core_dispatch(self,session_id,request_id,correlation_id):
  if not self._wait_current(session_id,request_id,correlation_id,states={'reserved'}):raise WeatherTurnRefused('weather_actor_changed')
  with self.lock:row=self.rows[(session_id,request_id)]
  claim=self.ledger.claim(session_id,correlation_id,request_id,row['input_sha256'],'ui_weather',row['capability'])
  if claim.get('claimed') is not True:raise WeatherTurnRefused('weather_claim_unavailable')
  committed=self.ledger.commit_dispatch(session_id,correlation_id,request_id,row['input_sha256'],'ui_weather',claim['claim_capability'])
  if committed.get('committed') is not True:raise WeatherTurnRefused('weather_dispatch_unavailable')
  with self.lock:row.update(state='dispatch_committed',claim=claim['claim_capability'])
  return {'committed':True,'request_id':request_id,'correlation_id':correlation_id,'replay_allowed':False}
 def accept_core_result(self,session_id,request_id,correlation_id,result):
  if not self._wait_current(session_id,request_id,correlation_id,states={'dispatch_committed'}):
   self.fail_core(session_id,request_id,correlation_id);raise WeatherTurnRefused('weather_actor_changed')
  if (not isinstance(result,dict) or result.get('ok') is not True or result.get('transport')!='jarvis_ii_pa_core'
      or result.get('response_status')!='COMPLETED' or result.get('correlation_id')!=correlation_id
      or result.get('core_return_correlation')!=correlation_id or not isinstance(result.get('reply'),str) or not result['reply'].strip()
      or not isinstance(result.get('spoken_text'),str) or not result['spoken_text'].strip()):
   self.fail_core(session_id,request_id,correlation_id);raise WeatherTurnRefused('weather_core_result_unconfirmed')
  try:result_hash=_hash(result)
  except Exception:
   self.fail_core(session_id,request_id,correlation_id);raise WeatherTurnRefused('weather_core_result_unconfirmed') from None
  with self.lock:row=self.rows[(session_id,request_id)];claim=row['claim']
  outcome=self.ledger.decision(request_id,claim,'PA_CORE',result_hash)
  if outcome.get('state')!='decided' or outcome.get('duplicate'):raise WeatherTurnRefused('weather_result_already_consumed')
  with self.lock:row.update(state='decided',result_sha256=result_hash,reply_sha256=_sha(result['reply']),spoken_sha256=_sha(result['spoken_text']))
  return {'state':'decided','request_id':request_id,'correlation_id':correlation_id,'result_sha256':result_hash,'replay_allowed':False}
 def accept_local_view(self,session_id,request_id,correlation_id,result):
  if not self._wait_current(session_id,request_id,correlation_id,states={'reserved'}):raise WeatherTurnRefused('weather_actor_changed')
  with self.lock:row=self.rows[(session_id,request_id)]
  if (row['objective'].strip()!=row['ui_action'] or not isinstance(result,dict) or result.get('transport')!='deterministic_weather_ui'
      or result.get('correlation_id')!=correlation_id or result.get('session_id')!=session_id or result.get('ok') is not True
      or result.get('reply')!='Opening the weather map.' or result.get('spoken_text')!='' or result.get('suppress_speech') is not True
      or result.get('advisory_verified') is not False or not isinstance(result.get('radar_view_model'),dict)):raise WeatherTurnRefused('weather_local_result_unconfirmed')
  result_hash=_hash(result)
  outcome=self.ledger.claim_and_decide(session_id,correlation_id,request_id,row['input_sha256'],'ui_weather',row['capability'],'LOCAL_VIEW',result_hash)
  if outcome.get('accepted') is not True:raise WeatherTurnRefused('weather_local_already_consumed')
  with self.lock:row.update(state='decided_local',result_sha256=result_hash)
  return {'state':'decided_local','request_id':request_id,'correlation_id':correlation_id,'replay_allowed':False}
 def _wait_current(self,session_id,request_id,correlation_id,*,states):
  deadline=time.monotonic()+2
  while True:
   current=self.current(session_id,request_id,correlation_id,states=states)
   if current is not None:return current is True
   if time.monotonic()>=deadline:return False
   threading.Event().wait(.01)
 def saved_output_current(self,session_id,request_id,correlation_id,spoken_hash):
  if not self.lock.acquire(blocking=False):return None
  try:row=self.rows.get((session_id,request_id))
  finally:self.lock.release()
  if not row or row['correlation_id']!=correlation_id or row['state']!='decided' or row['spoken_sha256']!=spoken_hash:return False
  writer=row['writer']
  if not writer.acquire(blocking=False):return None
  try:
   session=row['session'];actor=self.actor(session,request_id);current=self.session_current(session)
   if actor is None or current is None:return None
   if actor is not True or current is not True or getattr(session,'_home_generation',0)!=row['home_generation'] or getattr(session,'read_only',False):return False
   messages=getattr(session,'messages',None);last=messages[-1] if isinstance(messages,list) and messages else None
   return bool(isinstance(last,dict) and last.get('role')=='assistant' and last.get('_correlation_id')==correlation_id
       and isinstance(last.get('content'),str) and _sha(last['content'])==row['reply_sha256']
       and isinstance(last.get('spoken_text'),str) and _sha(last['spoken_text'])==spoken_hash)
  finally:writer.release()
 def fail_core(self,session_id,request_id,correlation_id):
  with self.lock:row=self.rows.get((session_id,request_id))
  if not row or row['correlation_id']!=correlation_id or row['state']!='dispatch_committed':return {'state':'unavailable','retry':False}
  outcome=self.ledger.mark_dispatch_unknown(request_id,row['claim'])
  if outcome.get('changed'):
   with self.lock:row['state']='dispatch_unknown'
  return outcome
 def mark_unknown_visible(self,session_id,request_id,correlation_id):
  with self.lock:row=self.rows.get((session_id,request_id))
  if not row or row['correlation_id']!=correlation_id:return False
  writer=row['writer']
  if not writer.acquire(timeout=2):return False
  try:
   session=row['session']
   if self.session_current(session) is not True:return False
   messages=getattr(session,'messages',None)
   if not isinstance(messages,list):return False
   pending=next((m for m in reversed(messages) if isinstance(m,dict) and m.get('role')=='assistant' and m.get('_correlation_id')==correlation_id and m.get('ask_jarvis_pending')),None)
   if pending is None:return False
   pending.update(content='Weather result could not be verified. Check this turn before retrying.',ask_jarvis_pending=False,ask_argus_pending=False,delivery_state='unknown',auto_resend=False,spoken_text='',spoken_reply='')
   if getattr(session,'active_stream_id',None)=='ask-argus-pending:'+correlation_id:session.active_stream_id=None
   if hasattr(session,'pending_started_at'):session.pending_started_at=None
   session.save();return True
  finally:writer.release()
