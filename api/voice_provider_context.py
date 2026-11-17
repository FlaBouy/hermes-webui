"""Private pure context adapter; production imports and caller are not wired."""
import copy
class ContextRefused(ValueError):pass
class CanonicalProviderContext:
 def __init__(self,owner,context_for,context_items,core_handoff_tool):
  if not callable(context_for) or not callable(context_items) or not isinstance(core_handoff_tool,dict):raise ContextRefused('context_dependencies_unavailable')
  self.owner,self.context_for,self.context_items,self.tool=owner,context_for,context_items,copy.deepcopy(core_handoff_tool)
 def __call__(self,session,turn_id):
  # Caller holds the existing session-writer and owner locks. The real
  # functions and tool definition must be injected by the owning server.
  lease=self.owner.lease or {}
  if lease.get('sid')!=session.session_id or lease.get('turn')!=turn_id:raise ContextRefused('voice_ownership_changed')
  workspace=lease.get('workspace');prefix=self.context_items(workspace) if workspace else []
  context=prefix+self.context_for(session)
  if not isinstance(prefix,list) or not isinstance(context,list):raise ContextRefused('canonical_context_unavailable')
  return copy.deepcopy(context),[copy.deepcopy(self.tool)]
