"""Profile-local synthetic content, exact approvals and local/MOCK artifacts only."""
from __future__ import annotations
import base64,hashlib,html,json,os,re,sqlite3,stat,struct,time,uuid
from pathlib import Path
from datetime import datetime,timezone
from contextlib import contextmanager,closing
from urllib.parse import quote,parse_qs
try: import fcntl
except ImportError: fcntl=None
APP_ID=0x4247434f
MAX_DB=64*1024*1024
MAX_ASSET=4*1024*1024
MAX_ARTIFACT=6*1024*1024
MAX_REQUEST=65536
ASSET_ID='daily-bones-20261020-reference'
ASSET_SHA='f46a743a95040a694a23cd4305e4f6c0a3ad259187efc490810d290058d7171e'
ASSET_PATH=Path('/Users/rick/Mounts/Z/DATA/Build Docs/DOT/Daily Bones/Daily-Bones-2026-10-20-Can-You-Hear-Me-Now.png')
NOTE_ID='760970c1870d4128b2c2eee83c3b54dc'
HISTORICAL_EVIDENCE={'reference':'native-pa-read:754483a6-0915-4137-9eb6-a0b12cd6d944','sha256':'3452d6e100c328913e65aa40cdfa832f44aecde563e76bace2a771029f1c7676','qualification':'root_verified_synthetic_poc','observed_revision':'version:2','clock':None,'clock_meaning':'proof_has_no_execution_timestamp'}
DESTINATIONS={'local-export','mock-blog','mock-social'}
TABLES={'records':('id','payload'),'revisions':('id','version','payload'),'approvals':('id','payload'),'jobs':('id','payload','artifact'),'operations':('id','payload_hash','receipt')}
class Conflict(ValueError): pass
class Unavailable(ValueError): pass

def canonical(value): return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(value): return hashlib.sha256(canonical(value)).hexdigest()
def stamp(): return datetime.now(timezone.utc).isoformat()
def ident(value):
 if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{32}',value): raise ValueError('Invalid record identity')
 return value

def exact(value,keys):
 if not isinstance(value,dict) or set(value)!=set(keys.split()): raise ValueError('Invalid fields')
 return value

def integer(value,low=1,high=9007199254740991):
 if type(value) is not int or not low<=value<=high: raise ValueError('Invalid version or numeric value')
 return value

def label(value,limit):
 if not isinstance(value,str) or not value.strip() or len(value)>limit or '\x00' in value: raise ValueError('Invalid text')
 return value

def color(value):
 if not isinstance(value,str) or not re.fullmatch('#[a-fA-F0-9]{6}',value): raise ValueError('Invalid color')
 return value

def text_values(value):
 exact(value,'headline body');label(value['headline'],160);label(value['body'],10000);return dict(value)
def graphic_values(value):
 exact(value,'fit zoom align background')
 if value['fit'] not in {'contain','cover'} or value['align'] not in {'top','center','bottom'}: raise ValueError('Invalid graphic controls')
 integer(value['zoom'],50,150);color(value['background']);return dict(value)
