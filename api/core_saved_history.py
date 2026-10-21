"""Acknowledge only Core finals already saved in this exact GUI conversation."""
from __future__ import annotations


def saved_core_final_matches(message, native, session_id):
    if not isinstance(message,dict) or not isinstance(native,dict):
        return False
    result = (native.get('core_disposition') or {}).get('receipt')
    saved = message.get('core_result_receipt')
    if not isinstance(result,dict):
        return False
    rid=native.get('request_id')
    # An app-authored negative outcome is also saved history, not an answer.
    if (message.get('_governed_read_notice') is True and message.get('role')=='assistant'
            and message.get('final_answer') is False and message.get('request_id')==rid
            and native.get('state')=='completed' and result.get('request_id')==rid
            and result.get('session_id')==session_id and result.get('final_answer') is False
            and result.get('status') in {'PARTIAL_EVIDENCE','NO_VERIFIED_EVIDENCE','UNSUPPORTED_SOURCE'}
            and str(message.get('content') or '').startswith('The request was accepted, but the read did not produce a verified answer.')):
        return True
    if not isinstance(saved,dict):
        return False
    return bool(rid and native.get('state')=='completed'
        and message.get('role')=='assistant' and message.get('delivery_state')=='completed'
        and (message.get('voice_timing') or {}).get('request_id')==rid
        and result.get('session_id')==session_id and result.get('request_id')==rid
        and result.get('final_answer') is True
        and isinstance(result.get('spokenText'),str) and result['spokenText']==message.get('content')
        and all(saved.get(k)==result.get(k) for k in
                ('request_id','session_id','operation_id','core_execution_id','status')))


def reconcile_saved_core_history(session, *, state_dir=None):
    from api.biggy_gpt import get_scoped_gpt_request_row, acknowledge_history
    scope='biggy:'+session.session_id
    for message in getattr(session,'messages',[]) or []:
        if not isinstance(message,dict):
            continue
        if isinstance(message.get('core_result_receipt'),dict):
            rid=message['core_result_receipt'].get('request_id')
        elif message.get('_governed_read_notice') is True:
            rid=message.get('request_id')
        else:
            continue
        if not rid:
            continue
        native=get_scoped_gpt_request_row(rid,conversation_scope=scope,state_dir=state_dir)
        if native and not native.get('history_acknowledged') and saved_core_final_matches(message,native,session.session_id):
            acknowledge_history(rid,state_dir=state_dir)
