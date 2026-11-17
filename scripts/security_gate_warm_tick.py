"""Hermes no-agent job: keep the existing local gate detector resident."""
import json
import os
from pathlib import Path
import socket
import stat
import sys
import urllib.request


def tick(home):
    root=Path(home).expanduser().resolve()/'webui-state/security-gate'
    path=root/'warm.sock'
    for directory in (root,):
        info=directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:raise ValueError('Private gate directory required')
    if not path.exists():
        # Existing loopback access route initializes the configured runtime only.
        # No sign-in, email acquisition, preview or approval is performed.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        with opener.open('http://127.0.0.1:8790/api/biggy/security-gate/access',timeout=15) as response:
            status=json.loads(response.read(4097))
        if status.get('mode')!='local-review-only' or status.get('external_export') is not False:raise ValueError('Local runtime unavailable')
    info=path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:raise ValueError('Private readiness socket required')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
        client.settimeout(135);client.connect(str(path));client.sendall(b'warm\n')
        raw=client.makefile('rb').readline(1025)
    if len(raw)>1024:raise ValueError('Readiness response bound')
    value=json.loads(raw)
    if value!={'ready':True,'mode':'local-review-only','external_export':False}:raise ValueError('Detector not ready')
    return value


if __name__=='__main__':
    try:
        home=os.environ.get('HERMES_HOME')
        if not home:raise ValueError('Profile required')
        print(json.dumps(tick(home)))
    except Exception:
        print(json.dumps({'ready':False,'reason':'local_gate_not_ready'}));sys.exit(1)