def composition_values(value):
 exact(value,'layout font_size text_color'+(' scene_sha256' if isinstance(value,dict) and 'scene_sha256' in value else ''))
 if 'scene_sha256' in value and (not isinstance(value['scene_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',value['scene_sha256'])):raise ValueError('Invalid composition snapshot hash')
 if value['layout'] not in {'stacked','side-by-side'}: raise ValueError('Invalid layout')
 integer(value['font_size'],16,36);color(value['text_color']);return dict(value)
def source_reference(ref):
 exact(ref,'namespace account_id id observed_revision')
 if ref['namespace'] not in {'biggy_note','fixture_note','content_brief'} or not isinstance(ref['id'],str) or not re.fullmatch('[A-Za-z0-9_:.-]{1,128}',ref['id']) or not isinstance(ref['account_id'],str) or not re.fullmatch('profile:[a-f0-9]{24}',ref['account_id']) or not isinstance(ref['observed_revision'],str) or not re.fullmatch('version:[1-9][0-9]{0,14}',ref['observed_revision']): raise ValueError('Invalid synthetic source reference')
 return ref

def source_refs(values):
 if not isinstance(values,list) or len(values)!=1: raise ValueError('Exactly one qualified synthetic source reference required')
 for value in values:
  exact(value,'reference source_time observed_at qualification historical_evidence');source_reference(value['reference'])
  if value['qualification'] not in {'verified_current','isolated_fixture','owner_statement'} or (value['historical_evidence']!=HISTORICAL_EVIDENCE and not (value['qualification'] in {'isolated_fixture','verified_current','owner_statement'} and value['historical_evidence'] is None)): raise ValueError('Invalid source evidence')
  for field in ('source_time','observed_at'):
   if value[field] is None and field=='source_time':continue
   date=datetime.fromisoformat(value[field].replace('Z','+00:00'))
   if date.tzinfo is None:raise ValueError('Unqualified source clock')
 return values

def clock(value):
 if not isinstance(value,str):raise ValueError('Invalid clock')
 parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
 if parsed.tzinfo is None:raise ValueError('Unqualified clock')
 return value

def validate_record(row):
 exact(row,'id version text graphic composition created_at updated_at provenance source_refs')
 ident(row['id']);integer(row['version']);source_refs(row['source_refs'])
 exact(row['text'],'revision headline body');integer(row['text']['revision']);text_values({k:v for k,v in row['text'].items() if k!='revision'})
 exact(row['graphic'],'revision asset_id asset_sha256 fit zoom align background');integer(row['graphic']['revision'])
 if row['graphic']['asset_id']!=ASSET_ID or row['graphic']['asset_sha256']!=ASSET_SHA: raise ValueError('Unapproved asset')
 graphic_values({k:v for k,v in row['graphic'].items() if k not in {'revision','asset_id','asset_sha256'}})
 exact(row['composition'],'revision layout font_size text_color'+(' scene_sha256' if 'scene_sha256' in row['composition'] else ''));integer(row['composition']['revision']);composition_values({k:v for k,v in row['composition'].items() if k!='revision'})
 if row['provenance']!={'kind':'synthetic_poc','asset_use':'approved_historical_reference','sample_only':True}:
  exact(row['provenance'],'kind asset_use sample_only actor')
  if row['provenance']['kind'] not in {'owner_draft','pa_proposal'} or row['provenance']['asset_use']!='versioned_local_library' or row['provenance']['sample_only'] is not False:raise ValueError('Invalid provenance')
  label(row['provenance']['actor'],160)
 if row['version']!=sum(row[k]['revision'] for k in ('text','graphic','composition'))-2:raise ValueError('Invalid component revision relationship')
 for key in ('created_at','updated_at'):clock(row[key])
 return row

def asset_bytes():
 # Fixed owner-approved path only. Never accepts a browser filesystem path.
 info=ASSET_PATH.lstat()
 if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_ASSET: raise Unavailable('Approved reference is unavailable')
 fd=os.open(ASSET_PATH,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  with os.fdopen(fd,'rb') as handle: raw=handle.read(MAX_ASSET+1)
 except Exception: raise Unavailable('Approved reference is unavailable') from None
 if len(raw)>MAX_ASSET or hashlib.sha256(raw).hexdigest()!=ASSET_SHA or raw[:8]!=b'\x89PNG\r\n\x1a\n' or len(raw)<24: raise Unavailable('Approved reference changed or is unavailable')
 width,height=struct.unpack('>II',raw[16:24])
 if not 0<width<=10000 or not 0<height<=10000: raise Unavailable('Approved reference dimensions are unavailable')
 return raw

def preview_tuple(row,destination):
 if destination not in DESTINATIONS: raise ValueError('Unsupported destination')
 value={'record_id':row['id'],'record_version':row['version'],'text_revision':row['text']['revision'],'graphic_revision':row['graphic']['revision'],'composition_revision':row['composition']['revision'],'asset_id':ASSET_ID,'asset_sha256':ASSET_SHA,'destination':destination,'source_refs_sha256':digest(row['source_refs'])}
 if 'scene_sha256' in row['composition']:value['scene_sha256']=row['composition']['scene_sha256']
 return value

def render_artifact(row,destination,png):
 validate_record(row)
 if len(png)>MAX_ASSET or hashlib.sha256(png).hexdigest()!=ASSET_SHA: raise Unavailable('Approved reference bytes do not match')
 text,graphic,composition=row['text'],row['graphic'],row['composition'];tuple_=preview_tuple(row,destination)
 layout='grid-template-columns:1fr 1fr' if composition['layout']=='side-by-side' else 'grid-template-columns:1fr'
 content='<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; img-src data:; style-src &apos;unsafe-inline&apos;"><title>SYNTHETIC Daily Bones preview</title><style>body{margin:0;padding:24px;background:#101b24;color:#ecf3f7;font:16px system-ui}main{max-width:1100px;margin:auto;display:grid;'+layout+';gap:24px}figure{margin:0;overflow:hidden;background:'+graphic['background']+';height:480px}img{width:100%;height:100%;object-fit:'+graphic['fit']+';object-position:'+graphic['align']+';transform:scale('+str(graphic['zoom']/100)+')}section{color:'+composition['text_color']+';font-size:'+str(composition['font_size'])+'px;white-space:pre-wrap;overflow-wrap:anywhere}small{display:block;color:#b8cbd7}pre{white-space:pre-wrap;font-size:12px}</style></head><body><p>SYNTHETIC POC · LOCAL ARTIFACT · NO EXTERNAL PUBLICATION</p><small>The approved graphic is historical reference material. Its service labels are not current status.</small><main><figure><img alt="Approved historical Daily Bones reference" src="data:image/png;base64,'+base64.b64encode(png).decode()+'"></figure><section><h1>'+html.escape(text['headline'])+'</h1><p>'+html.escape(text['body'])+'</p></section></main><details><summary>Exact reviewed revision and destination</summary><pre>'+html.escape(json.dumps(tuple_,sort_keys=True,indent=2))+'</pre></details><details><summary>Observed source provenance and historical evidence</summary><pre>'+html.escape(json.dumps(row['source_refs'],sort_keys=True,indent=2))+'</pre></details></body></html>'
 raw=content.encode()
 if len(raw)>MAX_ARTIFACT: raise Unavailable('Export artifact exceeds the bounded size')
 return raw

class Content:
 def __init__(self,profile_home,*,read_asset=asset_bytes,after_intent=None,inspect_source=None,resolve_source=None,actor=None,draft_kind=None,mutations_enabled=True):
  self.home=Path(profile_home);self.path=self.home/'webui-state/content/content.sqlite';self.read_asset=read_asset;self.after_intent=after_intent;self.inspect_source=inspect_source;self.resolve_source=resolve_source;self.actor=actor;self.draft_kind=draft_kind;self.mutations_enabled=mutations_enabled
 @property
 def binding_id(self): return 'profile:'+hashlib.sha256(str(self.home).encode()).hexdigest()[:24]
 def _path_safe(self):
  from api.pa_planner_passive_cache import _safe_path
  _safe_path(self.path)
 def _safe(self):
  self._path_safe()
  if not self.path.exists():
   if self.path.with_suffix('.init.json').exists(): raise Unavailable('Content initialization is unresolved; retained intent is preserved')
   return
  info=self.path.lstat()
  if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>MAX_DB: raise Unavailable('Content store permissions/type/size unavailable')
  fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
  try: header=os.read(fd,100)
  finally: os.close(fd)
  if len(header)<100 or header[:16]!=b'SQLite format 3\x00' or header[18:20]!=b'\x01\x01' or any(os.path.lexists(str(self.path)+s) for s in ('-wal','-shm','-journal')): raise Unavailable('Content store journal/header unavailable')
 @contextmanager
 def _lock(self,write=False):
  self._path_safe();lock=self.path.with_suffix('.lock')
  if write:
   if fcntl is None: raise Unavailable('Content writes require the existing Smedley backend')
   self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);self._path_safe()
   if stat.S_IMODE(self.path.parent.stat().st_mode)!=0o700: raise Unavailable('Private content directory required')
  try: fd=os.open(lock,(os.O_CREAT|os.O_RDWR if write else os.O_RDONLY)|os.O_NOFOLLOW,0o600)
  except FileNotFoundError:
   if write: raise
   yield;return
  try:
   info=os.fstat(fd)
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600: raise Unavailable('Private content lock required')
   if fcntl is None: raise Unavailable('Content lock unavailable')
   deadline=time.monotonic()+10
   while True:
    try: fcntl.flock(fd,(fcntl.LOCK_EX if write else fcntl.LOCK_SH)|fcntl.LOCK_NB);break
    except BlockingIOError:
     if time.monotonic()>deadline: raise Unavailable('Content store is busy')
     time.sleep(.02)
   yield
  finally: os.close(fd)
 def _schema(self,db):
  if db.execute('PRAGMA application_id').fetchone()!=(APP_ID,) or db.execute('PRAGMA user_version').fetchone()!=(1,): raise Unavailable('Foreign/unsupported content store')
  if {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}!=set(TABLES): raise Unavailable('Unknown content schema')
  if any(kind not in {'table','index'} or kind=='index' and sql is not None for kind,sql in db.execute('SELECT type,sql FROM sqlite_master')): raise Unavailable('Unknown content schema objects')
  for table,columns in TABLES.items():
   rows=list(db.execute('PRAGMA table_info('+table+')'))
   if tuple(r[1] for r in rows)!=columns: raise Unavailable('Unknown content columns')
   for i,r in enumerate(rows):
    expected_type='INTEGER' if r[1]=='version' else 'BLOB' if r[1]=='artifact' else 'TEXT'
    expected_notnull=0 if i==0 and table!='revisions' or r[1]=='artifact' else 1
    expected_pk=(i+1 if i<2 else 0) if table=='revisions' else (1 if i==0 else 0)
    if r[2]!=expected_type or r[3]!=expected_notnull or r[4] is not None or r[5]!=expected_pk:raise Unavailable('Unknown content column constraints')
  if db.execute('SELECT count(*) FROM records').fetchone()[0]>50 or db.execute('SELECT count(*) FROM revisions').fetchone()[0]>500 or db.execute('SELECT count(*) FROM jobs').fetchone()[0]>8 or db.execute('SELECT count(*) FROM approvals').fetchone()[0]>500: raise Unavailable('Content capacity reached')
  try:
   for rid,raw in db.execute('SELECT id,payload FROM records'):
    row=validate_record(json.loads(raw))
    if row['id']!=rid:raise ValueError('Record identity mismatch')
   for rid,version,raw in db.execute('SELECT id,version,payload FROM revisions'):
    row=validate_record(json.loads(raw))
    if row['id']!=rid or row['version']!=version: raise ValueError('Revision identity mismatch')
   for aid,raw in db.execute('SELECT id,payload FROM approvals'):
    approval=json.loads(raw);exact(approval,'id tuple approved_at');ident(aid)
    if aid!=approval['id']: raise ValueError('Approval mismatch')
    self._validate_tuple(approval['tuple']);clock(approval['approved_at'])
    retained=self._record(db,approval['tuple']['record_id'],approval['tuple']['record_version'])
    if preview_tuple(retained,approval['tuple']['destination'])!=approval['tuple']:raise ValueError('Approval revision mismatch')
   for jid,raw,artifact in db.execute('SELECT id,payload,artifact FROM jobs'):
    job=json.loads(raw);self._validate_job(job)
    if job['id']!=jid: raise ValueError('Job mismatch')
    if artifact is not None and (job['kind']!='export' or job['state']!='complete' or len(artifact)>MAX_ARTIFACT or hashlib.sha256(artifact).hexdigest()!=job['artifact_sha256']): raise ValueError('Artifact mismatch')
    if job['kind']=='export' and job['state']=='complete' and artifact is None: raise ValueError('Missing artifact')
   for op,payload_hash,raw in db.execute('SELECT id,payload_hash,receipt FROM operations'):
    receipt=json.loads(raw);self._receipt_valid(receipt)
    if receipt['operation_id']!=op or receipt['payload_hash']!=payload_hash: raise ValueError('Receipt mismatch')
    self._record(db,receipt['record_id'],receipt['record_version'])
    if receipt['approval_id'] is not None:
     found=db.execute('SELECT payload FROM approvals WHERE id=?',(receipt['approval_id'],)).fetchone()
     if found is None:raise ValueError('Missing retained approval result')
     target=json.loads(found[0])['tuple']
    elif receipt['job_id'] is not None:target=self._job(db,receipt['job_id'])['tuple']
    else:target={'record_id':receipt['record_id'],'record_version':receipt['record_version']}
    if target['record_id']!=receipt['record_id'] or target['record_version']!=receipt['record_version']:raise ValueError('Retained result identity mismatch')
  except (ValueError,TypeError,KeyError,OverflowError,AttributeError): raise Unavailable('Stored content data unavailable; original bytes are preserved') from None
 def _validate_tuple(self,value):
  exact(value,'record_id record_version text_revision graphic_revision composition_revision asset_id asset_sha256 destination source_refs_sha256'+(' scene_sha256' if 'scene_sha256' in value else ''));ident(value['record_id'])
  if not isinstance(value['source_refs_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',value['source_refs_sha256']):raise ValueError('Invalid source hash')
  if 'scene_sha256' in value and (not isinstance(value['scene_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',value['scene_sha256'])):raise ValueError('Invalid scene snapshot')
  for key in ('record_version','text_revision','graphic_revision','composition_revision'): integer(value[key])
  if value['asset_id']!=ASSET_ID or value['asset_sha256']!=ASSET_SHA or value['destination'] not in DESTINATIONS: raise ValueError('Invalid approved tuple')
 def _validate_job(self,job):
  exact(job,'id version kind state tuple approval_id artifact_job_id retry_of simulate_failure created_at finished_at artifact_sha256 result')
  ident(job['id']);integer(job['version']);self._validate_tuple(job['tuple']);ident(job['approval_id'])
  if job['kind'] not in {'export','mock_publish'} or job['state'] not in {'intent','complete','failed'} or type(job['simulate_failure']) is not bool: raise ValueError('Invalid job')
  for key in ('artifact_job_id','retry_of'):
   if job[key] is not None: ident(job[key])
  clock(job['created_at']);result=job['result']
  if not isinstance(result,dict) or result.get('external_write') is not False:raise ValueError('Invalid local job result')
  prefix='LOCAL EXPORT' if job['kind']=='export' else 'MOCK PUBLICATION'
  if job['state']=='intent':
   if result!={'label':prefix+' INTENT','external_write':False} or job['finished_at'] is not None or job['artifact_sha256'] is not None:raise ValueError('Invalid intent')
  else:
   clock(job['finished_at'])
   if job['state']=='failed':
    exact(result,'label reason external_write')
    if result['label']!=prefix+' FAILED' or result['reason'] not in {'simulated_mock_failure','revision_or_asset_unavailable'} or job['artifact_sha256'] is not None:raise ValueError('Invalid failed result')
   else:
    if not isinstance(job['artifact_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',job['artifact_sha256']):raise ValueError('Invalid completed hash')
    if job['kind']=='export':
     exact(result,'label external_write bytes mime download_proven');integer(result['bytes'],1,MAX_ARTIFACT)
     if result['label']!='LOCAL EXPORT READY' or result['mime']!='text/html' or result['download_proven'] is not False:raise ValueError('Invalid export result')
    elif result!={'label':'MOCK PUBLICATION SUCCEEDED','mock_publication_id':'mock-'+job['id'],'external_write':False}:raise ValueError('Invalid MOCK result')
 def _receipt_valid(self,r):
  exact(r,'schema operation_id payload_hash record_id record_version approval_id job_id')
  if r['schema']!='biggy.content.receipt.v1' or str(uuid.UUID(r['operation_id']))!=r['operation_id'] or not re.fullmatch('[a-f0-9]{64}',r['payload_hash']): raise ValueError('Invalid operation receipt')
  ident(r['record_id']);integer(r['record_version'])
  if r['approval_id'] is not None and r['job_id'] is not None:raise ValueError('Ambiguous operation result')
  for key in ('approval_id','job_id'):
   if r[key] is not None:ident(r[key])
 def _connect(self,readonly=False):
  db=sqlite3.connect('file:'+quote(str(self.path))+'?mode=ro',uri=True,timeout=10) if readonly else sqlite3.connect(self.path,timeout=10)
  db.execute('PRAGMA trusted_schema=OFF')
  if readonly: db.execute('PRAGMA query_only=ON')
  return db
 def _read(self):
  self._safe()
  if not self.path.exists(): return None
  info=self.path.stat();db=self._connect(True)
  try:
   db.execute('BEGIN');self._schema(db)
   current=self.path.stat()
   if (current.st_dev,current.st_ino)!=(info.st_dev,info.st_ino): raise Unavailable('Content store changed identity')
   return db
  except Exception: db.close();raise
 def current_source(self):
  if self.inspect_source is not None:
   observation=self.inspect_source()
  else:
   from api.profiles import get_hermes_home_for_profile
   from api.briefing_sources import Sources
   if self.home.resolve()!=get_hermes_home_for_profile('biggy').resolve():raise Unavailable('Synthetic source belongs to the qualified Biggy profile')
   packet=Sources(self.home).source('biggy_note')
   row=next((r for r in packet['rows'] if r['id']==NOTE_ID and r['account_id']==self.binding_id),None)
   if packet['state']!='ready' or row is None:raise Unavailable('Synthetic source is unavailable')
   observation={'reference':{k:row[k] for k in ('namespace','account_id','id','observed_revision')},'source_time':row['source_time'],'observed_at':packet['checked_at'],'qualification':'verified_current','historical_evidence':dict(HISTORICAL_EVIDENCE)}
  source_refs([observation])
  if observation['reference']['account_id']!=self.binding_id:raise Unavailable('Synthetic source profile unqualified')
  return observation
 def _qualify_source(self,ref):
  source_reference(ref);current=self.resolve_source(ref) if self.resolve_source is not None else self.current_source();source_refs([current])
  if current['reference']['account_id']!=self.binding_id:raise Unavailable('Source profile unqualified')
  if current['reference']!=ref:raise Conflict('Source revision changed. Review it and explicitly adopt its current revision')
  return current
 def _source_status(self,row):
  try:
   current=self.resolve_source(row['source_refs'][0]['reference']) if self.resolve_source is not None else self.current_source();return {'state':'matches' if current['reference']==row['source_refs'][0]['reference'] else 'changed','current':current,'checked_at':stamp()}
  except Conflict:return {'state':'changed','current':None,'checked_at':stamp()}
  except (Unavailable,OSError,ValueError,sqlite3.Error):return {'state':'unavailable','current':None,'checked_at':stamp()}
 def meta(self): return {'schema':'biggy.content.meta.v1','binding_id':self.binding_id,'profile':self.home.name,'asset':{'id':ASSET_ID,'sha256':ASSET_SHA,'label':'Approved historical Daily Bones reference'},'sample_only':self.draft_kind is None,'destinations':sorted(DESTINATIONS),'synthetic_source_id':NOTE_ID,'source_selection':'saved_biggy_notes' if self.draft_kind is not None else 'legacy_synthetic'}
 def snapshot(self):
  with self._lock():
   db=self._read()
   if db is None: return {'schema':'biggy.content.snapshot.v1','binding_id':self.binding_id,'initialized':False,'records':[],'revisions':[],'approvals':[],'jobs':[]}
   with closing(db):
    return {'schema':'biggy.content.snapshot.v1','binding_id':self.binding_id,'initialized':True,'records':[dict(json.loads(r[0]),source_status=self._source_status(json.loads(r[0]))) for r in db.execute('SELECT payload FROM records')],
      'revisions':[{'id':r[0],'version':r[1]} for r in db.execute('SELECT id,version FROM revisions ORDER BY version DESC')],
      'approvals':[json.loads(r[0]) for r in db.execute('SELECT payload FROM approvals')],'jobs':[json.loads(r[0]) for r in db.execute('SELECT payload FROM jobs')]}
 def _record(self,db,rid,version=None):
  ident(rid)
  row=db.execute('SELECT payload FROM records WHERE id=?',(rid,)).fetchone() if version is None else db.execute('SELECT payload FROM revisions WHERE id=? AND version=?',(rid,integer(version))).fetchone()
  if row is None: raise ValueError('Content record not found')
  return validate_record(json.loads(row[0]))
 def _job(self,db,jid):
  row=db.execute('SELECT payload FROM jobs WHERE id=?',(ident(jid),)).fetchone()
  if row is None: raise ValueError('Content job not found')
  job=json.loads(row[0]);self._validate_job(job);return job
 def _approved(self,db,row,destination,aid):
  self._qualify_source(row['source_refs'][0]['reference'])
  expected=preview_tuple(row,destination);found=db.execute('SELECT payload FROM approvals WHERE id=?',(ident(aid),)).fetchone()
  if not found or json.loads(found[0])['tuple']!=expected: raise Conflict('Approval does not cover this exact current revision and destination')
  return expected
 def _new_db(self):
  intent=self.path.with_suffix('.init.json');fd=os.open(intent,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
  try: os.write(fd,canonical({'schema':'biggy.content.init-intent.v1','at':stamp()}));os.fsync(fd)
  finally: os.close(fd)
  fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.fsync(fd);os.close(fd)
  directory=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY)
  try:os.fsync(directory)
  finally:os.close(directory)
 def _ddl(self,db):
  db.execute('CREATE TABLE records(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
  db.execute('CREATE TABLE revisions(id TEXT NOT NULL,version INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(id,version))')
  db.execute('CREATE TABLE approvals(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
  db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,payload TEXT NOT NULL,artifact BLOB)')
  db.execute('CREATE TABLE operations(id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,receipt TEXT NOT NULL)')
  db.execute('PRAGMA application_id='+str(APP_ID));db.execute('PRAGMA user_version=1')
 def _capacity(self,db):
  self._schema(db)
  if db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]>MAX_DB: raise Unavailable('Content storage capacity reached; nothing was saved')
 def _validate_request(self,request):
  if not isinstance(request,dict) or len(canonical(request))>MAX_REQUEST: raise ValueError('Invalid request size')
  fields={'seed':'source_ref','create':'source_ref headline body','adopt_source':'id version source_ref','update_text':'id version values','update_graphic':'id version values','update_composition':'id version values','approve':'id version destination confirmed','export':'id version destination approval_id','mock_publish':'id version destination approval_id artifact_job_id simulate_failure','retry_job':'job_id job_version','resume_job':'job_id job_version'}
  action=request.get('action')
  if action not in fields: raise ValueError('Unsupported content action')
  exact(request,'operation_id binding_id action '+fields[action]);op=request['operation_id']
  if not isinstance(op,str) or str(uuid.UUID(op))!=op: raise ValueError('Canonical operation UUID required')
  if request['binding_id']!=self.binding_id: raise Conflict('The active profile changed; your draft is retained')
  if 'source_ref' in request:source_reference(request['source_ref'])
  if 'id' in request: ident(request['id']);integer(request['version'])
  if action=='create':text_values({'headline':request['headline'],'body':request['body']})
  if action.startswith('update_'):{'update_text':text_values,'update_graphic':graphic_values,'update_composition':composition_values}[action](request['values'])
  if 'destination' in request and request['destination'] not in DESTINATIONS: raise ValueError('Unsupported destination')
  if action=='approve' and request['confirmed'] is not True: raise ValueError('Explicit approval required')
  if action in {'export','mock_publish'}: ident(request['approval_id'])
  if action=='mock_publish':
   ident(request['artifact_job_id'])
   if type(request['simulate_failure']) is not bool or request['destination']=='local-export': raise ValueError('Mock destination required')
  if action in {'retry_job','resume_job'}: ident(request['job_id']);integer(request['job_version'])
  return action
 def act(self,request):
  if self.mutations_enabled is not True:raise Unavailable('Content writes are disabled; retained records and downloads remain readable')
  action=self._validate_request(request);operation=request['operation_id'];payload_hash=digest(request);run=None
  with self._lock(True):
   self._safe();new=not self.path.exists()
   if new and action not in {'seed','create'}: raise Conflict('Create the explicitly synthetic sample first')
   if new:
    self._qualify_source(request['source_ref'])
    if action=='seed' or self.draft_kind is None:
     png=self.read_asset()
     if len(png)>MAX_ASSET or hashlib.sha256(png).hexdigest()!=ASSET_SHA:raise Unavailable('Approved reference bytes changed')
    self._new_db()
   info=self.path.stat()
   with closing(self._connect()) as db:
    with db:
     db.execute('BEGIN IMMEDIATE')
     if new: self._ddl(db)
     self._schema(db)
     if (self.path.stat().st_dev,self.path.stat().st_ino)!=(info.st_dev,info.st_ino): raise Unavailable('Content store identity changed')
     prior=db.execute('SELECT payload_hash,receipt FROM operations WHERE id=?',(operation,)).fetchone()
     if prior:
      if prior[0]!=payload_hash: raise Conflict('Operation UUID already has different content')
      return json.loads(prior[1])
     receipt={'schema':'biggy.content.receipt.v1','operation_id':operation,'payload_hash':payload_hash,'record_id':None,'record_version':None,'approval_id':None,'job_id':None}
     if action in {'seed','create'}:
      existing=db.execute('SELECT payload FROM records LIMIT 1').fetchone()
      if existing and action=='seed': raise Conflict('Synthetic sample already exists; reload it')
      observation=self._qualify_source(request['source_ref'])
      if action=='seed' or self.draft_kind is None:
       png=self.read_asset()
       if len(png)>MAX_ASSET or hashlib.sha256(png).hexdigest()!=ASSET_SHA: raise Unavailable('Approved reference bytes changed')
      rid=uuid.uuid4().hex;now=stamp();row={'id':rid,'version':1,'text':{'revision':1,'headline':'Daily Bones layout study — SYNTHETIC','body':'Synthetic review draft for the content toolbox. This is not the original owner post. The approved image is historical reference material; its labels do not report current service status.'},'graphic':{'revision':1,'asset_id':ASSET_ID,'asset_sha256':ASSET_SHA,'fit':'contain','zoom':100,'align':'center','background':'#14212b'},'composition':{'revision':1,'layout':'stacked','font_size':22,'text_color':'#edf3f8'},'created_at':now,'updated_at':now,'provenance':{'kind':'synthetic_poc','asset_use':'approved_historical_reference','sample_only':True},'source_refs':[observation]}
      if action=='create':
       row['text'].update(headline=request['headline'],body=request['body'])
       if self.draft_kind is not None:
        if self.draft_kind not in {'owner_draft','pa_proposal'}:raise ValueError('Invalid trusted draft provenance')
        row['provenance']={'kind':self.draft_kind,'asset_use':'versioned_local_library','sample_only':False,'actor':label(self.actor,160)}
      self._save_record(db,row);receipt.update(record_id=rid,record_version=1)
     elif action.startswith('update_'):
      row=self._record(db,request['id'])
      if row['version']!=request['version']: raise Conflict('This content changed on another screen. Your draft is retained')
      part=action.removeprefix('update_');row[part].update(request['values']);row[part]['revision']+=1;row['version']+=1;row['updated_at']=stamp();self._save_record(db,row);receipt.update(record_id=row['id'],record_version=row['version'])
     elif action=='adopt_source':
      row=self._record(db,request['id'])
      if row['version']!=request['version']:raise Conflict('Content changed before source adoption')
      observation=self._qualify_source(request['source_ref'])
      if observation['reference']==row['source_refs'][0]['reference']:raise Conflict('This source revision is already retained')
      row['source_refs']=[observation];row['version']+=1;row['composition']['revision']+=1;row['updated_at']=stamp();self._save_record(db,row);receipt.update(record_id=row['id'],record_version=row['version'])
     elif action=='approve':
      row=self._record(db,request['id'])
      if row['version']!=request['version']: raise Conflict('Preview revision changed before approval')
      self._qualify_source(row['source_refs'][0]['reference'])
      if row['provenance']['sample_only']:
       png=self.read_asset()
       if len(png)>MAX_ASSET or hashlib.sha256(png).hexdigest()!=ASSET_SHA:raise Unavailable('Approved reference bytes changed')
      elif 'scene_sha256' not in row['composition']:raise Conflict('Prepare and preview a saved graphic before approval')
      aid=uuid.uuid4().hex;approval={'id':aid,'tuple':preview_tuple(row,request['destination']),'approved_at':stamp()};db.execute('INSERT INTO approvals VALUES (?,?)',(aid,canonical(approval).decode()));receipt.update(record_id=row['id'],record_version=row['version'],approval_id=aid)
     elif action in {'export','mock_publish'}:
      row=self._record(db,request['id'])
      if not row['provenance']['sample_only']:raise Conflict('Use the versioned local-library export for this content package')
      if row['version']!=request['version']: raise Conflict('Preview revision changed before job submission')
      tuple_=self._approved(db,row,request['destination'],request['approval_id']);job=self._new_job(db,action,tuple_,request['approval_id'],request.get('artifact_job_id'),request.get('simulate_failure',False),None);run=job['id'];receipt.update(record_id=row['id'],record_version=row['version'],job_id=run)
     else:
      old=self._job(db,request['job_id'])
      if old['version']!=request['job_version']: raise Conflict('Job status changed; check its retained result')
      row=self._record(db,old['tuple']['record_id']);self._approved(db,row,old['tuple']['destination'],old['approval_id'])
      if action=='retry_job':
       if old['state']!='failed' or old['kind']!='mock_publish': raise ValueError('Only a failed MOCK publication can start an explicit linked retry')
       job=self._new_job(db,'mock_publish',old['tuple'],old['approval_id'],old['artifact_job_id'],False,old['id']);run=job['id']
      else:
       if old['state']!='intent': raise ValueError('Only an interrupted intent can be reconciled')
       run=old['id']
      receipt.update(record_id=row['id'],record_version=row['version'],job_id=run)
     db.execute('INSERT INTO operations VALUES (?,?,?)',(operation,payload_hash,canonical(receipt).decode()));self._capacity(db)
    # Intent commits before execution; exact operation replay never executes again.
    if run:
     if self.after_intent: self.after_intent(run)
     self._execute(db,run)
    return receipt
 def _save_record(self,db,row):
  validate_record(row);db.execute('INSERT OR REPLACE INTO records VALUES (?,?)',(row['id'],canonical(row).decode()));db.execute('INSERT INTO revisions VALUES (?,?,?)',(row['id'],row['version'],canonical(row).decode()))
 def _new_job(self,db,kind,tuple_,aid,artifact_job_id,fail,retry_of):
  if db.execute('SELECT count(*) FROM jobs').fetchone()[0]>=8: raise Unavailable('POC job capacity reached; retained results are preserved')
  if kind=='mock_publish':
   artifact=self._job(db,artifact_job_id)
   if artifact['kind']!='export' or artifact['state']!='complete' or artifact['tuple']!=tuple_: raise Conflict('MOCK publication requires an exact completed artifact for this revision/destination')
  job={'id':uuid.uuid4().hex,'version':1,'kind':kind,'state':'intent','tuple':tuple_,'approval_id':aid,'artifact_job_id':artifact_job_id,'retry_of':retry_of,'simulate_failure':fail,'created_at':stamp(),'finished_at':None,'artifact_sha256':None,'result':{'label':'LOCAL EXPORT INTENT' if kind=='export' else 'MOCK PUBLICATION INTENT','external_write':False}}
  db.execute('INSERT INTO jobs VALUES (?,?,NULL)',(job['id'],canonical(job).decode()));return job
 def _execute(self,db,jid):
  job=self._job(db,jid);artifact=None
  try:
   row=self._record(db,job['tuple']['record_id']);self._approved(db,row,job['tuple']['destination'],job['approval_id'])
   if preview_tuple(row,job['tuple']['destination'])!=job['tuple']: raise Conflict('Approval invalidated by a newer revision')
   if job['kind']=='export':
    artifact=render_artifact(row,job['tuple']['destination'],self.read_asset());job['artifact_sha256']=hashlib.sha256(artifact).hexdigest();result={'label':'LOCAL EXPORT READY','external_write':False,'bytes':len(artifact),'mime':'text/html','download_proven':False}
   elif job['simulate_failure']: raise RuntimeError('MOCK simulated failure')
   else:
    source=self._job(db,job['artifact_job_id']);job['artifact_sha256']=source['artifact_sha256'];result={'label':'MOCK PUBLICATION SUCCEEDED','mock_publication_id':'mock-'+job['id'],'external_write':False}
   job.update(state='complete',result=result)
  except Exception as exc:
   job.update(state='failed',result={'label':'MOCK PUBLICATION FAILED' if job['kind']=='mock_publish' else 'LOCAL EXPORT FAILED','reason':'simulated_mock_failure' if job['kind']=='mock_publish' and job['simulate_failure'] else 'revision_or_asset_unavailable','external_write':False});artifact=None;job['artifact_sha256']=None
  job.update(version=job['version']+1,finished_at=stamp())
  with db:
   db.execute('BEGIN IMMEDIATE');db.execute('UPDATE jobs SET payload=?,artifact=? WHERE id=?',(canonical(job).decode(),artifact,jid));self._capacity(db)
 def artifact(self,jid,rid,version):
  with self._lock():
   db=self._read()
   if db is None: raise ValueError('Artifact not found')
   with closing(db):
    job=self._job(db,jid)
    if job['kind']!='export' or job['state']!='complete' or job['tuple']['record_id']!=ident(rid) or job['tuple']['record_version']!=integer(version): raise ValueError('Exact authorized artifact not found')
    raw=db.execute('SELECT artifact FROM jobs WHERE id=?',(jid,)).fetchone()[0]
    return bytes(raw),job
 def receipt(self,op,payload_hash):
  if not isinstance(op,str) or str(uuid.UUID(op))!=op or not re.fullmatch('[a-f0-9]{64}',payload_hash or ''): raise ValueError('Exact operation identity required')
  with self._lock():
   db=self._read()
   if db is None: return None
   with closing(db):
    row=db.execute('SELECT payload_hash,receipt FROM operations WHERE id=?',(op,)).fetchone()
    if row is None:return None
    if row[0]!=payload_hash:raise Conflict('Operation content does not match')
    return json.loads(row[1])

def captured():
 from api.content_runtime import captured_adapter
 return captured_adapter(mode='owner',actor='authenticated_owner').store.content

def _bytes(handler,raw,mime,filename=None):
 handler.send_response(200);handler.send_header('Content-Type',mime);handler.send_header('Content-Length',str(len(raw)));handler.send_header('Cache-Control','no-store');handler.send_header('X-Content-Type-Options','nosniff')
 handler.send_header('Content-Security-Policy',"default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox")
 if filename:handler.send_header('Content-Disposition','attachment; filename="'+filename+'"')
 handler.end_headers();handler.wfile.write(raw);return True

def view(handler,store):
 from api.auth import csrf_token_for_session,is_auth_enabled,parse_cookie,verify_session
 token=''
 if is_auth_enabled():
  from api.local_trust import anonymous_local_browser_allowed
  cookie=parse_cookie(handler) or getattr(handler,'_trusted_auth_session_cookie_value',None)
  if cookie and verify_session(cookie):
   token=csrf_token_for_session(cookie) or ''
   if not token:raise Unavailable('Authenticated content token is unavailable')
  elif not anonymous_local_browser_allowed(handler):
   raise Unavailable('Authenticated content view is unavailable')
  # Existing trusted-local/qualified Serve admission uses the same blank-token
  # policy as the GUI shell. Outer POST Origin/CSRF checks remain authoritative.
 path=Path(__file__).resolve().parents[1]/'static/content-poc.html'
 from api.pa_planner_passive_cache import _safe_path
 _safe_path(path);info=path.lstat()
 if not stat.S_ISREG(info.st_mode) or info.st_size>65536:raise Unavailable('Content view is unavailable')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,'r') as handle:template=handle.read(65537)
 if len(template.encode())>65536:raise Unavailable('Content view is unavailable')
 for key,value in {'@@CSRF@@':token,'@@BINDING@@':store.binding_id,'@@PROFILE@@':store.home.name}.items():template=template.replace(key,html.escape(value,quote=True))
 raw=template.encode();handler.send_response(200)
 handler._skip_default_csp_report_only_once=True
 for name,value in [('Content-Type','text/html; charset=utf-8'),('Content-Length',str(len(raw))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('X-Frame-Options','SAMEORIGIN'),('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")]:handler.send_header(name,value)
 handler.end_headers();handler.wfile.write(raw);return True

def handle(handler,parsed,*,post=False):
 """Caller must be existing same-origin auth/CSRF/Origin dispatch; no new transport."""
 from api.helpers import j
 try:
  store=captured();query=parse_qs(parsed.query or '',keep_blank_values=True)
  if any(len(values)!=1 or not values[0] for values in query.values()):raise ValueError('Invalid query')
  if post:
   if parsed.path!='/api/biggy/pa/content' or query:raise ValueError('Invalid content action path')
   if (handler.headers.get('Content-Type') or '').split(';')[0].lower()!='application/json':raise ValueError('JSON required')
   size=int(handler.headers.get('Content-Length','0'))
   if not 0<size<=MAX_REQUEST:raise ValueError('Invalid content request size')
   request=json.loads(handler.rfile.read(size))
   if not isinstance(request,dict) or request.get('binding_id')!=store.binding_id:raise Conflict('The active profile changed; your draft is retained')
   return j(handler,{**store.act(request),'binding_id':store.binding_id})
  if parsed.path=='/api/biggy/pa/content/view':
   if query:raise ValueError('Unsupported view query')
   return view(handler,store)
  if parsed.path=='/api/biggy/pa/content' and query=={'meta':['1']}:return j(handler,store.meta())
  expected=query.pop('binding_id',[None])[0]
  if expected!=store.binding_id:raise Conflict('The active profile changed; your draft is retained')
  if parsed.path=='/api/biggy/pa/content/source':
   if query:raise ValueError('Unsupported source query')
   return j(handler,{'binding_id':store.binding_id,'source':store.current_source()})
  if parsed.path=='/api/biggy/pa/content/asset':
   if query!={'id':[ASSET_ID]}:raise ValueError('Approved asset identity required')
   return _bytes(handler,store.read_asset(),'image/png')
  if parsed.path=='/api/biggy/pa/content/artifact':
   if set(query)!={'job_id','record_id','version'}:raise ValueError('Exact artifact identity required')
   raw,job=store.artifact(query['job_id'][0],query['record_id'][0],int(query['version'][0]));return _bytes(handler,raw,'text/html; charset=utf-8','synthetic-content-'+job['id']+'.html')
  if parsed.path!='/api/biggy/pa/content':raise ValueError('Unknown content path')
  if set(query)=={'operation_id','payload_hash'}:return j(handler,{'binding_id':store.binding_id,'receipt':store.receipt(query['operation_id'][0],query['payload_hash'][0])})
  if query:raise ValueError('Unsupported query')
  return j(handler,store.snapshot())
 except Conflict as exc:return j(handler,{'error':str(exc)},status=409)
 except (Unavailable,OSError,sqlite3.Error):return j(handler,{'error':'Content storage or approved asset unavailable. Retained drafts and job identities are preserved.'},status=503)
 except (ValueError,TypeError,KeyError,OverflowError):return j(handler,{'error':'Invalid content request'},status=400)
