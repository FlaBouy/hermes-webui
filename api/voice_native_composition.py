"""Explicit native managed-audio composition; never installs on import."""
from api.voice_native_ack_output import NativeAckOutput
from api.voice_native_saved_output import SavedOutput
from api.voice_native_principal import NativePrincipalRegistry,NativeVoicePrincipal
from api.voice_native_core_final import build as build_core_final
from pathlib import Path
import json

class NativeCompositionRefused(ValueError):pass

def selection_from_handler(handler):
 """Read page proof from a bounded header, never a retained work body/URL."""
 raw=getattr(handler,'headers',{}).get('X-Biggy-Voice-Selection')
 if raw is None:return None
 if not isinstance(raw,str) or len(raw)>1024:raise NativeCompositionRefused('native_selection_unavailable')
 try:value=json.loads(raw)
 except (ValueError,TypeError):raise NativeCompositionRefused('native_selection_unavailable') from None
 if not isinstance(value,dict) or set(value)!={'client_id','capability','selection_epoch'} or not all(isinstance(v,str) for v in value.values()):raise NativeCompositionRefused('native_selection_unavailable')
 return value

def make_selection_guard(handler,session,selection_registry,visible,*,selection=None,required=True):
 if selection_registry is None:
  if required:raise NativeCompositionRefused('native_selection_unavailable')
  return None
 from api.voice_client_selection import SelectionActor
 selection=selection if selection is not None else selection_from_handler(handler)
 if not isinstance(selection,dict) or set(selection)!={'client_id','capability','selection_epoch'}:raise NativeCompositionRefused('native_selection_unavailable')
 actor=SelectionActor(handler,session,visible=visible)
 args={'client_id':selection['client_id'],'capability':selection['capability'],'epoch':selection['selection_epoch'],'actor':actor}
 if selection_registry.verify(session,**args) is not True:
  actor.close();raise NativeCompositionRefused('native_selection_unavailable')
 class Guard:
  def bind(self,session,request_id):selection_registry.bind_request(session,request_id,**args)
  def verify(self,session,request_id):return selection_registry.verify(session,request_id=request_id,**args)
  def matches(self,client_id,capability,epoch):
   import hashlib,hmac
   return (client_id==args['client_id'] and epoch==args['epoch'] and isinstance(capability,str)
           and hmac.compare_digest(hashlib.sha256(capability.encode()).digest(),hashlib.sha256(args['capability'].encode()).digest()))
  def matches_hash(self,client_id,capability_hash,epoch):
   import hashlib,hmac
   return (client_id==args['client_id'] and epoch==args['epoch'] and isinstance(capability_hash,str)
           and hmac.compare_digest(hashlib.sha256(args['capability'].encode()).hexdigest(),capability_hash))
  def close(self):actor.close()
 return Guard()

def capture_http(handler,session,body):
 """Capture only the original authenticated server-speech request, if wired."""
 from api.biggy_realtime import OWNER
 from api.governed_quick_ack import LANE_SMEDLEY,resolve_governed_ack_delivery_lane_from_chat_body
 if getattr(session,'profile',None)!='biggy' or resolve_governed_ack_delivery_lane_from_chat_body(body)!=LANE_SMEDLEY:return None
 capture=getattr(OWNER,'native_capture',None);bind=getattr(OWNER,'native_bind_principal',None)
 if not callable(capture) or not callable(bind):return None
 try:principal=capture(handler,session,selection_from_handler(handler))
 except Exception:return None
 return lambda request_id:bind(session,request_id,principal)

def build(*,owner,session_getter,session_current_fast,profile_current_fast,visible,writer_for,state_dir,notify_failure,request,destination,thread_factory=None,selection_registry=None,require_selection=True):
 if not all(callable(x) for x in (session_getter,session_current_fast,profile_current_fast,visible,writer_for,notify_failure,request)) or getattr(owner,'managed_audio',None) is None:raise NativeCompositionRefused('native_dependencies_unavailable')
 if require_selection and selection_registry is None:raise NativeCompositionRefused('native_selection_unavailable')
 if selection_registry is not None and getattr(owner,'native_selection_registry',None) is not selection_registry:raise NativeCompositionRefused('native_selection_unavailable')
 root=Path(state_dir)
 if not root.is_absolute():raise NativeCompositionRefused('native_state_directory_invalid')
 from api.biggy_gpt import get_scoped_gpt_request_row
 from api.core_record_orchestration import retained_record_result
 def read_scoped(rid,conversation_scope):return get_scoped_gpt_request_row(rid,conversation_scope=conversation_scope,state_dir=root)
 def read_record_final(rid,conversation_scope):return retained_record_result(rid,conversation_scope,state_dir=root)
 registry=NativePrincipalRegistry()
 ack=NativeAckOutput(owner,session_getter=session_getter,session_current_fast=registry.verify,writer_for=writer_for,read_scoped=read_scoped,request=request,destination=destination,notify_failure=notify_failure,thread_factory=thread_factory)
 core_final=build_core_final(writer_for=writer_for,session_current_fast=registry.verify,read_scoped=read_scoped,read_record_final=read_record_final)
 saved=SavedOutput(owner,session_current_fast=registry.verify,writer_for=writer_for,wait_exact_ack=ack.wait_exact,verify_core_final=core_final,notify_failure=notify_failure,request=request,destination=destination,thread_factory=thread_factory)
 class Composition:
  def capture(self,handler,session,selection=None):
   guard=make_selection_guard(handler,session,selection_registry,visible,selection=selection,required=require_selection)
   return NativeVoicePrincipal(handler,session,visible=visible,session_current_fast=session_current_fast,profile_current_fast=profile_current_fast,selection_guard=guard)
  def bind(self,session,request_id,principal):registry.bind(session,request_id,principal)
  def retire(self,session,request_id):registry.retire(session,request_id)
  def install(self):
   pairs={'native_ack_submit':ack.submit,'native_ack_check':ack.check,'native_saved_submit':saved.submit,'native_saved_check':saved.check,'native_capture':self.capture,'native_bind_principal':self.bind,'native_verify_principal':registry.verify,'native_retire_principal':self.retire,'native_selection_owns':registry.owns_selection,'native_selection_owns_hash':registry.owns_selection_hash}
   with owner.lock:
    if any(getattr(owner,key,None) is not None for key in pairs):raise NativeCompositionRefused('native_owner_already_configured')
    for key,value in pairs.items():setattr(owner,key,value)
   return self
 return Composition()
