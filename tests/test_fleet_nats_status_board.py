import copy
import importlib
import json
import os
from pathlib import Path
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.environ.get('NATS_SOURCE_ROOT', str(Path(__file__).resolve().parents[1])))
from api.fleet_nats import runtime
from api.fleet_nats.catalog import status_recipient


def config(tmp_path):
    return dict(receipt_root=str(tmp_path), expected_node='SMEDLEY', source_sha256='test')


def test_existing_commissioned_worker_mappings():
    assert status_recipient('THUNDERDOME') == 'TD'
    assert status_recipient('PROMETHEUS') == 'PROMETHEUS'
    with pytest.raises(PermissionError):
        status_recipient('PLATO')


def test_inventory_includes_registry_only_nodes_without_inventing_routes(monkeypatch, tmp_path):
    inv = importlib.import_module('api.fleet_nats.inventory')
    import api.biggy_fleet as fleet
    # The same machine registry used by existing fleet status owns membership.
    monkeypatch.setattr(fleet, '_REGISTRY_ROOT', tmp_path)
    (tmp_path/'machines.json').write_text(json.dumps({'schema':'fleet_machine_registry_v2',
        'machines':[{'id':x} for x in ['THUNDERDOME','PROMETHEUS','PLATO','UNCOMMISSIONED']]}))
    machines, digest = inv.registered_machines()
    assert [x['id'] for x in machines] == ['THUNDERDOME','PROMETHEUS','PLATO','UNCOMMISSIONED']
    assert machines[1]['expected_offline'] is True
    assert machines[2]['transport'] == 'ssh'
    assert machines[3]['transport'] == 'unsupported'
    assert len(digest) == 64


def test_all_registered_nodes_visible_before_first_request(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, 'registered_machines', lambda: ([{'id':x} for x in ['HAL9000','THUNDERDOME','PROMETHEUS','PLATO']], 'abc'))
    snap = runtime.StatusRuntime(config(tmp_path)).snapshot('owner')
    assert [x['id'] for x in snap['machines']] == ['HAL9000','THUNDERDOME','PROMETHEUS','PLATO']
    assert snap['observations'] == []
    assert snap['can_refresh'] is True


def test_registry_unavailable_disables_new_checks_without_fake_default_fleet(monkeypatch, tmp_path):
    def missing(): raise OSError('registry offline')
    monkeypatch.setattr(runtime, 'registered_machines', missing)
    r = runtime.StatusRuntime(config(tmp_path))
    assert r.snapshot('owner')['inventory_state'] == 'unavailable'
    assert r.snapshot('owner')['can_refresh'] is False
    with pytest.raises(ValueError): r.request('owner', str(uuid.uuid4()))
    assert list(r.batches.root.glob('*.intent.json')) == []


def make_row(role, correlation, state='completed', **extra):
    recipient={'HAL9000':'HAL','SMEDLEY':'SMEDLEY','THUNDERDOME':'TD','PROMETHEUS':'PROMETHEUS'}[role]
    return dict(role=role,correlation_id=correlation,state=state,acknowledged=True,
        authority='transport_observation_only',elapsed_ms=10,
        receipt=dict(status='COMPLETED',sender=recipient,recipient='SMEDLEY',task_id=correlation,
            message_id=str(uuid.uuid4()),created_at='2026-10-28T14:00:00Z'), **extra)


def test_correlated_four_worker_results_and_wrong_sender_rejected(tmp_path):
    roles=['HAL9000','SMEDLEY','THUNDERDOME','PROMETHEUS']
    correlations={x:'corr-'+x for x in roles}
    r=runtime.StatusRuntime(config(tmp_path),clock=lambda:1793196001)
    intent=dict(correlations=correlations,issued_at=1793195999)
    rows=[make_row(x,correlations[x]) for x in roles]
    value=dict(schema='biggy.fleet-nats.helper-result.v1',sender='SMEDLEY',source_sha256='test',observations=rows)
    result=r._validate(value,intent)
    assert len(result)==4
    assert all(x['acknowledged'] is True and x['receipt_created_at'] for x in result)
    assert next(x for x in result if x['role']=='THUNDERDOME')['recipient']=='TD'
    wrong=copy.deepcopy(value);wrong['observations'][2]['receipt']['sender']='SMEDLEY'
    with pytest.raises(ValueError): r._validate(wrong,intent)
    noack=copy.deepcopy(value);noack['observations'][3]['acknowledged']=False
    with pytest.raises(ValueError): r._validate(noack,intent)


def test_legacy_two_node_trace_remains_valid(tmp_path):
    r=runtime.StatusRuntime(config(tmp_path),clock=lambda:1793196001)
    correlations={x:'old-'+x for x in ['HAL9000','SMEDLEY']}
    v=dict(schema='biggy.fleet-nats.helper-result.v1',sender='SMEDLEY',source_sha256='test',
        observations=[make_row(x,c) for x,c in correlations.items()])
    assert len(r._validate(v,dict(correlations=correlations,issued_at=1793195999)))==2


