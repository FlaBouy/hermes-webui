"""Registry-backed machine visibility; only inventoried transports may perform I/O."""
import hashlib
import json
import re

# Existing commissioned worker names observed in Fleet STATUS, 2026-10-28.
NATS_RECIPIENTS = {'HAL9000': 'HAL', 'SMEDLEY': 'SMEDLEY',
                   'THUNDERDOME': 'TD', 'PROMETHEUS': 'PROMETHEUS'}
MACHINE_ID = re.compile(r'^[A-Z][A-Z0-9_-]{0,63}$')


def machine_descriptor(role):
    return dict(id=role, label={'HAL9000': 'HAL', 'THUNDERDOME': 'TD'}.get(role, role),
                transport='nats' if role in NATS_RECIPIENTS else 'ssh' if role == 'PLATO' else 'unsupported',
                purpose={'THUNDERDOME': 'Primary production interface',
                         'PROMETHEUS': 'Laptop · may be offline',
                         'PLATO': 'TrueNAS storage and services · no NATS worker required'}.get(role, 'Fleet worker' if role in NATS_RECIPIENTS else 'Registered machine · communications not commissioned'),
                expected_offline=role == 'PROMETHEUS')


def registered_machines():
    from api.biggy_fleet import _REGISTRY_ROOT
    path = _REGISTRY_ROOT / 'machines.json'
    with path.open('rb') as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError('fleet_registry_oversize')
    value = json.loads(raw)
    entries = value.get('machines') if isinstance(value, dict) else None
    if (not isinstance(value, dict) or value.get('schema') != 'fleet_machine_registry_v2' or not isinstance(entries, list)
            or not 1 <= len(entries) <= 32):
        raise ValueError('fleet_registry_invalid')
    ids = [row.get('id') if isinstance(row, dict) else None for row in entries]
    if any(not isinstance(role, str) or not MACHINE_ID.fullmatch(role) for role in ids) or len(set(ids)) != len(ids):
        raise ValueError('fleet_registry_identity_invalid')
    return [machine_descriptor(role) for role in ids], hashlib.sha256(raw).hexdigest()
