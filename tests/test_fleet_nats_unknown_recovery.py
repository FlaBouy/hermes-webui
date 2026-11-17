"""Reproduce a saved batch whose helper timed out before any per-role fence."""
import json
import uuid
from types import SimpleNamespace

import pytest
from api.fleet_nats import runtime


@pytest.mark.asyncio
async def test_missing_role_fences_return_individual_unknown_without_io(monkeypatch, tmp_path):
    from api.fleet_nats import helper
    class Transport:
        client = SimpleNamespace(node='SMEDLEY')
        async def close(self): pass
        async def trace(self, correlation): raise AssertionError('missing fence must not perform I/O')
        async def send_status(self, intent): raise AssertionError('trace must never publish')
    async def connect(_): return Transport()
    monkeypatch.setattr(helper.ExistingFleetTransport, 'connect', connect)
    value = dict(schema='biggy.fleet-nats.helper.v1', mode='trace', request_id=str(uuid.uuid4()),
        correlations={'SMEDLEY':'original-smedley','HAL9000':'original-hal','PLATO':'original-nas'},
        fleet_config='existing', receipt_root=str(tmp_path), expected_node='SMEDLEY',
        source_sha256=helper.source_digest())
    result = await helper.execute(value)
    assert len(result['observations']) == 3
    rows = {r['role']:r for r in result['observations']}
    assert rows['SMEDLEY']['reason'] == 'unknown_correlation_no_io'
    assert rows['HAL9000']['state'] == 'unknown'
    assert rows['PLATO']['reason'] == 'retained_ssh_report_missing'
    assert not list(tmp_path.glob('*.json'))


def saved_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime,'registered_machines',lambda:([{'id':'SMEDLEY','transport':'nats'}],'registry'))
    r = runtime.StatusRuntime(dict(receipt_root=str(tmp_path), expected_node='SMEDLEY', source_sha256='test'))
    rid = str(uuid.uuid4()); key='batch:owner:'+rid
    intent=dict(key=key,principal='owner',request_id=rid,issued_at=r.clock(),correlations={'SMEDLEY':'original'})
    r.batches.reserve(key,intent)
    r.batches.finish(key,dict(state='unknown',reason='TimeoutExpired',observations=[]))
    tracekey='trace:'+str(uuid.uuid4())
    r.traces.reserve(tracekey,dict(key=tracekey,batch_key=key,principal='owner',request_id=rid,observed_at=r.clock()))
    r.traces.finish(tracekey,dict(state='unknown',reason='RuntimeError',observations=[]))
    return r,rid,key


