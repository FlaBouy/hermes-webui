"""Closed Chief single-send Core helper using only the existing authenticated URL.

Import/build performs no I/O. The existing Chief consumer owns the retained owner
request and once-only invocation fence BEFORE calling; unknown outcome must never
call again. This helper does not send to the browser, create sessions or mint
owner/observer qualification. All positive fixtures inject server qualification.
"""
from __future__ import annotations
import copy
import hashlib
import json
import re
import time

BINDING_KEYS=set('schema source authority action profile session_id request_id room runtime_host gui_origin owner_scope_hash input_hash baseline_hash observer_binding_hash baseline_observed_at_ms requested_at_ms'.split())
CHECKS=set('owner_scope_verified parent_session_verified owner_action_retained observer_bound baseline_fresh writer_readiness_verified submission_consumer_ready'.split())
ROOM='212320ea54408196a7cdc61cb03f148a'
ORIGIN='https://smedley.tail061f03.ts.net:8790'
UUID=re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')
HASH=re.compile(r'[a-f0-9]{64}')
def canonical(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False)
def digest(v):return hashlib.sha256(canonical(v).encode('utf-8')).hexdigest()
def require(ok,reason):
    if not ok:raise ValueError('chief_send_'+reason)
def _now():return time.time_ns()//1000000
def validate_binding(binding,qualification):
    q=copy.deepcopy(binding);r=copy.deepcopy(qualification)
    require(type(q)is dict and set(q)==BINDING_KEYS,'binding_shape')
    expected={'schema':'chief.owner-send.admission.v2','source':'chief_gui','authority':'owner_chief','action':'chief_send_once','profile':'biggy','room':ROOM,'runtime_host':'SMEDLEY','gui_origin':ORIGIN}
    require(all(type(q[k])is str and q[k]==v for k,v in expected.items()),'binding_constants')
    require(type(q['session_id'])is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',q['session_id']) and type(q['request_id'])is str and UUID.fullmatch(q['request_id']),'identity')
    require(all(type(q[k])is str and HASH.fullmatch(q[k]) for k in ['owner_scope_hash','input_hash','baseline_hash','observer_binding_hash']),'hashes')
    require(all(type(q[k])is int and 0<q[k]<=9007199254740991 for k in ['baseline_observed_at_ms','requested_at_ms']),'clock_types')
    require(type(r)is dict and set(r)=={'schema','binding_hash','checks'} and r['schema']=='chief.owner-send.qualification.v2' and r['binding_hash']==digest(q) and type(r['checks'])is dict and set(r['checks'])==CHECKS and all(type(v)is bool for v in r['checks'].values()),'qualification_shape')
    return q,r

def build_phase_body(binding,qualification,*,phase,admission=None):
    q,r=validate_binding(binding,qualification)
    require(phase in {'admission','disposition'},'phase')
    b={'source':'chief_gui','authority':'owner_chief','request_id':q['request_id'],'session_id':q['session_id'],'correlation_id':q['request_id'],'core_phase':phase,'binding':q,'binding_hash':digest(q),'qualification':r,'qualification_hash':digest(r)}
    if phase=='disposition':b['admission_receipt']=copy.deepcopy(admission)
    else:require(admission is None,'unexpected_admission')
    return b

def verify_receipt(receipt,binding,qualification,*,phase,now_ms,admission=None):
    q,r=validate_binding(binding,qualification);v=copy.deepcopy(receipt)
    extra=set('phase decision_kind binding_hash qualification_hash correlation_id operation_id core_execution_id issued_at_ms expires_at_ms producer_kind trust_boundary native_rpc_allowed named_agent_node_executed final_answer coreControlReturn requestedTools max_submissions send_authorized permitted status'.split())
    if phase=='disposition':extra.add('admission_execution_id')
    require(type(v)is dict and set(v)==BINDING_KEYS|extra,'receipt_shape')
    # Canonical comparison preserves bool/int and float/int distinctions.
    require(all(canonical(v[k])==canonical(q[k]) for k in BINDING_KEYS),'receipt_binding')
    exact={'phase':phase,'decision_kind':'chief_send','binding_hash':digest(q),'qualification_hash':digest(r),'correlation_id':q['request_id'],'operation_id':'chief-send-'+digest(q),'producer_kind':'authenticated_owner_gui','trust_boundary':'authenticated_existing_caller_retained_owner_action','native_rpc_allowed':False,'named_agent_node_executed':False,'final_answer':False,'coreControlReturn':True,'requestedTools':[],'max_submissions':1,'send_authorized':phase=='disposition','permitted':True,'status':'accepted'}
    require(all(canonical(v[k])==canonical(value) for k,value in exact.items()),'receipt_authority')
    require(all(r['checks'].values()),'qualification_unavailable')
    require(type(v['core_execution_id'])is str and re.fullmatch(r'[1-9][0-9]{0,19}',v['core_execution_id']),'execution_id')
    require(type(now_ms)is int and type(v['issued_at_ms'])is int and type(v['expires_at_ms'])is int and q['requested_at_ms']<=v['issued_at_ms']<=now_ms<v['expires_at_ms']==q['baseline_observed_at_ms']+5000 and 0<=q['requested_at_ms']-q['baseline_observed_at_ms']<=5000,'receipt_expired')
    if phase=='disposition':
        require(type(admission)is dict and v['admission_execution_id']==admission['core_execution_id'] and v['admission_execution_id']!=v['core_execution_id'] and admission['operation_id']==v['operation_id'],'distinct_admission')
    return v

def _existing_exchange(body,phase):
    # Lazy, existing ingress/auth only. No alternate endpoint, fallback or retry.
    from urllib.request import urlopen
    from api.argus_route import exchange_native_core_phase,_pa_core_token
    return exchange_native_core_phase(body,phase=phase,opener=urlopen,token_provider=_pa_core_token)

def authorize_owner_chief_send(binding,*,qualification,transport=None,clock=None):
    """Two phases once. Consumer's durable once-fence must precede invocation.

    Optional injected transport/clock support offline qualification only. Production
    uses the existing Core transport. Exceptions/expiry/unknown propagate without
    retry. Returned admission_receipt is server-retained audit metadata, distinct
    from the unchanged exact Core authorization object.
    """
    q,r=validate_binding(binding,qualification);require(all(r['checks'].values()),'qualification_unavailable')
    call=_existing_exchange if transport is None else transport;now=_now if clock is None else clock
    require(callable(call) and callable(now),'transport_unavailable')
    require(q['requested_at_ms']<=now()<q['baseline_observed_at_ms']+5000,'binding_expired')
    ab=build_phase_body(q,r,phase='admission');ad=verify_receipt(call(copy.deepcopy(ab),'admission'),q,r,phase='admission',now_ms=now())
    db=build_phase_body(q,r,phase='disposition',admission=ad);final=verify_receipt(call(copy.deepcopy(db),'disposition'),q,r,phase='disposition',now_ms=now(),admission=ad)
    final['admission_receipt']=copy.deepcopy(ad)
    return final
