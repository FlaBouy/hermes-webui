import threading
from types import SimpleNamespace
from api import pa_parallel_router_trial as trial

def test_trial_is_coordinator_only_and_limited_to_two(monkeypatch):
    monkeypatch.setattr(trial,'_used',0)
    owner=SimpleNamespace(session_id='owner')
    coordinator=SimpleNamespace(session_id=trial.SID)
    assert not trial.eligible(owner,trial.PREFIX+' request')
    assert not trial.eligible(coordinator,'ordinary owner request')
    assert trial.eligible(coordinator,trial.PREFIX+' first')
    assert trial.eligible(coordinator,trial.PREFIX+' second')
    assert not trial.eligible(coordinator,trial.PREFIX+' third')

def test_local_starts_before_native_finishes_and_cannot_dispatch(monkeypatch,tmp_path):
    started=threading.Event();done=threading.Event()
    def local(message,context):
        started.set();done.wait(1)
        return {'ok':True,'seconds':0.01,'execution_authority':False,'candidate':{'lane':'travel'}}
    monkeypatch.setattr(trial,'route_local',local)
    import api.config
    monkeypatch.setattr(api.config,'STATE_DIR',tmp_path)
    calls=[]
    def native():
        assert started.wait(1)
        calls.append('native');done.set()
        return {'reply':'native result'}
    result=trial.run('fixture',{},native)
    assert calls==['native']
    assert result['reply']=='native result'
    assert result['parallel_route_trial']['early_tool_dispatch'] is False
    assert result['parallel_route_trial']['end_to_end_gain_proven'] is False