def image(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*.json')}


def test_owner_close_preserves_unknown_and_never_dispatches(tmp_path,monkeypatch):
    r,rid,key=saved_unknown(tmp_path,monkeypatch)
    before=image(tmp_path)
    token=r.snapshot('owner')['recovery_token']
    assert r.request('owner',str(uuid.uuid4()))[0]==409
    code,snap=r.abandon_unknown('owner',rid,token)
    assert code==200 and not snap['unknown_hold'] and snap['can_refresh']
    assert snap['state']=='abandoned_unknown' and snap['outcome_known'] is False
    assert snap['observations']==[] and snap['owner_decision']['reason']=='owner_closed_unknown_without_replay'
    for name,body in before.items():assert (tmp_path/name).read_bytes()==body
    assert r.batches.read(key)['outcome']['state']=='unknown'
    assert len(list(r.decisions.root.glob('*.intent.json')))==1
    def forbidden(*a):raise AssertionError('closing/tracing old batch must not run helper')
    r.runner=forbidden
    after_close=image(tmp_path)
    assert r.abandon_unknown('owner',rid,token)[0]==200
    assert r.request('owner',rid,'trace')[0]==200
    assert r.request('owner',rid,'refresh')[0]==200
    assert image(tmp_path)==after_close
    # A new owner click uses a fresh identity; a consumed old identity never dispatches.
    starts=[]
    class Thread:
        def __init__(self,target,args,**kw):self.target,self.args=target,args
        def start(self):starts.append(self.args)
    monkeypatch.setattr(runtime.threading,'Thread',Thread)
    new=str(uuid.uuid4());assert r.request('owner',new)[0]==202
    assert r.request('owner',new)[0]==200
    assert len(list(r.batches.root.glob('*.intent.json')))==2
    assert len(starts)==1
    assert r.batches.read(key)['intent']['correlations']=={'SMEDLEY':'original'}


def test_close_refuses_wrong_owner_stale_token_running_and_untraced(tmp_path,monkeypatch):
    r,rid,key=saved_unknown(tmp_path,monkeypatch)
    token=r.snapshot('owner')['recovery_token']
    with pytest.raises(ValueError):r.abandon_unknown('different-owner',rid,token)
    with pytest.raises(ValueError):r.abandon_unknown('owner',rid,'0'*64)
    r.running=key
    assert r.abandon_unknown('owner',rid,token)[0]==409
    r.running=None
    # A newer trace invalidates the decision token shown to the browser.
    t='trace:'+str(uuid.uuid4());r.traces.reserve(t,dict(key=t,batch_key=key,principal='owner',request_id=rid,observed_at=r.clock()+1))
    r.traces.finish(t,dict(state='unknown',observations=[],reason='newer_trace'))
    with pytest.raises(ValueError):r.abandon_unknown('owner',rid,token)
    assert r.snapshot('owner')['unknown_hold']
    assert not list(r.decisions.root.glob('*.intent.json'))


def test_owner_decision_survives_reload_but_corruption_holds(tmp_path,monkeypatch):
    r,rid,key=saved_unknown(tmp_path,monkeypatch)
    r.abandon_unknown('owner',rid,r.snapshot('owner')['recovery_token'])
    reloaded=runtime.StatusRuntime(r.config)
    assert not reloaded.snapshot('owner')['unknown_hold']
    p=next(r.decisions.root.glob('*.intent.json'));v=json.loads(p.read_text());v['request_id']=str(uuid.uuid4());p.write_text(json.dumps(v))
    with pytest.raises(ValueError):reloaded.snapshot('owner')


def test_real_unknown_and_completed_keep_distinct_contracts(tmp_path,monkeypatch):
    r,rid,key=saved_unknown(tmp_path,monkeypatch)
    assert r.snapshot('owner')['can_abandon_unknown']
    other=str(uuid.uuid4());k='batch:owner:'+other
    r.batches.reserve(k,dict(key=k,principal='owner',request_id=other,issued_at=r.clock()+1,correlations={}))
    r.batches.finish(k,dict(state='completed',observations=[]))
    # Unknown takes priority; a separate success is not the old check's completion.
    assert r.snapshot('owner')['request_id']==rid
    with pytest.raises(ValueError):r.abandon_unknown('owner',other,r.snapshot('owner')['recovery_token'])
    assert r.snapshot('different-owner')['owner_recovery_hold']


def test_untraced_and_other_owner_holds_are_not_released(tmp_path,monkeypatch):
    r,rid,key=saved_unknown(tmp_path,monkeypatch)
    # A different unresolved batch must continue to hold all new checks.
    other=str(uuid.uuid4());k='batch:someone-else:'+other
    r.batches.reserve(k,dict(key=k,principal='someone-else',request_id=other,issued_at=r.clock(),correlations={'SMEDLEY':'other'}))
    r.abandon_unknown('owner',rid,r.snapshot('owner')['recovery_token'])
    assert r.snapshot('owner')['unknown_hold'] and r.snapshot('owner')['owner_recovery_hold']
    assert r.request('owner',str(uuid.uuid4()))[0]==409
    assert not r.snapshot('someone-else')['can_abandon_unknown']
    with pytest.raises(ValueError):r.abandon_unknown('someone-else',other,'0'*64)


@pytest.mark.parametrize('authenticated,same_origin,csrf,expected',[(False,True,True,403),(True,False,True,403),(True,True,False,403),(True,True,True,200)])
def test_recovery_http_reuses_owner_provenance_csrf(monkeypatch,tmp_path,authenticated,same_origin,csrf,expected):
    import sys
    from api.fleet_nats import http
    r,rid,key=saved_unknown(tmp_path,monkeypatch)
    token=r.snapshot('owner')['recovery_token']
    monkeypatch.setattr(http,'auth_context',lambda h:('owner' if authenticated else None,'biggy','test-cookie'))
    monkeypatch.setattr(http,'current_runtime',lambda:r)
    monkeypatch.setitem(sys.modules,'api.routes',SimpleNamespace(
        _check_same_origin_browser_request=lambda *a,**k:same_origin,_check_csrf=lambda *a:csrf))
    def respond(h,value,status=200):return status,value
    code,value=http.handle_existing_post(SimpleNamespace(command='POST'),SimpleNamespace(path=http.REFRESH,query=''),
        dict(request_id=rid,mode='abandon_unknown',recovery_token=token),respond)
    assert code==expected
    assert r.batches.read(key)['outcome']['state']=='unknown'
    assert bool(list(r.decisions.root.glob('*.intent.json')))==(expected==200)


@pytest.mark.asyncio
async def test_partial_trace_retains_real_completion_beside_missing_role(monkeypatch,tmp_path):
    from datetime import datetime,timezone
    from api.fleet_nats import helper
    from api.fleet_nats.journal import TransportJournal
    now=datetime.now(timezone.utc)
    journal=TransportJournal(tmp_path)
    journal.reserve('SMEDLEY:SMEDLEY:retained',dict(correlation_id='retained',sender='SMEDLEY',
        role='SMEDLEY',recipient='SMEDLEY',issued_at=now.timestamp()-1))
    class Transport:
        client=SimpleNamespace(node='SMEDLEY')
        async def close(self):pass
        async def send_status(self,intent):raise AssertionError('trace published')
        async def trace(self,correlation):
            assert correlation=='retained'
            return {'receipts':[dict(task_id=correlation,sender='SMEDLEY',recipient='SMEDLEY',
                status=status,created_at=now.isoformat(),message_id=str(uuid.uuid4())) for status in ['ACKNOWLEDGED','COMPLETED']]}
    async def connect(_):return Transport()
    monkeypatch.setattr(helper.ExistingFleetTransport,'connect',connect)
    value=dict(schema='biggy.fleet-nats.helper.v1',mode='trace',request_id=str(uuid.uuid4()),
        correlations={'SMEDLEY':'retained','HAL9000':'missing'},fleet_config='existing',receipt_root=str(tmp_path),
        expected_node='SMEDLEY',source_sha256=helper.source_digest())
    out=await helper.execute(value)
    assert out['observations'][0]['state']=='completed' and out['observations'][0]['acknowledged']
    assert out['observations'][1]['state']=='unknown'
    r=runtime.StatusRuntime(dict(receipt_root=str(tmp_path/'batch'),expected_node='SMEDLEY',source_sha256=helper.source_digest()))
    checked=r._validate(out,dict(correlations=value['correlations'],issued_at=now.timestamp()-1))
    assert [x['state'] for x in checked]==['completed','unknown']
