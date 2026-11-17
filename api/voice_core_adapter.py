"""PRIVATE reviewed-adapter prototype. No network client is constructed here.

The callable must be the staged, authenticated existing Core adapter, and the
input must come from server-owned authority, never directly from n8n/client.
"""
import hashlib,math,re,time
class CoreAdapterRefused(ValueError):pass

def _id(x):return isinstance(x,str) and re.fullmatch(r'[-A-Za-z0-9_]{1,128}',x) is not None

class SelectedReadCoreAdapter:
 def __init__(self,core_callable,*,wall_time=time.time,monotonic=time.monotonic,policy_register=None):
  if not callable(core_callable):raise CoreAdapterRefused('core_unavailable')
  if policy_register is not None and not callable(policy_register):raise CoreAdapterRefused('policy_registration_invalid')
  self.core,self.wall_time,self.monotonic,self.policy_register=core_callable,wall_time,monotonic,policy_register
 def __call__(self,call):
  if not isinstance(call,dict) or call.get('schema')!='biggy.voice-core-call.v1' or call.get('capability_id')!='pa.core.turn' or call.get('adapter_version')!=1:raise CoreAdapterRefused('unsupported_capability')
  inp=call.get('input');corr=call.get('correlation_id');idem=call.get('idempotency_key');deadline=call.get('deadline_ms')
  if (not isinstance(inp,dict) or not _id(inp.get('session_id')) or not _id(corr) or not _id(idem) or inp.get('correlation_id')!=corr or inp.get('idempotency_key')!=idem or not isinstance(inp.get('authority'),str) or not inp['authority'].startswith('owner_') or not isinstance(inp.get('objective'),str) or not inp['objective'].strip() or inp['objective']!=inp['objective'].strip() or hashlib.sha256(inp['objective'].encode()).hexdigest()!=call.get('input_sha256')):raise CoreAdapterRefused('identity_changed')
  # This first adapter explicitly handles only an existing, selected read plan.
  # No fallback to an unplanned call, arbitrary URL, second model, or write.
  plan=inp.get('realtime_read_plan')
  if not isinstance(plan,dict) or not plan:raise CoreAdapterRefused('selected_read_plan_required')
  if not isinstance(deadline,int) or isinstance(deadline,bool):raise CoreAdapterRefused('invalid_deadline')
  remaining=(deadline-self.wall_time()*1000)/1000
  if not math.isfinite(remaining) or remaining<=0:return {'dispatch_state':'not_dispatched','error':'deadline_expired_before_dispatch','replay_allowed':False}
  policy_context=self.policy_register(call) if self.policy_register is not None else None
  if policy_context is not None:
   if (not isinstance(policy_context,dict) or set(policy_context)!={'session_id','turn_id','request_id','plan_sha256'}
       or policy_context.get('session_id')!=inp['session_id'] or policy_context.get('request_id')!=corr
       or not _id(policy_context.get('turn_id')) or not re.fullmatch(r'[a-f0-9]{64}',str(policy_context.get('plan_sha256') or ''))):raise CoreAdapterRefused('policy_registration_invalid')
  return self.core(inp['objective'],session_id=inp['session_id'],correlation_id=corr,idempotency_key=idem,deadline_monotonic=self.monotonic()+remaining,realtime_read_plan=plan,**({'selected_policy_context':policy_context} if policy_context is not None else {}))
