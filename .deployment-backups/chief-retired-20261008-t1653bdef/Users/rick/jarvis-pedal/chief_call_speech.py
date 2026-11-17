"""Private Chief reply consumer inside the existing pedal process, never a daemon.
Only completed target-bound Call records are eligible; claim precedes generation.
"""
import contextlib,fcntl,json,os,re,threading,time
from pathlib import Path
TARGET='01a10d13-9b95-7e70-800d-7e59274002de'
ROOT=Path('/Users/rick/hermes-webui/chief-product-state/call')
STOP=Path.home()/'.jarvis-ptt/sentinel-speech-stop'
EDGE_LOCK=threading.RLock()
UUID=re.compile(r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$')

def checked(path,maximum=65536):
    if path.is_symlink():raise ValueError('unsafe_call_speech_file')
    st=path.stat()
    if st.st_uid!=os.getuid() or st.st_mode & 0o077 or st.st_size>maximum:raise ValueError('unsafe_call_speech_file')
    return path.read_text()

def token():return checked(STOP,128) if STOP.exists() else ''

@contextlib.contextmanager
def speech_edge(root=ROOT):
    with EDGE_LOCK:
        if not Path(root).exists():yield;return # No Call session yet; ordinary pedal stop preserved.
        fd=os.open(Path(root)/'.speech-edge',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            st=os.fstat(fd)
            if st.st_uid!=os.getuid() or st.st_mode & 0o077:raise ValueError('unsafe_speech_edge')
            fcntl.flock(fd,fcntl.LOCK_EX);yield
        finally:os.close(fd)

def guarded_popen(cancelled,popen,error_type,root=ROOT):
    def spawn(*args,**kwargs):
        with speech_edge(root):
            if cancelled():raise error_type('speech_cancelled_before_playback')
            return popen(*args,**kwargs)
    return spawn

class Consumer:
    def __init__(self,root=ROOT):self.root=Path(root);self.cursor=0
    @contextlib.contextmanager
    def locked(self):
        if self.root.is_symlink() or self.root.stat().st_uid!=os.getuid() or self.root.stat().st_mode & 0o077:raise ValueError('unsafe_call_speech_root')
        fd=os.open(self.root/'.lock',os.O_RDWR|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            if st.st_uid!=os.getuid() or st.st_mode & 0o077:raise ValueError('unsafe_call_speech_lock')
            fcntl.flock(fd,fcntl.LOCK_EX);yield
        finally:os.close(fd)
    def load(self,name):return json.loads(checked(self.root/name))
    def save(self,job):
        name=job['turn_id']+'.json';tmp=self.root/(job['turn_id']+'.tmp')
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as out:json.dump(job,out);out.flush();os.fsync(out.fileno())
        os.replace(tmp,self.root/name)
        fd=os.open(self.root,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def eligible(self,job,session):
        return job.get('owner')=='rick-chief' and job.get('target')==TARGET and session.get('target')==TARGET and session.get('owner')=='rick-chief' and session.get('state')=='active' and job.get('call_id')==session.get('call_id') and job.get('stop_token')==token()
    def cancelled(self,job):
        try:
            with self.locked():return not self.eligible(job,self.load('active.json'))
        except Exception:return True
    def claim(self):
        with self.locked():
            paths=[p for p in self.root.glob('*.json') if p.name!='active.json']
            if len(paths)>4096:raise ValueError('call_speech_capacity')
            session=self.load('active.json')
            # Bounded oldest-first sweep; no arbitrary pathname or text argument.
            ordered=sorted(paths,key=lambda p:p.name)
            if ordered:self.cursor%=len(ordered)
            selected=(ordered[self.cursor:]+ordered[:self.cursor])[:256]
            self.cursor+=len(selected)
            for path in selected:
                if not UUID.fullmatch(path.stem):raise ValueError('invalid_speech_turn_path')
                job=self.load(path.name)
                if job.get('turn_id')!=path.stem:raise ValueError('speech_turn_mismatch')
                if job.get('speech_state')=='speaking':
                    job['speech_state']='cancelled';self.save(job) # Restart never replays an owned claim.
                if job.get('speech_state')!='ready':continue
                if job.get('state')!='completed' or not job.get('request_id') or not job.get('payload_hash') or not job.get('native_turn_id') or not job.get('response_id') or not isinstance(job.get('reply'),str) or len(job['reply'])>32000:raise ValueError('unverified_speech_final')
                if not self.eligible(job,session):job['speech_state']='cancelled';self.save(job);continue
                job['speech_state']='speaking';self.save(job);return job
    def finish(self,job,status):
        with self.locked():
            current=self.load(job['turn_id']+'.json')
            if any(current[k]!=job[k] for k in ('call_id','target','request_id','payload_hash','native_turn_id','response_id','reply')):raise ValueError('speech_receipt_changed')
            current['speech_state']=status;self.save(current)
    def run(self,shutdown,busy,say,clear,get_playback,stop):
        while not shutdown.wait(.1):
            job=None
            if busy() or not self.root.exists():continue
            try:
                with EDGE_LOCK:
                    job=self.claim()
                    if not job:continue
                    if self.cancelled(job):self.finish(job,'cancelled');continue
                    clear() # Right-stop edge uses this same short lock; generation guard persists afterward.
                before=get_playback();say(job['reply'],turn_id='call-'+job['turn_id'],cancelled=lambda:self.cancelled(job))
                playback=get_playback()
                if playback is None or playback is before:
                    self.finish(job,'cancelled' if self.cancelled(job) else 'failed');continue
                deadline=time.monotonic()+90
                while playback.is_alive() and not shutdown.is_set() and time.monotonic()<deadline:
                    if self.cancelled(job):stop('Chief Call speech cancelled');break
                    playback.join(.05)
                expired=playback.is_alive()
                if expired:stop('Chief Call speech deadline')
                self.finish(job,'cancelled' if self.cancelled(job) or shutdown.is_set() else 'failed' if expired else 'done')
            except Exception:
                if 'job' in locals() and job:
                    try:self.finish(job,'failed')
                    except Exception:pass # Unsafe store cannot be written; browser timeout remains truthful.
                time.sleep(.2)

class GuardedStop:
    def __init__(self,event,cancelled):self.event=event;self.cancelled=cancelled
    def is_set(self):return self.event.is_set() or self.cancelled()
