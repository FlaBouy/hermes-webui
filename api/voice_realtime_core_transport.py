"""Explicit private adapter to existing Core exchange; never auto-configured.

The existing Core webhook receives a bearer header. Do not deploy this adapter
until a reviewed ingress boundary prevents credential storage/exposure and the
Realtime-only Core contract has passed its complete graph tests.
"""
import copy,logging,re,time
from api.argus_route import exchange_native_core_phase

class RealtimeTransportRefused(ValueError):pass
def build(*,opener,token_provider,deadline,attestor,clock=time.time):
 if not callable(opener) or not callable(token_provider) or not callable(clock) or not (callable(deadline) or type(deadline) in (int,float)):raise RealtimeTransportRefused('transport_configuration_unavailable')
 if not all(callable(getattr(attestor,k,None)) for k in ('register','consumed')):raise RealtimeTransportRefused('attestor_configuration_unavailable')
 def bounded(request,timeout):
  bound=deadline() if callable(deadline) else deadline
  if type(bound) not in (int,float):raise RealtimeTransportRefused('transport_configuration_unavailable')
  remaining=bound-clock()
  if remaining<=0:raise RealtimeTransportRefused('core_deadline_expired')
  return opener(request,timeout=min(timeout,remaining))
 def envelope(binding):
  if not isinstance(binding,dict) or binding.get('schema')!='core.voice-realtime.binding.v1' or binding.get('source_kind')!='realtime_voice_v1':raise RealtimeTransportRefused('realtime_binding_invalid')
  return {**copy.deepcopy(binding),'source':'biggy_voice_realtime','authority':'owner_local_biggy_chat','correlation_id':'biggy-core-'+binding['request_id']}
 def exchange(payload,phase):
  def diagnostic(stage,error):
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_core stage=%s phase=%s exception=%s',stage,phase if phase in ('admission','disposition') else 'unknown',kind)
  try:digest=attestor.register({**copy.deepcopy(payload),'core_phase':phase})
  except Exception as error:diagnostic('attestation_register',error);raise
  try:result=exchange_native_core_phase(payload,phase=phase,opener=bounded,token_provider=token_provider)
  except Exception as error:diagnostic('exchange',error);raise
  try:
   if not attestor.consumed(payload['request_id'],phase,digest):raise RealtimeTransportRefused('core_attestation_unconfirmed')
  except Exception as error:diagnostic('attestation_consumed',error);raise
  return result
 def admission(binding):return exchange(envelope(binding),'admission')
 def disposition(binding,accepted,output):
  return exchange({**envelope(binding),'admission_receipt':copy.deepcopy(accepted),'realtime_output':copy.deepcopy(output)},'disposition')
 return {'admission':admission,'disposition':disposition}
