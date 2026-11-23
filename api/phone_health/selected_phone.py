"""Read-only polling target. Never grants source or device authority."""
from .store import Identity, fields, reject


def allows(root, owner, device):
    from . import _decode
    from .local_monitor import _private_file
    try:
        target = _decode(_private_file(root / 'selected-phone-v1.json', 4096))
    except FileNotFoundError:
        return True  # Existing installations without a selection keep their policy.
    fields(target, {'schema', 'owner', 'device'})
    if target['schema'] != 'biggy.health-selected-phone.v1':
        reject('selected_phone_policy_rejected', 403)
    Identity(target['owner'], target['device']).require(True)
    return owner == target['owner'] and device == target['device']
