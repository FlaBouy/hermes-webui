"""Explicit inactive composition for managed deterministic weather UI turns."""
from api.voice_turn_ledger import Ledger
from api.voice_weather_turns import WeatherTurns,WeatherTurnRefused
from api.voice_weather_output import WeatherOutput

class WeatherCompositionRefused(ValueError):pass

def build(*,owner,ledger_path,session_current_fast,writer_for,request,destination,notify_failure,thread_factory=None,coordinator_factory=None,invoke_coordinator=None):
 capture=getattr(owner,'native_capture',None);bind=getattr(owner,'native_bind_principal',None);verify=getattr(owner,'native_verify_principal',None)
 if not all(callable(x) for x in (capture,bind,verify,session_current_fast,writer_for,request,notify_failure)) or getattr(owner,'managed_audio',None) is None:raise WeatherCompositionRefused('weather_dependencies_unavailable')
 turns=WeatherTurns(Ledger(ledger_path),principal_current=verify,session_current_fast=session_current_fast,writer_for=writer_for)
 if (coordinator_factory is None)!=(invoke_coordinator is None):raise WeatherCompositionRefused('weather_coordinator_configuration_incomplete')
 if coordinator_factory is not None and (not callable(coordinator_factory) or not callable(invoke_coordinator)):raise WeatherCompositionRefused('weather_coordinator_configuration_incomplete')
 coordinator=coordinator_factory(turns) if coordinator_factory is not None else None
 if coordinator is not None and not callable(getattr(coordinator,'execute',None)):raise WeatherCompositionRefused('weather_coordinator_unavailable')
 output=WeatherOutput(owner,turns,request=request,destination=destination,notify_failure=notify_failure,thread_factory=thread_factory)
 class Composition:
  def begin(self,handler,session,body,objective,correlation_id,ack_text,voice_id):
   from api.argus_route import ack_spoken_text
   from api.biggy_voice_route import LOOKUP_ACK
   if ack_text not in {ack_spoken_text(),LOOKUP_ACK,'Looking that up.'}:raise WeatherCompositionRefused('weather_ack_unqualified')
   from api.voice_native_composition import selection_from_handler
   rid=body.get('request_id') or correlation_id;principal=capture(handler,session,selection_from_handler(handler));bind(session,rid,principal)
   identity=turns.begin(session,request_id=rid,correlation_id=correlation_id,body=body,objective=objective)
   identity['ack']=output.queue_ack(session.session_id,rid,correlation_id,ack_text,voice_id)
   return identity
  def execute(self,identity):
   if coordinator is None:raise WeatherCompositionRefused('weather_coordinator_unavailable')
   return coordinator.execute(identity['session_id'],identity['request_id'],identity['correlation_id'],invoke=invoke_coordinator)
  def accept_local(self,identity,result):return turns.accept_local_view(identity['session_id'],identity['request_id'],identity['correlation_id'],result)
  def fail(self,identity):return turns.fail_core(identity['session_id'],identity['request_id'],identity['correlation_id'])
  def mark_unknown(self,identity):return turns.mark_unknown_visible(identity['session_id'],identity['request_id'],identity['correlation_id'])
  def final(self,identity,text,voice_id):return output.queue_final(identity['session_id'],identity['request_id'],identity['correlation_id'],text,voice_id)
  def install(self):
   pairs={'weather_ack_check':output.ack_check,'weather_output_check':output.output_check,'weather_begin':self.begin,'weather_core_execute':self.execute,'weather_local_accept':self.accept_local,'weather_core_fail':self.fail,'weather_mark_unknown':self.mark_unknown,'weather_final_submit':self.final}
   with owner.lock:
    if any(getattr(owner,key,None) is not None for key in pairs):raise WeatherCompositionRefused('weather_owner_already_configured')
    for key,value in pairs.items():setattr(owner,key,value)
   return self
 return Composition()
