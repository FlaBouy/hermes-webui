import importlib.util, json, uuid
from pathlib import Path
import pytest
spec=importlib.util.spec_from_file_location('api.fleet_nats.runtime_candidate', 'work/nats-hold-fix/runtime_candidate.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def setup(tmp_path,state,trace=None):
    r=m.StatusRuntime({'receipt_root':str(tmp_path),'source_sha256':'test'})
    rid=str(uuid.uuid4()); key='batch:owner:'+rid
    i={'key':key,'principal':'owner','request_id':rid,'issued_at':1,'correlations':{}}
    r.batches.reserve(key,i)
    if state is not None:r.batches.finish(key,{'state':state,'observations':[]})
    if trace is not None:
        t={'key':'trace:'+str(uuid.uuid4()),'batch_key':key,'principal':'owner','request_id':rid,'observed_at':2}
        r.traces.reserve(t['key'],t);r.traces.finish(t['key'],{'state':trace,'observations':[]})
    return r

@pytest.mark.parametrize('state,trace',[(None,None),('unknown',None),('bogus',None),('unknown','bogus'),('unknown','unknown_hold_cleared_by_owner'),('unknown','unknown'),('unknown','consumed_trace_only')])
def test_bad_states_hold(tmp_path,state,trace):
    r=setup(tmp_path,state,trace); assert r.snapshot('owner')['unknown_hold'] is True
    assert r.request('owner',str(uuid.uuid4()),'refresh')[0]==409

@pytest.mark.parametrize('state,trace',[('completed',None),('failed',None),('unknown','completed'),('unknown','failed')])
def test_terminal_states_clear(tmp_path,state,trace):
    r=setup(tmp_path,state,trace); assert r.snapshot('owner')['unknown_hold'] is False

def test_exact_authorized_disposition_and_tampering():
    folder=Path.home()/'.hermes/webui/fleet-nats-status/receipts/traces'
    found=[]
    for p in folder.glob('*.intent.json'):
        i=json.loads(p.read_text())
        if i.get('record_type')=='owner_disposition' and i.get('request_id')=='15f83585-25bb-4bec-ba07-be33094579d4':
            o=json.loads(p.with_name(p.name.replace('.intent.json','.outcome.json')).read_text()); found.append((i,o))
    assert len(found)==1
    i,o=found[0]; assert m._trace_outcome(i,o)['state']=='unknown_hold_cleared_by_owner'
    assert m._trace_outcome({**i,'request_id':str(uuid.uuid4())},o)['state']=='unknown'
    assert m._trace_outcome(i,{**o,'success_claimed':True})['state']=='unknown'
