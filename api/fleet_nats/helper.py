"""Bounded helper for existing commissioned Fleet workers and PLATO reporting."""
import asyncio
import json
from pathlib import Path
import sys
import time
import uuid
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.fleet_nats import FleetStatusAdapter, TransportJournal  # noqa: E402
from api.fleet_nats.runtime import source_digest  # noqa: E402
from api.fleet_nats.inventory import NATS_RECIPIENTS, MACHINE_ID  # noqa: E402
from api.fleet_nats.machine_checks import plato_status  # noqa: E402
from api.fleet_nats.adapter import ID  # noqa: E402
from api.fleet_nats.transport import ExistingFleetTransport  # noqa: E402


def unavailable(role, correlation, reason, **extra):
    return dict(role=role, correlation_id=correlation, state='unavailable', reason=reason,
                authority='transport_observation_only', acknowledged=False, **extra)


async def worker_check(transport, adapter, role, correlation, mode):
    if mode == 'refresh':
        # Read only the latest existing record; scanning all retained heartbeat
        # history can follow a continuously growing stream indefinitely.
        try:
            async with asyncio.timeout(3):
                msg = await transport.bus.js.get_last_msg('FLEET_STATUS',
                    subject='fleet.heartbeat.' + NATS_RECIPIENTS[role])
            hb = json.loads(msg.data)
            stamp = datetime.fromisoformat(hb['timestamp'].replace('Z', '+00:00'))
            age = time.time() - stamp.timestamp()
            valid = (stamp.utcoffset() is not None and hb.get('node') == NATS_RECIPIENTS[role]
                     and hb.get('status') == 'ONLINE' and hb.get('services', {}).get('fleet_worker') == 'online'
                     and -5 <= age <= 45)
            if not valid:
                return unavailable(role, correlation, 'no_recent_worker_heartbeat', heartbeat_at=hb.get('timestamp'))
        except Exception:
            return unavailable(role, correlation, 'worker_heartbeat_unavailable')
    operation = adapter.request if mode == 'refresh' else adapter.trace
    return await operation(role, correlation, timeout=8)


async def execute(value):
    if (set(value) != {'schema','mode','request_id','correlations','fleet_config','receipt_root','expected_node','source_sha256'}
            or value['schema'] != 'biggy.fleet-nats.helper.v1' or value['mode'] not in {'refresh','trace'}
            or value['source_sha256'] != source_digest() or value['expected_node'] != 'SMEDLEY'
            or not isinstance(value['correlations'], dict) or not 1 <= len(value['correlations']) <= 32
            or any(not isinstance(k, str) or not MACHINE_ID.fullmatch(k)
                   or not isinstance(v, str) or not ID.fullmatch(v) for k,v in value['correlations'].items())
            or not isinstance(value['request_id'], str) or str(uuid.UUID(value['request_id'])) != value['request_id']):
        raise ValueError('finite_helper_input_required')
    journal = TransportJournal(value['receipt_root'])
    nats_roles = [r for r in value['correlations'] if r in NATS_RECIPIENTS]
    transport, connection_error = None, False
    if nats_roles:
        try:
            transport = await ExistingFleetTransport.connect(value['fleet_config'])
            if transport.client.node != value['expected_node']:
                raise PermissionError('existing_sender_mismatch')
        except Exception:
            connection_error = True
            if transport is not None:
                await transport.close()
            transport = None
    try:
        adapter = FleetStatusAdapter(transport, journal, sender=value['expected_node'], enabled_roles=nats_roles)
        async def check(role, correlation):
            if role in NATS_RECIPIENTS:
                if connection_error:
                    # No send attempted. A failed trace must preserve uncertainty.
                    row = unavailable(role, correlation, 'nats_connection_unavailable')
                    if value['mode'] == 'trace': row['state'] = 'unknown'
                    return row
                # An offline skip has no publication fence; trace returns its
                # retained report, rather than manufacturing a fresh request.
                key = 'check:' + role + ':' + correlation
                if value['mode'] == 'trace':
                    retained = journal.read(key).get('outcome')
                    if retained and retained.get('state') == 'unavailable':
                        return retained
                result = await worker_check(transport, adapter, role, correlation, value['mode'])
                if value['mode'] == 'refresh' and result['state'] == 'unavailable':
                    journal.reserve(key, dict(role=role, correlation_id=correlation))
                    journal.finish(key, result)
                return result
            if role == 'PLATO':
                return await plato_status(correlation, journal, value['mode'])
            return dict(role=role, correlation_id=correlation, state='unsupported',
                        reason='no_commissioned_communications_route', authority='transport_observation_only')
        async with asyncio.timeout(18):
            observations = await asyncio.gather(*(check(r,c) for r,c in value['correlations'].items()))
        return dict(schema='biggy.fleet-nats.helper-result.v1', sender=value['expected_node'],
                    source_sha256=source_digest(), observations=observations)
    finally:
        if transport is not None: await transport.close()


if __name__ == '__main__':
    raw = sys.stdin.read(8193)
    if len(raw) > 8192: raise SystemExit(2)
    try:
        result = asyncio.run(execute(json.loads(raw)))
    except Exception:
        raise SystemExit(3) from None
    sys.stdout.write(json.dumps(result, allow_nan=False))
