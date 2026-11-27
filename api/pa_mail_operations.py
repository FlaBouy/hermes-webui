"""Create-only provider-effect fence, using held directories; no body/credentials."""
import json,os
from contextlib import contextmanager
from pathlib import Path
@contextmanager
def directory(home,create=False):
    flags=os.O_RDONLY|os.O_DIRECTORY|getattr(os,'O_NOFOLLOW',0)
    handles=[]
    try:
        fd=os.open(Path(home),flags);handles.append(fd)
        for name in ('webui-state','mail-operations'):
            if create:
                try:os.mkdir(name,0o700,dir_fd=fd)
                except FileExistsError:pass
            fd=os.open(name,flags,dir_fd=fd);handles.append(fd)
        yield fd
    finally:
        for fd in reversed(handles):os.close(fd)

def existing(home,operation):
    try:
        with directory(home) as fd:
            try:os.stat(operation+'.json',dir_fd=fd,follow_symlinks=False);return True
            except FileNotFoundError:return False
    except FileNotFoundError:return False

def reserve(home,operation,payload_hash,action):
    with directory(home,True) as root:
        try:fd=os.open(operation+'.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600,dir_fd=root)
        except FileExistsError:raise BlockingIOError('Mail operation already reserved; check retained result, never resend') from None
        with os.fdopen(fd,'w') as f:
            json.dump({'schema':'biggy.mail.operation.v1','operation_id':operation,'payload_hash':payload_hash,'action':action,'state':'reserved_outcome_may_exist'},f);f.flush();os.fsync(f.fileno())
        os.fsync(root)
