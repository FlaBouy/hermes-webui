"""Read back an existing canonical fence; never accept browser authority fields."""
from __future__ import annotations
import json,re
from urllib.request import Request
from .exact_task_adapter import digest

ID=re.compile(r'^[A-Za-z0-9_-]{1,100}$')


def read_existing_request(request_id):
    if not isinstance(request_id,str) or not ID.fullmatch(request_id):raise ValueError('invalid_request_id')
    from api.biggy_workspace_embed import load_upstream_origin,_owner_session_token,_upstream_opener
    origin=load_upstream_origin()
    if not origin:raise ValueError('canonical_bridge_unavailable')
    request=Request(origin+'/api/v1/chief-coordination/'+request_id,
        headers={'Cookie':'biggy_owner_session='+_owner_session_token(),'Accept':'application/json'})
    with _upstream_opener().open(request,timeout=8) as response:
        raw=response.read(1_000_001)
        if response.status!=200 or len(raw)>1_000_000:raise ValueError('canonical_read_unavailable')
    state=json.loads(raw)
    if not isinstance(state,dict):raise ValueError('canonical_shape')
    return state


class CanonicalFenceAuthority:
    """qualification is a host-installed independent source/card/profile verifier.

    Canonical store read is needed in addition to qualification. Neither caller
    fields nor an owner HTTP session alone can attest Chief. cancel requires its
    own canonical cancel fence; a dispatch approval never authorizes termination.
    """
    def __init__(self,qualification,*,reader=read_existing_request):
        self.qualification,self.reader=qualification,reader

    def verify(self,purpose,context,now_ms):
        try:
            if not isinstance(context,dict) or type(context.get('revision')) is not int:return False
            rid,oid=context['request_id'],context['operation_id']
            if not isinstance(rid,str) or not ID.fullmatch(rid) or not isinstance(oid,str) or not ID.fullmatch(oid):return False
            state=self.reader(rid)
            if state.get('id')!=rid:return False
            op=state['operations'][oid]
            if digest(op['envelope'])!=digest(context) or not op.get('request_receipt'):return False
            if state.get('plan_hash')!=context.get('plan_hash') or state.get('approval',{}).get('plan_hash')!=state.get('plan_hash'):return False
            if context['data'].get('plan_hash')!=state.get('plan_hash'):return False
            if not self.qualification or self.qualification.verify(purpose,context,state,now_ms) is not True:return False
            if purpose=='dispatch_exact_task':
                return (op.get('kind')=='dispatch' and op.get('status')=='uncertain'
                    and state.get('phase')=='dispatch_pending' and context.get('action')=='dispatch'
                    and op.get('semantic_hash')==digest(context['data'])
                    and type(context.get('deadline_ms')) is int and now_ms<context['deadline_ms'])
            if purpose=='observe_exact_task':
                return op.get('kind')=='dispatch' and op.get('status') in {'uncertain','receipted'}
            if purpose=='cancel_exact_task':
                return (op.get('kind')=='cancel' and op.get('status')=='uncertain' and context.get('action')=='cancel'
                    and state.get('phase')=='cancel_pending' and type(context.get('deadline_ms')) is int
                    and now_ms<context['deadline_ms'])
            return False
        except (KeyError,TypeError,ValueError,OSError):return False
