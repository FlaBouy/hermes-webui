"""Purpose-limited source signing over the existing private Workspace bridge.

Only trusted host adapter code calls this helper. There is no signing HTTP route.
A source signature authenticates source facts; it grants no Chief/card authority.
"""
import hashlib
import hmac
import time
from .exact_task_adapter import digest
import json

KEY_ID = 'hermes-native-evidence-v1'  # Existing Workspace service identity; no worker.


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def sign_journal_call(call):
    fields = {'request_id','operation_id','action','context_hash'}
    if not isinstance(call, dict) or call.get('action') not in {'claim_once','record'}:
        raise ValueError('exact_source_journal_call_required')
    if call['action'] == 'record': fields.add('event')
    if set(call) != fields: raise ValueError('exact_source_journal_call_required')
    if call['action'] == 'record' and call['event'].get('provider') != 'codex':
        raise ValueError('owner_codex_only')
    return sign_source('execution_journal', call,
        dict(provider='codex',schema='chief.agent-operations.codex-source.v1',
             source_action=call['action'],request_id=call['request_id'],operation_id=call['operation_id']))


def sign_source(purpose, context, source):
    if purpose not in {'execution_journal','dispatch_receipt','cancel_receipt','verification'}:
        raise ValueError('native_source_purpose_required')
    if not isinstance(source, dict) or source.get('provider') != 'codex': raise ValueError('owner_codex_only')
    return _sign_packet(KEY_ID, 'smedley.native-evidence', purpose, context, source)


def sign_policy(purpose, context, source):
    if purpose not in {'authority','dispatch_authority','cancel_authority'} or source.get('provider') != 'codex':
        raise ValueError('qualified_codex_policy_required')
    return _sign_packet('hermes-coordination-policy-v1', 'smedley.coordination-policy', purpose, context, source)


def _sign_packet(key_id, principal, purpose, context, source):
    from api.biggy_workspace_embed import load_bridge_secret
    secret = load_bridge_secret()
    if not isinstance(secret, str) or len(secret) < 32: raise ValueError('existing_private_bridge_required')
    key = hmac.new(secret.encode('utf-8'), ('workspace-chief-coordination/'+key_id).encode('ascii'), hashlib.sha256).digest()
    now = time.time_ns() // 1_000_000
    packet = dict(schema='chief.coordination.service-receipt.v1', audience='workspace.chief-coordination',
        key_id=key_id,receipt_id='codex-source-'+digest([purpose,context,source]),principal=principal,
        purpose=purpose,context_hash=digest(context),issued_at_ms=now,expires_at_ms=now+30000,
        result='accepted',source=source)
    packet['signature'] = hmac.new(key,canonical(packet),hashlib.sha256).hexdigest()
    return packet
