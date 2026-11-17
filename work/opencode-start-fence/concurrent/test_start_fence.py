import importlib.util,uuid,concurrent.futures
import pytest
spec=importlib.util.spec_from_file_location('start_fence','work/opencode-start-fence/concurrent/start_fence.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def uid():return str(uuid.uuid4())
def test_late_start_stays_held_and_replay_denied(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('biggy','session',r,'a'*64)
 assert m.StartFence(tmp_path/'f.db').observe('biggy',r)['state']=='prepared'
 with pytest.raises(m.FenceError):f.prepare('biggy','session',uid(),'b'*64)
 f.start('biggy','session',r,'a'*64,'stream')
 with pytest.raises(m.FenceError):f.start('biggy','session',r,'a'*64,'stream2')
 with pytest.raises(m.FenceError):f.settle('biggy',r,'stream',False)
 with pytest.raises(m.FenceError):f.prepare('biggy','session',uid(),'b'*64)
 f.settle('biggy',r,'stream',True)
 assert f.observe('biggy',r)['state']=='settled'
 assert f.prepare('biggy','other',uid(),'b'*64)['state']=='prepared'

def test_prepare_idempotent_and_binding_exact(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64);assert f.prepare('p','s',r,'a'*64)['state']=='prepared'
 for profile,sid,digest in [('q','s','a'*64),('p','t','a'*64),('p','s','b'*64)]:
  with pytest.raises(m.FenceError):f.prepare(profile,sid,r,digest)
 with pytest.raises(m.FenceError):f.start('p','s',r,'b'*64,'stream')
 with pytest.raises(m.FenceError):f.cancel_prepared('p','s',r,'b'*64)

def test_competing_tabs_admit_only_one(tmp_path):
 path=tmp_path/'f.db'; m.StartFence(path)
 def try_prepare(_):
  try:m.StartFence(path).prepare('p','session',uid(),'a'*64);return True
  except m.FenceError:return False
 with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex: results=list(ex.map(try_prepare,range(8)))
 assert sum(results)==1


def test_cancel_tombstone_blocks_delayed_original(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64);f.cancel_prepared('p','s',r,'a'*64)
 with pytest.raises(m.FenceError):f.start('p','s',r,'a'*64,'late')
 assert f.observe('p',r)['state']=='cancelled'
 assert f.prepare('p','new',uid(),'b'*64)['state']=='prepared'

def test_cancel_and_delayed_start_atomic_race(tmp_path):
 path=tmp_path/'f.db';f=m.StartFence(path);r=uid();f.prepare('p','s',r,'a'*64)
 def a():
  try:m.StartFence(path).start('p','s',r,'a'*64,'stream');return 'started'
  except m.FenceError:return 'rejected'
 def b():
  try:m.StartFence(path).cancel_prepared('p','s',r,'a'*64);return 'cancelled'
  except m.FenceError:return 'rejected'
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
  futures=[ex.submit(a),ex.submit(b)]; results=[q.result() for q in futures]
 assert sorted(results) in [ ['cancelled','rejected'], ['rejected','started'] ]


def test_cancel_before_late_prepare_remains_tombstoned(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.cancel_prepared('p','s',r,'a'*64)
 assert f.prepare('p','s',r,'a'*64)['state']=='cancelled'
 with pytest.raises(m.FenceError):f.start('p','s',r,'a'*64,'late')

def test_restart_keeps_started_hold(tmp_path):
 path=tmp_path/'f.db';f=m.StartFence(path);r=uid();f.prepare('p','s',r,'a'*64);f.start('p','s',r,'a'*64,'stream')
 f=m.StartFence(path);assert f.observe('p',r)['state']=='started'
 with pytest.raises(m.FenceError):f.prepare('p','s',uid(),'b'*64)
 with pytest.raises(m.FenceError):f.cancel_prepared('p','s',r,'a'*64)
 with pytest.raises(m.FenceError):f.settle('p',r,'wrong-stream',True)

def test_competing_start_attempts_use_original_once(tmp_path):
 path=tmp_path/'f.db';f=m.StartFence(path);r=uid();f.prepare('p','s',r,'a'*64)
 def send(n):
  try:m.StartFence(path).start('p','s',r,'a'*64,'stream'+str(n));return True
  except m.FenceError:return False
 with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex: results=list(ex.map(send,range(8)))
 assert sum(results)==1

def test_different_profile_is_independent_but_identity_cannot_cross(tmp_path):
 f=m.StartFence(tmp_path/'f.db');a=uid();b=uid();f.prepare('biggy','s',a,'a'*64);f.prepare('other','t',b,'b'*64)
 assert f.observe('other',a) is None
 with pytest.raises(m.FenceError):f.start('other','s',a,'a'*64,'stream')


def test_unsettled_sessions_can_proceed_independently(tmp_path):
 f=m.StartFence(tmp_path/'f.db');first=uid();second=uid()
 f.prepare('biggy','s1',first,'a'*64)
 f.prepare('biggy','s2',second,'b'*64)
 f.start('biggy','s1',first,'a'*64,'stream1')
 f.start('biggy','s2',second,'b'*64,'stream2')
 f.settle('biggy',first,'stream1',True)
 assert f.observe('biggy',second)['state']=='started'
 with pytest.raises(m.FenceError):f.prepare('biggy','s2',uid(),'c'*64)
 assert f.prepare('biggy','s1',uid(),'c'*64)['state']=='prepared'
