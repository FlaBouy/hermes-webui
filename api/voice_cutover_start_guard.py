"""Review-only new-state startup latch; no production action on import.

The reviewed launcher MUST call mark_start_attempted before starting any new
service. Rollback is eligible only while this latch remains PREPARED and the
operator continuously holds the same cross-process lock and operational fence.
An earlier unguarded startup cannot be inferred away from empty tables.
"""
import contextlib,fcntl,hashlib,json,os,sqlite3,stat,uuid
from pathlib import Path
from urllib.parse import quote
from api.voice_shared_config import _local_apfs
DBS={'shared-audio.sqlite3':('settled','output_progress','browser_output','shared_turn','audio_edge'),
     'voice-turns.sqlite3':('turns',),'voice-realtime-core.sqlite3':('phases','rea_reports'),
     'voice-pull.sqlite3':('pulls',),'voice-rag.sqlite3':('rag_exchange',)}
class GuardRefused(ValueError):pass

def _fsync_dir(path):
 fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)
def _new(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  with os.fdopen(fd,'wb') as f:fd=None;f.write(data);f.flush();os.fsync(f.fileno())
 finally:
  if fd is not None:os.close(fd)
def _read(path,limit=1024*1024):
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  st=os.fstat(fd)
  if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or st.st_size>limit:raise GuardRefused('private_state_unavailable')
  with os.fdopen(fd,'rb') as f:fd=None;return f.read(limit+1),st
 finally:
  if fd is not None:os.close(fd)
def _snapshot(root,*,validate_empty):
 out={}
 for name,tables in DBS.items():
  path=root/name
  if any((root/(name+suffix)).exists() for suffix in ('-wal','-shm','-journal')):raise GuardRefused('database_auxiliary_state_present')
  raw,st=_read(path,limit=64*1024*1024)
  if validate_empty:
   db=sqlite3.connect('file:'+quote(str(path))+'?mode=ro',uri=True,timeout=.1)
   try:
    if db.execute('PRAGMA quick_check').fetchone()!=('ok',):raise GuardRefused('database_integrity_unconfirmed')
    if any(db.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone() is not None for table in tables):raise GuardRefused('new_activity_present')
    if name=='shared-audio.sqlite3' and db.execute('SELECT id,version,active FROM audio_state').fetchall()!=[(1,4,None)]:raise GuardRefused('audio_state_unavailable')
   except sqlite3.Error:raise GuardRefused('database_schema_unavailable') from None
   finally:db.close()
   current=path.lstat()
   if (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)!=(current.st_dev,current.st_ino,current.st_size,current.st_mtime_ns) or any((root/(name+suffix)).exists() for suffix in ('-wal','-shm','-journal')):raise GuardRefused('database_changed')
  out[name]={'sha256':hashlib.sha256(raw).hexdigest(),'device':st.st_dev,'inode':st.st_ino,'size':st.st_size}
 return out
class StartupGuard:
 def __init__(self,path):
  self.root=Path(path);st=self.root.lstat()
  if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or self.root.resolve(strict=True)!=self.root or not _local_apfs(self.root):raise GuardRefused('private_state_unavailable')
  self.lockpath=self.root/'cutover-start.lock';self.statepath=self.root/'cutover-start.json';self.lockfd=None
 def prepare(self,*,held):
  if not callable(getattr(held,'assert_current',None)) or (self.root/'PREPARING').exists():raise GuardRefused('prepared_fence_required')
  held.assert_current();snapshot=_snapshot(self.root,validate_empty=True);held.assert_current()
  _new(self.lockpath,b'');_new(self.statepath,json.dumps({'version':1,'phase':'PREPARED','databases':snapshot},sort_keys=True).encode());_fsync_dir(self.root)
 def _open_lock(self):
  fd=os.open(self.lockpath,os.O_RDWR|os.O_NOFOLLOW);st=os.fstat(fd);pathst=self.lockpath.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or (st.st_dev,st.st_ino)!=(pathst.st_dev,pathst.st_ino):os.close(fd);raise GuardRefused('startup_lock_unavailable')
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:os.close(fd);raise GuardRefused('startup_lock_busy') from None
  return fd
 def _state(self):
  try:value=json.loads(_read(self.statepath)[0])
  except (ValueError,UnicodeDecodeError):raise GuardRefused('startup_state_invalid') from None
  if not isinstance(value,dict) or set(value)!={'version','phase','databases'} or value['version']!=1 or value['phase'] not in ('PREPARED','START_ATTEMPTED'):raise GuardRefused('startup_state_invalid')
  return value
 def mark_start_attempted(self,*,held):
  fd=self._open_lock()
  try:
   held.assert_current();value=self._state()
   if value['phase']!='PREPARED' or _snapshot(self.root,validate_empty=True)!=value['databases']:raise GuardRefused('startup_state_changed')
   value['phase']='START_ATTEMPTED';tmp=self.root/('.cutover-start-'+uuid.uuid4().hex);_new(tmp,json.dumps(value,sort_keys=True).encode());os.replace(tmp,self.statepath);_fsync_dir(self.root)
  finally:os.close(fd)
 @contextlib.contextmanager
 def hold_no_start(self,*,held):
  fd=self._open_lock()
  try:
   def verify():
    held.assert_current();value=self._state()
    return value['phase']=='PREPARED' and _snapshot(self.root,validate_empty=True)==value['databases']
   if not verify():raise GuardRefused('rollback_activity_unconfirmed')
   yield verify
  finally:os.close(fd)

 def assert_start_attempted(self):
  fd=self._open_lock()
  try:
   if self._state()['phase']!='START_ATTEMPTED':raise GuardRefused('startup_not_committed')
  finally:os.close(fd)