def test_uncertain_batch_hold_and_replay_preserved(monkeypatch,tmp_path):
    monkeypatch.setattr(runtime,'registered_machines',lambda:([{'id':'THUNDERDOME'}],'abc'))
    r=runtime.StatusRuntime(config(tmp_path));rid=str(uuid.uuid4());key='batch:owner:'+rid
    old=dict(key=key,principal='owner',request_id=rid,issued_at=time.time(),correlations={'HAL9000':'original'})
    r.batches.reserve(key,old)
    assert r.snapshot('owner')['unknown_hold'] is True
    assert r.request('owner',str(uuid.uuid4()))[0]==409
    assert r.request('owner',rid)[0]==200
    assert r.batches.read(key)['intent']['correlations']=={'HAL9000':'original'}


def test_ack_only_retains_uncertain_result_and_failure_details(tmp_path):
    r=runtime.StatusRuntime(config(tmp_path),clock=lambda:1793196001)
    intent=dict(correlations={'THUNDERDOME':'ack-only'},issued_at=1793195999)
    row=dict(role='THUNDERDOME',correlation_id='ack-only',state='unknown',acknowledged=True,
        authority='transport_observation_only',elapsed_ms=8000,reason='completion_timeout')
    value=dict(schema='biggy.fleet-nats.helper-result.v1',sender='SMEDLEY',source_sha256='test',observations=[row])
    checked=r._validate(value,intent)[0]
    assert checked['state']=='unknown' and checked['acknowledged'] is True
    assert checked['reason']=='completion_timeout' and checked['recipient']=='TD'


def test_plato_requires_authenticated_host_and_storage_service_payload():
    m=importlib.import_module('api.fleet_nats.machine_checks')
    report=m.parse_plato_report(b'Plato\ndata\tONLINE\nix-test: Up 2 days (healthy)\n')
    assert m.public_plato_report({'report':report})==dict(pool_count=1,pools_online=1,service_count=1,unhealthy_services=0)
    for raw in [b'HTTP 200',b'WrongHost\ndata\tONLINE\nix-test: Up 2 days\n',b'Plato\n']:
        with pytest.raises(ValueError): m.parse_plato_report(raw)


@pytest.mark.asyncio
async def test_offline_worker_is_not_queued_and_trace_preserves_skip(monkeypatch, tmp_path):
    from types import SimpleNamespace
    helper=importlib.import_module('api.fleet_nats.helper')
    calls=[]
    class JS:
        async def get_last_msg(self, *args, **kwargs):
            return SimpleNamespace(data=json.dumps(dict(node='PROMETHEUS',status='ONLINE',
                timestamp='2020-01-01T00:00:00Z',services={'fleet_worker':'online'})).encode())
    class Transport:
        client=SimpleNamespace(node='SMEDLEY')
        bus=SimpleNamespace(js=JS())
        async def close(self): pass
        async def send_status(self, intent): calls.append(intent)
        async def trace(self, correlation): raise AssertionError('offline trace should use retained report')
    async def connect(_): return Transport()
    monkeypatch.setattr(helper.ExistingFleetTransport,'connect',connect)
    value=dict(schema='biggy.fleet-nats.helper.v1',mode='refresh',request_id=str(uuid.uuid4()),
        correlations={'PROMETHEUS':'offline-check'},fleet_config='existing',receipt_root=str(tmp_path),
        expected_node='SMEDLEY',source_sha256=helper.source_digest())
    first=await helper.execute(value)
    assert first['observations'][0]['state']=='unavailable'
    assert first['observations'][0]['reason']=='no_recent_worker_heartbeat'
    assert calls==[]
    second=await helper.execute(dict(value,mode='trace'))
    assert second['observations']==first['observations']
    assert calls==[]


@pytest.mark.asyncio
async def test_uncommissioned_node_is_visible_without_transport_io(monkeypatch,tmp_path):
    helper=importlib.import_module('api.fleet_nats.helper')
    async def forbidden(_): raise AssertionError('no transport may be invented')
    monkeypatch.setattr(helper.ExistingFleetTransport,'connect',forbidden)
    value=dict(schema='biggy.fleet-nats.helper.v1',mode='refresh',request_id=str(uuid.uuid4()),
        correlations={'NEW_NODE':'unsupported-check'},fleet_config='existing',receipt_root=str(tmp_path),
        expected_node='SMEDLEY',source_sha256=helper.source_digest())
    row=(await helper.execute(value))['observations'][0]
    assert row['state']=='unsupported' and row['reason']=='no_commissioned_communications_route'


@pytest.mark.asyncio
async def test_ack_survives_completion_timeout(tmp_path):
    from api.fleet_nats.adapter import FleetStatusAdapter
    from api.fleet_nats.journal import TransportJournal
    from datetime import datetime, timezone
    class Transport:
        async def send_status(self, intent): self.intent=intent
        async def trace(self, correlation):
            return dict(receipts=[dict(task_id=correlation,sender='TD',recipient='SMEDLEY',
                status='ACKNOWLEDGED',created_at=datetime.now(timezone.utc).isoformat(),message_id=str(uuid.uuid4()))])
    adapter=FleetStatusAdapter(Transport(),TransportJournal(tmp_path),sender='SMEDLEY',enabled_roles=['THUNDERDOME'])
    row=await adapter.request('THUNDERDOME','only-ack',timeout=0.1)
    assert row['state']=='unknown' and row['acknowledged'] is True
    assert row['reason']=='completion_timeout' and row['ack_created_at'] and row['ack_receipt_message_id']
