"""Qualify an already saved negative Core read. Pure; never execute or replay."""
from .ptt_contract.admission import Rejected

STATUSES = frozenset({'NO_VERIFIED_EVIDENCE', 'UNSUPPORTED_SOURCE'})

def qualify(target, rid, snapshot):
    if snapshot.get('runtime') != 'native':
        return None
    row = snapshot.get('row')
    if not isinstance(row, dict) or row.get('state') != 'completed' or row.get('request_id') != rid:
        return None
    phase = row.get('core_disposition')
    if not isinstance(phase, dict) or phase.get('state') != 'failed':
        return None
    receipt = phase.get('receipt')
    if not isinstance(receipt, dict) or receipt.get('status') not in STATUSES:
        return None
    binding = phase.get('binding')
    if (not isinstance(binding, dict) or binding.get('request_id') != rid
            or binding.get('session_id') != target.conversation
            or binding.get('conversation_scope_hash') != row.get('scope_hash')
            or binding.get('input_hash') != row.get('input_hash')
            or snapshot.get('input_hash') != row.get('input_hash')):
        raise Rejected('negative_read_binding')
    import hashlib
    if row.get('scope_hash') != hashlib.sha256((target.profile+':'+target.conversation).encode()).hexdigest():
        raise Rejected('negative_read_scope')
    from .ptt_contract.backend import Binding, native_status
    accepted=native_status(Binding(target.owner,target.profile,target.conversation,rid,row.get('input_hash')),
        target.owner,row,snapshot.get('admission'),snapshot.get('disposition'))
    if accepted.get('submission_accepted') is not True:
        raise Rejected('negative_read_admission')
    # Reuse the full, existing admission/operation/native-plan/result validator.
    from api.core_read_result import adapt_core_governed_read_result
    primary={'reply':row.get('reply'),'backend':'gpt','delivery_state':'completed',
             'timing':{'request_id':rid,'native_thread_id':row.get('native_thread_id'),
                       'native_turn_id':row.get('native_turn_id'),'response_id':row.get('response_id')}}
    result = adapt_core_governed_read_result(primary, receipt, binding=binding,
        admission_receipt=row.get('core_admission'), native_output=phase.get('parent_native_output'))
    if (result.get('final_answer') is not False or result.get('status') not in STATUSES
            or result.get('pending') is not False or result.get('suppress_speech') is not True
            or result.get('reply') or result.get('spoken_text')):
        raise Rejected('negative_read_not_terminal')
    notice = snapshot.get('negative_read_notice')
    if (not isinstance(notice, dict) or notice.get('request_id') != rid
            or notice.get('role') != 'assistant' or notice.get('_governed_read_notice') is not True
            or notice.get('final_answer') is not False or snapshot.get('has_final_reply') is not False):
        raise Rejected('negative_read_notice_missing')
    return {'request_id':rid, 'state':'failed', 'submission_accepted':True,
            'reason':'governed_read_no_verified_answer', 'terminal_evidence':result['status'],
            'final_answer':False, 'text_ready':False, 'audio_ready':False, 'retry_submit':False}

def accepted_http(packet, target, rid):
    return (packet.get('session_id') == target.conversation and packet.get('request_id') == rid
        and (packet.get('timing') or {}).get('request_id') == rid
        and packet.get('accepted_request') is True and packet.get('native_journal_submission') is True
        and packet.get('final_answer') is False and packet.get('status') == 'governed_read_failed'
        and packet.get('delivery_state') == 'governed_read_failed'
        and packet.get('reply', '') == '' and packet.get('answer', '') == '')
