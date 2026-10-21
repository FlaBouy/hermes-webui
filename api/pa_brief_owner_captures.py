"""Owner-approved immutable browser-capture display supplement; never Core evidence.
Reads only the explicitly installed private release. No collection or persistence.
"""
import hashlib,json,os,stat
from pathlib import Path
SCHEMA='pa.brief.owner-browser-captures.v1'
RELEASE_SHA256='c8e66086efd1d563faacf2726bb10942ff1d38496284f7a13b84452e43e3a78d'
FILENAME='owner-browser-captures.json'
def read_owner_captures(config):
 if config.profile!='biggy':raise ValueError('owner capture profile mismatch')
 config.validate()
 directory=Path(config.state_root)/'daily-brief-owner-captures'
 # Do not initialize state on GET; every component is descriptor anchored.
 fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
 try:
  for part in directory.parts[1:]:
   nextfd=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=nextfd
  mode=os.fstat(fd)
  if mode.st_uid!=os.getuid() or mode.st_mode&0o077:raise ValueError('private capture directory required')
  filefd=os.open(FILENAME,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
  try:
   info=os.fstat(filefd)
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or not 0<info.st_size<=32768:raise ValueError('private bounded capture file required')
   with os.fdopen(filefd,'rb',closefd=False) as stream:raw=stream.read(32769)
  finally:os.close(filefd)
 finally:os.close(fd)
 if hashlib.sha256(raw).hexdigest()!=RELEASE_SHA256:raise ValueError('owner capture release hash mismatch')
 result=json.loads(raw)
 if result.get('schema')!=SCHEMA or result.get('profile')!='biggy' or result.get('authority')!='owner-approved-capture-display-only-not-Core-receipt':raise ValueError('capture display authority mismatch')
 from api.pa_brief_hal_display import read_hal_display
 result['hal_display']=read_hal_display()
 return result
