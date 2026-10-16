import importlib.util,threading
from pathlib import Path
import pytest
p=Path(__file__).parents[1]/'pedal/quiescent_input.py';spec=importlib.util.spec_from_file_location('quiescent',p);Q=importlib.util.module_from_spec(spec);spec.loader.exec_module(Q)
class Abort(Exception):pass
class Device:
 def __init__(self,callback,finished_callback,*,finish=True,failclose=False,**params):self.callback=callback;self.finish=finished_callback;self.finish_enabled=finish;self.failclose=failclose;self.closed=False;self.calls=[];self.done=False
 def start(self):
  self.calls.append('start');self.callback(None,None,None,None)
 def frame(self):
  try:self.callback(None,None,None,None)
  except Abort:
   self.calls.append('callback_abort')
   if self.finish_enabled:self.done=True;self.calls.append('finished');self.finish()
 def stop(self,**kw):
  assert self.done,'REAL FAILURE MODEL: active stop would block in CoreAudio';self.calls.append('stop')
 def close(self,**kw):
  assert self.done;self.calls.append('close')
  if self.failclose:raise OSError('injected close failure')
  self.closed=True

def test_three_real_boundary_cycles_abort_finished_then_stop_close():
 for _ in range(3):
  b=Q.QuiescentInput(Device,lambda *a:None,Abort,timeout=.01).open();d=b.stream
  with pytest.raises(Q.InputBoundaryError):b.close_finished()
  assert d.calls==['start']
  b.stop_requested.set();d.frame();assert b.quiesce();assert b.close_finished()
  assert d.calls==['start','callback_abort','finished','stop','close']

def test_missing_finished_never_stop_close_or_ack():
 b=Q.QuiescentInput(lambda **kw:Device(**kw,finish=False),lambda *a:None,Abort,timeout=.001).open();b.stop_requested.set();b.stream.frame();assert not b.quiesce()
 with pytest.raises(Q.InputBoundaryError):b.close_finished()
 assert not b.closed and 'stop'not in b.stream.calls and 'close'not in b.stream.calls

def test_close_failure_retains_owner_and_never_retries_or_acks():
 b=Q.QuiescentInput(lambda **kw:Device(**kw,failclose=True),lambda *a:None,Abort,timeout=.001).open();b.stop_requested.set();b.stream.frame()
 with pytest.raises(Q.InputBoundaryError):b.close_finished()
 with pytest.raises(Q.InputBoundaryError):b.close_finished()
 assert not b.closed and b.stream.calls.count('close')==1

def test_stopflag_precedes_delegate_lock():
 called=[];b=Q.QuiescentInput(Device,lambda *a:called.append('delegate'),Abort,timeout=.001).open();called.clear();b.stop_requested.set()
 with pytest.raises(Abort):b.callback(None,None,None,None)
 assert called==[]


def test_integrated_cycle_three_times():
    import threading,time
    run_input_cycle=Q.run_input_cycle
    QuiescentInput=Q.QuiescentInput
    for _ in range(3):
        events=[];done=threading.Event()
        class Device:
            closed=False
            def __init__(self,callback,finished_callback,**kw):self.callback=callback;self.finish=finished_callback
            def start(self):
                def frames():
                    while True:
                        try:self.callback(None,0,None,None)
                        except Abort:
                            events.append('abort');self.finish();done.set();return
                        time.sleep(.001)
                threading.Thread(target=frames,daemon=True).start()
            def stop(self,**kw):assert done.is_set();events.append('stop')
            def close(self,**kw):events.append('close');self.closed=True
        boundary=QuiescentInput(Device,lambda *args:None,Abort,timeout=.1)
        until=time.monotonic()+.015
        run_input_cycle(boundary,lambda:time.monotonic()<until,lambda:events.append('open'),lambda:events.append('ACK'),lambda _:pytest.fail('unexpected fault'),lambda _:time.sleep(.002))
        assert events==['open','abort','stop','close','ACK']


def test_integrated_missing_finish_retains_owner():
    run_input_cycle=Q.run_input_cycle
    QuiescentInput=Q.QuiescentInput
    class Halt(Exception):pass
    events=[]
    class Device:
        closed=False
        def __init__(self,callback,finished_callback,**kw):self.callback=callback
        def start(self):self.callback(None,0,None,None)
        def stop(self,**kw):events.append('UNSAFE_STOP')
        def close(self,**kw):events.append('UNSAFE_CLOSE')
    boundary=QuiescentInput(Device,lambda *args:None,Abort,timeout=.001)
    def fault(reason):events.append('hold');raise Halt()
    with pytest.raises(Halt):run_input_cycle(boundary,lambda:False,lambda:None,lambda:events.append('ACK'),fault,lambda _:None)
    assert events==['hold'] and boundary.stream is not None and not boundary.closed
