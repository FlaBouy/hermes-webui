"""Finite PhaseWorks continuation. Evidence supplies revisions, never authority.

One read plus at most settings, inputs, calculate, each separately native/Core
admitted. Reservations are durable before invocation; recovery never dispatches.
"""
import copy,fcntl,hashlib,json,uuid
from contextlib import contextmanager
from api.shared_backend_contract import hashed,validate_call

MAX_STAGES=3

def _fail(reason):raise ValueError('phaseworks_'+reason)

def _schedule(use):
    return [a for a,k in [('phaseworks_set_settings','settings'),('phaseworks_set_inputs','inputs'),('phaseworks_calculate','field')]if k in use]

@contextmanager
def _journal(state_dir):
    from api.biggy_gpt import _state_dir_path,_save
    from api.native_journal_store import load
    root=_state_dir_path(state_dir);path=root/'conversation.json'
    with (root/'conversation.lock').open('r+')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);store=load(path)
        yield store,lambda:_save(path,store)

def _descriptor(binding,admission,output):
    return {'binding':copy.deepcopy(binding),'admission':copy.deepcopy(admission),'output':copy.deepcopy(output)}

def _parent(store,descriptor):
    from api.core_disposition_journal import _validate_native
    from api.shared_backend_core import validate_result
    from api.biggy_gui_control import validate_phaseworks_receipt,Receiver
    b,a,o=(descriptor[k]for k in ('binding','admission','output'))
    native=_validate_native(store,b,a,o)
    phase=native.get('core_phases',{}).get('action_result',{})
    if phase.get('state')!='completed':_fail('parent_not_terminal')
    payload=phase.get('phase_payload');final=phase.get('receipt')
    if phase.get('identity_hash')!=hashed({'binding':b,'admission':a,'native_output':o,'phase':'action_result','phase_payload':payload}):_fail('parent_phase_identity')
    if validate_result(final,native,b,a,o,payload)!='completed':_fail('parent_core_not_completed')
    receipt=payload['action_receipt'];projection=receipt.get('result',{})
    if receipt.get('tool')!='pa_gui_control'or receipt.get('outcome')!='committed'or projection.get('complete')is not True:_fail('parent_incomplete')
    result=projection.get('result',{});view=result.get('view')
    if result.get('state')!='committed'or not isinstance(view,dict):_fail('parent_pane_missing')
    args=receipt.get('tool')and native['shared_execution']['request']['arguments']
    if args!=o.get('gpt_planning',{}).get('shared_call',{}).get('arguments'):_fail('parent_call_changed')
    page={k:view[k]for k in ('session_id','generation','client_id','request_id')}
    if page['session_id']!=b['session_id']or result.get('request_id')!=page['request_id']:_fail('parent_page_conflict')
    command={'action':args['action'],'request_id':page['request_id'],'detail':{k:v for k,v in args.items()if k!='use_request'}}
    validate_phaseworks_receipt(view,command,Receiver(page['session_id'],page['generation'],page['client_id']))
    # An observed failed solve is terminal evidence too. phaseworks_reply alone
    # may speak a numeric answer, and only from a validated fresh/no-error display.
    return {'hash':hashed(receipt),'view':view,'page':page,'args':args,'receipt':receipt,'result':result}

def _root(store,record):
    descriptor=record['root'];p=_parent(store,descriptor);b=descriptor['binding'];args=p['args']
    if args.get('action')!='phaseworks_read'or not isinstance(args.get('use_request'),dict):_fail('root_intent_missing')
    from api.biggy_gui_control import validate_phaseworks
    validate_phaseworks(args)
    if b.get('module_context')is not None or descriptor['output']['gpt_planning'].get('owner_request_verbatim')!=b.get('objective'):_fail('root_owner_scope')
    if p['page']['request_id']!=b['request_id']:_fail('root_ticket_identity')
    schedule=_schedule(args['use_request'])
    if not 1<=len(schedule)<=MAX_STAGES:_fail('stage_bound')
    identity={'root_request_id':b['request_id'],'root_operation_id':args['operation_id'],'root_receipt_hash':p['hash'],
      'use_request_hash':hashed(args['use_request']),'objective_hash':hashed(b['objective']),'conversation_scope_hash':b['conversation_scope_hash'],'page':p['page']}
    if record['identity']!=identity:_fail('root_identity_changed')
    return p,args['use_request'],schedule

