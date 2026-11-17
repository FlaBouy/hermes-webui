"""Isolated candidate: transactional JSON rows, preserving unknown fields.

No automatic migration. Migration/export are explicit offline operations.
Existing conversation flock and scoped request locks remain owning boundaries.
"""
import copy
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import uuid
from contextlib import closing
from collections.abc import MutableMapping
from pathlib import Path

MARKER=b'BIGGY_JOURNAL_SQLITE_V1: legacy JSON access refused\n'
SECTIONS=('requests','scopes','admissions')
MAX_IMPORT=128*1024*1024
METRICS={'rows_read':0,'bytes_read':0,'rows_written':0,'bytes_written':0}

def encode(v):return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def sync_directory(path):
 fd=os.open(path,os.O_RDONLY)
 try:os.fsync(fd)
 finally:os.close(fd)

def database(path):return Path(path).with_name('conversation.sqlite3')
def active(path):
 p=Path(path)
 if p.name!='conversation.json':return False
 if release_pending(p):raise ValueError('journal_release_pending')
 if recovery_pending(p):raise ValueError('journal_forward_recovery_pending')
 if shelf_pending(p):raise ValueError('journal_shelf_recovery_pending')
 if not database(p).exists():return False
 if not p.is_dir() or p.is_symlink() or p.resolve()!=p:raise ValueError('journal_migration_or_mixed_version_unconfirmed')
 marker=p/'storage-format';info=marker.lstat()
 if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.getuid() or marker.read_bytes()!=MARKER:raise ValueError('journal_format_marker_invalid')
 return True

def connect(path):
 p=database(path);st=p.lstat()
 if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1 or p.resolve()!=p:raise ValueError('journal_database_identity')
 c=sqlite3.connect('file:'+str(p)+'?mode=rw',uri=True,timeout=5,isolation_level=None)
 c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA foreign_keys=ON')
 if c.execute('PRAGMA user_version').fetchone()[0]!=1:c.close();raise ValueError('journal_schema_unsupported')
 if c.execute("SELECT value FROM control WHERE key='import_verified'").fetchone()!=('1',):c.close();raise ValueError('journal_import_unverified')
 return c

def _claim(c,section,key,value):
 c.execute('DELETE FROM owners WHERE section=? AND key=?',(section,key))
 thread=owner=None
 if section=='requests':thread=value.get('native_thread_id');owner=value.get('scope_hash')
 if section=='scopes':thread=value.get('receiver');owner=key
 if thread:
  if not owner:raise ValueError('journal_native_owner_missing')
  if c.execute('SELECT 1 FROM owners WHERE thread=? AND owner<>? LIMIT 1',(thread,owner)).fetchone():raise ValueError('journal_native_owner_conflict')
  c.execute('INSERT INTO owners VALUES(?,?,?,?)',(section,key,thread,owner))

def _put(c,section,key,value,revision):
 if section in SECTIONS and not isinstance(value,dict):raise ValueError('journal_row_shape')
 raw=encode(value);owner=value.get('scope_hash') if section in ('requests','admissions') else None
 _claim(c,section,key,value)
 c.execute('INSERT INTO entries VALUES(?,?,?,?,?) ON CONFLICT(section,key) DO UPDATE SET body=excluded.body,revision=excluded.revision,owner=excluded.owner',(section,key,raw,revision,owner))
 METRICS['rows_written']+=1;METRICS['bytes_written']+=len(raw.encode())

