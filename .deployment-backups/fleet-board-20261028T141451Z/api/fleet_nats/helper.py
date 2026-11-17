"""Bounded standalone helper for the existing FleetComms Python environment."""
import asyncio
import json
from pathlib import Path
import sys
import uuid

# -I excludes inherited PYTHONPATH/user-site; import only this reviewed package.
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from api.fleet_nats import FleetStatusAdapter, TransportJournal  # noqa: E402
from api.fleet_nats.runtime import ROLES, source_digest  # noqa: E402
from api.fleet_nats.adapter import ID  # noqa: E402
from api.fleet_nats.transport import ExistingFleetTransport  # noqa: E402


async def execute(value):
    if (set(value)!={'schema','mode','request_id','correlations','fleet_config','receipt_root','expected_node','source_sha256'}
            or value['schema']!='biggy.fleet-nats.helper.v1' or value['mode'] not in {'refresh','trace'}
            or value['source_sha256']!=source_digest() or value['expected_node']!='SMEDLEY'
            or not isinstance(value['correlations'],dict) or set(value['correlations'])!=set(ROLES)
            or any(not isinstance(v,str) or not ID.fullmatch(v) for v in value['correlations'].values())
            or not isinstance(value['request_id'],str) or str(uuid.UUID(value['request_id']))!=value['request_id']):
        raise ValueError('finite_helper_input_required')
    transport=await ExistingFleetTransport.connect(value['fleet_config'])
    try:
        if transport.client.node!=value['expected_node']:raise PermissionError('existing_sender_mismatch')
        adapter=FleetStatusAdapter(transport,TransportJournal(value['receipt_root']),
                                  sender=transport.client.node,enabled_roles=ROLES)
        observations=[]
        async with asyncio.timeout(20):
            for role in ROLES:
                operation=adapter.request if value['mode']=='refresh' else adapter.trace
                observations.append(await operation(role,value['correlations'][role],timeout=8))
        return dict(schema='biggy.fleet-nats.helper-result.v1',sender=transport.client.node,
                    source_sha256=source_digest(),observations=observations)
    finally:await transport.close()


if __name__=='__main__':
    raw=sys.stdin.read(8193)
    if len(raw)>8192:raise SystemExit(2)
    try:
        result=asyncio.run(execute(json.loads(raw)))
    except Exception:
        # No broker/config exception text or credentials reach the HTTP process.
        raise SystemExit(3) from None
    sys.stdout.write(json.dumps(result,allow_nan=False))
