"""Profile-owned briefing metadata only. Source content/lifecycles stay authoritative."""
from __future__ import annotations
import hashlib,json,math,os,re,sqlite3,stat,uuid,time
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from urllib.parse import quote
try:import fcntl
except ImportError:fcntl=None
APP_ID=0x42474355
VERSION=1
MAX_BYTES=16*1024
MAX_DB_BYTES=64*1024*1024
NAMESPACES=frozenset({'workspace_task','office_planner','biggy_note','project_review','calendar_event','mail_message','feed_item'})
ACTIONS=frozenset({'select','unselect','rank','defer_briefing','mark_briefing_handled','reopen_briefing'})
REF_KEYS={'namespace','account_id','id','observed_revision'}
ROW_KEYS={'key','ref','version','selected','rank','deferred_until','briefing_handled','created_at','updated_at'}
TABLES={'curation':('key','payload'),'history':('seq','item_key','event'),'operations':('id','payload_hash','receipt')}
class Conflict(ValueError):pass
class Unavailable(ValueError):pass
class InitializationIncomplete(Unavailable):pass

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def text(value,name,limit=256):
 if not isinstance(value,str) or not value.strip() or value!=value.strip() or len(value)>limit or any(ord(c)<32 for c in value):raise ValueError('Invalid '+name)
 return value

def reference(ref):
 if not isinstance(ref,dict) or set(ref)!=REF_KEYS or ref['namespace'] not in NAMESPACES:raise ValueError('Invalid source reference')
 for key in ('account_id','id','observed_revision'):text(ref[key],key)
 return dict(ref)
def key_of(ref):return digest({key:ref[key] for key in ('namespace','account_id','id')})
def instant(value,nullable=False):
 if value is None and nullable:return None
 text(value,'instant',80)
 try:stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
 except (ValueError,TypeError):raise ValueError('Invalid timezone-aware instant') from None
 if stamp.tzinfo is None or stamp.utcoffset() is None:raise ValueError('Instant requires timezone')
 return value

def validate_row(row,key):
 if not isinstance(row,dict) or set(row)!=ROW_KEYS or row.get('key')!=key:raise ValueError('Invalid stored curation')
 ref=reference(row['ref'])
 if key_of(ref)!=key or type(row['version']) is not int or row['version']<1:raise ValueError('Invalid stored curation identity/version')
 for name in ('selected','briefing_handled'):
  if type(row[name]) is not bool:raise ValueError('Invalid stored curation boolean')
 if type(row['rank']) is not int or not 0<=row['rank']<=100000:raise ValueError('Invalid stored rank')
 instant(row['deferred_until'],True);instant(row['created_at']);instant(row['updated_at'])
 return row

def validate_request(request):
 if not isinstance(request,dict) or len(canonical(request))>MAX_BYTES:raise ValueError('Invalid curation request size')
 action=request.get('action');allowed={'operation_id','action','ref','version'}|({'value'} if action in {'rank','defer_briefing'} else set())
 if set(request)!=allowed or action not in ACTIONS:raise ValueError('Invalid curation action/fields')
 operation=request['operation_id']
 if not isinstance(operation,str):raise ValueError('Invalid operation UUID')
 try:parsed=uuid.UUID(operation)
 except (ValueError,AttributeError):raise ValueError('Invalid operation UUID') from None
 if str(parsed)!=operation:raise ValueError('Operation UUID must be canonical')
 reference(request['ref'])
 if type(request['version']) is not int or not 0<=request['version']<=9007199254740991:raise ValueError('Invalid curation version')
 if action=='rank' and (type(request['value']) is not int or not 0<=request['value']<=100000):raise ValueError('Invalid rank')
 if action=='defer_briefing':instant(request['value'],True)
 return request