class Rows(MutableMapping):
 def __init__(self,journal,section):
  self.cache={};self.journal=journal;self.section=section;self.original={};self.revisions={}
 def _fetch(self,key):
  self.journal.check_identity()
  if key in self.revisions:return
  with closing(connect(self.journal.path)) as c:row=c.execute('SELECT body,revision FROM entries WHERE section=? AND key=?',(self.section,key)).fetchone()
  self.revisions[key]=None if row is None else row[1]
  if row:
   value=json.loads(row[0])
   if not isinstance(value,dict) or not isinstance(row[1],int) or row[1]<1:raise ValueError('journal_stored_row_malformed')
   self.cache[key]=value;self.original[key]=copy.deepcopy(value)
   METRICS['rows_read']+=1;METRICS['bytes_read']+=len(row[0].encode())
 def __getitem__(self,key):self._fetch(key);return self.cache[key]
 def get(self,key,default=None):
  self._fetch(key);return self.cache.get(key,default)
 def __contains__(self,key):self._fetch(key);return key in self.cache
 def __setitem__(self,key,value):self._fetch(key);self.cache[key]=value
 def setdefault(self,key,default=None):
  self._fetch(key)
  if not key in self.cache:self.cache[key]=default
  return self.cache[key]
 def keys(self):
  self.journal.check_identity()
  clause=' AND owner=?' if self.section=='requests' and self.journal.scope_hash else ''
  args=(self.section,self.journal.scope_hash) if clause else (self.section,)
  with closing(connect(self.journal.path)) as c:keys=[r[0] for r in c.execute('SELECT key FROM entries WHERE section=?'+clause+' ORDER BY rowid',args)]
  return list(dict.fromkeys([*keys,*self.cache.keys()]))
 def __iter__(self):return iter(self.keys())
 def __len__(self):return len(self.keys())
 def __bool__(self):return bool(self.keys())
 def _bulk(self):
  self.journal.check_identity()
  # One indexed scan per mapping, never one connection per historical row.
  clause=' AND owner=?' if self.section=='requests' and self.journal.scope_hash else ''
  args=(self.section,self.journal.scope_hash) if clause else (self.section,)
  with closing(connect(self.journal.path)) as c:
   for key,raw,revision in c.execute('SELECT key,body,revision FROM entries WHERE section=?'+clause+' ORDER BY rowid',args):
    if key in self.revisions:continue
    value=json.loads(raw)
    if not isinstance(value,dict) or type(revision) is not int or revision<1:raise ValueError('journal_stored_row_malformed')
    self.cache[key]=value;self.original[key]=copy.deepcopy(value);self.revisions[key]=revision
    METRICS['rows_read']+=1;METRICS['bytes_read']+=len(raw.encode())
 def values(self):
  self._bulk();return [self[k] for k in self.keys()]
 def items(self):
  self._bulk();return [(k,self[k]) for k in self.keys()]
 def __deepcopy__(self,memo):return {k:copy.deepcopy(v,memo) for k,v in self.items()}
 def __delitem__(self,key):raise ValueError('journal_rows_cannot_be_removed')
 def pop(self,*args,**kwargs):raise ValueError('journal_rows_cannot_be_removed')
 def popitem(self):raise ValueError('journal_rows_cannot_be_removed')
 def clear(self):raise ValueError('journal_rows_cannot_be_removed')
 def copy(self):return copy.deepcopy(dict(self.items()))
 def __copy__(self):return self.copy()

