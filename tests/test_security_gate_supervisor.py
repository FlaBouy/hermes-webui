import json
import os
from pathlib import Path
import subprocess
import sys
import time
import pytest

pytestmark=pytest.mark.skipif(sys.platform!='darwin',reason='macOS sandbox enforcement')
PYTHON=os.environ.get('BIGGY_GATE_TEST_PYTHON',sys.executable)
SUPERVISOR=Path(__file__).resolve().parents[1]/'api/security_gate/detector_supervisor.py'

def test_isolated_worker_uses_standard_http_and_denies_network(tmp_path):
    if subprocess.run([PYTHON,'-I','-c','import psutil'],capture_output=True).returncode:pytest.skip('Configured detector runtime lacks psutil')
    (tmp_path/'http.py').write_text("raise RuntimeError('unsafe script import path')")
    worker=tmp_path/'worker.py';worker.write_text("import sys,json,http.client,socket,errno;sys.stdin.buffer.read();blocked=False\ntry:socket.create_connection(('1.1.1.1',443),timeout=.5)\nexcept OSError as e:blocked=e.errno in (errno.EPERM,errno.EACCES)\nprint(json.dumps({'complete':True,'spans':[],'network_blocked':blocked}))")
    p=subprocess.run([PYTHON,'-I',str(SUPERVISOR),str(worker),str(tmp_path),'10'],input=b'{"text":"synthetic"}',capture_output=True,start_new_session=True,timeout=15)
    assert p.returncode==0 and json.loads(p.stdout)['scan']['network_blocked']

def test_time_ceiling_kills_worker_and_its_descendant(tmp_path):
    if subprocess.run([PYTHON,'-I','-c','import psutil'],capture_output=True).returncode:pytest.skip('Configured detector runtime lacks psutil')
    marker=tmp_path/'helper.pid';worker=tmp_path/'worker.py';worker.write_text("import subprocess,sys,time;from pathlib import Path;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);Path(sys.argv[1]).joinpath('helper.pid').write_text(str(p.pid));time.sleep(60)")
    p=subprocess.run([PYTHON,'-I',str(SUPERVISOR),str(worker),str(tmp_path),'1'],input=b'{}',capture_output=True,start_new_session=True,timeout=8)
    assert p.returncode!=0 and json.loads(p.stdout)['receipt']['stop_reason']=='time_ceiling'
    pid=int(marker.read_text())
    for _ in range(20):
        state=subprocess.run(['ps','-p',str(pid),'-o','stat='],capture_output=True,text=True).stdout.strip()
        if not state or state.startswith('Z'):break
        time.sleep(.05)
    assert not state or state.startswith('Z')
