"""Verified idempotent save of an accepted Bones PNG to the existing owner folder."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,io,os,re,stat,uuid,errno
from PIL import Image
DIRECTORY=Path('/Users/rick/Mounts/Z/DATA/Build Docs/DOT/Daily Bones')
def save_png(raw,*,headline,created_at,job_id,record_id,record_version,directory=None):
    folder=Path(directory) if directory is not None else DIRECTORY
    if not folder.is_dir():raise ValueError('Daily Bones destination folder is unavailable; accepted export is retained, folder save not confirmed')
    with Image.open(io.BytesIO(raw))as image:
        if image.format!='PNG':raise ValueError('Daily Bones export must be PNG')
        image.verify()
    digest=hashlib.sha256(raw).hexdigest()
    day=datetime.fromisoformat(created_at).astimezone(ZoneInfo('America/Chicago')).date().isoformat()
    title=re.sub(r'[^\w .-]+','',headline).strip(' .')[:90] or 'Daily Bones'
    target=folder/(day+' - '+title+' - '+digest[:12]+'.png')
    def verify():
        fd=os.open(target,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError('Daily Bones destination is not a regular file')
            with os.fdopen(fd,'rb',closefd=False)as handle:stored=handle.read(len(raw)+1)
        finally:os.close(fd)
        if stored!=raw:raise ValueError('Daily Bones filename exists with different bytes; no file overwritten')
        with Image.open(io.BytesIO(stored))as image:image.verify()
    duplicate=False
    if target.exists():verify();duplicate=True
    else:
        temp=folder/('.bones-'+str(uuid.uuid4())+'.partial')
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,'wb')as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
            try:os.link(temp,target)
            except FileExistsError:duplicate=True
            except OSError as error:
                if error.errno not in {errno.EPERM,errno.EOPNOTSUPP,errno.ENOTSUP}:raise
                # Some SMB servers lack hard links. Exclusive creation still never replaces a file.
                try:out=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                except FileExistsError:duplicate=True
                else:
                    with os.fdopen(out,'wb')as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
            verify()
        finally:temp.unlink(missing_ok=True)
    return {'state':'saved','path':str(target),'sha256':digest,'bytes':len(raw),'duplicate':duplicate,'job_id':job_id,'record_id':record_id,'record_version':record_version}
