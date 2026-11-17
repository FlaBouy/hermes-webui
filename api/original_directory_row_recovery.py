"""Rare, descriptor-bound append-only recovery audit; no dispatch or path writes."""
import copy,hashlib,json,os,sqlite3,uuid
from api.original_directory_recovery_io import regular,file_identity,MAX_JOURNAL_BYTES
from api.native_journal_store import MARKER
SECTION='original_directory_recovery_authorizations'
INTENT='conversation.shelf-row-intent.json'

def _read_at(lease,name,limit=MAX_JOURNAL_BYTES):
 fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=lease.directory_fd)
 try:
  before=os.fstat(fd);regular(before)
  if before.st_size>limit:raise ValueError('shelf_row_bound')
  with os.fdopen(fd,'rb',closefd=False) as f:raw=f.read(limit+1)
  if len(raw)>limit or file_identity(os.fstat(fd))!=file_identity(before) or file_identity(os.stat(name,dir_fd=lease.directory_fd,follow_symlinks=False))!=file_identity(before):raise PermissionError('shelf_row_file_changed')
  return raw
 finally:os.close(fd)

def _optional(lease,name):
 try:return _read_at(lease,name)
 except FileNotFoundError:return None

def _write_at(lease,name,raw):
 temp='.shelf-intent-'+uuid.uuid4().hex
 fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=lease.directory_fd)
 try:
  with os.fdopen(fd,'wb',closefd=False) as f:f.write(raw);f.flush();os.fsync(f.fileno())
  lease.guard();os.replace(temp,name,src_dir_fd=lease.directory_fd,dst_dir_fd=lease.directory_fd);os.fsync(lease.directory_fd)
 finally:os.close(fd)

