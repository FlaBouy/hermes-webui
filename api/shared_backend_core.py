"""Exact shared-call decisions on the installed Core journal and transport.
No model authority fields, resends, latest-revision substitution or provider calls.
"""
from __future__ import annotations
import copy,fcntl,json
from api.shared_backend_contract import validate_call,validate_retained_call,validate_capability,validate_retained_capability,catalog,hashed
from api.core_source_contract import canonical_hash
from api.shared_backend_projection import bounded_result

def expected_request(binding,admission,output,*,retained=False):
    value=output.get('gpt_planning',{}).get('shared_call')
    call=validate_retained_call(value,admission=admission) if retained else validate_call(value)
    if call['tool']=='pa_gui_control' and call['arguments']['action']=='galaxy_focus_selected_document':
        from api.core_document_source import validate_document_capability
        docs=[c for c in admission.get('source_capabilities',[]) if c.get('namespace')=='library_document']
        if len(docs)!=1:raise ValueError('GUI selected document capability missing')
        doc=validate_document_capability(docs[0]);selected=doc['selected_document']
        if doc['session_id']!=binding['session_id'] or doc['profile']!='biggy' or selected is None or not selected['content_sha256']:
            raise ValueError('GUI selected document identity/hash missing')
    kind='shared_backend_action' if call['access']=='write' else 'shared_backend_read'
    if output.get('decision_kind')!=kind:raise ValueError('Shared decision capability mismatch')
    matches=[c for c in admission.get('source_capabilities',[]) if c.get('namespace')=='shared_backend']
    if len(matches)!=1:raise ValueError('Shared source capability missing')
    cap=(validate_retained_capability if retained else validate_capability)(matches[0],profile='biggy',session_id=binding['session_id']);tools=cap.get('tools');entry=catalog()[call['tool']]
    expected=next((tool for tool in tools if tool['name']==call['tool']),None)
    if (cap.get('profile')!='biggy' or cap.get('session_id')!=binding['session_id'] or cap.get('actor')!='pa'
            or cap.get('qualified') is not True or not isinstance(cap.get('account_id'),str)
            or cap.get('catalog_hash')!=hashed(tools) or expected not in tools
           ):
        raise ValueError('Shared trusted source context mismatch')
    import hashlib
    if hashlib.sha256(('biggy:'+binding['session_id']).encode()).hexdigest()!=binding['conversation_scope_hash']:raise ValueError('Shared conversation scope mismatch')
    if call['tool']=='pa_workspace_mutate':
        args=call['arguments'];account=cap.get('office_binding') if args['namespace']=='office_planner_task' else cap.get('workspace_binding')
        if not account or args['authority_binding']!=account:raise ValueError('Shared observed task authority changed')
    return {'request_id':binding['request_id'],'session_id':binding['session_id'],'profile':'biggy',
        'account_id':cap['account_id'],'actor':'pa','operation_id':call['arguments'].get('operation_id') if call['access']=='write' else admission['operation_id'],
        'tool':call['tool'],'access':call['access'],'arguments':call['arguments'],'payload_hash':hashed(call['arguments']),
        'workspace_binding':cap['workspace_binding'],'office_binding':cap.get('office_binding')}

def validate_disposition(decision,binding,admission,output,*,retained=False):
    request=expected_request(binding,admission,output,retained=retained)
    if decision.get('status')!='ACTION_REQUESTED' or decision.get('execution_authorized') is not True or decision.get('final_answer') is not False or decision.get('action_request')!=request:raise ValueError('Shared exact disposition mismatch')
    return request

def result_outcome(result):
    value=result
    if isinstance(value,dict) and value.get('qualification')=='bounded_native_projection':value=value.get('result')
    if isinstance(value,dict) and value.get('omitted_fields') is True:value=value.get('summary')
    if not isinstance(value,dict):return 'unknown'
    state=value.get('state')
    if state in {'rejected','failed'}:return state
    if state in {'pending_reconciliation','outcome_unknown','unknown','not_found','uncertain','ambiguous','identity_mismatch','active','running','rendering'}:return 'pending'
    if value.get('error'):return 'unknown'
    if state=='queued':return 'queued'
    if state in {'committed','complete','cancelled'}:return 'committed'
    if 'state' in value:return 'unknown'
    if value.get('schema')=='biggy.content.receipt.v1' and isinstance(value.get('record_id'),str) and type(value.get('record_version')) is int:return 'committed'
    if isinstance(value.get('id'),str) and (type(value.get('revision')) is int or value.get('kind') in {'brand','template','asset'}):return 'committed'
    if isinstance(value.get('record_id'),str) and type(value.get('version')) is int:return 'committed'
    if isinstance(value.get('imported_ids'),list) and value.get('format')=='biggy-collections-v1':return 'committed'
    return 'unknown'

