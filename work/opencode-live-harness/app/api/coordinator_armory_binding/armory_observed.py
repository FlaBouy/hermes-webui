"""In-process read-only tools from the existing independently checked observer.

The request supplies lookup keys only. Actual command, actor, room and arguments
come from the lifecycle worker's private current-observer verifier.
"""
import time
import uuid
try:
    from .armory_mcp import ArmoryMcp, AuthContext, TOOLS, sha, validate
except ImportError:
    from armory_mcp import ArmoryMcp, AuthContext, TOOLS, sha, validate


class ObservedArmory:
    def __init__(self, backend, receipt_sink, witness_lookup, claim, *, clock=None, result_sink=None):
        self.backend = backend
        self.lookup = witness_lookup
        self.claim = claim
        self.result_sink = result_sink
        self.clock = clock or (lambda: time.time_ns() // 1000000)
        self.facade = ArmoryMcp(backend, receipt_sink, clock=self.clock)

    def invoke(self, transport_request_id, reply_message_id, command_sha256):
        witness = self.lookup(transport_request_id, reply_message_id, command_sha256)
        now = self.clock()
        if not isinstance(witness, dict) or witness.get('schema') != 'chief.coordination.command-observation.v1':
            raise PermissionError('fresh_independent_observer_required')
        if (witness.get('transport_request_id') != transport_request_id
                or witness.get('reply_message_id') != reply_message_id
                or witness.get('command_sha256') != command_sha256
                or type(witness.get('fresh_checked_at_ms')) is not int
                or not 0 <= now - witness['fresh_checked_at_ms'] <= 5000):
            raise PermissionError('observer_scope_or_freshness_mismatch')
        command = witness.get('command')
        if (not isinstance(command, dict) or sha(command) != command_sha256
                or command.get('action') != 'armory_read'
                or command.get('commit') != command.get('nonce')
                or not command.get('nonce')):
            raise PermissionError('exact_committed_armory_command_required')
        data = command.get('data')
        if not isinstance(data, dict) or set(data) != {'tool', 'arguments'}:
            raise ValueError('exact_tool_arguments_required')
        if not any(t['name'] == data['tool'] and not t['_write'] for t in TOOLS):
            raise PermissionError('readonly_armory_tool_required')
        definition = next(t for t in TOOLS if t['name'] == data['tool'])
        validate(data['arguments'], definition['inputSchema'])
        for key in ('room', 'paired_identity_hash', 'owner_message_id', 'reply_sha256', 'challenge_sha256'):
            if not isinstance(witness.get(key), str) or not witness[key]:
                raise PermissionError('incomplete_observer_source')
        proof = {k: witness[k] for k in ('schema', 'command_sha256', 'challenge_sha256',
                 'transport_request_id', 'owner_message_id', 'reply_message_id', 'reply_sha256',
                 'room', 'paired_identity_hash', 'fresh_checked_at_ms')}
        proof.update(native_tool_call=False, native_parent_link_verified=False,
                     native_generation_complete=False)
        # Durable claim is exclusive. Failure/unknown never automatically retries.
        self.claim(command_sha256, {'witness': proof, 'claim_id': uuid.uuid4().hex})
        auth = AuthContext(subject='observed-chief:' + witness['room'], client_id='existing-chief-dialog-relay',
                           scopes=frozenset({'armory.read'}), expires_at_ms=now + 60000,
                           authentication_source='independently verified existing private Chief observer')
        result = self.facade.invoke(data['tool'], data['arguments'], auth, source_witness=proof)
        if self.result_sink is not None:
            self.result_sink(command_sha256, result)
        return result


def invoke_existing_command(transport_request_id, reply_message_id, command_sha256):
    """Production composition entrypoint; never accepts a caller's witness."""
    from pathlib import Path
    from api.chief_gui.http_gateway import lookup_existing_command
    from api.coordinator_armory import LOCK
    try:
        from .armory_backend import ProductionBackend
    except ImportError:
        from armory_backend import ProductionBackend
    backend = ProductionBackend(Path('/Users/rick/.hermes/profiles/biggy'))

    def claim(key, record):
        state = backend.home / 'webui' / 'coordinator-armory'
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        store = backend.store_class(state / 'review.sqlite')
        try:
            store.record('observed-command-claim', key, record)
        finally:
            store.close()

    def save_result(key, result):
        store = backend.store_class(backend.home / 'webui' / 'coordinator-armory' / 'review.sqlite')
        try:
            store.record('observed-command-result', key, result)
        finally:
            store.close()

    with LOCK:
        return ObservedArmory(backend, backend.save_receipt, lookup_existing_command, claim,
                              result_sink=save_result).invoke(
            transport_request_id, reply_message_id, command_sha256)


def lookup_existing_result(command_sha256):
    """Private read-only reconciliation. Does not execute, recheck or resend."""
    import hashlib
    import json
    from pathlib import Path
    import re
    import sqlite3
    from urllib.parse import quote
    if not isinstance(command_sha256, str) or not re.fullmatch('[a-f0-9]{64}', command_sha256):
        raise ValueError('exact_command_sha256_required')
    path = Path('/Users/rick/.hermes/profiles/biggy/webui/coordinator-armory/review.sqlite')
    if not path.is_file():
        return {'state': 'not_claimed', 'command_sha256': command_sha256}
    conn = sqlite3.connect('file:' + quote(str(path)) + '?mode=ro', uri=True, timeout=3)
    try:
        def read(kind):
            row = conn.execute('SELECT hash,body FROM records WHERE kind=? AND id=?', (kind, command_sha256)).fetchone()
            if row is None: return None
            value = json.loads(row[1])
            if sha(value) != row[0]: raise RuntimeError('stored_result_integrity_failure')
            return value
        result, claim = read('observed-command-result'), read('observed-command-claim')
        return {'state': 'recorded' if result is not None else 'claimed_uncertain' if claim is not None else 'not_claimed',
                'command_sha256': command_sha256, 'result': result, 'claim': claim,
                'retry_permitted': False if claim is not None else None}
    finally:
        conn.close()