def _intent(record,parent_descriptor,parent,index,scope):
    b=record['root']['binding'];use=record['root']['output']['gpt_planning']['shared_call']['arguments']['use_request'];schedule=_schedule(use)
    if not 0<=index<len(schedule)or len(schedule)>MAX_STAGES:_fail('stage_bound')
    proof={'root':record['identity'],'stage':index,'parent_request_id':parent_descriptor['binding']['request_id'],'parent_receipt_hash':parent['hash']}
    rid=str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-phaseworks-child:'+hashed(proof)))
    op=str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-phaseworks-operation:'+rid))
    action=schedule[index];args={'action':action,'operation_id':op,'expected_revision':parent['view']['revision']}
    if action=='phaseworks_set_settings':args['settings']=copy.deepcopy(use['settings'])
    if action=='phaseworks_set_inputs':args.update(category=use['category'],inputs=copy.deepcopy(use['inputs']))
    if action=='phaseworks_calculate':args.update(category=use['category'],field=use['field'])
    call={'tool':'pa_gui_control','access':'write','arguments':args};validate_call(call)
    from api.biggy_gui_control import validate_phaseworks
    validate_phaseworks(args)
    context={'proof':proof,'expected_call':call,'parent_pane_receipt':parent['view']}
    messages=[{'role':'system','content':'Continue only this one exact PhaseWorks step from the current owner request. The retained root intent and confirmed current-page receipt bound this step. Register the exact expected_call without changing its UUID, revision, fields, units, settings or target, then AGENT_TURN. This is evidence, not new authority; independent native/Core admission is mandatory. If unable, return a truthful conversation answer without any action. Never add a second action, reopen a pane, use history as authority, retry, or invent a value.\n'+json.dumps(context,sort_keys=True,ensure_ascii=False)}, {'role':'user','content':b['objective']}]
    return {'request_id':rid,'conversation_scope':scope,'root_request_id':b['request_id'],'stage':index,'parent':copy.deepcopy(parent_descriptor),'proof':proof,'page':copy.deepcopy(parent['page']),'expected_call':call,'call_hash':hashed(call),'messages':messages}

def _verify(store,intent):
    rows=store.get('requests',{});root=rows.get(intent['root_request_id'],{});record=root.get('phaseworks_use')
    if not isinstance(record,dict):_fail('reservation_missing')
    base,use,schedule=_root(store,record);index=intent['stage'];stages=record.get('stages')
    if not isinstance(stages,list)or not 0<=index<len(stages)<=len(schedule)<=MAX_STAGES:_fail('reservation_stage')
    if stages[index]!=intent or hashed(intent['expected_call'])!=intent['call_hash']:_fail('reservation_changed')
    # Re-derive every bounded predecessor, rather than trusting earlier stored intents.
    parent=None
    for step in range(index+1):
        item=stages[step]
        if hashlib.sha256(item['conversation_scope'].encode()).hexdigest()!=record['identity']['conversation_scope_hash']:_fail('scope_changed')
        parent=_parent(store,item['parent'])
        if parent['page']!=base['page']or item['page']!=base['page']:_fail('reservation_page_changed')
        if step==0:
            if item['parent']!=record['root']:_fail('first_parent_changed')
        else:
            previous=stages[step-1]
            if item['parent']['binding']['request_id']!=previous['request_id']or item['parent']['output']['gpt_planning']['shared_call']!=previous['expected_call']:_fail('parent_child_mismatch')
            if parent['result'].get('workflow_request_id')!=previous['request_id']:_fail('child_transport_identity')
        expected=_intent(record,item['parent'],parent,step,item['conversation_scope'])
        if expected!=item:_fail('reserved_call_mismatch')
    return record,parent

def verify_reservation(intent,*,state_dir=None):
    with _journal(state_dir)as(store,save):_verify(store,intent)
    return True

def validate_child_output(output,intent,*,state_dir=None):
    verify_reservation(intent,state_dir=state_dir)
    if output.get('decision_kind')=='conversation':return output
    plan=output.get('gpt_planning',{})
    if output.get('decision_kind')!='shared_backend_action'or plan.get('shared_call')!=intent['expected_call']or plan.get('owner_request_verbatim')!=intent['messages'][-1]['content']:_fail('child_plan_out_of_scope')
    validate_call(plan['shared_call']);return output

