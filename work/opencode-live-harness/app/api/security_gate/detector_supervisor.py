"""Offline child supervisor; raw input/output never logged or saved."""
import json
import os
import signal
from pathlib import Path
import subprocess
import sys

LIMITS=json.loads(Path(__file__).with_name("inspection_limits.json").read_text())
import threading
import time
import psutil

if os.getpgrp()!=os.getpid():sys.exit(2)  # Never signal a caller's process group.
raw=sys.stdin.buffer.read(LIMITS["pipe_bytes"]+1)
if len(raw)>LIMITS["pipe_bytes"]:sys.exit(1)
worker,model,timeout=Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])
p=subprocess.Popen(['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network*)',sys.executable,'-I',str(worker),str(model)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
result={};started=time.monotonic();peak=0;failure=None

def communicate():
    try:result['stdout'],_=p.communicate(raw)
    except Exception:result['error']=True

t=threading.Thread(target=communicate,daemon=True);t.start()
while p.poll() is None:
    try:
        process=psutil.Process(p.pid);rss=process.memory_info().rss+sum(x.memory_info().rss for x in process.children(recursive=True));peak=max(peak,rss)
    except psutil.NoSuchProcess:break
    if peak>5*1024**3:failure='memory_ceiling'
    if psutil.virtual_memory().available<1024**3:failure='available_memory_floor'
    if time.monotonic()-started>timeout:failure='time_ceiling'
    if failure:
        print(json.dumps({'scan':{'complete':False},'receipt':{'exit_code':None,'stop_reason':failure,'sampled_peak_rss_bytes':peak,'elapsed_seconds':time.monotonic()-started,'network_policy':'OS deny network*'}}),flush=True)
        os.killpg(os.getpgrp(),signal.SIGKILL)
    time.sleep(.1)
p.wait();t.join(timeout=3)
if failure or p.returncode or t.is_alive() or result.get('error') or len(result.get('stdout',b''))>1024*1024:
    print(json.dumps({'scan':{'complete':False},'receipt':{'exit_code':p.returncode,'stop_reason':failure or 'child_unavailable','sampled_peak_rss_bytes':peak,'elapsed_seconds':time.monotonic()-started,'network_policy':'OS deny network*'}}),flush=True);os.killpg(os.getpgrp(),signal.SIGKILL)
try:scan=json.loads(result['stdout'])
except Exception:sys.exit(1)
print(json.dumps({'scan':scan,'receipt':{'elapsed_seconds':time.monotonic()-started,'sampled_peak_rss_bytes':peak,'network_policy':'OS deny network*','rss_limit_bytes':5*1024**3,'timeout_seconds':timeout}}),flush=True)
