"""Offline exact retained-output reconciliation primitive; never auto-installed.

This is NOT a fence and does not decide that a browser, process, or sink has
stopped. A separately reviewed authority must hold and continuously verify the
old-incarnation fence for the entire operation. No HTTP entry point is provided.
Unknown delivery and the original bytes are retained in a private audit bundle.
"""
import hashlib,json,os,stat,uuid
from pathlib import Path
from api.retained_output import Metadata

class ColdRecoveryRefused(ValueError):pass

def _read_private(path,limit=65536):
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  st=os.fstat(fd)
  if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or st.st_size>limit:raise ColdRecoveryRefused('private_record_unavailable')
  with os.fdopen(fd,'rb') as f:fd=None;return f.read(limit+1)
 finally:
  if fd is not None:os.close(fd)

def _sync_dir(path):
 fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)

def _write_new(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  with os.fdopen(fd,'wb') as stream:fd=None;stream.write(data);stream.flush();os.fsync(stream.fileno())
 finally:
  if fd is not None:os.close(fd)

def reconcile(*,metadata_path,audit_root,expected_sha256,fence):
 """Apply once only under an already-held, continuously verified real fence.

 `fence.hold(expected_sha256)` is an injected, independently reviewed context
 manager. Its `assert_current()` must verify all old producers fenced and all
 relevant sinks terminal; this primitive cannot establish or forge that proof.
 """
 if (not isinstance(expected_sha256,str) or len(expected_sha256)!=64 or any(c not in '0123456789abcdef' for c in expected_sha256)
     or not callable(getattr(fence,'hold',None))):raise ColdRecoveryRefused('fence_authority_required')
 path=Path(metadata_path);root=Path(audit_root);st=root.lstat()
 if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise ColdRecoveryRefused('private_audit_unavailable')
 with fence.hold(expected_sha256) as held:
  if not callable(getattr(held,'assert_current',None)):raise ColdRecoveryRefused('fence_authority_required')
  held.assert_current();raw=_read_private(path)
  if hashlib.sha256(raw).hexdigest()!=expected_sha256:raise ColdRecoveryRefused('retained_record_changed')
  metadata=Metadata(path);value=metadata.read();active=value.get('active')
  if not isinstance(active,dict) or active.get('namespace')!='biggy':raise ColdRecoveryRefused('exact_active_record_required')
  original=dict(active);capture=original['capture_id'];existing=value['settled']
  if capture in existing:raise ColdRecoveryRefused('receipt_already_settled')
  if len(existing)>=64:raise ColdRecoveryRefused('settled_receipts_need_review')
  bundle=root/('cold-output-'+uuid.uuid4().hex);bundle.mkdir(mode=0o700);_sync_dir(root)
  _write_new(bundle/'original.private.json',raw)
  audit={'schema':'biggy.cold-output-reconciliation.v1','state':'prepared','original_sha256':expected_sha256,'delivery':'unknown','acoustic_delivery_verified':False,'replay_allowed':False}
  _write_new(bundle/'audit.json',json.dumps(audit,sort_keys=True).encode());_sync_dir(bundle)
  held.assert_current()
  if hashlib.sha256(_read_private(path)).hexdigest()!=expected_sha256:raise ColdRecoveryRefused('retained_record_changed')
  changed,cleared,kind=metadata.retire(value,original,strict_session=True)
  if not changed or not cleared or kind!='retired_active':raise ColdRecoveryRefused('retained_record_not_retired')
  # Exact old record moves to the existing tombstone, never a fabricated receipt.
  if value['active'] is not None or value['settled'].get(capture)!=original:raise ColdRecoveryRefused('retained_record_invalid')
  held.assert_current();metadata.save(value)
  # If the operational fence is lost while the write is in progress, keep
  # the prepared audit and outcome unknown; never report a completed recovery.
  held.assert_current()
  saved=metadata.read()
  if saved['active'] is not None or saved['settled'].get(capture)!=original:raise ColdRecoveryRefused('reconciliation_write_unknown')
  # Failure here leaves a durable prepared bundle and an unknown transition;
  # callers must inspect it, never automatically repeat or restore old output.
  held.assert_current()
  audit['reconciled_sha256']=hashlib.sha256(_read_private(path)).hexdigest()
  audit['state']='completed';tmp=bundle/'audit.completed.tmp';_write_new(tmp,json.dumps(audit,sort_keys=True).encode());os.replace(tmp,bundle/'audit.json');_sync_dir(bundle)
  return {'state':'reconciled_delivery_unknown','audit_directory':str(bundle),'acoustic_delivery_verified':False,'replay_allowed':False}


def rollback_completed(*,metadata_path,audit_directory,held,verify_no_new_activity):
 """Restore the exact old hold only before any new admission, under a fence.

 A completed transition, exact current digest and a trusted durable-journal
 verifier are mandatory. Prepared/uncertain transitions never auto-rollback.
 The caller retains the fence after success or any exception.
 """
 if not callable(getattr(held,'assert_current',None)) or not callable(verify_no_new_activity):raise ColdRecoveryRefused('rollback_authority_required')
 bundle=Path(audit_directory);st=bundle.lstat()
 if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise ColdRecoveryRefused('private_audit_unavailable')
 audit_path=bundle/'audit.json';original_path=bundle/'original.private.json';path=Path(metadata_path)
 try:audit=json.loads(_read_private(audit_path))
 except (ValueError,UnicodeDecodeError):raise ColdRecoveryRefused('rollback_audit_invalid') from None
 original=_read_private(original_path);old_sha=hashlib.sha256(original).hexdigest()
 current_sha=audit.get('reconciled_sha256') if isinstance(audit,dict) else None
 if (not isinstance(audit,dict) or audit.get('schema')!='biggy.cold-output-reconciliation.v1' or audit.get('state')!='completed'
     or audit.get('delivery')!='unknown' or audit.get('replay_allowed') is not False or audit.get('original_sha256')!=old_sha
     or not isinstance(current_sha,str) or len(current_sha)!=64):raise ColdRecoveryRefused('rollback_audit_invalid')
 def ensure_safe():
  held.assert_current()
  if verify_no_new_activity() is not True:raise ColdRecoveryRefused('rollback_new_activity_unconfirmed')
  if hashlib.sha256(_read_private(path)).hexdigest()!=current_sha:raise ColdRecoveryRefused('rollback_current_record_changed')
 ensure_safe()
 # Record intent first. If anything fails after this durable point, retain the
 # fence and inspect; never repeat or automatically copy over newer custody.
 audit['state']='rollback_prepared';tmp=bundle/'audit.rollback-prepared.tmp';_write_new(tmp,json.dumps(audit,sort_keys=True).encode());os.replace(tmp,audit_path);_sync_dir(bundle)
 ensure_safe()
 tmp=path.parent/('.cold-restore-'+uuid.uuid4().hex);_write_new(tmp,original)
 held.assert_current()
 if verify_no_new_activity() is not True or hashlib.sha256(_read_private(path)).hexdigest()!=current_sha:raise ColdRecoveryRefused('rollback_new_activity_unconfirmed')
 os.replace(tmp,path);_sync_dir(path.parent)
 held.assert_current()
 if verify_no_new_activity() is not True or hashlib.sha256(_read_private(path)).hexdigest()!=old_sha:raise ColdRecoveryRefused('rollback_write_unknown')
 audit['state']='rollback_completed';tmp=bundle/'audit.rollback-completed.tmp';_write_new(tmp,json.dumps(audit,sort_keys=True).encode());os.replace(tmp,audit_path);_sync_dir(bundle)
 return {'state':'original_hold_restored_delivery_unknown','replay_allowed':False,'acoustic_delivery_verified':False}
