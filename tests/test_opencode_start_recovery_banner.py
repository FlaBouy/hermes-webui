import importlib.util
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from urllib.parse import urlparse
import pytest

ROOT=Path(os.environ.get('BANNER_CANDIDATE',Path(__file__).resolve().parents[1]))


def routes_module():
    spec=importlib.util.spec_from_file_location('api.routes_banner_candidate',ROOT/'api/routes.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('phase',['starting','submitted','unresolved'])
def test_status_preserves_hold_and_exposes_exact_native_identity(monkeypatch,phase):
    from api import opencode_start_gate,opencode_recovery
    routes=routes_module()
    monkeypatch.setattr(routes,'get_session',lambda *a,**kw:SimpleNamespace(profile='biggy'))
    monkeypatch.setattr(routes,'_session_visible_to_active_profile',lambda *a:True)
    monkeypatch.setattr(routes,'j',lambda h,data,**kw:data)
    row={'session_id':'gui','request_id':'original','stream_id':'stream','state':'accepted'}
    monkeypatch.setattr(opencode_start_gate,'store',lambda p:SimpleNamespace(observe=lambda *a:row,current=lambda *a:row))
    monkeypatch.setattr(opencode_recovery,'status',lambda *a:{'held':True,'phase':phase,'stream_id':'stream','request_id':'original'})
    data=routes.handle_get(SimpleNamespace(),urlparse('/api/opencode/start-reservation?session_id=gui&request_id=original'))
    assert data['held'] is True and data['state']=='accepted'
    assert data['native_phase']==phase and data['native_stream_id']=='stream' and data['native_request_id']=='original'
    assert data['requested_state']=='accepted' and data['requested_draft'] is None


def test_real_banner_code_distinguishes_connected_from_uncertain():
    result=subprocess.run(['node',str(ROOT/'tests/opencode_start_recovery_banner.mjs'),str(ROOT/'static/opencode-start-recovery.js')],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('failure_at,expected_status',[('session',404),('journal',503),('native',503)])
def test_missing_session_is_distinct_from_status_failure(monkeypatch,failure_at,expected_status):
    from api import opencode_start_gate,opencode_recovery
    routes=routes_module()
    def missing(*args,**kwargs):
        raise KeyError('missing')
    monkeypatch.setattr(routes,'get_session',missing if failure_at=='session' else lambda *a,**kw:SimpleNamespace(profile='biggy'))
    monkeypatch.setattr(routes,'_session_visible_to_active_profile',lambda *a:True)
    monkeypatch.setattr(routes,'bad',lambda h,message,status:(status,{'error':message}))
    monkeypatch.setattr(routes,'j',lambda h,data,**kw:(kw.get('status',200),data))
    journal=SimpleNamespace(current=missing if failure_at=='journal' else lambda *a:None)
    monkeypatch.setattr(opencode_start_gate,'store',lambda p:journal)
    monkeypatch.setattr(opencode_recovery,'status',missing if failure_at=='native' else lambda *a:{})
    status,data=routes.handle_get(SimpleNamespace(),urlparse('/api/opencode/start-reservation?session_id=missing'))
    assert status==expected_status
    if failure_at=='session':
        assert data['error']=='Session not found'
    else:
        assert data=={'held':True,'error':'admission_status_unavailable'}
