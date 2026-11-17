"""Inactive, provider-free weather admission for a private coordinator.

Only an already authenticated WeatherTurns row can create a reference. The
reference and Core adapter registry are process local; a restart never repeats
an uncertain durable dispatch. No endpoint or service is installed here.
"""
import copy,hmac,re,secrets,threading,time
from api.voice_session_lock import voice_session_locks
from api.voice_weather_turns import _hash,_sha

class WeatherCoordinatorRefused(ValueError):pass

class WeatherCoordinator:
 def __init__(self,owner,turns,secret,*,registry,request_factory,deadline_policy,wall_time=time.time):
  if (not isinstance(secret,str) or len(secret)<32 or not callable(registry)
      or not callable(getattr(registry,'supports',None)) or not callable(request_factory) or not callable(deadline_policy)):
   raise WeatherCoordinatorRefused('configuration_unavailable')
  self.owner,self.turns,self.secret,self.registry=owner,turns,secret,registry
  self.request_factory,self.deadline_policy,self.wall_time=request_factory,deadline_policy,wall_time
  self.lock=threading.RLock();self.refs={}
 def owns_reference(self,reference):
  with self.lock:return reference in self.refs
 def _auth(self,secret):
  if not isinstance(secret,str) or not hmac.compare_digest(secret,self.secret):raise WeatherCoordinatorRefused('unauthorized')
 def _row(self,reference):
  with self.lock:row=self.refs.get(reference)
  if row is None:raise WeatherCoordinatorRefused('unknown_or_consumed')
  return row
 def _current_locked(self,row,state):
  turn=row['turn'];session=turn['session']
  if (turn['state']!=state or self.turns.actor(session,turn['request_id']) is not True
      or self.turns.session_current(session) is not True or getattr(session,'read_only',False)
      or getattr(session,'_home_generation',0)!=turn['home_generation']):raise WeatherCoordinatorRefused('ownership_changed')
 def reserve(self,session_id,request_id,correlation_id):
  with self.turns.lock:turn=self.turns.rows.get((session_id,request_id))
  if turn is None or turn['correlation_id']!=correlation_id:raise WeatherCoordinatorRefused('turn_unavailable')
  with voice_session_locks(self.owner.lock,turn['writer']),self.turns.lock,self.lock:
   self._current_locked({'turn':turn},'reserved')
   if turn.get('coordinator_ref'):raise WeatherCoordinatorRefused('already_reserved')
   if turn['objective'].strip()==turn['ui_action']:raise WeatherCoordinatorRefused('local_view_not_coordinated')
   ref='v_'+secrets.token_hex(14);turn['coordinator_ref']=ref;self.refs[ref]={'turn':turn,'stage':'reserved'}
   return ref
 def claim(self,reference,secret):
  self._auth(secret);row=self._row(reference);turn=row['turn'];session=turn['session']
  with voice_session_locks(self.owner.lock,turn['writer']),self.turns.lock,self.lock:
   if row['stage']!='reserved':raise WeatherCoordinatorRefused('already_claimed_or_unknown')
   self._current_locked(row,'reserved');rid=turn['request_id'];corr=turn['correlation_id'];sid=session.session_id
   deadline=self.deadline_policy(session,rid,corr)
   if type(deadline) is not int or not int(self.wall_time()*1000)<deadline<=9007199254740991:raise WeatherCoordinatorRefused('deadline_unavailable')
   inp=self.request_factory(session,rid,corr,turn['objective'],turn['ui_action'])
   if (not isinstance(inp,dict) or inp.get('session_id')!=sid or inp.get('objective')!=turn['objective']
       or inp.get('correlation_id')!=corr or inp.get('idempotency_key')!=rid):raise WeatherCoordinatorRefused('core_request_unavailable')
   key=('pa.core.weather',1)
   if not self.registry.supports(*key):raise WeatherCoordinatorRefused('capability_unavailable')
   claimed=self.turns.ledger.claim(sid,corr,rid,turn['input_sha256'],'ui_weather',turn['capability'])
   if claimed.get('claimed') is not True:raise WeatherCoordinatorRefused('claim_not_new')
   call={'schema':'biggy.voice-core-call.v1','capability_id':key[0],'adapter_version':key[1],'input_sha256':turn['input_sha256'],'correlation_id':corr,'idempotency_key':rid,'deadline_ms':deadline,'input':copy.deepcopy(inp)}
   turn.update(state='claimed',claim=claimed['claim_capability']);row.update(stage='claimed',call=call)
   envelope={'schema':'biggy.voice-ui-turn.v1','source':'ui_weather','session_id':sid,'turn_id':reference,'request_id':rid,'correlation_id':corr,'input_sha256':turn['input_sha256'],'advisory_kind':'tool'}
   row['envelope']=copy.deepcopy(envelope)
   return {'schema':'biggy.voice-claim.v2','claimed':True,'turn_ref':reference,'voice_turn':envelope,'core_call':copy.deepcopy(call),'deadline_ms':deadline}
 def dispatch(self,reference,secret):
  self._auth(secret);row=self._row(reference);turn=row['turn'];session=turn['session']
  with voice_session_locks(self.owner.lock,turn['writer']),self.turns.lock,self.lock:
   if row['stage']!='claimed':raise WeatherCoordinatorRefused('already_dispatched_or_unknown')
   self._current_locked(row,'claimed');call=row['call'];rid=turn['request_id'];corr=turn['correlation_id']
   if int(self.wall_time()*1000)>=call['deadline_ms']:raise WeatherCoordinatorRefused('deadline_expired')
   if not self.registry.supports(call['capability_id'],call['adapter_version']):raise WeatherCoordinatorRefused('capability_unavailable')
   done=self.turns.ledger.commit_dispatch(session.session_id,corr,rid,turn['input_sha256'],'ui_weather',turn['claim'])
   if done.get('committed') is not True:raise WeatherCoordinatorRefused('dispatch_not_new')
   turn['state']='dispatch_committed';row['stage']='dispatch_committed';payload=copy.deepcopy(call)
  try:result=self.registry(payload)
  except Exception:
   self.turns.fail_core(session.session_id,rid,corr)
   return {'state':'unknown','request_id':rid,'replay_allowed':False}
  with self.lock:row['result']=copy.deepcopy(result)
  return {'state':'result_received_unverified','request_id':rid,'result':result,'replay_allowed':False}
 def execute(self,session_id,request_id,correlation_id,*,invoke):
  """Call one authenticated coordinator and consume only its exact result."""
  if not callable(invoke):raise WeatherCoordinatorRefused('coordinator_unavailable')
  reference=self.reserve(session_id,request_id,correlation_id)
  try:
   response=invoke(reference)
   row=self._row(reference)
   with self.lock:expected=copy.deepcopy(row.get('envelope'))
   if (not isinstance(response,dict) or response.get('schema')!='biggy.voice-coordinator.v1'
       or response.get('decision')!='PA_CORE' or response.get('voice_turn')!=expected
       or not isinstance(response.get('core_result'),dict)
       or response['core_result'].get('state')!='result_received_unverified'
       or response['core_result'].get('request_id')!=request_id):raise WeatherCoordinatorRefused('coordinator_result_unconfirmed')
   result=response['core_result'].get('result');self.accept(reference,result)
   return result
  except Exception:
   self.turns.fail_core(session_id,request_id,correlation_id)
   raise WeatherCoordinatorRefused('coordinator_result_unknown_no_retry') from None
 def accept(self,reference,response):
  row=self._row(reference);turn=row['turn'];session=turn['session']
  with voice_session_locks(self.owner.lock,turn['writer']),self.turns.lock,self.lock:
   if row['stage']!='dispatch_committed' or 'result' not in row or response!=row['result']:
    raise WeatherCoordinatorRefused('result_unavailable_or_changed')
   self._current_locked(row,'dispatch_committed');corr=turn['correlation_id'];rid=turn['request_id']
   if (not isinstance(response,dict) or response.get('ok') is not True or response.get('transport')!='jarvis_ii_pa_core'
       or response.get('response_status')!='COMPLETED' or response.get('correlation_id')!=corr
       or response.get('core_return_correlation')!=corr or not isinstance(response.get('reply'),str) or not response['reply'].strip()
       or not isinstance(response.get('spoken_text'),str) or not response['spoken_text'].strip()):
    self.turns.ledger.mark_dispatch_unknown(rid,turn['claim']);turn['state']='dispatch_unknown';row['stage']='unknown'
    raise WeatherCoordinatorRefused('core_result_unconfirmed')
   result_hash=_hash(response);outcome=self.turns.ledger.decision(rid,turn['claim'],'PA_CORE',result_hash)
   if outcome.get('state')!='decided' or outcome.get('duplicate'):raise WeatherCoordinatorRefused('result_already_consumed')
   turn.update(state='decided',result_sha256=result_hash,reply_sha256=_sha(response['reply']),spoken_sha256=_sha(response['spoken_text']))
   row['stage']='decided'
   return {'state':'decided','request_id':rid,'correlation_id':corr,'result_sha256':result_hash,'replay_allowed':False}
