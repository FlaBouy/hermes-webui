"""Explicit private composition for the staged coordinator; no auto-install.

Every authority, PA request/deadline policy and n8n transport must be injected
by a reviewed local configuration. This module never initializes a database,
starts a service, or reads a secret on import.
"""
from api.voice_turn_ledger import Ledger
from api.voice_coordinator_admission import RealtimeTurns
from api.voice_coordinator_runtime import VoiceCoordinatorRuntime
from api.voice_provider_stream import ServerProviderTurns
from api.voice_provider_transport import server_owned_transport_factory
from api.voice_provider_context import CanonicalProviderContext
from api.voice_source_authority import CurrentVoiceSource
from api.voice_core_adapter import SelectedReadCoreAdapter
from api.voice_browser_output import BrowserTurnOutput
from api.voice_managed_authority import queue_coordinated_physical_ack,queue_coordinated_physical_output,coordinated_ack_status

class CompositionRefused(ValueError):pass

def build(*,owner,ledger_path,claim_secret,session_getter,session_lock,physical_current,chief_active,profile_compatible,privacy_enrolled,context_for,context_items,core_handoff_tool,pa_request_factory,deadline_policy,core_callable,invoke_coordinator,voice_id,direct_core_authority=None,realtime_core_gate_factory=None,capture_rea=None,watch_rea=None,worker_scope=None,connector=None,sidecar_destination=None,sidecar_request=None,thread_factory=None,sidecar_thread_factory=None):
 checks=(session_getter,session_lock,physical_current,chief_active,profile_compatible,privacy_enrolled,context_for,context_items,pa_request_factory,deadline_policy,core_callable,invoke_coordinator,worker_scope)
 if not all(callable(value) for value in checks) or not isinstance(core_handoff_tool,dict) or not isinstance(voice_id,str) or not voice_id:raise CompositionRefused('explicit_dependencies_required')
 if not callable(realtime_core_gate_factory):raise CompositionRefused('realtime_core_gate_required')
 if getattr(owner,'managed_audio',None) is None:raise CompositionRefused('managed_audio_unavailable')
 source=CurrentVoiceSource(physical_current,chief_active,profile_compatible)
 context=CanonicalProviderContext(owner,context_for,context_items,core_handoff_tool)
 core=SelectedReadCoreAdapter(core_callable)
 slot={}
 verifier=ServerProviderTurns(lambda sid,tid:server_owned_transport_factory(slot['admission'],owner,privacy_enrolled,connector=connector)(sid,tid))
 def bound_pa_request(session,tid,rid,text,verified):
  base=pa_request_factory(session,tid,rid,text,verified)
  args=verified.get('tool_arguments') if isinstance(verified,dict) else None
  if not isinstance(args,dict) or 'read_plan' not in args:return base
  from api.voice_selected_read_request import build as selected_read
  if not isinstance(base,dict):raise CompositionRefused('pa_authority_unavailable')
  selected=selected_read(session=session,turn_id=tid,request_id=rid,owner_text=text,verified_result=verified,authority=base.get('authority'))
  if any(base.get(key)!=selected[key] for key in ('session_id','objective','correlation_id','idempotency_key','authority')):raise CompositionRefused('pa_authority_changed')
  if 'realtime_read_plan' in base and base['realtime_read_plan']!=selected['realtime_read_plan']:raise CompositionRefused('selected_plan_changed')
  return {**base,'realtime_read_plan':selected['realtime_read_plan']}
 admission=RealtimeTurns(owner,Ledger(ledger_path),verifier,claim_secret,session_getter=session_getter,session_lock=session_lock,source_authority=source,pa_request_factory=bound_pa_request,provider_request_factory=context,deadline_policy=deadline_policy,core_adapter=core,direct_core_authority=direct_core_authority)
 def authorize_gate(session,tid,rid,context_hash):
  if session_getter(session.session_id) is not session:raise CompositionRefused('core_gate_custody_changed')
  admission.assert_provider_custody(session.session_id,tid,request_id=rid,context_sha256=context_hash,allow_committed=True)
 gate=realtime_core_gate_factory(verifier,authorize_gate)
 if not callable(getattr(gate,'run',None)) or not callable(getattr(gate,'verify_direct',None)):raise CompositionRefused('core_gate_unavailable')
 admission.realtime_core_gate=gate;admission.direct_core_authority=gate.verify_direct
 slot['admission']=admission;browser=BrowserTurnOutput(admission)
 def ack(session,tid,rid):
  return queue_coordinated_physical_ack(owner,admission,session,tid,rid,voice_id=voice_id,destination=sidecar_destination,request=sidecar_request,thread_factory=sidecar_thread_factory)
 def ack_status(sid,tid,rid,oid):return coordinated_ack_status(owner,sid,tid,rid,oid)
 def reserve(identity,ack_receipt,result):
  if identity.get('source')=='physical':
   speaker=result.get('voice_personality')
   if speaker not in {'biggy','argus'}:raise CompositionRefused('voice_speaker_unavailable')
   if speaker=='argus':
    from api.argus_route import argus_voice_id
    output_voice=argus_voice_id()
   else:output_voice=voice_id
   return queue_coordinated_physical_output(owner,admission,identity,ack_receipt,result,voice_id=output_voice,destination=sidecar_destination,request=sidecar_request,thread_factory=sidecar_thread_factory)
  if identity.get('source')=='browser_realtime':
   session=session_getter(identity['session_id']);claim=identity.get('browser')
   if session is None or not isinstance(claim,dict):raise CompositionRefused('browser_authority_unavailable')
   with owner.lock:
    current=owner.lease or {};lease=current.get('token')
   return browser.reserve(session,identity['turn_id'],identity['request_id'],lease,result['text'],**claim)
  raise CompositionRefused('unsupported_voice_source')
 runtime=VoiceCoordinatorRuntime(admission,invoke_coordinator,reserve,start_physical_ack=ack,physical_ack_status=ack_status,thread_factory=thread_factory,supported_sources=('physical_pedal','browser'),browser_output=browser,capture_rea=capture_rea,watch_rea=watch_rea,worker_scope=worker_scope)
 return runtime