class Journal(dict):
 def __init__(self,path,scope=None):
  self.path=Path(path);self.file_identity=(database(path).stat().st_dev,database(path).stat().st_ino);self.scope_hash=hashlib.sha256(scope.encode()).hexdigest() if scope else None
  with closing(connect(path)) as c:
   rows=c.execute("SELECT key,body,revision FROM entries WHERE section='meta'").fetchall()
   self.storage_id=c.execute("SELECT value FROM control WHERE key='storage_id'").fetchone()[0]
  super().__init__({key:json.loads(body) for key,body,version in rows})
  self.meta_original=copy.deepcopy(dict(self));self.meta_revisions={key:version for key,body,version in rows}
  for section in SECTIONS:dict.__setitem__(self,section,Rows(self,section))
 def __getitem__(self,key):
  self.check_identity();return dict.__getitem__(self,key)
 def get(self,key,default=None):
  self.check_identity();return dict.get(self,key,default)
 def check_identity(self):
  info=database(self.path).lstat()
  if (info.st_dev,info.st_ino)!=self.file_identity or not stat.S_ISREG(info.st_mode):raise ValueError('journal_storage_identity_changed')
  if release_pending(self.path):raise ValueError('journal_release_pending')
  if recovery_pending(self.path):raise ValueError('journal_forward_recovery_pending')
  if shelf_pending(self.path):raise ValueError('journal_shelf_recovery_pending')
 def save(self,hook=None):
  self.check_identity()
  if self.scope_hash:
   with self.path.with_suffix('.lock').open('a+') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX);return self._save_transaction(hook)
  return self._save_transaction(hook)
 def _save_transaction(self,hook=None):
  if not active(self.path):raise ValueError('journal_backend_changed')
  changes=[]
  for section in SECTIONS:
   rows=dict.__getitem__(self,section)
   if not isinstance(rows,Rows):raise ValueError('journal_section_replacement_forbidden')
   for key,value in rows.cache.items():
    if key not in rows.original or value!=rows.original[key]:changes.append((section,key,value,rows.revisions[key]))
  meta={k:v for k,v in dict.items(self) if k not in SECTIONS}
  if set(meta)!=set(self.meta_original):raise ValueError('journal_top_level_identity_changed')
  for key,value in meta.items():
   if value!=self.meta_original[key]:raise ValueError('journal_top_level_identity_changed')
  with closing(connect(self.path)) as c:
   c.execute('BEGIN IMMEDIATE')
   try:
    if c.execute("SELECT value FROM control WHERE key='storage_id'").fetchone()!=(self.storage_id,):raise ValueError('journal_storage_identity_changed')
    for section,key,value,old in changes:
     row=c.execute('SELECT revision FROM entries WHERE section=? AND key=?',(section,key)).fetchone()
     if (None if row is None else row[0])!=old:raise ValueError('journal_row_cas_conflict')
     _put(c,section,key,value,1 if old is None else old+1)
    if changes:c.execute("UPDATE control SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")
    if hook:hook('before_commit')
    c.execute('COMMIT')
    if hook:hook('after_commit')
   except BaseException:
    if c.in_transaction:c.execute('ROLLBACK')
    raise
  for section,key,value,old in changes:
   if section=='meta':self.meta_original[key]=copy.deepcopy(value);self.meta_revisions[key]=old+1
   else:
    rows=self[section];rows.original[key]=copy.deepcopy(value);rows.revisions[key]=1 if old is None else old+1
 def ownership_check(self):
  with closing(connect(self.path)) as c:
   if c.execute('SELECT thread FROM owners GROUP BY thread HAVING count(DISTINCT owner)>1').fetchone():raise ValueError('journal_owner_conflict')

def load(path,scope=None):
 if active(path):return Journal(path,scope)
 return json.loads(Path(path).read_text())

def export(path):
 if not active(path):return json.loads(Path(path).read_text())
 out={}
 with closing(connect(path)) as c:
  for section,key,raw in c.execute('SELECT section,key,body FROM entries ORDER BY rowid'):
   if section=='meta':out[key]=json.loads(raw)
   else:out.setdefault(section,{})[key]=json.loads(raw)
 for section in SECTIONS:out.setdefault(section,{})
 return out

