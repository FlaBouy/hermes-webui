import json
import os
from pathlib import Path
import sys
import uuid

import pytest

sys.path.insert(0,os.environ.get('NATS_SOURCE_ROOT',str(Path(__file__).resolve().parents[1])))
from api.fleet_nats import runtime
from api.fleet_nats.adapter import FleetStatusAdapter

EVIDENCE=Path(__file__).parent/'fixtures/fleet-nats-td-clock-20261028.json'


def test_actual_td_receipts_are_accepted_with_existing_five_second_clock_budget():
    r=json.loads(EVIDENCE.read_text())
    # Original per-role fence, not a reconstructed request timestamp.
    issued=1793197094.284297
    terminal,ack,error=FleetStatusAdapter._receipts(r['trace'],r['correlation'],'SMEDLEY','TD',issued)
    assert error is None and ack is True
    assert terminal['message_id']=='969167a8-ec7a-408d-bb14-76645e60fc3e'


def test_clock_budget_does_not_admit_stale_or_foreign_receipts():
    r=json.loads(EVIDENCE.read_text())
    for offset in (6,600):
        _,_,error=FleetStatusAdapter._receipts(r['trace'],r['correlation'],'SMEDLEY','TD',1793197094.284297+offset)
        assert error=='receipt_time_outside_request'
    terminal,ack,error=FleetStatusAdapter._receipts(r['trace'],str(uuid.uuid4()),'SMEDLEY','TD',1793197094.284297)
    assert terminal is None and ack is False and error is None


def setup_batch(tmp_path,*,trace):
    record=json.loads((Path(__file__).parent/'fixtures/fleet-nats-partial-batch-20261028.json').read_text())
    r=runtime.StatusRuntime(dict(receipt_root=str(tmp_path),source_sha256='test',expected_node='SMEDLEY'))
    i=record['intent'];r.batches.reserve(i['key'],i);r.batches.finish(i['key'],record['outcome'])
    if trace:
        t=dict(key='trace:'+str(uuid.uuid4()),batch_key=i['key'],principal=i['principal'],request_id=i['request_id'],observed_at=1793197115)
        r.traces.reserve(t['key'],t);r.traces.finish(t['key'],record['outcome'])
    return r,i


@pytest.mark.parametrize('trace',[False,True])
def test_actual_partial_batch_retains_four_completed_nodes_and_td_reason(tmp_path,trace):
    r,i=setup_batch(tmp_path,trace=trace)
    s=r.snapshot(i['principal']);rows={x['role']:x for x in s['observations']}
    assert len(rows)==5
    assert sum(x['state']=='completed' for x in rows.values())==4
    assert rows['THUNDERDOME']['reason']=='receipt_time_outside_request'
    assert s['unknown_hold'] is True and s['can_refresh'] is False and s['can_trace'] is True
    assert s['request_roles']==list(i['correlations']) and s['request_issued_at']==i['issued_at']
    assert r.request(i['principal'],str(uuid.uuid4()))[0]==409