def read_qualified(tool,result):
    """Known adapter read shapes, checked before bounded projection. No write inference."""
    if tool=='pa_records_backlinks':return isinstance(result,list) and all(isinstance(v,dict) and isinstance(v.get('id'),str) and type(v.get('revision')) is int for v in result)
    if not isinstance(result,dict) or result.get('error'):return False
    if tool=='pa_rolodex_lookup':
        from api.shared_rolodex_read import qualified
        return qualified(result)
    if tool=='pa_workspace_catalog':return isinstance(result.get('binding'),str) and isinstance(result.get('tasks'),list) and isinstance(result.get('projects'),list) and isinstance(result.get('pagination'),dict)
    if tool=='pa_workspace_receipt':return result.get('state') in {'committed','not_found','identity_mismatch'}
    if tool=='pa_records_catalog':return all(isinstance(result.get(k),list) for k in ('collections','views','templates'))
    if tool=='pa_records_get':return isinstance(result.get('id'),str) and type(result.get('revision')) is int
    if tool in {'pa_records_events','pa_records_attachment_intents','pa_records_import_intents','pa_records_promotion_intents'}:return isinstance(result.get('items'),list)
    if tool=='pa_records_attachment':return isinstance(result.get('attachment'),dict) and isinstance(result.get('data_base64'),str)
    if tool=='pa_records_export':return result.get('format')=='biggy-collections-v1'
    if tool=='pa_records_receipt':return result.get('state') in {'committed','not_found'}
    if tool in {'pa_records_search','pa_records_view','pa_records_backlinks'}:return any(isinstance(result.get(k),list) for k in ('items','rows','records','references','backlinks'))
    if tool=='pa_content_library':return isinstance(result.get('binding_id'),str) and all(isinstance(result.get(k),list) for k in ('objects','jobs'))
    if tool=='pa_content_read':return isinstance(result.get('record'),dict)
    if tool=='pa_content_preview':return isinstance(result.get('tuple'),dict) and isinstance(result.get('png_base64'),str)
    if tool=='pa_content_job_status':return result.get('state') in {'queued','active','complete','failed','cancelled'} and isinstance(result.get('id'),str)
    return False

def validate_result_inputs(native,binding,admission,output,payload):
    retained=native.get('core_disposition',{})
    if retained.get('state')!='action_requested':raise ValueError('Shared disposition not retained')
    request=validate_disposition(retained.get('receipt',{}),binding,admission,output,retained=True)
    if not isinstance(payload,dict) or set(payload)!={'action_receipt','action_receipt_hash'}:raise ValueError('Shared result payload invalid')
    receipt=payload['action_receipt'];fields={'schema','operation_id','tool','access','payload_hash','account_id','actor','result','result_hash','outcome'}
    if (not isinstance(receipt,dict) or set(receipt)!=fields or receipt.get('schema')!='biggy.shared.action.receipt.v1'
            or any(receipt.get(k)!=request[k] for k in ('operation_id','tool','access','payload_hash','account_id','actor'))
            or receipt['result_hash']!=hashed(receipt['result']) or payload['action_receipt_hash']!=hashed(receipt)):
        raise ValueError('Shared retained result identity mismatch')
    if request['access']=='write' and receipt['outcome']!=result_outcome(receipt['result']):raise ValueError('Shared write outcome mismatch')
    if request['access']=='read' and receipt['outcome'] not in {'read_complete','unknown'}:raise ValueError('Shared read outcome invalid')
    execution=native.get('shared_execution',{})
    if execution.get('receipt')!=receipt or execution.get('request')!=request:raise ValueError('Shared result lacks retained actual adapter proof')
    return request

