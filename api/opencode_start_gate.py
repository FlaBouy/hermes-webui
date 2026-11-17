"""Isolated candidate. Authenticate and resolve profiles before calling this API."""
import hashlib,json,os,stat,fcntl
from contextlib import contextmanager
from pathlib import Path
from api.opencode_start_fence import StartFence,FenceError

def payload_identity(body):
    if not isinstance(body,dict): raise FenceError('invalid_body')
    rid=body.get('request_id');sid=body.get('session_id')
    raw=json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    if len(raw)>2*1024*1024:raise FenceError('body_too_large')
    return sid,rid,hashlib.sha256(raw).hexdigest()

def store(profile):
    from api.profiles import _resolve_profile_home_for_name
    root=_resolve_profile_home_for_name(profile or 'default')/'webui'/'opencode-start-fence'
    if root.is_symlink():raise FenceError('invalid_store')
    root.mkdir(parents=True,mode=0o700,exist_ok=True)
    root_stat=root.stat()
    if root_stat.st_mode & 0o077 or (hasattr(os,'getuid') and root_stat.st_uid != os.getuid()):raise FenceError('invalid_store_mode')
    path=root/'admission.sqlite3'
    if path.is_symlink():raise FenceError('invalid_store')
    fd=os.open(path,os.O_CREAT|os.O_WRONLY|getattr(os,'O_NOFOLLOW',0),0o600);os.close(fd)
    info=path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077 or (hasattr(os,'getuid') and info.st_uid != os.getuid()):raise FenceError('invalid_store_mode')
    return StartFence(path)

@contextmanager
def session_fence(profile,session_id):
    if not isinstance(session_id,str) or not session_id or len(session_id)>128:raise FenceError('invalid_session')
    db=store(profile)
    root=Path(db.path).parent
    path=root/('session-'+hashlib.sha256(session_id.encode()).hexdigest()+'.lock')
    fd=os.open(path,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077 or (hasattr(os,'getuid') and info.st_uid != os.getuid()):raise FenceError('invalid_lock')
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)

def prepare(profile,body,draft=None):
    sid,rid,digest=payload_identity(body)
    result=store(profile).prepare(profile,sid,rid,digest,draft=draft)
    return {'request_id':rid,'session_id':sid,'state':result['state']}

def identity(body):
    sid,rid,digest=payload_identity(body)
    return (sid,rid,digest)

def refuse_unstarted(profile,body):
    """Tombstone only this exact prepared request after ingress refused it.

    The admission lock serializes this with a delayed native start. Started,
    guarded, foreign and changed-payload requests retain their existing holds.
    Cancellation preserves the draft and permanently rejects the original ID.
    """
    sid,rid,digest=identity(body)
    with session_fence(profile,sid):
        journal=store(profile)
        row=journal.observe(profile,rid)
        if not row or (row['session_id'],row['payload_digest'])!=(sid,digest):
            return False
        if row['state']=='cancelled':return True
        if row['state']!='prepared':return False
        journal.cancel_prepared(profile,sid,rid,digest)
        return True
