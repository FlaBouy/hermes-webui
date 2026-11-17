import importlib.util
from pathlib import Path
import json,time,datetime
import pytest


def module():
    spec=importlib.util.spec_from_file_location('managed_health_under_test',Path(__file__).parents[1]/'api/managed_health.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod


def test_stale_and_future_timestamps_never_healthy(tmp_path):
    m=module();p=tmp_path/'state.json';spec={'kind':'json_file','path':str(p),'timestamp':'at','max_age_seconds':20,'summary':'Fresh'}
    p.write_text(json.dumps({'at':time.time()-100}));assert m.probe(spec)[0]=='stale'
    for stamp in [time.time()+100,float('nan'),float('inf'),None,'2026-10-22T12:00:00']:
        p.write_text(json.dumps({'at':stamp}))
        with pytest.raises(ValueError):m.probe(spec)


def test_fresh_file_with_error_not_healthy(tmp_path):
    m=module();p=tmp_path/'state.json';p.write_text(json.dumps({'at':time.time(),'status':'error'}))
    assert m.probe({'kind':'json_file','path':str(p),'timestamp':'at','summary':'Fresh'})[0]=='failing'


def test_project_root_ready_does_not_hide_failed_receipts(tmp_path):
    m=module();p=tmp_path/'root.json';r=tmp_path/'receipts.json';p.write_text(json.dumps({'at':time.time(),'state':'READY'}));r.write_text(json.dumps({'a':{'state':'FAILED'},'b':{'state':'NEEDS_REVIEW'}}))
    state,summary,evidence=m.probe({'kind':'project_review','path':str(p),'timestamp':'at','expect':{'state':'READY'},'receipts':str(r),'summary':'Ready'})
    assert state=='degraded' and evidence['receipt_states']=={'FAILED':1,'NEEDS_REVIEW':1}


@pytest.mark.parametrize('url',['http://example.com/health','https://127.0.0.1/health','http://localhost/health','http://user:pass@127.0.0.1/health','http://127.0.0.1/health?command=run'])
def test_probe_never_contacts_remote_or_credentialed_urls(url):
    m=module()
    with pytest.raises(ValueError,match='loopback'):m.probe({'kind':'http_json','url':url,'expect':{'ok':True}})


def test_http_assertions_fail_closed(monkeypatch):
    m=module()
    class Response:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self,n):return b'{"ok":1}'
    class Opener:
        def open(self,*a,**kw):return Response()
    monkeypatch.setattr(m.urllib.request,'build_opener',lambda *a:Opener())
    with pytest.raises(ValueError,match='assertion'):m.probe({'kind':'http_json','url':'http://127.0.0.1/health','expect':{'ok':True}})


def test_missing_probe_and_failed_probe_truthful(tmp_path):
    m=module();row={'application_status':'Unknown'};errors=[];m.observe({},row,errors)
    assert row['health_state']=='unverified' and row['application_status']=='Unknown'
    m.observe({'health_probe':{'kind':'json_file','path':str(tmp_path/'missing'),'timestamp':'at','summary':'ok'}},row,errors)
    assert row['health_state']=='unverified' and errors


def test_redirects_refused():
    m=module()
    with pytest.raises(ValueError,match='redirect'):m.NoRedirect().redirect_request(None,None,302,'',{},'http://example.com')


def test_inspected_idle_does_not_claim_delivery():
    m=module();row={};m.observe({'verification':{'classification':'intentionally_idle','finding':'At EOF','blocker':'Delivery unverified'}},row,[])
    assert row['health_state']=='intentionally_idle' and row['health_limitation']=='Delivery unverified'

@pytest.mark.parametrize('code,state',[(503,'failing'),(403,'unverified')])
def test_http_failure_is_separate_from_authorization_block(monkeypatch,code,state):
    m=module();monkeypatch.setattr(m,'probe',lambda spec:(_ for _ in ()).throw(m.urllib.error.HTTPError('http://127.0.0.1/health',code,'blocked',{},None)))
    row={};errors=[];m.observe({'health_probe':{}},row,errors)
    # An empty spec deliberately means no probe.
    m.observe({'health_probe':{'kind':'http_json'}},row,errors)
    assert row['health_state']==state and errors


def test_dashboard_does_not_hide_real_alarm_or_use_legacy_source(tmp_path):
    m=module();p=tmp_path/'feed.json';spec={'kind':'dashboard_feed','path':str(p),'timestamp':'updated_epoch','summary':'Fresh'}
    p.write_text(json.dumps({'updated_epoch':time.time(),'rag_jarvis_kb':{'state':'ALARM','watcher_details':{'project':{'source':'project-review'}}}}))
    state,text,evidence=m.probe(spec);assert state=='degraded' and 'current RAG' in text
    p.write_text(json.dumps({'updated_epoch':time.time(),'rag_jarvis_kb':{'state':'INACTIVE','watcher_details':{'project':{'source':'project.json'}}}}))
    assert 'retired' in m.probe(spec)[1]
