"""Bounded resident child supervisor, executed by the pinned Python runtime."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import psutil

if os.getpgrp()!=os.getpid():sys.exit(2)
limits=json.loads(Path(__file__).with_name('inspection_limits.json').read_text())
p=subprocess.Popen(['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network*)',sys.executable,'-I',sys.argv[1],sys.argv[2],'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
peak=0;parent=os.getppid()

def watch():
    global peak
    while True:
        try:
            proc=psutil.Process(p.pid)
            rss=proc.memory_info().rss+sum(c.memory_info().rss for c in proc.children(recursive=True));peak=max(peak,rss)
            if os.getppid()!=parent or rss>5*1024**3 or psutil.virtual_memory().available<1024**3 or p.poll() is not None:break
        except (psutil.NoSuchProcess,psutil.AccessDenied):break
        time.sleep(.1)
    os.killpg(os.getpgrp(),signal.SIGKILL)

threading.Thread(target=watch,daemon=True).start()
def response(ready=False):
    raw=p.stdout.readline(1024*1024+1)
    if not raw.endswith(b'\n') or len(raw)>1024*1024:raise ValueError('Output bound')
    value=json.loads(raw)
    if not ready:value['peak']=peak
    print(json.dumps(value),flush=True)
try:
    response(ready=True)
    while True:
        raw=sys.stdin.buffer.readline(limits['pipe_bytes']+1)
        if not raw:break
        if len(raw)>limits['pipe_bytes'] or not raw.endswith(b'\n'):raise ValueError('Input bound')
        peak=0;p.stdin.write(raw);p.stdin.flush();del raw
        response()
finally:os.killpg(os.getpgrp(),signal.SIGKILL)
