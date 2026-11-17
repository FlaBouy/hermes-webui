"""Project only a verified Core clock answer already saved canonically. No IO."""
def saved_clock_reply(target,rid,snapshot,messages):
    from .ptt_contract.backend import Binding,native_status
    from .ptt_contract.admission import Rejected
    if snapshot.get('runtime')!='native':return None
    row=snapshot.get('row')
    if not isinstance(row,dict) or row.get('state')!='completed':return None
    phase=row.get('core_disposition') or {};receipt=phase.get('receipt') or {}
    if receipt.get('clock_evidence') is None:return None
    if phase.get('state')!='completed':raise Rejected('clock_reply_disposition_not_completed')
    binding=Binding(target.owner,target.profile,target.conversation,rid,snapshot.get('input_hash'))
    accepted=native_status(binding,target.owner,row,snapshot.get('admission'),snapshot.get('disposition'))
    if accepted.get('submission_accepted') is not True:raise Rejected('clock_reply_admission')
    original=phase.get('binding') or {}
    if (original.get('request_id')!=rid or original.get('session_id')!=target.conversation
            or original.get('conversation_scope_hash')!=binding.scope_hash
            or original.get('input_hash')!=snapshot.get('input_hash')):raise Rejected('clock_reply_scope')
    from api.core_read_result import adapt_core_governed_read_result
    primary={'reply':row.get('reply'),'backend':'gpt','delivery_state':'completed',
             'timing':{'request_id':rid,'native_thread_id':row.get('native_thread_id'),
                       'native_turn_id':row.get('native_turn_id'),'response_id':row.get('response_id')}}
    result=adapt_core_governed_read_result(primary,receipt,binding=original,
        admission_receipt=row.get('core_admission'),native_output=phase.get('parent_native_output'))
    if not result.get('ok') or result.get('final_answer')is not True or not result.get('clock_evidence'):return None
    if not isinstance(messages,list)or len(messages)>10000:raise Rejected('bounded_clock_history')
    from api.core_saved_history import saved_core_final_matches
    rows=[m for m in messages if isinstance(m,dict)and m.get('role')=='assistant'
          and isinstance(m.get('voice_timing'),dict)and m['voice_timing'].get('request_id')==rid]
    if len(rows)!=1:return None
    message=rows[0]
    if (not saved_core_final_matches(message,row,target.conversation) or message.get('content')!=result['reply']
            or any(message['voice_timing'].get(k)!=row.get(k)for k in ['native_thread_id','native_turn_id'])):
        raise Rejected('clock_reply_canonical_identity')
    return {'request_id':rid,'session_id':target.conversation,'input_hash':binding.digest,
            'final_answer_recorded':True,'text':result['reply']}
