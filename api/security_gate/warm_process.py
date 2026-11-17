"""App-owned, offline warm model. Only weights survive between requests."""
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from .approval_store import Denied
from .limits import LIMITS


class WarmProcess:
    def __init__(self,python,worker,model,*,timeout=120,idle_seconds=600):
        self.python=Path(python);self.worker=Path(worker);self.model=Path(model)
        self.timeout=timeout;self.idle_seconds=idle_seconds;self.process=None;self.scratch=None
        self.guard=threading.RLock();self.serial=threading.Lock();self.started=None;self.last_used=time.monotonic();self.peak=0;self.closed=False
        self.stop=threading.Event();self.watch=threading.Thread(target=self._watch,daemon=True);self.watch.start()

    def _kill(self):
        with self.guard:
            p=self.process;self.process=None
            if p is not None:
                try:os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                p.wait(timeout=5)
                for stream in (p.stdin,p.stdout):
                    if stream:stream.close()
            if self.scratch:self.scratch.cleanup();self.scratch=None

    def _watch(self):
        while not self.stop.wait(.1):
            with self.guard:
                p=self.process
                if p is None:continue
                expired=(time.monotonic()-self.started>self.timeout) if self.started is not None else (time.monotonic()-self.last_used>self.idle_seconds)
                if expired or p.poll() is not None:self._kill()

    def _exchange(self,p,payload=None):
        result=queue.Queue(maxsize=1)
        def io():
            try:
                if payload is not None:p.stdin.write(payload);p.stdin.flush()
                raw=p.stdout.readline(1024*1024+1)
                if not raw.endswith(b'\n') or len(raw)>1024*1024:raise ValueError('Response bound')
                result.put(json.loads(raw))
            except Exception:result.put(None)
        t=threading.Thread(target=io,daemon=True);t.start()
        remaining=max(.01,self.timeout-(time.monotonic()-self.started))
        try:value=result.get(timeout=remaining)
        except queue.Empty:raise Denied('Local inspection timed out') from None
        if not isinstance(value,dict):raise Denied('Local inspection unavailable')
        return value

    def request(self,text):
        if not self.serial.acquire(False):raise Denied('Local inspection is already running')
        started=time.monotonic()
        try:
            with self.guard:
                if self.closed:raise Denied('Local detector is closed')
                self.started=started;self.peak=0;reused=self.process is not None and self.process.poll() is None
                if not reused:
                    self._kill();self.scratch=tempfile.TemporaryDirectory(prefix='gate-offline-')
                    env={'PATH':'/usr/bin:/bin','HOME':self.scratch.name,'TMPDIR':self.scratch.name,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','TOKENIZERS_PARALLELISM':'false','PYTHONNOUSERSITE':'1'}
                    self.process=subprocess.Popen([str(self.python),'-I',str(Path(__file__).with_name('warm_supervisor.py')),str(self.worker),str(self.model)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,start_new_session=True)
                p=self.process
            if not reused and self._exchange(p)!={'ready':True}:raise Denied('Local detector did not become ready')
            identity=uuid.uuid4().hex;raw=(json.dumps({'id':identity,'text':text},ensure_ascii=False)+'\n').encode()
            if len(raw)>LIMITS['pipe_bytes']:raise Denied('Inspection input exceeds bound')
            value=self._exchange(p,raw)
            if set(value)!={'id','scan','peak'} or value['id']!=identity:raise Denied('Local detector response mismatch')
            return {'scan':value['scan'],'receipt':{'elapsed_seconds':time.monotonic()-started,'sampled_peak_rss_bytes':value['peak'],'network_policy':'OS deny network*','rss_limit_bytes':5*1024**3,'timeout_seconds':self.timeout,'warm_reused':reused}}
        except Exception:
            self._kill();raise
        finally:
            with self.guard:self.started=None;self.last_used=time.monotonic()
            self.serial.release()

    def close(self):
        with self.guard:self.closed=True
        self.stop.set();self._kill()
        if threading.current_thread()!=self.watch:self.watch.join(timeout=2)
