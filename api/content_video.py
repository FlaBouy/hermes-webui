"""Owner-local, chunked presentation intake. No provider upload or Post capability."""
import base64,fcntl,hashlib,json,os,re,shutil,stat,tempfile,uuid
from pathlib import Path
from api import content_poc as core
from api.content_publication import Publication
CHUNK=1024*1024
MAX_BYTES=2*1024*1024*1024
FORMATS={'.mp4':'video/mp4','.mov':'video/quicktime','.webm':'video/webm'}
KIND='content_video_intake'

def identity(value):
 if not isinstance(value,str) or str(uuid.UUID(value))!=value:raise ValueError('Canonical video identity required')
 return value

def fields(value):
 core.exact(value,'title body target')
 if not isinstance(value['title'],str) or not 1<=len(value['title'])<=160 or not value['title'].strip():raise ValueError('Presentation title required, up to160 characters')
 if not isinstance(value['body'],str) or not 1<=len(value['body'])<=10000 or not value['body'].strip():raise ValueError('Presentation text required, up to10000 characters')
 if value['target']!=Publication.TARGET:raise core.Conflict('Video destination/account/category is not supported')
 return value

class VideoIntake:
 def __init__(self,store):
  from api.content_bones_export import DIRECTORY
  self.store=store;self.root=store.path.parent/'videos';self.binding=store.content.binding_id;self.export_directory=getattr(store,'video_export_directory',DIRECTORY)
 def directory(self,upload,create=False):
  identity(upload);path=self.root/upload
  from api.pa_planner_passive_cache import _safe_path
  _safe_path(path)
  if create:path.mkdir(parents=True,mode=0o700,exist_ok=True);self.root.chmod(0o700)
  for p in [self.root,path]:
   if p.is_symlink() or not p.is_dir() or p.stat().st_uid!=os.getuid() or stat.S_IMODE(p.stat().st_mode)!=0o700:raise core.Unavailable('Owned video storage unavailable')
  return path
 def load(self,db,upload):
  identity(upload);row=db.execute('select payload from jobs where id=?',(upload,)).fetchone()
  if not row:raise core.Conflict('Video intake not found')
  value=json.loads(row[0])
  if value.get('kind')!=KIND or value.get('binding_id')!=self.binding:raise core.Conflict('Video belongs to another workspace')
  return value
 def save(self,db,value):db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),value['id']))
 def public(self,v):
  return {k:v.get(k) for k in ['id','binding_id','filename','mime','expected_bytes','received_bytes','state','sha256','version','approvals','error','daily_bones_export','approval_invalidated']} | {'local_only':True,'external_write':False,'publishing_available':False,'preview_url':'/api/biggy/shared/content/video?upload_id='+v['id']+'&binding_id='+self.binding if v.get('sha256') else None}
 def status(self,upload):
  with self.store.db() as db:
   identity(upload)
   if not db.execute('select 1 from jobs where id=?',(upload,)).fetchone():return {'id':upload,'binding_id':self.binding,'state':'not_found','external_write':False}
   return self.public(self.load(db,upload))
 def start(self,v):
  core.exact(v,'upload_id filename size mime');identity(v['upload_id']);core.integer(v['size'],1,MAX_BYTES)
  name=v['filename']
  if not isinstance(name,str) or not 1<=len(name)<=240 or any(ord(c)<32 or c in '/\\' for c in name) or Path(name).suffix.lower() not in FORMATS or FORMATS[Path(name).suffix.lower()]!=v['mime']:raise ValueError('Choose MP4, MOV or WebM with a matching video type')
  fingerprint=core.digest(v)
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');row=db.execute('select payload from jobs where id=?',(v['upload_id'],)).fetchone()
   if row:
    old=self.load(db,v['upload_id'])
    if old['start_hash']!=fingerprint:raise core.Conflict('Video identity already belongs to another file')
    return self.public(old)
   if shutil.disk_usage(self.store.path.parent).free<2*v['size']+100*1024*1024:raise core.Unavailable('Not enough local disk space to retain this presentation safely')
   self.directory(v['upload_id'],True)
   value={'id':v['upload_id'],'kind':KIND,'binding_id':self.binding,'filename':name,'mime':v['mime'],'expected_bytes':v['size'],'received_bytes':0,'state':'uploading','version':1,'start_hash':fingerprint,'chunks':[],'approvals':[]}
   db.execute('insert into jobs values(?,?,NULL)',(value['id'],core.canonical(value).decode()));return self.public(value)
 def chunk(self,v):
  core.exact(v,'upload_id index data_base64 sha256');core.integer(v['index'],0,MAX_BYTES//CHUNK)
  if not isinstance(v['data_base64'],str) or len(v['data_base64'])>4*((CHUNK+2)//3):raise ValueError('Video chunk too large')
  raw=base64.b64decode(v['data_base64'],validate=True)
  if not 0<len(raw)<=CHUNK:raise ValueError('Bounded nonempty video chunk required')
  digest=hashlib.sha256(raw).hexdigest()
  if v['sha256'] is not None and v['sha256']!=digest:raise core.Conflict('Video chunk hash mismatch')
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self.load(db,v['upload_id']);index=v['index']
   if value['state']!='uploading':raise core.Conflict('This upload is terminal; select a new video explicitly')
   if index<len(value['chunks']):
    if value['chunks'][index]!={'sha256':digest,'bytes':len(raw)}:raise core.Conflict('Existing chunk differs; preserved without overwrite')
    return self.public(value)
   if index!=len(value['chunks']) or value['received_bytes']+len(raw)>value['expected_bytes']:raise core.Conflict('Video chunk is out of order or exceeds the selected size')
   if value['received_bytes']+len(raw)<value['expected_bytes'] and len(raw)!=CHUNK:raise ValueError('Only the final video chunk may be short')
   if index==0:
    valid=raw.startswith(bytes.fromhex('1a45dfa3')) if value['mime']=='video/webm' else len(raw)>=12 and raw[4:8]==b'ftyp'
    if not valid:raise ValueError('Video container does not match the selected type; export MP4/MOV/WebM again')
   path=self.directory(value['id'])/('chunk-%06d'%index)
   if path.exists():
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise core.Conflict('Retained uncertain chunk differs; no overwrite')
   else:
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
   value['chunks'].append({'sha256':digest,'bytes':len(raw)});value['received_bytes']+=len(raw);self.save(db,value);return self.public(value)
 def cancel(self,upload):
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self.load(db,upload)
   if value['state'] not in {'uploading','cancelled'}:raise core.Conflict('Completed video is retained; cancel cannot discard it')
   value['state']='cancelled';self.save(db,value);return self.public(value)
 def finalize(self,upload):
  folder=self.directory(upload)
  fd=os.open(folder/'finalize.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
  try:
   try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:raise core.Conflict('Local finalization is already running; check its result without replay')
   with self.store.db() as db,db:
    db.execute('BEGIN IMMEDIATE');value=self.load(db,upload)
    if value['state'] in {'saved_local','accepted_local'}:return self.public(value)
    if value['state'] not in {'uploading','finalizing'} or value['received_bytes']!=value['expected_bytes']:raise core.Conflict('Video is incomplete or cancelled; no finalize')
    value['state']='finalizing';self.save(db,value)
   digest,final=self.assemble(value,folder)
   with self.store.db() as db,db:
    db.execute('BEGIN IMMEDIATE');current=self.load(db,upload)
    if current['state']!='finalizing' or current['chunks']!=value['chunks']:raise core.Conflict('Finalization state changed; retained data preserved')
    current.update(state='saved_local',sha256=digest,asset_mtime_ns=final.stat().st_mtime_ns);self.save(db,current);return self.public(current)
  finally:os.close(fd)
 def assemble(self,value,folder):
  tmp=folder/'assembled.tmp';final=folder/'asset'
  if tmp.is_symlink() or final.is_symlink():raise core.Unavailable('Unexpected video path; retained files preserved')
  digest=hashlib.sha256();size=0
  # A retained temporary assembly may be resumed only through explicit finalize;
  # chunk bytes and their hashes remain authoritative and are never refetched.
  fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'wb') as out:
   for i,row in enumerate(value['chunks']):
    p=folder/('chunk-%06d'%i)
    if p.is_symlink() or p.stat().st_uid!=os.getuid():raise core.Unavailable('Owned video chunk unavailable')
    raw=p.read_bytes()
    if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256']:raise core.Conflict('Retained video chunk changed')
    digest.update(raw);size+=len(raw);out.write(raw)
   out.flush();os.fsync(out.fileno())
  if size!=value['expected_bytes']:raise core.Conflict('Video length mismatch')
  sha=digest.hexdigest()
  if final.exists():
   h=hashlib.sha256()
   with final.open('rb') as f:
    for chunk in iter(lambda:f.read(CHUNK),b''):h.update(chunk)
   if h.hexdigest()!=sha:raise core.Conflict('Existing completed asset differs; preserve it')
   tmp.unlink()
  else:os.replace(tmp,final)
  return sha,final
 def asset(self,value):
  p=self.directory(value['id'])/'asset'
  info=p.lstat()
  if p.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size!=value['expected_bytes'] or info.st_mtime_ns!=value['asset_mtime_ns']:raise core.Conflict('Saved video changed; reselect rather than publish')
  return p
 def review(self,v):
  core.exact(v,'upload_id version fields');core.integer(v['version'],1,1000000);fields(v['fields'])
  with self.store.db() as db:value=self.load(db,v['upload_id'])
  if value['state'] not in {'saved_local','accepted_local'} or value['version']!=v['version']:raise core.Conflict('Saved video/version changed')
  self.asset(value);package={'binding_id':self.binding,'upload_id':value['id'],'version':value['version'],'asset_sha256':value['sha256'],'bytes':value['expected_bytes'],'mime':value['mime'],**v['fields']}
  return {'package':package,'review_hash':core.digest(package),'external_write':False,'publishing_available':False}
 def approve(self,v,operation):
  core.exact(v,'upload_id version fields review_hash confirmed');identity(operation)
  if v['confirmed'] is not True:raise core.Conflict('Explicit exact video/text review required')
  reviewed=self.review({k:v[k] for k in ['upload_id','version','fields']})
  if reviewed['review_hash']!=v['review_hash']:raise core.Conflict('Video, text or destination changed after review')
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self.load(db,v['upload_id'])
   if value['version']!=v['version']:raise core.Conflict('Video revision changed; review again')
   for (payload,) in db.execute('select payload from jobs'):
    row=json.loads(payload)
    if any(a.get('approval_id')==operation for a in row.get('approvals',[])):raise core.Conflict('Approval operation already retained; check its result without replay')
   from datetime import datetime,timezone
   approval={'approved_at':datetime.now(timezone.utc).isoformat(),'approval_id':operation,'review_hash':reviewed['review_hash'],'package':reviewed['package'],'scope':'local_video_and_text_only','external_write':False}
   value['approvals'].append(approval);value.update(state='accepted_local',version=value['version']+1,approval_invalidated=False);self.save(db,value)
  return self.folder_save({'upload_id':value['id'],'approval_id':operation})
 def folder_save(self,v):
  core.exact(v,'upload_id approval_id');identity(v['approval_id'])
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self.load(db,v['upload_id'])
   if value['state']!='accepted_local' or not value['approvals'] or value['approvals'][-1]['approval_id']!=v['approval_id']:raise core.Conflict('Current accepted video/text approval required for folder copy')
   approval=value['approvals'][-1];source=self.asset(value);value['daily_bones_export']={'state':'pending','approval_id':v['approval_id']};self.save(db,value)
  try:
   from api.content_video_export import save
   result=save(source,approval,value['mime'],self.export_directory)
  except (OSError,ValueError) as error:result={'state':'not_saved','approval_id':v['approval_id'],'reason':str(error)[:240]}
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');current=self.load(db,v['upload_id'])
   if current['approvals'][-1]['approval_id']==v['approval_id']:current['daily_bones_export']=result;self.save(db,current)
  return self.public(current)
 def invalidate(self,v):
  core.exact(v,'upload_id version');core.integer(v['version'],1,1000000)
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self.load(db,v['upload_id'])
   if value['version']!=v['version']:raise core.Conflict('Video revision changed; check saved state without replay')
   if value['state']=='accepted_local':
    value.update(state='saved_local',version=value['version']+1,approval_invalidated=True);self.save(db,value)
  return self.public(value)
 def dispatch(self,tool,v,operation):
  identity(operation)
  name=tool.removeprefix('content.video.')
  if name in {'publication_capabilities','publication_status','publish_preview','publish','publish_prepared','publication_reconcile','publication_stop','manual_report'}:
   from api.content_video_publication import VideoAPI
   return VideoAPI(self.store).dispatch(name,v,operation)
  if name=='capabilities':
   core.exact(v,'');return {'chunk_bytes':CHUNK,'max_bytes':MAX_BYTES,'formats':FORMATS,'provider_max_bytes':None,'provider_formats':None,'publishing_available':False,'local_only':True}
  if name=='destinations':
   core.exact(v,'');return {'destinations':[dict(row,video_intake_supported=row['id']==Publication.TARGET['destination'],video_publication_available=False,video_reason='Exact video controls and permission must be qualified separately.' if row['id']==Publication.TARGET['destination'] else 'Video publishing is not supported for this destination.') for row in Publication.catalog()]}
  if name=='invalidate':return self.invalidate(v)
  if name=='start':return self.start(v)
  if name=='chunk':return self.chunk(v)
  if name in {'status','cancel','finalize'}:
   core.exact(v,'upload_id');return getattr(self,name)(v['upload_id'])
  if name=='review':return self.review(v)
  if name=='folder_save':return self.folder_save(v)
  if name=='approve':return self.approve(v,operation)
  raise ValueError('Unsupported local video action; external publishing unavailable')
 def serve(self,handler,query):
  core.exact(query,'upload_id binding_id')
  if query['binding_id']!=self.binding:raise core.Conflict('Video workspace changed')
  with self.store.db() as db:value=self.load(db,query['upload_id'])
  if value['state'] not in {'saved_local','accepted_local'}:raise core.Conflict('Video is not ready for local preview')
  path=self.asset(value);size=value['expected_bytes'];start=0;end=size-1;status=200;header=handler.headers.get('Range')
  if header:
   match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
   if not match or not any(match.groups()):raise ValueError('Single video byte range required')
   first,last=match.groups()
   if first:start=int(first);end=min(int(last),end) if last else end
   else:start=max(0,size-int(last))
   if start> end or start>=size:handler.send_response(416);handler.send_header('Content-Range','bytes */'+str(size));handler.end_headers();return True
   status=206
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(fd,'rb') as f:
   pinned=os.fstat(f.fileno())
   if not stat.S_ISREG(pinned.st_mode) or pinned.st_size!=size or pinned.st_mtime_ns!=value['asset_mtime_ns']:raise core.Conflict('Video changed before preview; no bytes served')
   try:
    handler.send_response(status)
    for k,v in {'Content-Type':value['mime'],'Content-Length':str(end-start+1),'Accept-Ranges':'bytes','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Cross-Origin-Resource-Policy':'same-origin'}.items():handler.send_header(k,v)
    if status==206:handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
    handler.end_headers();f.seek(start);remaining=end-start+1
    while remaining:
     raw=f.read(min(CHUNK,remaining))
     if not raw:raise core.Unavailable('Video changed during preview')
     handler.wfile.write(raw);remaining-=len(raw)
   except (BrokenPipeError,ConnectionResetError):return True
  return True
