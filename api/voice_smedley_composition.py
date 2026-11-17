"""Explicit inactive Smedley managed-output composition."""
from api.voice_smedley_output import SmedleyOutput,SmedleyOutputRefused

def build(*,owner,session_current_fast,profile_current_fast,visible,writer_for,request,destination,notify_failure,thread_factory=None,selection_registry=None,require_selection=True):
 if getattr(owner,'managed_audio',None) is None:raise SmedleyOutputRefused('smedley_authority_unavailable')
 if require_selection and selection_registry is None:raise SmedleyOutputRefused('smedley_selection_unavailable')
 if selection_registry is not None and getattr(owner,'native_selection_registry',None) is not selection_registry:raise SmedleyOutputRefused('smedley_selection_unavailable')
 output=SmedleyOutput(owner,session_current_fast=session_current_fast,profile_current_fast=profile_current_fast,visible=visible,writer_for=writer_for,request=request,destination=destination,notify_failure=notify_failure,thread_factory=thread_factory,selection_registry=selection_registry,require_selection=require_selection)
 class Composition:
  def install(self):
   pairs={'smedley_saved_submit':output.submit,'smedley_saved_check':output.check,'smedley_selection_owns':output.principals.owns_selection,'smedley_selection_owns_hash':output.principals.owns_selection_hash}
   with owner.lock:
    if any(getattr(owner,key,None) is not None for key in pairs):raise SmedleyOutputRefused('smedley_owner_already_configured')
    for key,value in pairs.items():setattr(owner,key,value)
   return self
 return Composition()
