import importlib.util,json
from pathlib import Path
import pytest
spec=importlib.util.spec_from_file_location('api.opencode_recovery_candidate','work/opencode-start-fence/concurrent/recovery_candidate.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
@pytest.fixture
def isolated(tmp_path,monkeypatch):
 monkeypatch.setattr(m,'_directory',lambda profile:tmp_path)
 m._LIVE.clear();yield tmp_path;m._LIVE.clear()

def test_two_conversations_have_independent_holds(isolated):
 assert m.reserve('biggy','A','streamA','/tmp')
 assert m.reserve('biggy','B','streamB','/tmp')
 assert not m.reserve('biggy','A','streamC','/tmp')
 assert m.status('biggy','A')['stream_id']=='streamA'
 assert m.status('biggy','B')['stream_id']=='streamB'
 m.update('biggy','streamA',session_id='A',phase='submitted')
 assert m.status('biggy','B')['phase']=='starting'
 with pytest.raises(RuntimeError):m.update('biggy','streamA',session_id='B',phase='corrupt')

def test_legacy_hold_remains_with_its_conversation(isolated):
 (isolated/'active.json').write_text(json.dumps({'session_id':'old','stream_id':'legacy','phase':'unresolved'}))
 assert m.status('biggy','old')['held']
 assert not m.status('biggy','new')['held']
 assert m.reserve('biggy','new','streamNew','/tmp')
 assert json.loads((isolated/'active.json').read_text())['stream_id']=='legacy'

def test_unscoped_legacy_hold_fails_closed(isolated):
 (isolated/'active.json').write_text(json.dumps({'stream_id':'legacy'}))
 with pytest.raises(ValueError):m.status('biggy','new')
 with pytest.raises(ValueError):m.reserve('biggy','new','stream','/tmp')

def test_restart_does_not_hide_either_hold(isolated):
 assert m.reserve('biggy','A','streamA','/tmp'); assert m.reserve('biggy','B','streamB','/tmp')
 m._LIVE.clear()
 assert m.status('biggy','A')['phase']=='unresolved'
 assert m.status('biggy','B')['phase']=='unresolved'

class Native:
 def request(self,method,path,body=None):
  if path.endswith('/children'):return []
  if path.endswith('/message'):
   return [{'info':{'id':'user','role':'user'},'parts':[]}, {'info':{'id':'assistant','role':'assistant','time':{'completed':1}},'parts':[]}]
  if path=='/session/status':return {}
  raise AssertionError(path)

def test_terminal_evidence_releases_only_matching_conversation(isolated):
 assert m.reserve('biggy','A','a','/tmp');assert m.reserve('biggy','B','b','/tmp')
 m.update('biggy','a',session_id='A',native_id='nativeA',before=[])
 m.update('biggy','b',session_id='B',native_id='nativeB',before=[])
 with pytest.raises(RuntimeError):m.finish('biggy','a',Native(),session_id='B')
 assert m.finish('biggy','a',Native(),session_id='A')
 assert not m.status('biggy','A')['held']
 assert m.status('biggy','B')['held']

def test_slow_native_verification_does_not_block_other_session(isolated):
 import threading
 from concurrent.futures import ThreadPoolExecutor
 entered=threading.Event();release=threading.Event()
 class Slow(Native):
  def request(self,method,path,body=None):
   if path.endswith('/children'):
    entered.set();assert release.wait(3)
   return super().request(method,path,body)
 assert m.reserve('biggy','A','a','/tmp');m.update('biggy','a',session_id='A',native_id='nativeA',before=[])
 with ThreadPoolExecutor(max_workers=2) as pool:
  first=pool.submit(m.finish,'biggy','a',Slow(),session_id='A')
  try:
   assert entered.wait(2)
   second=pool.submit(m.reserve,'biggy','B','b','/tmp')
   assert second.result(timeout=1) is True
  finally:release.set()
  assert first.result(timeout=2) is True
