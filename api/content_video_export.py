"""Bounded, verified copy to the existing owner Daily Bones directory. No mounts."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import errno,hashlib,json,os,re,stat,uuid
from api.content_bones_export import DIRECTORY
BLOCK=1024*1024

def file_hash(path):
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW);digest=hashlib.sha256();size=0
 with os.fdopen(fd,'rb') as f:
  if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise ValueError('Expected regular video file')
  for chunk in iter(lambda:f.read(BLOCK),b''):digest.update(chunk);size+=len(chunk)
 return digest.hexdigest(),size

def save(source,approval,mime,folder):
 folder=Path(folder)
 if not folder.is_dir():raise ValueError('Daily Bones destination is unavailable; no mount or folder was created')
 package=approval['package'];digest=package['asset_sha256'];expected=package['bytes']
 if file_hash(source)!=(digest,expected):raise ValueError('Accepted video source changed; no folder copy')
 day=datetime.fromisoformat(approval['approved_at']).astimezone(ZoneInfo('America/Chicago')).date().isoformat();title=re.sub(r'[^\w .-]+','',package['title']).strip(' .')[:90] or 'Presentation'
 ext={'video/mp4':'.mp4','video/quicktime':'.mov','video/webm':'.webm'}[mime];target=folder/(day+' - '+title+' - '+digest[:12]+ext);duplicate=target.exists()
 if not duplicate:
  temp=folder/('.video-'+str(uuid.uuid4())+'.partial');fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  try:
   with os.fdopen(fd,'wb') as out,os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
    for chunk in iter(lambda:f.read(BLOCK),b''):out.write(chunk)
    out.flush();os.fsync(out.fileno())
   if file_hash(temp)!=(digest,expected):raise ValueError('Video copy changed during transfer')
   try:os.link(temp,target)
   except FileExistsError:duplicate=True
   except OSError as error:
    if error.errno not in {errno.EPERM,errno.EOPNOTSUPP,errno.ENOTSUP}:raise
    try:outfd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:duplicate=True
    else:
     with os.fdopen(outfd,'wb') as out,temp.open('rb') as f:
      for chunk in iter(lambda:f.read(BLOCK),b''):out.write(chunk)
      out.flush();os.fsync(out.fileno())
  finally:temp.unlink(missing_ok=True)
 if file_hash(target)!=(digest,expected):raise ValueError('Daily Bones filename has different bytes; no file overwritten')
 meta=target.with_name(target.name+'.'+approval['review_hash'][:12]+'.approved.json');raw=json.dumps(approval,ensure_ascii=False,sort_keys=True,indent=2).encode()
 try:fd=os.open(meta,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 except FileExistsError:
  fd=os.open(meta,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(fd,'rb') as f:
   if f.read(len(raw)+1)!=raw:raise ValueError('Existing video metadata differs; preserved')
 else:
  with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 return {'state':'saved','path':str(target),'metadata_path':str(meta),'sha256':digest,'bytes':expected,'duplicate':duplicate,'approval_id':approval['approval_id']}
