"""Bounded byte verification against independently approved artifact identities.

approved and read_bytes are installed by the trusted host, never receipt data.
The host reader must bind already-approved immutable objects/handles; it must not
resolve receipt paths or follow untrusted URLs, symlinks or redirects.
This verifies bytes/scope only, not semantic correctness or owner close approval.
"""
import hashlib


def verify_artifacts(assignment, receipt, *, approved, read_bytes):
    refs = receipt.get('evidence_refs')
    if (not isinstance(refs, list) or not 1 <= len(refs) <= 32 or
        any(not isinstance(ref, str) for ref in refs) or len(set(refs)) != len(refs)):
        return False
    for ref in refs:
        if not isinstance(ref, str):
            return False
        record = approved.get(ref)
        if not record or record.get('task_id') != assignment['task_id'] or record.get('payload_sha256') != assignment['payload_sha256']:
            return False
        size = record.get('size')
        if type(size) is not int or not 0 <= size <= 4*1024*1024:
            return False
        try:
            data = read_bytes(ref, size + 1)
        except (OSError, KeyError, ValueError):
            return False
        if not isinstance(data, bytes) or len(data) != size or hashlib.sha256(data).hexdigest() != record.get('sha256'):
            return False
    return True
