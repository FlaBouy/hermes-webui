import os
from pathlib import Path
import sys
import pytest
from api.security_gate.warm_process import WarmProcess
from api.security_gate.approval_store import Denied

pytestmark=pytest.mark.skipif(sys.platform!='darwin',reason='OS sandbox')
PYTHON=os.environ.get('BIGGY_GATE_TEST_PYTHON',sys.executable)

def worker(tmp_path, code):
    p=tmp_path/'worker.py'
    p.write_text('import json,sys,os,socket,errno,time\n'+code)
    return WarmProcess(Path(PYTHON),p,tmp_path,timeout=2,idle_seconds=30)

def test_reuses_process_and_separates_requests(tmp_path):
    p=worker(tmp_path,"print(json.dumps({'ready':True}),flush=True)\nfor line in sys.stdin:\n v=json.loads(line);print(json.dumps({'id':v['id'],'scan':{'complete':True,'spans':[],'pid':os.getpid(),'length':len(v['text'])}}),flush=True)\n")
    try:
        a=p.request('first private fixture');b=p.request('x')
        assert a['scan']['pid']==b['scan']['pid']
        assert b['scan']['length']==1
        assert b['receipt']['warm_reused'] is True
    finally:p.close()
    assert p.process is None

def test_network_stays_denied(tmp_path):
    p=worker(tmp_path,"print(json.dumps({'ready':True}),flush=True)\nfor line in sys.stdin:\n v=json.loads(line);blocked=False\n try:socket.create_connection(('1.1.1.1',443),timeout=.2)\n except OSError as e:blocked=e.errno in (errno.EPERM,errno.EACCES)\n print(json.dumps({'id':v['id'],'scan':{'complete':True,'spans':[],'blocked':blocked}}),flush=True)\n")
    try:assert p.request('synthetic')['scan']['blocked']
    finally:p.close()

def test_timeout_reaps_process(tmp_path):
    p=worker(tmp_path,"print(json.dumps({'ready':True}),flush=True)\nfor line in sys.stdin:time.sleep(30)\n")
    with pytest.raises(Denied):p.request('synthetic')
    assert p.process is None

def test_wrong_correlation_destroys_worker(tmp_path):
    p=worker(tmp_path,"print(json.dumps({'ready':True}),flush=True)\nfor line in sys.stdin:print(json.dumps({'id':'wrong','scan':{'complete':True,'spans':[]}}),flush=True)\n")
    with pytest.raises(Denied):p.request('synthetic')
    assert p.process is None

def test_idle_evicts_and_closed_instance_cannot_restart(tmp_path):
    import time
    p=worker(tmp_path,"print(json.dumps({'ready':True}),flush=True)\nfor line in sys.stdin:\n v=json.loads(line);print(json.dumps({'id':v['id'],'scan':{'complete':True,'spans':[]}}),flush=True)\n")
    p.idle_seconds=.15
    p.request('synthetic')
    for _ in range(30):
        if p.process is None:break
        time.sleep(.05)
    assert p.process is None
    p.close()
    with pytest.raises(Denied):p.request('synthetic')

@pytest.fixture
def short_home():
    import tempfile
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="gate-test-") as root:yield Path(root)

def test_owner_only_control_and_tick_do_not_scan_mail(short_home,monkeypatch):
    tmp_path=short_home
    import socket
    from tests.conftest import _REAL_SOCKET_CONNECT
    original=socket.socket.connect
    monkeypatch.setattr(socket.socket,"connect",lambda self,address:_REAL_SOCKET_CONNECT(self,address) if self.family==socket.AF_UNIX else original(self,address))
    from api.security_gate.warm_control import WarmControl
    from scripts.security_gate_warm_tick import tick
    root=tmp_path/'webui-state/security-gate';root.mkdir(parents=True,mode=0o700)
    class Detector:
        calls=0
        closed=False
        def warm(self):self.calls+=1
        def close(self):self.closed=True
    d=Detector();control=WarmControl(root,d)
    try:
        assert tick(tmp_path)=={'ready':True,'mode':'local-review-only','external_export':False}
        assert (root/'warm.sock').stat().st_mode&0o777==0o600
        before=d.calls
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.connect(str(root/'warm.sock'));client.sendall(b'email:private\n')
            assert b'unsupported_readiness_command' in client.recv(1024)
        assert d.calls==before
        with pytest.raises(BlockingIOError):WarmControl(root,d)
    finally:control.close()
    assert d.closed and not (root/'warm.sock').exists()
