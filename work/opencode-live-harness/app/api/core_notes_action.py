"""Finite model-selected Notes writes on the existing native/Core receipt path."""
from __future__ import annotations
import copy
import hashlib
import re
from api.core_source_contract import canonical_hash

NOTE_SCHEMA={'type':'object','additionalProperties':False,'properties':{
    'title':{'type':'string','maxLength':240},'body':{'type':'string','maxLength':100000},
    'folder_id':{'type':'string','maxLength':128},'links':{'type':'array','maxItems':2,'items':{'type':'object','additionalProperties':False,'properties':{'kind':{'enum':['task','workspace_task','project','workspace_project']},'id':{'type':'string','maxLength':128}},'required':['kind','id']}}},'required':['title','body']}
ACTION_SCHEMA={'type':'object','additionalProperties':False,'properties':{
    'action':{'enum':['create','update','delete','restore']},'id':{'type':'string','pattern':'^[a-f0-9]{32}$'},
    'version':{'type':'integer','minimum':1},'note':NOTE_SCHEMA},'required':['action']}

def validate_action(value):
    if not isinstance(value,dict) or value.get('action') not in {'create','update','delete','restore'}:
        raise ValueError('notes_action_invalid')
    action=value['action'];expected={'action'}|({'note'} if action=='create' else {'id','version','note'} if action=='update' else {'id','version'})
    if set(value)!=expected: raise ValueError('notes_action_shape')
    if action!='create' and (not isinstance(value['id'],str) or not re.fullmatch('[a-f0-9]{32}',value['id']) or type(value['version']) is not int or not 1<=value['version']<=9007199254740991):
        raise ValueError('notes_action_identity_version')
    if action in {'create','update'}:
        from api.biggy_notes import text
        note=value['note']
        if not isinstance(note,dict) or set(note)-{'title','body','folder_id','links'} or not {'title','body'}<=set(note): raise ValueError('notes_action_note_shape')
        text(note['title'],'title',240);text(note['body'],'body',100000)
        if 'folder_id' in note:
            text(note['folder_id'],'folder',128,True)
            if not re.fullmatch(r'(?:default|[a-f0-9]{32})',note['folder_id']):raise ValueError('notes_action_folder')
        links=note.get('links',[])
        if not isinstance(links,list) or len(links)>2:raise ValueError('notes_action_links')
        from api.biggy_notes import LINK_CATEGORIES
        kinds=set()
        for link in links:
            if (not isinstance(link,dict) or set(link)!={'kind','id'} or not isinstance(link.get('kind'),str) or link['kind'] not in LINK_CATEGORIES or LINK_CATEGORIES[link['kind']] in kinds
                    or not isinstance(link['id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',link['id'])):raise ValueError('notes_action_links')
            kinds.add(LINK_CATEGORIES[link['kind']])
    out=copy.deepcopy(value)
    if action in {"create","update"}:out["note"]["title"]=out["note"]["title"].strip()
    return out

def validate_disposition(decision,binding,admission,output):
    action=validate_action(output.get('gpt_planning',{}).get('notes_action'))
    caps=admission.get('source_capabilities',[])
    match=[c for c in caps if c.get('namespace')=='biggy_notes']
    if len(match)!=1 or match[0].get('operations')!=['list','detail','create','update','delete','restore'] or match[0].get('qualified') is not True:
        raise ValueError('notes_action_capability_missing')
    profile=match[0]['profile']
    if (hashlib.sha256((profile+':'+binding['session_id']).encode()).hexdigest()!=binding['conversation_scope_hash']
            or match[0]['session_id']!=binding['session_id'] or decision.get('status')!='ACTION_REQUESTED'
            or decision.get('final_answer') is not False or decision.get('execution_authorized') is not True
            or decision.get('action_request')!={'request_id':binding['request_id'],'session_id':binding['session_id'],
                'profile':profile,'operation_id':admission['operation_id'],'action':action,'action_hash':canonical_hash(action)}):
        raise ValueError('notes_action_disposition_binding')
    return decision['action_request']

def validate_result_inputs(native,binding,admission,output,payload):
    row=native.get('core_disposition',{});decision=row.get('receipt')
    if row.get('state')!='action_requested' or not isinstance(decision,dict):raise ValueError('notes_action_not_retained')
    request=validate_disposition(decision,binding,admission,output)
    receipt=payload.get('action_receipt')
    op=canonical_hash({k:request[k] for k in ('profile','session_id','request_id','operation_id')})
    if (set(payload)!={'action_receipt','action_receipt_hash'} or not isinstance(receipt,dict)
            or receipt.get('operation_id')!=op or receipt.get('payload_hash')!=request['action_hash']
            or payload['action_receipt_hash']!=canonical_hash(receipt)):
        raise ValueError('notes_action_local_receipt_mismatch')
    note=receipt.get('note')
    if not isinstance(note,dict) or (request['action']['action']!='create' and note.get('id')!=request['action']['id']):
        raise ValueError('notes_action_result_note_mismatch')
    return request

def validate_result(decision,native,binding,admission,output,payload):
    request=validate_result_inputs(native,binding,admission,output,payload)
    source=native['core_disposition']['receipt']
    expected={k:binding[k] for k in ('request_id','session_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier')}
    expected.update(phase='action_result',status='COMPLETED',permitted=True,decision_kind='notes_action',
        final_answer=True,operation_id=admission['operation_id'],admission_execution_id=admission['core_execution_id'],
        action_disposition_execution_id=source['core_execution_id'],correlation_id=admission['correlation_id'],
        action_request=request,action_receipt=payload['action_receipt'],action_receipt_hash=payload['action_receipt_hash'])
    if (not isinstance(decision,dict) or any(decision.get(k)!=v for k,v in expected.items()) or not isinstance(decision.get('core_execution_id'),str)
            or not decision['core_execution_id'] or decision['core_execution_id'] in {admission['core_execution_id'],source['core_execution_id']}):
        raise ValueError('notes_action_final_receipt_mismatch')
    return 'completed'

def complete(primary,binding,admission,output,decision,*,conversation_scope,sources,submit,state_dir=None):
    """Use exact retained authorization; local save+receipt commit once, remote phase once."""
    from api.biggy_gpt import get_scoped_gpt_request_row,begin_governed_handoff,consume_governed_handoff
    from api.core_disposition_journal import _validate_decision,resolve_core_phase,get_scoped_core_phase
    request=validate_disposition(decision,binding,admission,output)
    native=get_scoped_gpt_request_row(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir)
    retained=native.get('core_disposition',{})
    if retained.get('state')!='action_requested' or retained.get('receipt')!=decision or _validate_decision(decision,binding,admission,output)!='action_requested':
        raise ValueError('notes_action_not_retained')
    from api.biggy_notes import Notes,store
    bound=sources.bindings.get('biggy_notes')
    if bound is None:raise ValueError('notes_action_profile_store_mismatch')
    current=store(profile_home=bound.database.parents[2])
    if bound is None or bound.profile!=request['profile'] or bound.session_id!=binding['session_id'] or current.path!=bound.database:
        raise ValueError('notes_action_profile_store_mismatch')
    op=canonical_hash({k:request[k] for k in ('profile','session_id','request_id','operation_id')})
    try:
        receipt=current.act(request['action'],operation=op)
    except ValueError as exc:
        try:
            if not native.get('handoff_consumed'):
                begin_governed_handoff(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir)
                consume_governed_handoff(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir)
        except Exception:
            pass
        return {**copy.deepcopy(primary),'agent_handoff':False,'reply':'The note was not changed. '+str(exc),
                'delivery_state':'completed','notes_action_status':'not_saved','notes_action_error':str(exc),'execution_backend':'governed_pa'}
    payload={'action_receipt':receipt,'action_receipt_hash':canonical_hash(receipt)}
    final=None
    try:
        phase=resolve_core_phase(binding,admission,output,phase='action_result',phase_payload=payload,state_dir=state_dir,
            submit=lambda b,a,o,p:submit(b,a,decision,p))
        final=phase.get('receipt')
        if not isinstance(final,dict): raise ValueError('notes_action_final_unconfirmed')
        validate_result(final,{'core_disposition':retained},binding,admission,output,payload)
    except Exception:
        # After the durable local commit, a remote/journal fault cannot turn a
        # completed local save into a failure claim or authorize a duplicate.
        return {**copy.deepcopy(primary),'agent_handoff':False,'reply':'The note was saved locally. The final acknowledgment is unconfirmed; it was not saved again.',
                'delivery_state':'completed','notes_action_receipt':receipt,'core_action_final_uncertain':True,
                'notes_action_status':'saved_local_final_unconfirmed','execution_backend':'governed_pa'}
    history_uncertain=False
    try:
        if not native.get('handoff_consumed'):
            begin_governed_handoff(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir)
            consume_governed_handoff(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir)
    except Exception:
        history_uncertain=True
    verb={'create':'Saved','update':'Updated','delete':'Moved to trash','restore':'Restored'}[request['action']['action']]
    return {**copy.deepcopy(primary),'agent_handoff':False,'reply':verb+' “'+(receipt['note']['title'] or 'Untitled note')+'”.',
            'delivery_state':'completed','notes_action_receipt':receipt,'core_admission_receipt':admission,'core_disposition_receipt':final,
            'execution_backend':'governed_pa','reasoning_authority':'native_frontier_gpt',
            'notes_action_status':'completed_history_unconfirmed' if history_uncertain else 'completed',
            'core_action_final_uncertain':False}