def validate_result(decision,native,binding,admission,output,payload):
    request=validate_result_inputs(native,binding,admission,output,payload);source=native['core_disposition']['receipt'];outcome=payload['action_receipt']['outcome']
    if outcome in {'committed','queued','read_complete'}:status,final,state='COMPLETED',True,'completed'
    elif outcome in {'rejected','failed'}:status,final,state='FAILED',True,'failed'
    else:status,final,state='TOOL_PENDING',False,'accepted'
    expected={k:binding[k] for k in ('request_id','session_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier')}
    expected.update(phase='action_result',status=status,permitted=True,decision_kind=output['decision_kind'],final_answer=final,operation_id=admission['operation_id'],admission_execution_id=admission['core_execution_id'],action_disposition_execution_id=source['core_execution_id'],correlation_id=admission['correlation_id'],action_request=request,action_receipt=payload['action_receipt'],action_receipt_hash=payload['action_receipt_hash'])
    if any(decision.get(k)!=v for k,v in expected.items()) or not isinstance(decision.get('core_execution_id'),str) or not decision['core_execution_id'] or decision['core_execution_id'] in {admission['core_execution_id'],source['core_execution_id']}:raise ValueError('Shared terminal result mismatch')
    return state

def complete(primary,binding,admission,output,decision,*,conversation_scope,sources,submit,state_dir=None):
    from api.biggy_gpt import _state_dir_path,_save,begin_governed_handoff,consume_governed_handoff
    from api.native_journal_store import load
    from api.core_disposition_journal import _validate_native,_validate_decision,resolve_core_phase
    request=validate_disposition(decision,binding,admission,output);root=_state_dir_path(state_dir);path=root/'conversation.json'
    runtime=getattr(sources,'shared_backend',None)
    if runtime is None or runtime.capability not in admission.get('source_capabilities',[]):raise PermissionError('Actual shared source admission missing')
    def transaction(change):
        with (root/'conversation.lock').open('a+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX);store=load(path);native=_validate_native(store,binding,admission,output)
            retained=native.get('core_disposition',{})
            if retained.get('state')!='action_requested' or retained.get('receipt')!=decision or _validate_decision(decision,binding,admission,output)!='action_requested':raise ValueError('Shared authorization not retained')
            result,modified=change(native)
            if modified:_save(path,store)
            return copy.deepcopy(result)
    def reserve(native):
        prior=native.get('shared_execution')
        if prior is not None:
            if prior.get('request')!=request:raise ValueError('Shared execution immutable identity conflict')
            return (prior,False),False
        row={'request':request,'state':'reserved','receipt':None};native['shared_execution']=row
        return (row,True),True
    row,first=transaction(reserve);receipt=row.get('receipt')
    if receipt is None:
        call=output['gpt_planning']['shared_call']
        try:
            if first and call['tool']=='pa_gui_control':
                result=runtime.dispatch_gui(call,request_id=binding['request_id'],objective=binding['objective'],**({'admission':admission} if call['arguments']['action']=='galaxy_focus_selected_document' else {}))
            elif first and call['tool']=='pa_olympus_control':
                result=runtime.dispatch_olympus(call,request_id=binding['request_id'],objective=binding['objective'])
            else:
                result=runtime.dispatch(call) if first else runtime.recover(call) if call['access']=='write' else {'state':'outcome_unknown','resend':False}
        except ValueError as exc:
            # GUI validation raises before any effect: a deterministic refusal, not an uncertain outcome.
            import logging;logging.getLogger(__name__).warning('shared dispatch refused tool=%s reason=%s',call.get('tool'),exc)
            result={'state':'rejected','reason':str(exc)[:120]} if first and call.get('tool')=='pa_gui_control' else {'state':'outcome_unknown','resend':False}
        except Exception:
            import logging;logging.getLogger(__name__).exception('shared dispatch fault tool=%s',call.get('tool'))
            result={'state':'outcome_unknown','resend':False}
        outcome=('read_complete' if read_qualified(call['tool'],result) else 'unknown') if call['access']=='read' else result_outcome(result)
        workspace_view = (call['tool']=='pa_workspace_catalog' and output.get('gpt_planning',{}).get('structured_intent',{}).get('kind') in {'workspace_tasks_list','workspace_task_create_preflight'})
        projected=bounded_result(call['tool'],call['arguments'],result,workspace_view=workspace_view)
        if outcome in {'unknown','pending'}:
            return {**copy.deepcopy(primary),'agent_handoff':False,'reply':'The shared operation is unconfirmed. The original request is retained for receipt-only recovery; it was not resent.','delivery_state':'completed','execution_backend':'governed_pa','shared_backend_status':outcome,'shared_backend_result':projected,'core_action_final_uncertain':True}
        receipt={'schema':'biggy.shared.action.receipt.v1',**{k:request[k] for k in ('operation_id','tool','access','payload_hash','account_id','actor')},'result':projected,'result_hash':hashed(projected),'outcome':outcome}
        def save(native):
            current=native['shared_execution']
            if current['request']!=request:raise ValueError('Shared execution changed')
            if current['receipt'] is not None and current['receipt']!=receipt:raise ValueError('Shared execution result changed')
            current.update(receipt=receipt,state='observed');return current,True
        transaction(save)
    payload={'action_receipt':receipt,'action_receipt_hash':hashed(receipt)};final=None
    try:
        phase=resolve_core_phase(binding,admission,output,phase='action_result',phase_payload=payload,state_dir=state_dir,submit=lambda b,a,o,p:submit(b,a,decision,p));final=phase.get('receipt')
        if not isinstance(final,dict):raise ValueError('Shared final receipt unconfirmed')
    except Exception:pass
    outcome=receipt['outcome'];known=outcome in {'committed','queued','read_complete','rejected','failed'}
    if known:
        try:
            begin_governed_handoff(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir);consume_governed_handoff(binding['request_id'],conversation_scope=conversation_scope,state_dir=state_dir)
        except Exception:pass
    reply={'committed':'The shared change was saved.','queued':'The export request was queued; rendering is not yet complete.','read_complete':'The shared read completed.','rejected':'The authority rejected this change without saving it.','failed':'The shared operation returned a failed outcome.'}.get(outcome,'The shared operation is unconfirmed. Its original identity is retained; it was not resent.')
    if outcome=='read_complete':
        from api.workspace_catalog_projection import catalog_reply
        task_reply = catalog_reply(receipt['result'], binding.get('objective', '')) if request['tool']=='pa_workspace_catalog' else None
        reply = task_reply or reply+'\n'+json.dumps(receipt['result'],ensure_ascii=False)
    if request['tool']=='pa_rolodex_lookup':
        from api.shared_rolodex_read import reply as rolodex_reply
        reply=rolodex_reply(receipt['result'],final is not None)
    from api.biggy_gui_control import SCREEN_ACTIONS,screen_reply,PHASEWORKS_ACTIONS,phaseworks_reply
    if request['tool']=='pa_gui_control' and request['arguments'].get('action') in SCREEN_ACTIONS:
        # Audio pane and Visual Phone: say what was opened, or the plain reason it was not.
        inner=receipt['result'].get('result') if isinstance(receipt.get('result'),dict) else None
        reply=(phaseworks_reply(request['arguments'],outcome,final is not None and receipt['result'].get('complete') is True,inner) if request['arguments'].get('action') in PHASEWORKS_ACTIONS else screen_reply(request['arguments'],outcome,final is not None,inner.get('reason') if isinstance(inner,dict) else None))
    elif request['tool']=='pa_gui_control':
        reply=('The requested GUI view is open.' if final is not None and outcome=='committed' else
               'The GUI action is not confirmed by the active receiver and Core.' if final is None else
               'The GUI action was refused or could not complete safely.')
    if request['tool']=='pa_olympus_control':
        if final is None:
            reply='OLYMPUS returned a result, but its Core receipt is unconfirmed.'
        elif outcome=='committed':
            from api.olympus_control import action_reply
            reply=action_reply(request['arguments']['action'], receipt['result'].get('result'))
        else:
            reply='OLYMPUS could not confirm that command on the active display.'
    return {**copy.deepcopy(primary),'agent_handoff':False,'reply':reply,'delivery_state':'completed','execution_backend':'governed_pa','shared_backend_result':receipt,'core_action_final_uncertain':final is None,'core_disposition_receipt':final,'shared_backend_status':outcome}
