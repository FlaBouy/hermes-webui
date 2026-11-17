import hashlib
import json
from pathlib import Path
from datetime import datetime
import pytest
from api.security_gate.core_attest import qualified,URL
from tests.test_security_gate_local_runtime import local_gate as local_gate


def enrolled(e):
    policy=Path(__file__).resolve().parents[1]/'api/security_gate/core_egress.cjs';sha=hashlib.sha256(policy.read_bytes()).hexdigest()
    graph={'version':'fixture-v1','nodes':[],'connections':{}};digest=hashlib.sha256(json.dumps({'nodes':[],'connections':{}},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    config={'schema':'biggy.local-core.enrollment.v1','url':URL,'container':'biggy-pa-core','image_id':'fixture-image','policy_sha256':sha,'workflow_id':'cD6uUqpzXQl3n3iU','workflow_version':'fixture-v1','workflow_sha256':digest}
    p=e.root/'core-local.json';p.write_text(json.dumps(config));p.chmod(0o600)
    start='2026-10-22T15:00:00.000Z';millis=datetime.fromisoformat(start.replace('Z','+00:00')).timestamp()*1000
    values={'endpoint':'unix:///Users/rick/.colima/default/docker.sock','meta':{'image':'fixture-image','running':True,'started':start,'ports':{'5678/tcp':[{'HostPort':'5680'}]}},'probe':{'sha':sha,'main':{'pid':7,'receipt':{'pid':7,'policy_sha256':sha,'started':millis+500}}},'graph':graph}
    def runner(args,input=None):
        if args[1:3]==['context','inspect']:return values['endpoint']
        if 'inspect' in args:return json.dumps(values['meta'])
        if 'node' in args:return json.dumps(values['probe'])
        assert input and 'SELECT' in input;return json.dumps(values['graph'])
    return values,runner


def test_attested_local_core_requires_actual_pinned_vm_process_and_published_graph(local_gate):
    e=local_gate;values,runner=enrolled(e)
    assert qualified(e.runtime,URL,runner=runner)
    assert not qualified(e.runtime,'http://127.0.0.1:9999',runner=runner)

@pytest.mark.parametrize('change',['context','image','port','no-receipt','stale-receipt','node-policy','graph-version','graph-content'])
def test_changed_or_unqualified_core_fails_closed(local_gate,change):
    e=local_gate;values,runner=enrolled(e)
    if change=='context':values['endpoint']='ssh://remote.invalid'
    elif change=='image':values['meta']['image']='changed-image'
    elif change=='port':values['meta']['ports']={}
    elif change=='no-receipt':values['probe']['main']=None
    elif change=='stale-receipt':values['probe']['main']['receipt']['started']-=120000
    elif change=='node-policy':values['probe']['sha']='changed'
    elif change=='graph-version':values['graph']['version']='changed'
    else:values['graph']['nodes']=[{'url':'https://foreign.invalid'}]
    assert not qualified(e.runtime,URL,runner=runner)
