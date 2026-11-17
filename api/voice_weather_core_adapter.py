"""Explicit weather adapter into the existing bounded PA Core transport."""
import math,re,time
from api.voice_weather_turns import _hash

class WeatherCoreAdapterRefused(ValueError):pass
def _id(value):return isinstance(value,str) and re.fullmatch(r'[-A-Za-z0-9_]{1,128}',value) is not None

class WeatherCoreAdapter:
 def __init__(self,core,*,wall_time=time.time,monotonic=time.monotonic):
  if not callable(core):raise WeatherCoreAdapterRefused('core_unavailable')
  self.core,self.wall_time,self.monotonic=core,wall_time,monotonic
 def __call__(self,call):
  if not isinstance(call,dict) or call.get('schema')!='biggy.voice-core-call.v1' or call.get('capability_id')!='pa.core.weather' or call.get('adapter_version')!=1:raise WeatherCoreAdapterRefused('unsupported_capability')
  inp=call.get('input');corr=call.get('correlation_id');rid=call.get('idempotency_key');deadline=call.get('deadline_ms')
  if (not isinstance(inp,dict) or not all(_id(x) for x in (inp.get('session_id'),corr,rid)) or inp.get('correlation_id')!=corr or inp.get('idempotency_key')!=rid
      or not isinstance(inp.get('objective'),str) or not inp['objective'].strip() or not isinstance(inp.get('ui_action'),str) or not inp['ui_action'].strip()
      or _hash({'action':inp['ui_action'],'objective':inp['objective'],'correlation_id':corr})!=call.get('input_sha256')):raise WeatherCoreAdapterRefused('identity_changed')
  if type(deadline) is not int:raise WeatherCoreAdapterRefused('invalid_deadline')
  remaining=(deadline-self.wall_time()*1000)/1000
  if not math.isfinite(remaining) or remaining<=0:return {'dispatch_state':'not_dispatched','error':'deadline_expired_before_dispatch','replay_allowed':False}
  return self.core(inp['objective'],session_id=inp['session_id'],correlation_id=corr,idempotency_key=rid,deadline_monotonic=self.monotonic()+remaining,receipt_contract='biggy.weather-receipt.v1')
