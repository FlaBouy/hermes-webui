"""Isolated actual staged coordinator; no listener, browser, hardware, or credentials."""
import importlib.util
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT=Path(__file__).resolve().parents[1]
SOURCE_ROOT=ROOT/'candidate' if (ROOT/'candidate').is_dir() else Path(__file__).resolve().parents[3]
SPEC=importlib.util.spec_from_file_location('api.chief_gui.staged_startup_connect',SOURCE_ROOT/'api/chief_gui/startup_connect.py')
connect=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(connect)
RID='11111111-1111-4111-8111-111111111111'
RID2='22222222-2222-4222-8222-222222222222'


@pytest.fixture
def service(tmp_path,monkeypatch):
    from api.chief_gui import writer_readiness
    now=[1792200000000]
    relay=SimpleNamespace(lock=threading.RLock(),snapshot=None,job=None,owner='17')
    runtime=SimpleNamespace(relay=relay,start=Mock(return_value=relay))
    wakes=[]
    svc=connect.ConnectService(runtime,path=tmp_path/'connect.json',now_ms=lambda:now[0],
                               wake=lambda:wakes.append('wake') or 'chrome_running',safe_attach=lambda:True)
    monkeypatch.setattr(writer_readiness,'writer_identity',lambda relay,**kw: {'verified':True} if relay.snapshot else None)
    svc._binding=lambda headers:('a'*64,'boot')
    yield svc,now,wakes
    if svc.launch_thread:svc.launch_thread.join(timeout=2)
    connect._gate(0)


def test_boot_starts_existing_runtime_and_coalesces_clients(service):
    svc,now,wakes=service
    first=svc.request({'request_id':RID,'trigger':'boot'})
    second=svc.request({'request_id':RID2,'trigger':'reconnect'})
    assert first['phase']==second['phase']=='connecting'
    assert second['request_id']==RID
    svc.launch_thread.join(timeout=2)
    assert wakes==['wake']
    assert svc.runtime.start.call_count==2
    assert svc.poll({})['connect']['request_id']==RID


def test_create_fence_survives_restart_no_repeat(service):
    svc,now,wakes=service
    svc.request({'request_id':RID,'trigger':'boot'})
    assert svc.claim_create({}, {'request_id':RID})=={'allowed':True}
    assert svc.claim_create({}, {'request_id':RID})=={'allowed':False}
    again=connect.ConnectService(svc.runtime,path=svc.path,now_ms=lambda:now[0],wake=lambda:pytest.fail('No restart launch'),safe_attach=lambda:True)
    again._binding=svc._binding
    assert again.poll({})['connect']['allow_create'] is False
    assert again.request({'request_id':RID2,'trigger':'boot'})['request_id']==RID


def test_attachment_ack_is_not_connection_or_green(service):
    svc,now,wakes=service
    svc.request({'request_id':RID,'trigger':'boot'})
    out=svc.result({}, {'request_id':RID,'outcome':'observer_attached'})
    assert out['phase']=='connecting' and out['pending'] is True
    svc.runtime.relay.snapshot={'native_call':{'captured_at_ms':now[0]-2000}}
    assert svc.status()['phase']=='connecting'
    svc.runtime.relay.snapshot['native_call']['captured_at_ms']=now[0]
    assert svc.status()['phase']=='connected'
    now[0]+=2000
    assert svc.status()['phase']=='unavailable'
    assert svc.status()['reason']=='observer_stale'


def test_terminal_or_expired_same_request_never_replays_effect(service):
    svc,now,wakes=service
    svc.request({'request_id':RID,'trigger':'boot'})
    svc.launch_thread.join(timeout=2)
    svc.result({}, {'request_id':RID,'outcome':'target_ambiguous'})
    assert svc.request({'request_id':RID,'trigger':'reconnect'})['phase']=='unavailable'
    assert wakes==['wake']
    svc.request({'request_id':RID2,'trigger':'reconnect'})
    now[0]+=60001
    assert svc.status()['phase']=='unavailable'
    assert svc.poll({})['connect'] is None


