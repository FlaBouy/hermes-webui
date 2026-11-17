import importlib.util,uuid,concurrent.futures
import pytest
from api import opencode_start_fence as m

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


def test_unknown_state_remains_blocking(tmp_path):
 import sqlite3
 path=tmp_path/'f.db';f=m.StartFence(path);r=uid();f.prepare('p','s',r,'a'*64)
 with sqlite3.connect(path) as db:db.execute("UPDATE reservations SET state='unexpected' WHERE request_id=?",(r,))
 assert f.current('p','s')['state']=='unexpected'
 with pytest.raises(m.FenceError):f.prepare('p','s',uid(),'b'*64)

def test_cancel_before_prepare_never_authorizes_late_start(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.cancel_request('p','s',r)
 assert f.prepare('p','s',r,'a'*64)['state']=='cancelled'
 with pytest.raises(m.FenceError):f.start('p','s',r,'a'*64,'stream')

def test_settlement_is_exact_and_idempotent(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64);f.start('p','s',r,'a'*64,'x')
 f.settle('p',r,'x',True);f.settle('p',r,'x',True)
 with pytest.raises(m.FenceError):f.settle('p',r,'wrong',True)

def test_guarded_crash_gap_can_be_closed_only_by_exact_stream(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64)
 f.start_guarded('p','s',r,'a'*64,'stream')
 assert f.current('p','s')['state']=='starting_guarded'
 with pytest.raises(m.FenceError):f.abort_guarded_gap('p','s',r,'other')
 f.abort_guarded_gap('p','s',r,'stream')
 assert f.observe('p',r)['state']=='cancelled'
 with f._db() as db:
  assert db.execute('SELECT reason FROM admission_resolutions WHERE request_id=?',(r,)).fetchone()['reason']=='guarded_before_recovery_record'
 with pytest.raises(m.FenceError):f.start_guarded('p','s',r,'a'*64,'stream')

def test_legacy_started_is_never_cleared_as_guarded_gap(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64);f.start('p','s',r,'a'*64,'stream')
 with pytest.raises(m.FenceError):f.abort_guarded_gap('p','s',r,'stream')
 assert f.observe('p',r)['state']=='started'

def test_guarded_recovery_record_can_settle(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64);f.start_guarded('p','s',r,'a'*64,'stream')
 f.settle('p',r,'stream',True)
 assert f.observe('p',r)['state']=='settled'

def test_deleted_session_cannot_prepare_new_work(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64)
 with pytest.raises(m.FenceError):f.mark_deleted('p','s')
 f.cancel_prepared('p','s',r,'a'*64);f.mark_deleted('p','s')
 with pytest.raises(m.FenceError):f.prepare('p','s',uid(),'b'*64)
 assert f.prepare('p','other',uid(),'b'*64)['state']=='prepared'

def test_delete_and_prepare_race_never_admits_deleted_conversation(tmp_path):
 path=tmp_path/'f.db';m.StartFence(path)
 def prepare():
  try:m.StartFence(path).prepare('p','s',uid(),'a'*64);return 'prepared'
  except m.FenceError:return 'rejected'
 def delete():
  try:m.StartFence(path).mark_deleted('p','s');return 'deleted'
  except m.FenceError:return 'rejected'
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
  a=ex.submit(prepare);b=ex.submit(delete);out=(a.result(),b.result())
 assert out in (('prepared','rejected'),('rejected','deleted'))

def test_pre_dispatch_draft_is_durable_and_scoped(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();draft={'text':'keep this exact draft','files':[{'name':'plan.pdf','path':''}]}
 f.prepare('p','s',r,'a'*64,draft=draft);f.start_guarded('p','s',r,'a'*64,'stream')
 assert m.StartFence(tmp_path/'f.db').draft('p','s',r)==draft
 assert f.draft('p','other',r) is None and f.draft('other','s',r) is None
 f.abort_guarded_gap('p','s',r,'stream')
 assert f.draft('p','s',r)==draft
 with pytest.raises(m.FenceError):f.start_guarded('p','s',r,'a'*64,'stream')

def test_settled_request_discards_saved_draft(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();f.prepare('p','s',r,'a'*64,draft={'text':'only until settled','files':[]})
 f.start_guarded('p','s',r,'a'*64,'stream');f.mark_started('p','s',r,'stream');f.settle('p',r,'stream',True)
 assert f.draft('p','s',r) is None

def test_draft_cleanup_requires_deletion_tombstone(tmp_path):
 f=m.StartFence(tmp_path/'f.db');r=uid();draft={'text':'retained prompt','files':[]}
 f.prepare('p','s',r,'a'*64,draft=draft)
 with pytest.raises(m.FenceError):f.purge_deleted_drafts('p','s')
 f.cancel_request('p','s',r);f.mark_deleted('p','s');f.purge_deleted_drafts('p','s')
 assert f.draft('p','s',r) is None
