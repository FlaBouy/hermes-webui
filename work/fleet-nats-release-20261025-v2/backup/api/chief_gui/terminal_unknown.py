"""Read-only projection of Workspace's owner policy. No local lifecycle authority."""
import time
from .core_submission import canonical_hash, text_hash

REQUEST_ID='01700d25-0aa6-4f15-9381-e717ad3a939a'
CANONICAL_ID='armory-production-acceptance-20261025'
ROW_HASH='d2a50490475fe49c29acf1892a74317fee59dfba9a3e999ebaab0d08ba869456'
INPUT_HASH='ad7cdf8d2215ecb6c3e8e5cf1e027d939cdcdd3333143638bed0ed45dcad5d68'

def independent_eligible(relay, data, *, reader=None, now_ms=None):
    """Only a fresh separate canonical approval can lift the old cross-request hold.

    This never bypasses fresh Core, witness, writer, owner, native-call or UUID
    fences. Calls and ordinary readiness remain stood down until separately scoped.
    """
    if not isinstance(data,dict) or data.get('request_id')==REQUEST_ID:return False
    row=relay.receipts.get(REQUEST_ID)
    if not row or canonical_hash(row)!=ROW_HASH or row.get('send_fence') is not True:return False
    if relay.job and relay.job.get('request_id')!=REQUEST_ID:return False
    input_hash=text_hash(data.get('text',''))
    if input_hash==INPUT_HASH:return False
    try:
        if reader is None:
            from api.chief_agent_operations.canonical_fence import read_existing_request
            reader=read_existing_request
        state=reader(CANONICAL_ID)
        now=int(time.time()*1000) if now_ms is None else now_ms
        d=state.get('transport_dispositions',{}).get(REQUEST_ID,{})
        a=state.get('independent_transport_approvals',{}).get(data.get('request_id'),{})
        return bool(state.get('id')==CANONICAL_ID and d.get('schema')=='chief.owner-terminal-unknown.v1'
            and d.get('disposition')=='abandoned_unknown' and d.get('delivery_status')=='unknown'
            and d.get('send_fence_consumed') is True and d.get('replay_permitted') is False
            and d.get('pins',{}).get('original_row_sha256')==ROW_HASH
            and a.get('request_id')==data.get('request_id') and a.get('input_sha256')==input_hash
            and a.get('policy_revision')==state.get('revision')
            and type(a.get('expires_at_ms')) is int and a.get('approved_at_ms',now+1)<=now<a['expires_at_ms']
            and a.get('normal_gates_required') is True and a.get('dependent_replay_permitted') is False)
    except (ValueError,TypeError,KeyError,OSError,RuntimeError):return False
