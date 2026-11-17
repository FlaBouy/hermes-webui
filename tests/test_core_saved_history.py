from copy import deepcopy
from api.core_saved_history import saved_core_final_matches


def case():
    result={'request_id':'rid','session_id':'sid','operation_id':'op','core_execution_id':'exec','status':'COMPLETED','final_answer':True,'spokenText':'Actual route result.'}
    native={'request_id':'rid','state':'completed','core_disposition':{'receipt':result}}
    message={'role':'assistant','delivery_state':'completed','voice_timing':{'request_id':'rid'},'content':'Actual route result.', 'core_result_receipt':{k:result[k] for k in ('request_id','session_id','operation_id','core_execution_id','status')}}
    return message,native


def test_only_exact_saved_source_final_can_acknowledge_native_history():
    message,native=case()
    assert saved_core_final_matches(message,native,'sid')
    assert not saved_core_final_matches(message,native,'other')
    for key,value in [('content','Different result.'),('delivery_state','pending')]:
        changed=deepcopy(message);changed[key]=value
        assert not saved_core_final_matches(changed,native,'sid')
    for key,value in [('final_answer',False),('core_execution_id','other')]:
        changed=deepcopy(native);changed['core_disposition']['receipt'][key]=value
        assert not saved_core_final_matches(message,changed,'sid')


def test_explicit_voice_release_retires_idle_audio_gate_but_not_inflight_work():
    from types import SimpleNamespace
    from api.biggy_realtime import ConversationOwner
    session=SimpleNamespace(session_id='sid',messages=[])
    for inflight in (False,True):
        owner=ConversationOwner();owner.lease={'sid':'sid','token':'private-fixture','expires':owner.clock()+100,'turn':None,'handoff':'rid'}
        owner.handoffs={('sid','rid'),('other','other-rid')}
        if inflight: owner.native_pending.add('sid')
        owner.action('release',session,{'lease':'private-fixture'})
        assert owner.lease is None
        assert (('sid','rid') in owner.handoffs) is inflight
        assert ('other','other-rid') in owner.handoffs


def test_saved_negative_read_notice_releases_history_without_claiming_success():
    message,native=case()
    native['core_disposition']['receipt'].update(status='NO_VERIFIED_EVIDENCE',final_answer=False)
    notice={'role':'assistant','request_id':'rid','_governed_read_notice':True,'final_answer':False,
            'content':'The request was accepted, but the read did not produce a verified answer. Nothing was resent.'}
    assert saved_core_final_matches(notice,native,'sid')
    assert not saved_core_final_matches(notice,native,'other')
    notice['request_id']='different'
    assert not saved_core_final_matches(notice,native,'sid')


def test_unsupported_tool_is_terminal_saved_history_not_a_stuck_turn():
    message,native=case()
    native['core_disposition']['receipt'].update(status='UNSUPPORTED_SOURCE',final_answer=False)
    notice={'role':'assistant','request_id':'rid','_governed_read_notice':True,'final_answer':False,
            'content':'The request was accepted, but the read did not produce a verified answer. Nothing was resent.'}
    assert saved_core_final_matches(notice,native,'sid')
    assert not saved_core_final_matches(notice,native,'other')
    native['core_disposition']['receipt']['final_answer']=True
    assert not saved_core_final_matches(notice,native,'sid')
