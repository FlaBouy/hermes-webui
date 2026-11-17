"""Private bridge to existing physical selection and Chief custody checks."""
class SourceRefused(PermissionError):pass
class CurrentVoiceSource:
 def __init__(self,physical_current,chief_active,profile_compatible):
  if not all(callable(x) for x in (physical_current,chief_active,profile_compatible)):raise SourceRefused('source_checks_unavailable')
  self.physical_current,self.chief_active,self.profile_compatible=physical_current,chief_active,profile_compatible
 def __call__(self,session,lease):
  if getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False) or not self.profile_compatible(session):raise SourceRefused('profile_changed')
  transport=lease.get('transport')
  if transport=='physical_pedal':self.physical_current(session,lease)
  elif transport=='browser':
   if self.chief_active():raise SourceRefused('chief_custody_unavailable')
  else:raise SourceRefused('voice_source_unavailable')
