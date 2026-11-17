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
    fences. This predicate grants no Call readiness; the separate Call-only
    projection below handles reviewed terminal dispositions without granting Send.
    """
    if not isinstance(data,dict) or data.get('request_id')==REQUEST_ID:return False
    row=relay.receipts.get(REQUEST_ID)
    if not row or canonical_hash(row)!=ROW_HASH or row.get('send_fence') is not True:return False
    from .delivery import transport_resolved
    if (relay.job and relay.job.get('request_id')!=REQUEST_ID and not transport_resolved(relay.job)
            and relay.job.get('request_id') not in call_abandonments(relay,reader=reader,now_ms=now_ms,fresh=True)):return False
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

# Call-only projection of terminal owner dispositions. No receipt/job mutation and
# no Send permission. The existing canonical task is the only registered source;
# new transport IDs in that source use the same proof checks, not an ID allowlist.
_call_policy_cache = None

def call_abandonments(relay, *, reader=None, now_ms=None, fresh=False):
    """Return exact unknown rows abandoned by the canonical owner.

    Display polling can reuse a <=1s source observation. Call admission and browser
    claim use fresh=True and reread authority. Failure/expiry never extends green.
    A queued/claimed job is never terminal, even with a matching disposition.
    """
    global _call_policy_cache
    now = int(time.time()*1000) if now_ms is None else now_ms
    current = relay.job
    if current and current.get('phase') not in ('unknown','replied','failed'):
        return set()
    candidates = {rid: row for rid,row in relay.receipts.items()
                  if isinstance(row,dict) and row.get('send_fence') is True
                  and isinstance(row.get('job'),dict) and row['job'].get('phase')=='unknown'}
    if not candidates:return set()
    try:
        if reader is None:
            from api.chief_agent_operations.canonical_fence import read_existing_request
            stamp=time.monotonic()
            if not fresh and _call_policy_cache and 0<=stamp-_call_policy_cache[0]<1:
                state=_call_policy_cache[1]
            else:
                state=read_existing_request(CANONICAL_ID)
                _call_policy_cache=(time.monotonic(),state)
        else:state=reader(CANONICAL_ID)
        if state.get('id')!=CANONICAL_ID or type(state.get('revision'))is not int or state['revision']<1:return set()
        result=set()
        for rid,row in candidates.items():
            job=row['job'];d=state.get('transport_dispositions',{}).get(rid,{})
            pins=d.get('pins',{})
            if (job.get('request_id')!=rid or row.get('receipt',{}).get('request_id')!=rid
                or row.get('owner_action',{}).get('request_id')!=rid
                or not job.get('id') or job.get('phase')!='unknown'
                or current and current.get('request_id')==rid and canonical_hash({k:v for k,v in current.items() if k!='capability_gap'})!=canonical_hash({k:v for k,v in job.items() if k!='capability_gap'})):
                continue
            if (d.get('schema')=='chief.owner-terminal-unknown.v1'
                and d.get('disposition')=='abandoned_unknown' and d.get('delivery_status')=='unknown'
                and d.get('send_fence_consumed')is True and d.get('replay_permitted')is False
                and d.get('execution_authorized')is False
                and isinstance(d.get('owner_approval'),str) and bool(d['owner_approval'].strip())
                and type(d.get('at_ms'))is int and 0<d['at_ms']<=now
                and pins.get('request_id')==rid and pins.get('job_id')==job['id']
                and pins.get('original_row_sha256')==canonical_hash(row)):
                result.add(rid)
        return result
    except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError):
        if reader is None:_call_policy_cache=None
        return set()


def fresh_owner_send_available(relay, *, fresh=False):
    """Eligibility to accept a new explicit owner intent; never a Send grant."""
    from .delivery import transport_resolved, delivered
    from .prequeue_reconciliation import proven_not_dispatched
    abandoned=call_abandonments(relay,fresh=fresh)
    if REQUEST_ID not in abandoned or relay.current_writer_readiness() is None:return False
    if (relay.job and relay.job.get('request_id')!=REQUEST_ID and not transport_resolved(relay.job)
            and relay.job.get('request_id') not in abandoned):return False
    for rid,row in relay.receipts.items():
        if rid in abandoned or proven_not_dispatched(row):continue
        receipt=row.get('receipt',{})
        if not delivered(row.get('job')) and (receipt.get('outcome')=='unknown'
                or receipt.get('accepted')is True and not transport_resolved(row.get('job'))):return False
    return True

def approve_exact_owner_send(state, data, owner_scope, *, now_ms=None, opener=None):
    """Existing canonical owner event, once, only after authenticated GUI Send.

    No invocation on polling/boot. No new identity, broad grant or retries.
    Canonical authority owns revision, expiry and once-only approval semantics.
    """
    import json
    from urllib.request import Request
    from api.biggy_workspace_embed import load_upstream_origin,_owner_session_token,_upstream_opener
    now=int(time.time()*1000) if now_ms is None else now_ms
    origin=load_upstream_origin()
    if not origin:raise ValueError('canonical_bridge_unavailable')
    reference=canonical_hash({'action':'authenticated_gui_send','owner_scope':owner_scope,'owner_action':data,'canonical_revision':state['revision']})
    event={'revision':state['revision'],'action':'approve_independent','data':{
        'request_id':data['request_id'],'input_sha256':text_hash(data['text']),
        'approval_ref':reference,'expires_at_ms':now+25000}}
    request=Request(origin+'/api/v1/chief-coordination/'+CANONICAL_ID+'/owner',
        data=json.dumps(event).encode(),headers={'Cookie':'biggy_owner_session='+_owner_session_token(),
        'Accept':'application/json','Content-Type':'application/json','X-Biggy-Client':'api'})
    with (opener or _upstream_opener()).open(request,timeout=8) as response:
        raw=response.read(1000001)
        if response.status!=200 or len(raw)>1000000:raise ValueError('canonical_approval_unconfirmed')
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('canonical_approval_shape')
    return value

def reserve_exact_owner_send(relay, data, owner_scope, *, reader=None, approver=None):
    """Durably retain the click before approval; uncertainty never retries it."""
    import copy
    from api.chief_agent_operations.canonical_fence import read_existing_request
    reader=reader or read_existing_request
    if (data['request_id']==REQUEST_ID or text_hash(data['text'])==INPUT_HASH
            or not fresh_owner_send_available(relay,fresh=True)):
        raise ValueError('fresh_independent_owner_intent_unavailable')
    state=reader(CANONICAL_ID)
    # Revalidate the returned exact source against the untouched historical row.
    if REQUEST_ID not in call_abandonments(relay,reader=lambda _:state,fresh=True):
        raise ValueError('terminal_owner_disposition_unavailable')
    rid=data['request_id']
    if rid in relay.receipts:raise ValueError('owner_intent_already_reserved')
    if len(relay.receipts)>=1024:raise ValueError('Receipt capacity')
    receipt={'schema':'chief.gui-relay.v1','room':data['room'],'observed_at_ms':int(time.time()*1000),
        'request_id':rid,'accepted':False,'outcome':'unknown','capability_gap':'exact_owner_approval_pending_no_retry'}
    relay.receipts[rid]={'owner_action':copy.deepcopy(data),'owner_scope':owner_scope,'receipt':receipt}
    try:relay._persist()
    except Exception:
        del relay.receipts[rid];raise RuntimeError('Owner intent persistence failed before canonical approval')
    try:
        approved=(approver or approve_exact_owner_send)(state,data,owner_scope)
        from .approval_time_order import await_approval_time
        await_approval_time(approved,rid)
        if not independent_eligible(relay,data,reader=lambda _:approved):raise ValueError('exact_owner_approval_unconfirmed')
        a=approved['independent_transport_approvals'][rid]
        relay.receipts[rid]['independent_owner_approval']={k:a[k] for k in ('request_id','input_sha256','approval_ref','policy_revision','approved_at_ms','expires_at_ms')}
        relay._persist()
        return None
    except Exception as error:
        import json
        from urllib.error import HTTPError
        code=getattr(error,'code',None)
        detail=None
        if isinstance(error,HTTPError):
            try:
                value=json.loads(error.read(1024))
                detail=value.get('error') if isinstance(value,dict) else None
            except Exception:pass
        allowed={'origin_refused','unauthorized','stale_revision','fresh_independent_owner_scope_required','independent_scope_already_consumed'}
        receipt['approval_refusal']={'error_type':type(error).__name__[:40],'http_status':code if type(code)is int else None,'code':detail if detail in allowed else 'unrecorded_or_unclassified'}
        if (code==403 and detail=='origin_refused') or (code==401 and detail=='unauthorized'):
            receipt['outcome']='rejected_before_queue'
            receipt['capability_gap']='exact_owner_approval_refused_before_core'
        else:receipt['capability_gap']='exact_owner_approval_unknown_no_retry'
        relay._persist()
        return copy.deepcopy(receipt)
