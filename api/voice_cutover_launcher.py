"""Reviewed fixed-label start sequence. No work occurs on import.

This is not a deployment tool: callers must supply verified targets, a live
operational fence and reviewed confirmations. Any partial start is retained
for manual assessment; no operation retries or rollback are automatic.
"""
import hashlib,os,plistlib,stat,subprocess
from pathlib import Path
PRODUCTION_LABELS=('com.flabo.smedley.rag-api','com.flabo.smedley.hermes-webui','ai.biggy.webui','com.flabo.smedley.jarvis-pedal')
PRODUCTION_ROOT=Path('/Users/rick/Library/LaunchAgents')
class LauncherRefused(ValueError):pass
class LaunchdBackend:
 def __init__(self,entries,*,fixture=False):
  if not isinstance(entries,dict) or not entries:raise LauncherRefused('launcher_entries_invalid')
  if fixture:
   if any(not isinstance(label,str) or not label.startswith('ai.codex.voice-fixture.') for label in entries):raise LauncherRefused('fixture_label_invalid')
  elif tuple(entries)!=PRODUCTION_LABELS:raise LauncherRefused('launcher_scope_invalid')
  self.entries=dict(entries);self.fixture=fixture
 def start(self,label):
  if label not in self.entries:raise LauncherRefused('launcher_scope_invalid')
  entry=self.entries[label]
  if not isinstance(entry,dict) or set(entry)!={'plist','sha256'}:raise LauncherRefused('launcher_entry_invalid')
  path=Path(entry['plist']);expected=entry['sha256']
  if not self.fixture and path!=PRODUCTION_ROOT/(label+'.plist'):raise LauncherRefused('launcher_path_invalid')
  def read_checked():
   fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
   try:
    info=os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1:raise LauncherRefused('launcher_plist_invalid')
    with os.fdopen(fd,'rb') as f:fd=None;raw=f.read(1048577)
   finally:
    if fd is not None:os.close(fd)
   if len(raw)>1048576 or hashlib.sha256(raw).hexdigest()!=expected:raise LauncherRefused('launcher_plist_changed')
   return raw,(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)
  raw,identity=read_checked()
  try:definition=plistlib.loads(raw)
  except Exception:raise LauncherRefused('launcher_plist_invalid') from None
  if definition.get('Label')!=label:raise LauncherRefused('launcher_label_changed')
  if read_checked()[1]!=identity:raise LauncherRefused('launcher_plist_changed')
  proc=subprocess.run(['/bin/launchctl','bootstrap','gui/'+str(os.getuid()),str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=False)
  if proc.returncode!=0:raise LauncherRefused('service_start_unconfirmed')
  if read_checked()[1]!=identity:raise LauncherRefused('service_config_changed_after_start')

def launch(*,guard,fence,backend,verify_review,audit):
 if not all(callable(x) for x in (verify_review,audit)) or verify_review() is not True:raise LauncherRefused('review_unconfirmed')
 fence.assert_current();audit({'event':'startup_review_verified'})
 # The latch becomes irreversible before the fence is lifted or any job starts.
 guard.mark_start_attempted(held=fence);audit({'event':'startup_attempt_committed'})
 fence.close_after_review();started=[]
 for label in backend.entries:
  guard.assert_start_attempted()
  if verify_review() is not True:raise LauncherRefused('review_changed_after_start_commit')
  audit({'event':'service_bootstrap_started','label':label});backend.start(label);started.append(label)
  audit({'event':'service_bootstrap_returned','label':label})
 return {'state':'bootstrap_submitted','started_labels':started,'service_ready_verified':False,'automatic_rollback_allowed':False}
