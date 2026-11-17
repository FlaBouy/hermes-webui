"""Source-owned Paperclip evidence contract for existing Core interpretation."""
from __future__ import annotations
import copy
from datetime import datetime, timezone
import hashlib

from api.biggy_retained_reads import schema, validate_selection, retrieve, require

NAMESPACE='paperclip_retained'
DESCRIPTION='Read retained owned Paperclip task artifacts and hash-bound ECC; factual acceptance is separate'


def selection(value):
    require(isinstance(value,dict) and value.get('namespace')==NAMESPACE,'namespace')
    return {'namespace':NAMESPACE,**validate_selection({k:v for k,v in value.items() if k!='namespace'})}


def selection_schema():
    result=schema();result['properties']['namespace']={'const':NAMESPACE};result['required'].append('namespace')
    return result


def capability(profile,session_id):
    require(profile=='biggy' and isinstance(session_id,str) and 1<=len(session_id)<=128,'capability_scope')
    return {'namespace':NAMESPACE,'profile':profile,'session_id':session_id,'qualified':True,
            'description':DESCRIPTION,'operations':['read','search'],'revision_field':'source_revision',
            'provenance_fields':['task_id','attempt_id','proof','semantic_review'],
            'owner_approval_coverage':'not_an_approval_queue','execution_supported':False}


def validate_capability(value):
    require(isinstance(value,dict) and value==capability(value.get('profile'),value.get('session_id')),'capability')
    return value


def validate_request(request,admitted,*,plan=None,binding=None,operation_id=None):
    from api.core_source_contract import canonical_json
    require(isinstance(request,dict) and isinstance(admitted,list),'source_request')
    caps=[c for c in admitted if isinstance(c,dict) and c.get('namespace')==NAMESPACE]
    require(len(caps)==1,'admitted_capability');cap=validate_capability(caps[0])
    identity={'request_id','session_id','profile','operation_id'}
    require(all(isinstance(request.get(k),str) and request[k] for k in identity),'request_identity')
    selected=selection({k:v for k,v in request.items() if k not in identity})
    require(request['profile']==cap['profile'] and request['session_id']==cap['session_id'],'request_scope')
    if binding is not None:
        require(request['request_id']==binding['request_id'] and request['operation_id']==operation_id
            and request['session_id']==binding['session_id']
            and hashlib.sha256(('biggy:'+request['session_id']).encode()).hexdigest()==binding['conversation_scope_hash'],'request_binding')
    if plan is not None:
        require(plan.get('allowed_read_tools')==['records_read'] and plan.get('document_read') is None
                and plan.get('structured_intent',{}).get('write_requested') is False
                and plan.get('structured_intent',{}).get('needs_evidence') is True
                and plan.get('delivery_presentation','text_only')=='text_only'
                and canonical_json(selection(plan.get('record_read')))==canonical_json(selected),'plan_binding')
    return cap


def validate_packet(packet,request,admitted):
    from api.core_source_contract import canonical_hash
    validate_request(request,admitted)
    keys={'schema','namespace','profile','session_id','request_id','operation_id','source_observed_at',
          'source_revision','complete','rows','gaps','owner_approval_coverage','selection','truncated'}
    require(isinstance(packet,dict) and set(packet)==keys and packet['schema']=='core.paperclip-retained-read.v1','packet_shape')
    require(all(packet[k]==request[k] for k in ('namespace','profile','session_id','request_id','operation_id')),'packet_binding')
    selected=selection({k:v for k,v in request.items() if k not in {'profile','session_id','request_id','operation_id'}})
    require(packet['selection']==selected,'packet_selection')
    rows=packet['rows'];require(isinstance(rows,list) and len(rows)<=4,'packet_rows')
    require(packet['source_revision']==canonical_hash(rows) and type(packet['truncated']) is bool
            and packet['complete']==(not packet['truncated'])
            and packet['gaps']==(['search_limit'] if packet['truncated'] else [])
            and packet['owner_approval_coverage']=='not_an_approval_queue','packet_summary')
    try: observed=datetime.fromisoformat(packet['source_observed_at'])
    except (TypeError,ValueError): raise ValueError('retained_read_clock') from None
    require(observed.tzinfo is not None,'clock')
    require(len(str(packet).encode())<=256*1024,'packet_bound')
    seen=set()
    for row in rows:
        require(isinstance(row,dict) and type(row.get('execution_verified')) is bool
                and isinstance(row.get('semantic_review'),dict)
                and row['semantic_review'].get('status') in {'unreviewed','accepted','rejected'},'packet_row')
        require(row.get('task_id') not in seen,'duplicate_task')
        seen.add(row.get('task_id'))
        if 'task_ids' in selected:
            require(row.get('task_id') in selected['task_ids'] or row.get('identifier') in selected['task_ids'],'row_selection')
        if row['semantic_review']['status']=='accepted':
            require(row['execution_verified'] and isinstance(row['semantic_review'].get('source'),dict),'accepted_proof')
        if row['semantic_review']['status']=='rejected':
            require('artifacts' not in row and 'ecc' not in row,'rejected_content')
    return packet


def validate_envelope(envelope,request,admitted):
    from api.core_source_contract import packet_from_core_receipt
    return validate_packet(packet_from_core_receipt(envelope),request,admitted)


class RetainedSource:
    def __init__(self,binding,*,reader=retrieve,reviews=()):
        self.capability=capability(binding.profile,binding.session_id)
        self.reader=reader;self.reviews=copy.deepcopy(reviews)
    def read(self,request,*,verify_disposition):
        from api.core_source_contract import canonical_hash
        require(callable(verify_disposition) and verify_disposition(copy.deepcopy(request)) is True,'disposition_required')
        validate_request(request,[self.capability])
        selected=selection({k:v for k,v in request.items() if k not in {'request_id','operation_id','profile','session_id'}})
        data=self.reader({k:v for k,v in selected.items() if k!='namespace'},reviews=self.reviews)
        require(verify_disposition(copy.deepcopy(request)) is True,'disposition_changed')
        rows=data['results']
        packet={'schema':'core.paperclip-retained-read.v1',**{k:request[k] for k in ('namespace','profile','session_id','request_id','operation_id')},
            'source_observed_at':datetime.now(timezone.utc).isoformat(),'source_revision':canonical_hash(rows),
            'complete':not data['truncated'],'rows':rows,'gaps':['search_limit'] if data['truncated'] else [],
            'owner_approval_coverage':'not_an_approval_queue','selection':selected,'truncated':data['truncated']}
        return validate_packet(packet,request,[self.capability])