def test_custody_refusal_does_not_write_or_wake(service):
    svc,now,wakes=service
    svc.safe_attach=lambda:False
    out=svc.request({'request_id':RID,'trigger':'boot'})
    assert out['reason']=='native_or_text_custody_held'
    assert not svc.path.exists() and not wakes


def test_native_readiness_and_claim_gate_during_connect(monkeypatch):
    spec=importlib.util.spec_from_file_location('api.chief_gui.staged_native_call',SOURCE_ROOT/'api/chief_gui/native_call.py')
    native=importlib.util.module_from_spec(spec);spec.loader.exec_module(native)
    monkeypatch.setitem(sys.modules,'api.chief_gui.startup_connect',connect)
    connect._gate(10**15)
    try:
        assert native.call_active() is True
        assert native.CallService(None)._binding(None,None) is None
    finally:
        connect._gate(0)


def test_fixed_launcher_does_not_open_url_restart_or_read_profiles():
    run=Mock(side_effect=[SimpleNamespace(stdout='/System/irrelevant\n'),SimpleNamespace(stdout='')])
    assert connect.wake_chrome(run)=='chrome_launch_requested'
    assert run.call_args_list[0].args[0]==['/bin/ps','-A','-o','comm=']
    assert run.call_args_list[1].args[0]==['/usr/bin/open','-g','-b','com.google.Chrome']
    assert all('shell' not in row.kwargs for row in run.call_args_list)
    run=Mock(return_value=SimpleNamespace(stdout='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome\n'))
    assert connect.wake_chrome(run)=='chrome_running'
    assert run.call_count==1


def test_invalid_scope_never_starts_runtime(service):
    svc,now,wakes=service
    with pytest.raises(ValueError):svc.request({'request_id':RID,'trigger':'boot','url':'https://elsewhere'})
    svc.runtime.start.assert_not_called()


def test_rebind_requires_old_absence_and_preserves_historical_fences(service):
    svc,now,wakes=service
    relay=svc.runtime.relay
    relay.receipts={'old':{'send_fence':True,'job':{'phase':'unknown'}}}
    relay.gui_owner=('original','parent')
    relay.job={'phase':'unknown','request_id':'historical'}
    original=(repr(relay.receipts),relay.gui_owner,repr(relay.job))
    svc.request({'request_id':RID,'trigger':'reconnect'})
    data={'request_id':RID,'tab_id':'19','document_id':'new-document','previous_observer_id':'17','previous_absent':False}
    assert svc.bind_observer({},data)=={'allowed':False}
    assert relay.owner=='17'
    data['previous_absent']=True
    assert svc.bind_observer({},data)=={'allowed':True}
    assert relay.owner=='19' and relay.snapshot is None
    assert (repr(relay.receipts),relay.gui_owner,repr(relay.job))==original
    assert svc.bind_observer({},data)=={'allowed':False},'Stale previous-owner attestation cannot rebind again'


def test_helper_and_observer_both_pinned(tmp_path,monkeypatch):
    spec=importlib.util.spec_from_file_location('api.chief_gui.staged_writer',SOURCE_ROOT/'api/chief_gui/writer_readiness.py')
    writer=importlib.util.module_from_spec(spec);spec.loader.exec_module(writer)
    extension=SOURCE_ROOT/'integrations/smedley-chief/extension'
    observer=tmp_path/'observer-only.js';observer.write_bytes((extension/'observer-only.js').read_bytes())
    controls=tmp_path/'native-controls.js';controls.write_bytes((extension/'native-controls.js').read_bytes())
    monkeypatch.setattr(writer,'WRITER_PATH',observer)
    assert writer.source_current(writer.EXPECTED_WRITER_SHA256)
    controls.write_text('modified public helper')
    assert not writer.source_current(writer.EXPECTED_WRITER_SHA256)