def migrate(path,hook=None):
 """Offline only, caller must hold exclusive conversation.lock and stop writers.
 Candidate is intentionally restricted to the admitted task's disposable roots.
 """
 p=Path(path);
 if p.resolve()!=p:raise ValueError('migration_path_alias')
 allowed=Path('/Users/rick/Documents/Codex/2026-11-11/m/work/resume-20261111/journal-active').resolve()
 if not p.is_relative_to(allowed):raise ValueError('prototype_migration_outside_task')
 archive=p.with_name('conversation.legacy.json');db=database(p);temp=p.with_name('conversation.sqlite3.preparing')
 if db.exists():
  if p.is_dir():
   if not active(p):raise ValueError('migration_guard_invalid')
   with closing(connect(p)) as c:
    if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('migration_integrity')
   return {'state':'already_active','writes_preserved':True}
  # Crash after DB publication: verify full original identity before completing switch.
  with closing(connect(p)) as c:expected=c.execute("SELECT value FROM control WHERE key='legacy_sha256'").fetchone()[0]
  original=p if p.exists() else p.with_name('conversation.original.json')
  if hashlib.sha256(original.read_bytes()).hexdigest()!=expected or archive.read_bytes()!=original.read_bytes():raise ValueError('migration_source_drift')
 else:
  info=p.lstat()
  if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.getuid():raise ValueError('migration_source_identity')
  raw=p.read_bytes()
  if len(raw)>MAX_IMPORT:raise ValueError('migration_bound')
  value=json.loads(raw,object_pairs_hook=_unique_object)
  if not isinstance(value,dict) or any(not isinstance(value.get(k),dict) for k in SECTIONS):raise ValueError('migration_shape')
  if archive.exists():
   if archive.read_bytes()!=raw:raise ValueError('migration_archive_conflict')
  else:
   with archive.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
   archive.chmod(0o600);sync_directory(p.parent)
  if temp.exists():temp.unlink() # Owned unactivated staging DB only; rebuild from verified archive.
  fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
  c=sqlite3.connect(temp,isolation_level=None)
  try:
   c.executescript('PRAGMA synchronous=FULL; PRAGMA journal_mode=DELETE; PRAGMA user_version=1; CREATE TABLE entries(section TEXT,key TEXT,body TEXT,revision INTEGER,owner TEXT,PRIMARY KEY(section,key)); CREATE INDEX request_scope ON entries(section,owner); CREATE TABLE owners(section TEXT,key TEXT,thread TEXT,owner TEXT,PRIMARY KEY(section,key)); CREATE INDEX thread_ownership ON owners(thread,owner); CREATE TABLE control(key TEXT PRIMARY KEY,value TEXT);')
   c.execute('BEGIN IMMEDIATE')
   c.executemany('INSERT INTO control VALUES(?,?)',[('legacy_sha256',hashlib.sha256(raw).hexdigest()),('generation','0'),('import_verified','0'),('storage_id',str(uuid.uuid4()))])
   for key,item in value.items():
    if key in SECTIONS:
     for rid,row in item.items():_put(c,key,rid,row,1)
    else:_put(c,'meta',key,item,1)
   check={}
   for section,key,body in c.execute('SELECT section,key,body FROM entries ORDER BY rowid'):
    if section=='meta':check[key]=json.loads(body)
    else:check.setdefault(section,{})[key]=json.loads(body)
   for section in SECTIONS:check.setdefault(section,{})
   if check!=value or list(check['requests'])!=list(value['requests']):raise ValueError('migration_roundtrip_mismatch')
   c.execute("UPDATE control SET value='1' WHERE key='import_verified'")
   if hook:hook('import_before_commit')
   c.execute('COMMIT')
   if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('migration_integrity')
  finally:c.close()
  os.chmod(temp,0o600)
  with temp.open('rb') as f:os.fsync(f.fileno())
  os.replace(temp,db);sync_directory(p.parent)
  if hook:hook('database_published')
 # A directory barrier refuses both old JSON reads and atomic replace writers.
 # Offline handoff is recoverable under the exclusive conversation lock.
 guard=p.with_name('conversation.guard.preparing')
 guard.mkdir(exist_ok=True,mode=0o700)
 with (guard/'storage-format').open('wb') as f:f.write(MARKER);f.flush();os.fsync(f.fileno())
 if hook:hook('before_marker')
 original=p.with_name('conversation.original.json')
 if p.exists():
  if p.read_bytes()!=archive.read_bytes():raise ValueError('migration_source_drift')
  if original.exists():raise ValueError('migration_original_collision')
  os.rename(p,original);sync_directory(p.parent)
 if hook:hook('original_renamed')
 os.rename(guard,p)
 fd=os.open(p.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
 if hook:hook('after_marker')
 original=json.loads(archive.read_text())
 if export(p)!=original:raise ValueError('migration_roundtrip_mismatch')
 return {'state':'active','legacy_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'verified_roundtrip':True}

def rollback_before_writes(path,hook=None):
 p=_task_path(path)
 if p.with_name("conversation.recovery-intent.json").exists():raise ValueError("forward_recovered_store_no_legacy_rollback")
 with closing(connect(p)) as c:
  if int(c.execute("SELECT value FROM control WHERE key='generation'").fetchone()[0]):raise ValueError('new_writes_exist_preserve_and_export')
 archive=p.with_name('conversation.legacy.json');raw=archive.read_bytes()
 if p.is_dir():
  if not active(p):raise ValueError('migration_not_active')
  p.rename(p.with_name('conversation.guard.rolled-back'))
 elif p.exists() and p.read_bytes()!=raw:raise ValueError('rollback_source_drift')
 if hook:hook('rollback_guard_removed')
 if not p.exists():
  temp=p.with_name('conversation.rollback.preparing')
  with temp.open('wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
  os.replace(temp,p)
 if hook:hook('rollback_original_restored')
 database(p).rename(database(p).with_suffix('.sqlite3.rolled-back'))
 fd=os.open(p.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)

def _unique_object(pairs):
 out={}
 for key,value in pairs:
  if key in out:raise ValueError('duplicate_json_key')
  out[key]=value
 return out


def snapshot_unlocked(path, *, request_ids=None, max_bytes=128*1024*1024):
 """Caller holds conversation.lock. Return a detached, bounded historical view.
 request_ids restrict requests/admissions only; no new authority or writes.
 """
 if request_ids is not None:
  if not isinstance(request_ids,(list,tuple)) or len(request_ids)>1000 or any(not isinstance(x,str) or not x or len(x)>200 for x in request_ids):raise ValueError('journal_snapshot_ids')
 if not active(path):
  p=Path(path)
  if p.is_symlink() or p.resolve()!=p or p.stat().st_size>max_bytes:raise ValueError('journal_snapshot_identity_or_bound')
  value=json.loads(p.read_bytes())
  if not isinstance(value,dict) or any(not isinstance(value.get(k),dict) for k in SECTIONS):raise ValueError('journal_snapshot_shape')
  if request_ids is not None:
   for section in ('requests','admissions'):value[section]={k:v for k,v in value[section].items() if k in request_ids}
  return value
 out={};size=0
 with closing(connect(path)) as c:
  # Single statement snapshot preserves metadata and row insertion order.
  sql='SELECT section,key,body FROM entries'
  args=()
  if request_ids is not None:
   sql+=' WHERE section NOT IN ("requests","admissions") OR key IN ('+','.join('?' for _ in request_ids)+')';args=tuple(request_ids)
  for section,key,raw in c.execute(sql+' ORDER BY rowid',args):
   size+=len(raw.encode())
   if size>max_bytes:raise ValueError('journal_snapshot_bound')
   value=json.loads(raw)
   if section!='meta' and not isinstance(value,dict):raise ValueError('journal_snapshot_shape')
   if section=='meta':out[key]=value
   else:out.setdefault(section,{})[key]=value
 for section in SECTIONS:out.setdefault(section,{})
 return out

def snapshot(path, *, request_ids=None, max_bytes=128*1024*1024, nonblocking=False):
 """Read-only existing-lock API; never initializes a missing store or lock."""
 p=Path(path);lockpath=p.with_suffix('.lock')
 if any(x.is_symlink() for x in (p,lockpath,*p.parents)):raise ValueError('journal_snapshot_path_alias')
 with lockpath.open('rb') as lock:
  fcntl.flock(lock,fcntl.LOCK_SH|(fcntl.LOCK_NB if nonblocking else 0))
  return snapshot_unlocked(p,request_ids=request_ids,max_bytes=max_bytes)

def _task_path(path):
 p=Path(path)
 allowed=Path('/Users/rick/Documents/Codex/2026-11-11/m/work/resume-20261111/journal-active')
 if p.resolve()!=p or not p.is_relative_to(allowed):raise ValueError('prototype_recovery_outside_task')
 return p

def _regular_bytes(path):
 info=path.lstat()
 if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or path.resolve()!=path:raise ValueError('recovery_file_identity')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  opened=os.fstat(fd)
  if (opened.st_dev,opened.st_ino)!=(info.st_dev,info.st_ino) or opened.st_size>MAX_IMPORT:raise ValueError('recovery_file_identity')
  with os.fdopen(fd,'rb',closefd=False) as f:raw=f.read(MAX_IMPORT+1)
  after=os.fstat(fd);named=path.lstat()
  identity=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
  if len(raw)>MAX_IMPORT or identity(after)!=identity(opened) or identity(named)!=identity(opened):raise ValueError('recovery_file_changed')
  return raw
 finally:os.close(fd)

def _durable_json(path,value):
 temp=path.with_name(path.name+'.preparing')
 if temp.exists():
  _regular_bytes(temp);temp.unlink()
 fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb') as f:f.write(encode(value).encode());f.flush();os.fsync(f.fileno())
 os.replace(temp,path);sync_directory(path.parent)

def recovery_pending(path):
 intent=Path(path).with_name('conversation.recovery-intent.json')
 if not intent.exists() and not intent.is_symlink():return False
 body=json.loads(_regular_bytes(intent))
 if body.get('schema')!='biggy.journal.forward-recovery.v1' or body.get('state') not in ('prepared','completed'):raise ValueError('recovery_intent_invalid')
 return body['state']!='completed'

def _validate_recovery_intent(intent):
 fields={'schema','state','old_storage_id','new_storage_id','generation','old_sha256','new_sha256'}
 if not isinstance(intent,dict) or set(intent)!=fields or intent['schema']!='biggy.journal.forward-recovery.v1' or intent['state'] not in ('prepared','completed') or type(intent['generation']) is not int or intent['generation']<0:raise ValueError('recovery_intent_invalid')
 try:
  for key in ('old_storage_id','new_storage_id'):
   if str(uuid.UUID(intent[key]))!=intent[key]:raise ValueError('identity')
  if intent['old_storage_id']==intent['new_storage_id']:raise ValueError('identity')
  for key in ('old_sha256','new_sha256'):
   if len(intent[key])!=64 or any(c not in '0123456789abcdef' for c in intent[key]):raise ValueError('hash')
 except (ValueError,TypeError,AttributeError):raise ValueError('recovery_intent_invalid') from None

def forward_recover(path, *, expected_storage_id, expected_generation, hook=None):
 """Offline task-only clone/verify/atomic replacement, retaining ALL rows.
 Never activates old JSON; preserves DB preimage and original source archives.
 Acquires existing lock. Startup readers/writers refuse a pending durable intent.
 """
 p=_task_path(path);db=database(p);ip=p.with_name('conversation.recovery-intent.json')
 # Per-generation immutable artifacts allow repeated recovery without overwriting evidence.
 if str(uuid.UUID(expected_storage_id))!=expected_storage_id or type(expected_generation) is not int or expected_generation<0:raise ValueError('recovery_expected_identity')
 backup=p.with_name('conversation.recovery-'+expected_storage_id+'-original.sqlite3');candidate=p.with_name('conversation.recovery-'+expected_storage_id+'-next.sqlite3')
 with p.with_suffix('.lock').open('rb') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  def sidecar_guard():
   if any(Path(str(db)+suffix).exists() or Path(str(db)+suffix).is_symlink() for suffix in ('-wal','-shm','-journal')):raise ValueError('recovery_sidecar_unconfirmed')
  sidecar_guard()
  prepare=True
  if ip.exists():
   intent=json.loads(_regular_bytes(ip));_validate_recovery_intent(intent)
   same=intent.get('old_storage_id')==expected_storage_id and intent.get('generation')==expected_generation
   if intent.get('state')=='completed':
    with closing(connect(p)) as c:current=dict(c.execute('SELECT * FROM control'))
    if same:
     if current['storage_id']!=intent['new_storage_id']:raise ValueError('recovery_completed_identity')
     return intent
    if current['storage_id']!=expected_storage_id or int(current['generation'])!=expected_generation:raise ValueError('recovery_generation_cas')
    # A later descriptor-bound audit also changes storage identity. A new, exact
    # current-generation recovery may archive the prior completed operation;
    # retrying the old operation still requires its exact postimage identity.
    if current['storage_id']==intent['old_storage_id'] or expected_generation<intent['generation']:raise ValueError('recovery_completed_identity')
    prior_backup=p.with_name('conversation.recovery-'+intent['old_storage_id']+'-original.sqlite3')
    if hashlib.sha256(_regular_bytes(prior_backup)).hexdigest()!=intent['old_sha256']:raise ValueError('recovery_backup_changed')
    archive=p.with_name('conversation.recovery-intent-'+intent['old_storage_id']+'.json')
    raw=_regular_bytes(ip)
    if archive.exists():
     if _regular_bytes(archive)!=raw:raise ValueError('recovery_archive_conflict')
    else:_durable_json(archive,intent)
    if hook:hook('recovery_archived')
   else:
    if not same or intent.get('state')!='prepared':raise ValueError('recovery_intent_binding')
    prepare=False
  if prepare:
   if not active(p):raise ValueError('recovery_store_not_active')
   with closing(connect(p)) as c:
    sid=c.execute("SELECT value FROM control WHERE key='storage_id'").fetchone()[0]
    gen=int(c.execute("SELECT value FROM control WHERE key='generation'").fetchone()[0])
    if sid!=expected_storage_id or gen!=expected_generation:raise ValueError('recovery_generation_cas')
    if c.execute('PRAGMA journal_mode').fetchone()!=('delete',):raise ValueError('recovery_journal_mode_unsupported')
    if any(Path(str(db)+suffix).exists() for suffix in ('-wal','-shm','-journal')):raise ValueError('recovery_sidecar_unconfirmed')
    if c.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('recovery_integrity')
   raw=_regular_bytes(db);oldsha=hashlib.sha256(raw).hexdigest()
   if backup.exists():
    if _regular_bytes(backup)!=raw:raise ValueError('recovery_backup_conflict')
   else:
    fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
   if candidate.exists():_regular_bytes(candidate);candidate.unlink()
   fd=os.open(candidate,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
   newid=str(uuid.uuid4())
   with closing(sqlite3.connect(backup)) as src,closing(sqlite3.connect(candidate)) as dst:
    src.backup(dst);dst.execute("UPDATE control SET value=? WHERE key='storage_id'",(newid,));dst.commit()
    if dst.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('recovery_candidate_integrity')
    for table in ('entries','owners'):
     if src.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchall()!=dst.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchall():raise ValueError('recovery_full_equality')
    if dict(src.execute('SELECT * FROM control'))!={**dict(dst.execute('SELECT * FROM control')),'storage_id':sid}:raise ValueError('recovery_control_equality')
   with candidate.open('rb') as f:os.fsync(f.fileno())
   sync_directory(p.parent)
   if hook:hook('recovery_prepared')
   intent={'schema':'biggy.journal.forward-recovery.v1','state':'prepared','old_storage_id':sid,'new_storage_id':newid,'generation':gen,'old_sha256':oldsha,'new_sha256':hashlib.sha256(_regular_bytes(candidate)).hexdigest()}
   _durable_json(ip,intent)
   if hook:hook('recovery_intent')
  sidecar_guard()
  if hashlib.sha256(_regular_bytes(backup)).hexdigest()!=intent['old_sha256']:raise ValueError('recovery_backup_changed')
  current=hashlib.sha256(_regular_bytes(db)).hexdigest()
  if current==intent['old_sha256']:
   if hashlib.sha256(_regular_bytes(candidate)).hexdigest()!=intent['new_sha256']:raise ValueError('recovery_candidate_changed')
   sidecar_guard();os.replace(candidate,db);sync_directory(p.parent)
  elif current!=intent['new_sha256']:raise ValueError('recovery_current_changed')
  if hook:hook('recovery_replaced')
  with closing(connect(p)) as c:
   if c.execute('PRAGMA integrity_check').fetchone()!=('ok',) or c.execute("SELECT value FROM control WHERE key='storage_id'").fetchone()!=(intent['new_storage_id'],):raise ValueError('recovery_postimage_unconfirmed')
  intent['state']='completed';_durable_json(ip,intent)
  if hook:hook('recovery_completed')
  return intent

def startup_check(path):
 """Read-only proposed offline startup preflight. Not wired into server startup."""
 p=Path(path)
 if any(x.is_symlink() for x in (p,*p.parents)):raise ValueError('journal_startup_path_alias')
 if any(p.with_name(name).exists() for name in ('conversation.sqlite3.preparing','conversation.guard.preparing')):raise ValueError('journal_startup_migration_incomplete')
 if release_pending(p):raise ValueError('journal_release_pending')
 if recovery_pending(p):raise ValueError('journal_forward_recovery_pending')
 if shelf_pending(p):raise ValueError('journal_shelf_recovery_pending')
 if not p.exists() and not database(p).exists():return {'format':'absent','initialized':False}
 with p.with_suffix('.lock').open('rb') as lock:
  fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
  if active(p):
   with closing(connect(p)) as c:
    if c.execute('PRAGMA quick_check').fetchone()!=('ok',):raise ValueError('journal_startup_integrity')
    control=dict(c.execute('SELECT * FROM control'))
   return {'format':'sqlite-v1','storage_id':control['storage_id'],'generation':int(control['generation']),'initialized':True}
  value=snapshot_unlocked(p)
  return {'format':'legacy-json','initialized':True,'request_count':len(value['requests'])}


def shelf_pending(path):
 intent=Path(path).with_name('conversation.shelf-row-intent.json')
 if not intent.exists() and not intent.is_symlink():return False
 body=json.loads(_regular_bytes(intent))
 if body.get('schema')!='biggy.shelf-row-commit.v1' or body.get('state') not in ('prepared','completed'):raise ValueError('shelf_row_intent_invalid')
 return body['state']!='completed'


def release_pending(path):
 intent=Path(path).with_name('conversation.release-intent.json')
 if not intent.exists() and not intent.is_symlink():return False
 body=json.loads(_regular_bytes(intent))
 if body.get('schema')!='biggy.journal.release-intent.v1' or body.get('state') not in ('prepared','completed'):raise ValueError('release_intent_invalid')
 return body['state']!='completed'

def startup_check_if_needed(path):
 p=Path(path)
 artifacts=('conversation.sqlite3','conversation.sqlite3.preparing','conversation.guard.preparing','conversation.recovery-intent.json','conversation.shelf-row-intent.json','conversation.release-intent.json')
 if p.is_dir() or any(p.with_name(name).exists() or p.with_name(name).is_symlink() for name in artifacts):return startup_check(p)
 return {'format':'legacy-unmodified','checked':False}
