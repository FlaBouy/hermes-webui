"""Observed peer replies by explicit application reference; never native parent/finality.

Caller owns the authenticated paired observer and durable receipt lock. No I/O,
new queue, interpretation of instructions, or task/worker lifecycle transition.
"""
import hashlib
import re
from .delivery import delivered

ROOM='212320ea54408196a7cdc61cb03f148a'
SCHEMA='chief.reference-reply-observation.v1'
REFERENCE=re.compile(r'\breference\s+([A-Za-z][A-Za-z0-9_-]{9,119})(?=[\s.,;:]|$)',re.IGNORECASE)


def text_hash(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()


def reference_for(text):
    matches=REFERENCE.findall(text)
    return matches[0]if len(matches)==1 else None


def observe_reference_replies(job, receipts, messages, identity, *, now_ms):
    """Return new genuine observed rows only, not an answer-complete assertion.

    An exact source reference is required in both the retained request and Chief
    text. Mere adjacency, a familiar label or a native generation idle edge is
    insufficient. A repeated reference across accepted requests is ambiguous.
    """
    if not isinstance(job,dict)or not isinstance(identity,dict)or type(now_ms)is not int or not delivered(job):return []
    rid=job.get('request_id');row=receipts.get(rid);delivery=job.get('delivery_receipt')
    body=job.get('text');binding=job.get('core_binding')or{}
    if (not isinstance(row,dict)or not isinstance(body,str)or not isinstance(delivery,dict)
            or delivery.get('schema')!='chief.owner-echo-delivery.v1'or delivery.get('validated')is not True
            or delivery.get('request_id')!=rid or delivery.get('input_hash')!=text_hash(body)
            or binding.get('input_hash')!=text_hash(body)
            or identity.get('binding_hash')!=delivery.get('paired_identity_hash')
            or (identity.get('context')or{}).get('room')!=ROOM
            or (identity.get('context')or{}).get('runtime_host')!='SMEDLEY'
            or row.get('send_fence')is not True or row.get('core_binding')!=binding
            or (row.get('owner_action')or{}).get('text')!=body):return []
    ref=reference_for(body)
    if not ref:return []
    matching=[]
    for key,item in receipts.items():
        value=(item.get('owner_action')or{}).get('text',item.get('text',''))
        if isinstance(value,str)and reference_for(value)==ref:matching.append(key)
    if matching!=[rid]:return []
    if not isinstance(messages,list)or len(messages)>64:return []
    ids=[m.get('id')for m in messages if isinstance(m,dict)]
    if len(ids)!=len(messages)or len(set(ids))!=len(ids):return []
    owner=next((i for i,m in enumerate(messages)if m.get('id')==delivery.get('owner_message_id')
                and m.get('speaker')=='Rick'and m.get('text')==body),None)
    if owner is None:return []
    existing=row.get('reference_reply_observations',[])
    if not isinstance(existing,list)or len(existing)>=128:return []
    known={(r.get('reply_message_id'),r.get('reply_sha256'))for r in existing}
    results=[]
    token=re.compile(r'(?<![A-Za-z0-9_-])'+re.escape(ref)+r'(?![A-Za-z0-9_-])')
    for message in messages[owner+1:]:
        if message.get('speaker')=='Rick':break # A second owner input ends this scoped observation.
        mid=message.get('id');value=message.get('text')
        if (message.get('speaker')!='Chief'or not isinstance(mid,str)or not mid.startswith(ROOM+'~')
                or not isinstance(value,str)or not 1<=len(value)<=16000 or not token.search(value)):continue
        key=(mid,text_hash(value))
        if key in known:continue
        results.append(dict(schema=SCHEMA,request_id=rid,room=ROOM,reference=ref,
            sender='Chief',recipient_session_id=binding.get('session_id'),
            owner_message_id=delivery['owner_message_id'],reply_message_id=mid,
            input_hash=delivery['input_hash'],reply_sha256=key[1],text=value,observed_at_ms=now_ms,
            paired_identity_hash=identity['binding_hash'],verification='authenticated_room_explicit_reference',
            native_parent_link_verified=False,answer_complete=False,work_status='unconfirmed'))
        known.add(key)
        if len(existing)+len(results)>=128:break
    return results
