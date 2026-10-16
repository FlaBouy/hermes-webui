"""One real Store/coordinator custody, synthetic physical and native facts only."""
import copy,importlib.util,sys,threading,uuid
from pathlib import Path
from types import SimpleNamespace
import pytest
ROOT=Path(__file__).parents[1]
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
H=load('coherent_helper',ROOT/'pedal/chief_call_handoff.py')
ROOM=H.TARGET['room'];SOURCE='a'*64;GEN='pedal:synthetic'
def setup(tmp_path,monkeypatch):
 now=[100000];monkeypatch.setattr(H,'CONTROL_PATH',tmp_path/'no-control.json');store=H.Store(tmp_path/'call.json',now_ms=lambda:now[0]);pedal=H.PedalCustody(store,GEN,lambda:None)
 pedal.tick(input_open=True);pedal.output_tick(output_open=True)
 ids=[ROOM+'~base'];ended=[]
 def binding():return {'target':H.TARGET,**{k:True for k in ('paired','room_verified','profile_verified','start_call_available','text_idle','browser_voice_idle')},'observer_id':'tab','observed_at_ms':now[0],'call_lifecycle_baseline':{'observer_id':'tab','source_sha256':SOURCE,'manual_start_revision':0,'timeline_ids':list(ids),'ended_ids':list(ended)}}
 def facts(active=False,command_idle=True):
  now[0]+=1
  return {'observer_id':'tab','source_sha256':SOURCE,'observed_at_ms':now[0],'active':active,'controls_present':active,'manual_start_revision':0,'timeline_ids':list(ids),'ended_ids':list(ended),'command_idle':command_idle,'launch_ready':not active}
 return now,store,pedal,ids,ended,binding,facts

def start(now,s,p,b):
 rid=str(uuid.uuid4());s.request('left_pedal',generation=GEN,request_id=rid,issued_at_ms=now[0],binding=b())
 assert not p.tick(input_open=True);assert not p.output_tick(output_open=True)
 assert not p.tick(input_open=False);assert not p.output_tick(output_open=False)
 s.reserve_dispatch(rid,b());s.dispatch_result(rid,'dispatched');return rid

def restore(s,p,rid,facts):
 assert s.peek()['phase']=='return_requested'
 assert p.tick(input_open=False);assert p.output_tick(output_open=False)
 p.tick(input_open=True);p.output_tick(output_open=True)
 assert s.peek()['phase']=='restoring','both physical ACKs alone cannot rearm'
 s.observe_native_call(rid,facts());assert s.peek()['phase']=='idle'

def test_three_consecutive_calls_native_end_right_and_starting_right(tmp_path,monkeypatch):
 now,s,p,ids,ended,b,f=setup(tmp_path,monkeypatch)
 for i in range(3):
  assert H.physical_ready(s.peek(),now[0],GEN)
  rid=start(now,s,p,b)
  if i==2:s.request_end(rid,generation=GEN,issued_at_ms=now[0])
  s.observe_native_call(rid,f(True));assert s.peek()['phase']==('ending'if i==2 else 'active')
  if i==1:s.request_end(rid,generation=GEN,issued_at_ms=now[0])
  if i:
   s.reserve_hangup(rid,{'observer_id':'tab','source_sha256':SOURCE});s.dispatch_result(rid,'dispatched','hangup')
   with pytest.raises(H.HandoffError):s.reserve_hangup(rid,{'observer_id':'tab','source_sha256':SOURCE})
  card=ROOM+'~CalpicoMessage~'+str(i);ids.append(card);ended.append(card);s.observe_native_call(rid,f())
  restore(s,p,rid,f)
  assert s.peek()['start_result']=='dispatched'
 assert len(s.peek()['recent_start_events'])==3

def test_new_generation_no_fake_ready_and_stale_heartbeat(tmp_path,monkeypatch):
 now,s,p,*_=setup(tmp_path,monkeypatch);assert H.physical_ready(s.peek(),now[0])
 now[0]+=1501;assert not H.physical_ready(s.peek(),now[0])
 q=H.PedalCustody(s,'new-gen',lambda:None);q.tick(input_open=True);assert not H.physical_ready(s.peek(),now[0]);q.output_tick(output_open=True);assert H.physical_ready(s.peek(),now[0],'new-gen');assert not H.physical_ready(s.peek(),now[0],GEN)

def test_right_before_start_reservation_cancels_exact_event_not_next(tmp_path,monkeypatch):
 now,s,p,ids,ended,b,f=setup(tmp_path,monkeypatch);rid=str(uuid.uuid4());s.request_end(rid,generation=GEN,issued_at_ms=now[0])
 with pytest.raises(H.HandoffError):s.request('left_pedal',generation=GEN,request_id=rid,issued_at_ms=now[0],binding=b())
 other=start(now,s,p,b);assert other!=rid and s.peek()['dispatch_reserved']

def test_pre_fence_half_release_cancel_restores_without_native_call(tmp_path,monkeypatch):
 now,s,p,ids,ended,b,f=setup(tmp_path,monkeypatch);rid=str(uuid.uuid4());s.request('gui',request_id=rid,issued_at_ms=now[0],binding=b())
 p.tick(input_open=True);p.tick(input_open=False);s.request_end(rid,issued_at_ms=now[0]);assert not s.peek()['dispatch_reserved'];restore(s,p,rid,f)

def test_unknown_never_replays_but_actual_same_call_facts_can_resolve(tmp_path,monkeypatch):
 now,s,p,ids,ended,b,f=setup(tmp_path,monkeypatch);rid=start(now,s,p,b)
 # A late uncertain after native active cannot erase genuine evidence.
 s.observe_native_call(rid,f(True))
 wrong=f(True);wrong['source_sha256']='b'*64
 with pytest.raises(H.HandoffError):s.observe_native_call(rid,wrong)
 s.mark_uncertain(rid,'test_unknown');assert s.peek()['phase']=='uncertain'
 with pytest.raises(H.HandoffError):s.request('gui',request_id=str(uuid.uuid4()),issued_at_ms=now[0],binding=b())
 s.observe_native_call(rid,f(True));assert s.peek()['phase']=='active'