class Curation:
 def __init__(self,path,qualify):self.path=Path(path);self.qualify=qualify
 def _safe(self):
  from api.pa_planner_passive_cache import _safe_path
  _safe_path(self.path)
  if not self.path.exists() and self.path.with_suffix('.init.json').exists():raise InitializationIncomplete('Curation initialization unresolved; retained intent requires reconciliation')
  if self.path.exists():
   info=self.path.lstat()
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>MAX_DB_BYTES:raise Unavailable('Curation store permissions/type/size invalid')
   fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
   try:header=os.read(fd,100)
   finally:os.close(fd)
   if len(header)<100 and self.path.with_suffix('.init.json').exists():raise InitializationIncomplete('Curation initialization incomplete; retained bytes preserved')
   if len(header)<100 or header[:16]!=b'SQLite format 3\x00' or header[18:20]!=b'\x01\x01':raise Unavailable('Curation journal/header is not qualified')
   if any(os.path.lexists(str(self.path)+suffix) for suffix in ('-wal','-shm','-journal')):raise Unavailable('Curation has active/unqualified journal sidecars')
 def _validate(self,db):
  try:return self._validate_contents(db)
  except (ValueError,TypeError,KeyError,OverflowError):raise Unavailable('Stored briefing data is unavailable; original records are preserved') from None
 def _validate_contents(self,db):
  if db.execute('PRAGMA application_id').fetchone()!=(APP_ID,) or db.execute('PRAGMA user_version').fetchone()!=(VERSION,):raise Unavailable('Unsupported curation store')
  if set(row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'"))!=set(TABLES):raise Unavailable('Invalid curation schema')
  if any(kind not in {'table','index'} or (kind=='index' and sql is not None) for kind,sql in db.execute('SELECT type,sql FROM sqlite_master')):raise Unavailable('Unexpected curation schema objects')
  for name,columns in TABLES.items():
   actual=list(db.execute('PRAGMA table_info('+name+')'))
   expected=[(column,'INTEGER' if name=='history' and index==0 else 'TEXT',0 if index==0 else 1,1 if index==0 else 0) for index,column in enumerate(columns)]
   if [(row[1],row[2],row[3],row[5]) for row in actual]!=expected:raise Unavailable('Invalid curation columns')
  if db.execute('SELECT count(*) FROM curation').fetchone()[0]>5000:raise Unavailable('Curation row limit')
  for key,raw in db.execute('SELECT key,payload FROM curation'):validate_row(json.loads(raw),key)
  for key,raw in db.execute('SELECT item_key,event FROM history'):
   event=json.loads(raw)
   if (not isinstance(event,dict) or set(event)!={'action','key','ref','curation_version','at','operation_id','after'} or event.get('key')!=key or event.get('action') not in ACTIONS or type(event.get('curation_version')) is not int or event['curation_version']<1):raise Unavailable('Invalid curation history')
   if key_of(reference(event['ref']))!=key:raise Unavailable('Invalid history source')
   instant(event['at']);text(event['operation_id'],'history operation',36)
   after=event['after']
   if not isinstance(after,dict) or set(after)!={'selected','rank','deferred_until','briefing_handled'} or type(after['selected']) is not bool or type(after['briefing_handled']) is not bool or type(after['rank']) is not int or not 0<=after['rank']<=100000:raise Unavailable('Invalid curation history afterstate')
   instant(after['deferred_until'],True)
  for operation,payload_hash,raw in db.execute('SELECT id,payload_hash,receipt FROM operations'):
   receipt=json.loads(raw)
   if (not isinstance(receipt,dict) or set(receipt)!={'schema','operation_id','payload_hash','item'} or receipt.get('schema')!='biggy.briefing.curation-receipt.v1' or receipt.get('operation_id')!=operation or receipt.get('payload_hash')!=payload_hash or not re.fullmatch(r'[a-f0-9]{64}',payload_hash)):raise Unavailable('Invalid curation receipt')
   validate_row(receipt['item'],receipt['item']['key'])
 def _reader_lock(self):
  lock=self.path.with_suffix('.lock')
  try:fd=os.open(lock,os.O_RDONLY|os.O_NOFOLLOW)
  except FileNotFoundError:return None
  try:
   info=os.fstat(fd)
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600:raise Unavailable('Invalid curation lock')
   if fcntl is None:raise Unavailable('Curation read lock unavailable')
   deadline=time.monotonic()+10
   while True:
    try:fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);return fd
    except BlockingIOError:
     if time.monotonic()>=deadline:raise Unavailable('Curation initialization/write busy')
     time.sleep(.02)
  except Exception:os.close(fd);raise
 def _read(self):
  fd=self._reader_lock()
  try:
   try:return self._read_unlocked()
   except InitializationIncomplete:
    if fd is not None or not self.path.with_suffix('.lock').exists():raise
  finally:
   if fd is not None:os.close(fd)
  # One bounded lock acquisition for a first-initialization race; never reinitialize.
  fd=self._reader_lock()
  try:return self._read_unlocked()
  finally:
   if fd is not None:os.close(fd)
 def _read_unlocked(self):
  self._safe()
  if not self.path.exists():return None
  identity=self.path.stat();db=sqlite3.connect('file:'+quote(str(self.path))+'?mode=ro',uri=True,timeout=10)
  try:
   db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF');db.execute('BEGIN');self._validate(db)
   now=self.path.stat()
   if (now.st_dev,now.st_ino)!=(identity.st_dev,identity.st_ino):raise Unavailable('Curation store identity changed')
   return db
  except Exception:db.close();raise
 def snapshot(self,*,after=0,limit=100):
  if type(after) is not int or after<0 or type(limit) is not int or not 1<=limit<=100:raise ValueError('Invalid history pagination')
  db=self._read()
  if db is None:return {'schema':'biggy.briefing.curation.v1','initialized':False,'items':[],'history':[],'history_more':False}
  with closing(db):
   items=[json.loads(row[0]) for row in db.execute('SELECT payload FROM curation ORDER BY key')]
   history=list(db.execute('SELECT seq,event FROM history WHERE seq>? ORDER BY seq LIMIT ?',(after,limit+1)))
   return {'schema':'biggy.briefing.curation.v1','initialized':True,'items':items,'history':[{'seq':seq,**json.loads(raw)} for seq,raw in history[:limit]],'history_more':len(history)>limit}
 def receipt(self,operation,payload_hash):
  if not isinstance(operation,str) or str(uuid.UUID(operation))!=operation or not isinstance(payload_hash,str) or not re.fullmatch(r'[a-f0-9]{64}',payload_hash):raise ValueError('Invalid receipt identity')
  db=self._read()
  if db is None:return {'state':'unknown','receipt':None}
  with closing(db):
   receipt=self._replay(db,operation,payload_hash)
   return {'state':'retained' if receipt else 'unknown','receipt':receipt}
 def _replay(self,db,operation,payload_hash):
  found=db.execute('SELECT payload_hash,receipt FROM operations WHERE id=?',(operation,)).fetchone()
  if not found:return None
  if found[0]!=payload_hash:raise Conflict('Operation UUID has different content')
  receipt=json.loads(found[1])
  if receipt.get('operation_id')!=operation or receipt.get('payload_hash')!=payload_hash:raise Unavailable('Invalid operation receipt')
  validate_row(receipt['item'],receipt['item']['key']);return receipt
 def act(self,request):
  validate_request(request);payload_hash=digest(request);operation=request['operation_id'];ref=reference(request['ref']);key=key_of(ref)
  # Replay lookup is read-only and precedes source calls; a lost source cannot repeat a save.
  old_hint=None
  before=self._read()
  if before is not None:
   with closing(before):
    replay=self._replay(before,operation,payload_hash)
    if replay is not None:return replay
    found=before.execute('SELECT payload FROM curation WHERE key=?',(key,)).fetchone();old_hint=json.loads(found[0]) if found else None
  if old_hint is None and request['action'] in {'unselect','reopen_briefing'}:raise Conflict('Briefing item not found')
  qualified=None
  if request['action']=='select' or old_hint is None:
   qualified=reference(self.qualify(dict(ref)))
   if qualified!=ref:raise Conflict('This source changed. Refresh before selecting it.')
  from api.pa_planner_passive_cache import _safe_path
  _safe_path(self.path)
  if fcntl is None:raise Unavailable('Curation writes require the Smedley backend')
  self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);_safe_path(self.path)
  lock_path=self.path.with_suffix('.lock')
  from api.pa_planner_passive_cache import _safe_path
  _safe_path(lock_path);fd=os.open(lock_path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  try:
   info=os.fstat(fd)
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600:raise Unavailable('Invalid curation lock')
   fcntl.flock(fd,fcntl.LOCK_EX);self._safe();new=not self.path.exists()
   if new:
    if qualified is None or request['version']!=0:raise Conflict('First curation mutation needs a qualified source and version zero')
    intent=self.path.with_suffix('.init.json')
    intent_fd=os.open(intent,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    try:
     os.write(intent_fd,canonical({'schema':'biggy.curation.init-intent.v1','at':datetime.now(timezone.utc).isoformat(),'application_id':APP_ID}));os.fsync(intent_fd)
    finally:os.close(intent_fd)
    leaf=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(leaf)
   identity=self.path.stat()
   with closing(sqlite3.connect(self.path,timeout=10)) as db:
    db.execute('PRAGMA trusted_schema=OFF')
    with db:
     db.execute('BEGIN IMMEDIATE')
     if new:
      db.execute('CREATE TABLE curation (key TEXT PRIMARY KEY,payload TEXT NOT NULL)')
      db.execute('CREATE TABLE history (seq INTEGER PRIMARY KEY,item_key TEXT NOT NULL,event TEXT NOT NULL)')
      db.execute('CREATE TABLE operations (id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,receipt TEXT NOT NULL)')
      db.execute('PRAGMA application_id='+str(APP_ID));db.execute('PRAGMA user_version='+str(VERSION))
     self._validate(db)
     current=self.path.stat()
     if (current.st_dev,current.st_ino)!=(identity.st_dev,identity.st_ino):raise Unavailable('Curation store identity changed')
     replay=self._replay(db,operation,payload_hash)
     if replay is not None:return replay
     found=db.execute('SELECT payload FROM curation WHERE key=?',(key,)).fetchone();old=json.loads(found[0]) if found else None
     if request['version']!=(old['version'] if old else 0):raise Conflict('This briefing item changed on another screen. Refresh before retrying.')
     if old and old['ref']!=ref and request['action']!='select':raise Conflict('The selected source revision changed')
     if old is None and qualified is None:raise Conflict('Qualified source required for first curation')
     if old is None and db.execute('SELECT count(*) FROM curation').fetchone()[0]>=5000:raise Unavailable('Curation row limit')
     stamp=datetime.now(timezone.utc).isoformat()
     row=dict(old) if old else {'key':key,'ref':qualified,'version':0,'selected':False,'rank':50000,'deferred_until':None,'briefing_handled':False,'created_at':stamp,'updated_at':stamp}
     action=request['action']
     if action=='select':
      if old and old['ref']!=qualified:row.update(briefing_handled=False,deferred_until=None)
      row.update(selected=True,ref=qualified)
     elif action=='unselect':row['selected']=False
     elif action=='rank':row['rank']=request['value']
     elif action=='defer_briefing':row['deferred_until']=request['value']
     elif action=='mark_briefing_handled':row['briefing_handled']=True
     elif action=='reopen_briefing':row['briefing_handled']=False
     row.update(version=row['version']+1,updated_at=stamp);validate_row(row,key)
     event={'action':action,'key':key,'ref':row['ref'],'curation_version':row['version'],'at':stamp,'operation_id':operation,'after':{name:row[name] for name in ('selected','rank','deferred_until','briefing_handled')}}
     receipt={'schema':'biggy.briefing.curation-receipt.v1','operation_id':operation,'payload_hash':payload_hash,'item':row}
     db.execute('INSERT OR REPLACE INTO curation VALUES (?,?)',(key,canonical(row).decode()))
     db.execute('INSERT INTO history(item_key,event) VALUES (?,?)',(key,canonical(event).decode()))
     db.execute('INSERT INTO operations VALUES (?,?,?)',(operation,payload_hash,canonical(receipt).decode()))
     return receipt
  finally:os.close(fd)
