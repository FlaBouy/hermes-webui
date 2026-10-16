"""Exact owner-echo transport delivery; never Chief work completion."""
import hashlib,json,copy
ROOM='212320ea54408196a7cdc61cb03f148a'
CONTRACT='chief.owner-echo-delivery.v1'

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def text_hash(value):return hashlib.sha256(value.encode()).hexdigest()

def delivered(job):
    receipt=(job or {}).get('delivery_receipt')
    return bool(isinstance(receipt,dict) and receipt.get('schema')==CONTRACT and receipt.get('validated')is True
                and receipt.get('request_id')==job.get('request_id') and receipt.get('input_hash')==text_hash(job.get('text',''))
                and isinstance(job.get('core_binding'),dict) and receipt.get('core_binding_hash')==digest(job['core_binding'])
                and isinstance(receipt.get('owner_message_id'),str) and receipt['owner_message_id'].startswith(ROOM+'~'))

def transport_resolved(job):return not job or job.get('phase')in ('replied','failed')or delivered(job)

def owner_echo(job,messages):
    """Compare only genuinely visible contiguous suffix; never reconstruct history."""
    baseline=job.get('retained_baseline')
    if not isinstance(baseline,list)or not baseline or len(baseline)>62 or not isinstance(messages,list)or len(messages)>64:return None
    def valid(rows):return all(isinstance(r,dict)and set(r)=={'id','speaker','text'}and isinstance(r['id'],str)and r['id'].startswith(ROOM+'~')and r['speaker']in ('Rick','Chief')and isinstance(r['text'],str)for r in rows)and len({r['id']for r in rows})==len(rows)
    if not valid(baseline)or not valid(messages):return None
    anchor=baseline[-1]['id'];index=next((i for i,r in enumerate(messages)if r['id']==anchor),None)
    if index is None:return None
    overlap=min(len(baseline),index+1)
    if messages[index-overlap+1:index+1]!=baseline[-overlap:]:return None
    tail=messages[index+1:]
    owners=[r for r in tail if r['speaker']=='Rick']
    if len(owners)!=1 or owners[0]['text']!=job.get('text'):return None
    if owners[0]['id']in {r['id']for r in baseline}:return None
    return {'owner_message_id':owners[0]['id'],'overlap_count':overlap,'anchor_id':anchor,'overlap_hash':digest(baseline[-overlap:])}

def prove_delivery(job,row,messages,identity,*,now_ms):
    if not isinstance(job,dict)or not isinstance(row,dict)or not identity:return None
    binding=row.get('core_binding',{});grant=row.get('core_grant',{});action=row.get('owner_action',{})
    context=identity.get('context',{});original=job.get('writer_context',{})
    if (row.get('job',{}).get('id')!=job.get('id') or job.get('core_binding')!=binding
        or row.get('send_fence')is not True or row.get('receipt',{}).get('accepted')is not True
        or binding.get('schema')!='chief.owner-send.admission.v2' or binding.get('room')!=ROOM
        or binding.get('authority')!='owner_chief' or binding.get('action')!='chief_send_once' or binding.get('profile')!='biggy'
        or binding.get('baseline_hash')!=digest(job.get('retained_baseline'))
        or binding.get('request_id')!=job.get('request_id')or binding.get('input_hash')!=text_hash(job.get('text',''))
        or action.get('session_id')!=binding.get('session_id') or binding.get('owner_scope_hash')!=text_hash(row.get('owner_scope',''))
        or action.get('text')!=job.get('text')or action.get('request_id')!=job.get('request_id')
        or any(grant.get(k)!=v for k,v in binding.items()) or grant.get('binding_hash')!=digest(binding)or grant.get('send_authorized')is not True or grant.get('max_submissions')!=1
        or context.get('tab')!=original.get('tab')or context.get('browser_profile_hash')!=original.get('browser_profile_hash')):return None
    echo=owner_echo(job,messages)
    if echo is None:return None
    return dict(schema=CONTRACT,validated=True,request_id=job['request_id'],input_hash=binding['input_hash'],
                observed_at_ms=now_ms,core_binding_hash=digest(binding),paired_identity_hash=identity['binding_hash'],
                work_status='unconfirmed',**echo)