def _format_guard(lease):
 lease.guard()
 fd=os.open('conversation.json',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=lease.directory_fd)
 try:
  info=os.fstat(fd)
  if info.st_uid!=os.getuid():raise PermissionError('shelf_row_guard_owner')
  marker=os.open('storage-format',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
  try:
   regular(os.fstat(marker))
   if os.read(marker,1024)!=MARKER:raise ValueError('shelf_row_format')
  finally:os.close(marker)
  identity=(info.st_dev,info.st_ino)
  if hasattr(lease,'format_identity') and lease.format_identity!=identity:raise PermissionError('shelf_row_guard_changed')
  lease.format_identity=identity
 finally:os.close(fd)
 for name in ['conversation.sqlite3-journal','conversation.sqlite3-wal','conversation.sqlite3-shm']:
  if _optional(lease,name) is not None:raise ValueError('shelf_row_sidecar_unconfirmed')
 pending=_optional(lease,'conversation.recovery-intent.json')
 if pending is not None and json.loads(pending).get('state')!='completed':raise ValueError('shelf_row_forward_recovery_pending')

def _decode(raw):
 if len(raw)<100 or raw[:16]!=b'SQLite format 3\x00' or raw[18:20]!=b'\x01\x01':raise ValueError('shelf_row_delete_mode_required')
 c=sqlite3.connect(':memory:');c.deserialize(raw)
 try:
  if c.execute('PRAGMA journal_mode').fetchone()[0] not in ('memory','delete') or c.execute('PRAGMA user_version').fetchone()!=(1,) or c.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('shelf_row_database')
  control=dict(c.execute('SELECT * FROM control'))
  if control.get('import_verified')!='1':raise ValueError('shelf_row_unverified')
  entries=c.execute('SELECT rowid,* FROM entries ORDER BY rowid').fetchall();owners=c.execute('SELECT * FROM owners ORDER BY rowid').fetchall();value={}
  for _,section,key,body,revision,owner in entries:
   item=json.loads(body)
   if section=='meta':value[key]=item
   else:value.setdefault(section,{})[key]=item
  for section in ['requests','scopes','admissions']:value.setdefault(section,{})
  return c,value,entries,owners,control
 except BaseException:c.close();raise

def read_bound(lease):
 _format_guard(lease)
 intent=_optional(lease,INTENT)
 if intent is not None and json.loads(intent).get('state')!='completed':raise ValueError('shelf_row_commit_unconfirmed')
 raw=lease._read_bytes();c,value,entries,owners,control=_decode(raw);c.close()
 lease.row_original=copy.deepcopy(value);lease.row_raw=raw;lease.row_control=control
 return value

def replace_bound(lease,value,hook=None):
 _format_guard(lease);lease._guard_original_leaf()
 original=lease.row_original
 if {k:v for k,v in value.items() if k!=SECTION}!={k:v for k,v in original.items() if k!=SECTION}:raise ValueError('shelf_row_only_audit_append')
 old=original.get(SECTION,{});new=value.get(SECTION,{})
 if not isinstance(old,dict) or not isinstance(new,dict) or any(new.get(k)!=v for k,v in old.items()) or len(new)!=len(old)+1:raise ValueError('shelf_row_exact_append_required')
 added=list(set(new)-set(old))
 if len(added)!=1:raise ValueError('shelf_row_exact_append_required')
 audit=new[added[0]]
 from api.original_directory_recovery import digest,key,repair_id
 if not isinstance(audit,dict) or audit.get('state')!='consumed_before_dispatch' or audit.get('schema')!='biggy.original-directory-recovery-audit.v1' or audit.get('repair_identity')!=repair_id() or added[0]!=key(audit.get('scope_hash'),repair_id()) or audit.get('audit_hash')!=digest({k:v for k,v in audit.items() if k!='audit_hash'}):raise ValueError('shelf_row_audit_invalid')
 c,_,entries,owners,control=_decode(lease.row_raw)
 try:
  raw=json.dumps(new,ensure_ascii=False,allow_nan=False,separators=(',',':'));prior=c.execute("SELECT revision FROM entries WHERE section='meta' AND key=?",(SECTION,)).fetchone()
  c.execute("INSERT INTO entries VALUES('meta',?,?,?,NULL) ON CONFLICT(section,key) DO UPDATE SET body=excluded.body,revision=excluded.revision",(SECTION,raw,1 if prior is None else prior[0]+1))
  newid=str(uuid.uuid4());generation=int(control['generation'])+1
  c.execute("UPDATE control SET value=? WHERE key='storage_id'",(newid,));c.execute("UPDATE control SET value=? WHERE key='generation'",(str(generation),));c.commit()
  if c.execute('SELECT * FROM owners ORDER BY rowid').fetchall()!=owners:raise ValueError('shelf_row_owners_changed')
  after=c.execute('SELECT rowid,* FROM entries ORDER BY rowid').fetchall()
  if [r for r in after if not(r[1]=='meta' and r[2]==SECTION)]!=[r for r in entries if not(r[1]=='meta' and r[2]==SECTION)]:raise ValueError('shelf_row_entries_changed')
  expected={**control,'generation':str(generation),'storage_id':newid}
  if dict(c.execute('SELECT * FROM control'))!=expected:raise ValueError('shelf_row_controls_changed')
  image=c.serialize()
 finally:c.close()
 if len(image)>MAX_JOURNAL_BYTES:raise ValueError('shelf_row_bound')
 pending='conversation.shelf-row-'+uuid.uuid4().hex+'.sqlite3'
 before='conversation.shelf-before-'+uuid.uuid4().hex+'.sqlite3'
 _write_at(lease,before,lease.row_raw)
 _write_at(lease,pending,image)
 intent={'schema':'biggy.shelf-row-commit.v1','state':'prepared','old_sha256':hashlib.sha256(lease.row_raw).hexdigest(),'new_sha256':hashlib.sha256(image).hexdigest(),'old_storage_id':control['storage_id'],'new_storage_id':newid,'generation':generation,'pending':pending,'before':before,'audit_hash':audit['audit_hash'],'directory_chain':[list(x) for x in lease.chain_identity],'lock_identity':list(lease.lock_identity)}
 validate_transition(lease.row_raw,image,intent)
 _write_intent(lease,intent)
 if hook:hook('shelf_intent')
 _format_guard(lease);lease._replace_bytes(image)
 if hook:hook('shelf_replaced')
 lease.revalidate_committed();intent['state']='completed';_write_intent(lease,intent)
 if hook:hook('shelf_completed')

def resume_bound(root,qualify):
 """Offline task-only reconciliation of exact durable audit image, no dispatch."""
 from api.native_journal_store import _task_path
 from api.original_directory_recovery_io import BoundJournal
 _task_path(root/'conversation.json')
 with BoundJournal(root,qualify_current_home=qualify) as lease:
  lease.row_store=True;lease.leaf_name='conversation.sqlite3';_format_guard(lease)
  intent=json.loads(_read_at(lease,INTENT,16384))
  if intent.get('schema')!='biggy.shelf-row-commit.v1' or intent.get('directory_chain')!=[list(x) for x in lease.chain_identity] or intent.get('lock_identity')!=list(lease.lock_identity):raise ValueError('shelf_row_intent_identity')
  name=intent.get('pending','')
  import re
  if not re.fullmatch(r'conversation\.shelf-row-[a-f0-9]{32}\.sqlite3',name):raise ValueError('shelf_row_intent_path')
  image=_read_at(lease,name)
  if hashlib.sha256(image).hexdigest()!=intent['new_sha256']:raise ValueError('shelf_row_pending_changed')
  before=intent.get('before','')
  if not re.fullmatch(r'conversation\.shelf-before-[a-f0-9]{32}\.sqlite3',before):raise ValueError('shelf_row_intent_path')
  old_image=_read_at(lease,before)
  if hashlib.sha256(old_image).hexdigest()!=intent['old_sha256']:raise ValueError('shelf_row_preimage_changed')
  validate_transition(old_image,image,intent)
  current=lease._read_bytes();sha=hashlib.sha256(current).hexdigest()
  if sha==intent['old_sha256']:
   if intent.get('state')!='prepared':raise ValueError('shelf_row_state_conflict')
   lease._replace_bytes(image);lease.revalidate_committed()
  elif sha!=intent['new_sha256']:raise ValueError('shelf_row_current_changed')
  intent['state']='completed';_write_intent(lease,intent)
  return {'state':'completed','dispatch_allowed':False,'audit_hash':intent['audit_hash']}


def validate_transition(old_image,new_image,intent):
 old,ov,oe,oo,oc=_decode(old_image)
 new,nv,ne,no,nc=_decode(new_image)
 try:
  if oo!=no or [r for r in oe if not(r[1]=='meta' and r[2]==SECTION)]!=[r for r in ne if not(r[1]=='meta' and r[2]==SECTION)]:raise ValueError('shelf_row_transition_invariants')
  if nc!={**oc,'generation':str(int(oc['generation'])+1),'storage_id':intent['new_storage_id']} or oc['storage_id']!=intent['old_storage_id'] or int(nc['generation'])!=intent['generation']:raise ValueError('shelf_row_transition_controls')
  if intent['new_storage_id']==oc['storage_id'] or str(uuid.UUID(intent['new_storage_id']))!=intent['new_storage_id']:raise ValueError('shelf_row_storage_identity')
  prior=[r for r in oe if r[1]=='meta' and r[2]==SECTION];changed=[r for r in ne if r[1]=='meta' and r[2]==SECTION]
  if len(changed)!=1 or changed[0][4]!=(prior[0][4]+1 if prior else 1) or changed[0][5] is not None or (prior and changed[0][0]!=prior[0][0]):raise ValueError('shelf_row_audit_revision')
  a=ov.get(SECTION,{});b=nv.get(SECTION,{})
  if not isinstance(a,dict) or not isinstance(b,dict) or len(b)!=len(a)+1 or any(b.get(k)!=v for k,v in a.items()):raise ValueError('shelf_row_transition_append')
  added=list(set(b)-set(a))
  if len(added)!=1:raise ValueError('shelf_row_transition_append')
  audit=b[added[0]]
  from api.original_directory_recovery import digest,key,repair_id,old_record,eligible,blockers,QUESTION,SNAPSHOT
  fields={'schema','scope_hash','repair_identity','old_request_id','new_request_id','old_record_revision','principal_hash','confirmation_id','intent_hash','state','observed_at','audit_hash'}
  import re
  if not isinstance(audit,dict) or set(audit)!=fields or audit['audit_hash']!=intent['audit_hash'] or audit['audit_hash']!=digest({k:v for k,v in audit.items() if k!='audit_hash'}) or audit['schema']!='biggy.original-directory-recovery-audit.v1' or audit['state']!='consumed_before_dispatch' or audit['repair_identity']!=repair_id() or added[0]!=key(audit['scope_hash'],repair_id()) or audit['intent_hash']!=digest({'question':QUESTION,'snapshot':SNAPSHOT}) or not re.fullmatch('[a-f0-9]{64}',audit['principal_hash']):raise ValueError('shelf_row_transition_audit')
  for field in ('old_request_id','new_request_id','confirmation_id'):
   if str(uuid.UUID(audit[field]))!=audit[field]:raise ValueError('shelf_row_transition_identity')
  row=old_record(ov,audit['old_request_id'],audit['scope_hash'])
  if digest(row)!=audit['old_record_revision'] or not eligible(row) or audit['new_request_id'] in ov['requests']:raise ValueError('shelf_row_transition_old_record')
  blockers(ov,audit['scope_hash'],audit['old_request_id'])
 finally:old.close();new.close()


def _write_intent(lease,intent):
 raw=json.dumps(intent).encode();prior=_optional(lease,INTENT)
 if prior is not None and prior!=raw:
  old=json.loads(prior)
  if old.get('state')=='prepared':
   if intent!={**old,'state':'completed'}:raise ValueError('shelf_row_pending_intent_conflict')
  elif old.get('state')=='completed':
   identity=old.get('new_storage_id','')
   if str(uuid.UUID(identity))!=identity:raise ValueError('shelf_row_intent_identity')
   archive='conversation.shelf-intent-'+identity+'.json';saved=_optional(lease,archive)
   if saved is not None and saved!=prior:raise ValueError('shelf_row_intent_archive_conflict')
   if saved is None:_write_at(lease,archive,prior)
  else:raise ValueError('shelf_row_intent_state')
 _write_at(lease,INTENT,raw)
