import importlib.util,uuid
from pathlib import Path
import pytest

def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
fence=load('fence','work/opencode-start-fence/concurrent/start_fence.py')
recovery=load('api.opencode_recovery_candidate','work/opencode-start-fence/concurrent/recovery_candidate.py')
coordinator=load('coordinator','work/opencode-start-fence/concurrent/coordinator_candidate.py')

class Native:
 def __init__(self, busy=False):self.busy=busy
 def request(self,method,path,body=None):
  if path.endswith('/children'):return []
  if path.endswith('/message'):return [{'info':{'id':'u','role':'user'},'parts':[]},{'info':{'id':'a','role':'assistant','time':{'completed':1}},'parts':[]}]
  if path=='/session/status':return {'native':{'type':'busy'}} if self.busy else {}
  raise AssertionError(path)

@pytest.fixture
def coord(tmp_path,monkeypatch):
 root=tmp_path/'recovery';root.mkdir();monkeypatch.setattr(recovery,'_directory',lambda profile:root);recovery._LIVE.clear()
 yield coordinator.Coordinator(fence.StartFence(tmp_path/'f.db'),recovery)
 recovery._LIVE.clear()

def test_completion_is_derived_from_native_recovery(coord):
 r=str(uuid.uuid4());coord.prepare('p','s',r,'a'*64);coord.admit('p','s',r,'a'*64,'stream','/tmp')
 recovery.update('p','stream',session_id='s',native_id='native',before=[])
 assert not coord.finish('p','s',r,'stream',Native(True))
 assert coord.fence.observe('p',r)['state']=='started'
 assert coord.finish('p','s',r,'stream',Native())
 assert coord.fence.observe('p',r)['state']=='settled'

def test_reservation_failure_never_unblocks_original(coord,monkeypatch):
 r=str(uuid.uuid4());coord.prepare('p','s',r,'a'*64)
 monkeypatch.setattr(recovery,'reserve',lambda *args:False)
 with pytest.raises(RuntimeError):coord.admit('p','s',r,'a'*64,'stream','/tmp')
 assert coord.fence.observe('p',r)['state']=='started'
 with pytest.raises(fence.FenceError):coord.prepare('p','s',str(uuid.uuid4()),'b'*64)

def test_delayed_original_rejected_after_atomic_cancel(coord):
 r=str(uuid.uuid4());coord.prepare('p','s',r,'a'*64);coord.cancel_prepared('p','s',r,'a'*64)
 with pytest.raises(fence.FenceError):coord.admit('p','s',r,'a'*64,'late','/tmp')
 assert recovery.status('p','s')['held'] is False