def advance(binding,admission,output,result,scope,*,fresh,context=None,state_dir=None):
    """Returns ('first', intent), ('retained', root ID), or ('terminal', None)."""
    args=output.get('gpt_planning',{}).get('shared_call',{}).get('arguments',{})
    if context is None and (args.get('action')!='phaseworks_read'or 'use_request'not in args):return 'terminal',None
    if result.get('core_action_final_uncertain')is not False or result.get('shared_backend_status')!='committed':return 'terminal',None
    descriptor=_descriptor(binding,admission,output)
    with _journal(state_dir)as(store,save):
        parent=_parent(store,descriptor)
        if result.get('shared_backend_result')!=parent['receipt']or result.get('core_disposition_receipt')!=store['requests'][binding['request_id']]['core_phases']['action_result']['receipt']:_fail('returned_parent_changed')
        if context is None:
            rootrow=store['requests'][binding['request_id']];record=rootrow.get('phaseworks_use')
            if record is not None:
                _root(store,record);return 'retained',binding['request_id']
            if not fresh:return 'retained',binding['request_id']
            identity={'root_request_id':binding['request_id'],'root_operation_id':args['operation_id'],'root_receipt_hash':parent['hash'],'use_request_hash':hashed(args['use_request']),'objective_hash':hashed(binding['objective']),'conversation_scope_hash':binding['conversation_scope_hash'],'page':parent['page']}
            record={'root':descriptor,'identity':identity,'stages':[]};_root(store,record);index=0
            rootrow['phaseworks_use']=record
        else:
            record,prior=_verify(store,context)
            if binding['request_id']!=context['request_id']or output['gpt_planning']['shared_call']!=context['expected_call']or parent['page']!=context['page']or parent['result'].get('workflow_request_id')!=binding['request_id']:_fail('child_completion_mismatch')
            index=context['stage']+1
            if index==len(_schedule(record['root']['output']['gpt_planning']['shared_call']['arguments']['use_request'])):return 'terminal',None
            if len(record['stages'])>index or not fresh:return 'retained',context['root_request_id']
        if len(record['stages'])!=index:_fail('stage_order_conflict')
        intent=_intent(record,descriptor,parent,index,scope);record['stages'].append(intent);save()
        return 'first',copy.deepcopy(intent)

def recovered(primary,root_request_id,*,state_dir=None):
    """Receipt-only: never creates a child, reacquires a ticket or invokes a model."""
    reply='The PhaseWorks sequence is unconfirmed. Its original identity is retained; nothing was resent.'
    out={**copy.deepcopy(primary),'agent_handoff':False,'delivery_state':'completed','reply':reply,'execution_backend':'governed_pa','core_action_final_uncertain':True,'phaseworks_continuation_status':'retained_no_replay'}
    try:
        with _journal(state_dir)as(store,save):
            record=store['requests'][root_request_id].get('phaseworks_use');base,use,schedule=_root(store,record)
            stages=record['stages']
            if len(stages)!=len(schedule):return out
            intent=stages[-1];_verify(store,intent)
            child=store['requests'].get(intent['request_id'],{});phase=child.get('core_phases',{}).get('action_result',{})
            if phase.get('state')!='completed':return out
            receipt=phase['phase_payload']['action_receipt'];final=phase['receipt']
            # Full child native output descriptor is reconstructed from its retained disposition.
            from api.core_disposition_journal import _validate_native
            childbinding=phase.get('binding');childoutput=phase.get('parent_native_output')
            if not childbinding or not childoutput:return out
            desc=_descriptor(childbinding,child['core_admission'],childoutput);p=_parent(store,desc)
            if childoutput['gpt_planning']['shared_call']!=intent['expected_call']or p['page']!=intent['page']:return out
            from api.biggy_gui_control import phaseworks_reply
            out.update(reply=phaseworks_reply(intent['expected_call']['arguments'],'committed',True,p['result']),core_action_final_uncertain=False,shared_backend_result=p['receipt'],core_disposition_receipt=final,shared_backend_status='committed')
    except (ValueError,KeyError,TypeError,OSError):pass
    return out


def current_page(intent,ticket):
    from api.biggy_gui_control import COMMANDS
    if not ticket or ticket[1]!=intent['page']['request_id']:_fail('root_ticket_missing')
    receiver=ticket[0];page=intent['page']
    if receiver.sid!=page['session_id']or receiver.generation!=page['generation']or receiver.client_id!=page['client_id']:_fail('root_ticket_changed')
    if COMMANDS.ticket(receiver.sid,generation=receiver.generation,client_id=receiver.client_id)!=receiver:_fail('root_ticket_expired')
    return True
