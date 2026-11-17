"""Read-only voice authority from server lease + retained exact source receipt.

This never claims audio, infers a selected session, admits a generic action or
rewrites Chief custody. Call before I/O and again before result commit.
"""
import re

def physical_current(session,lease):
    if lease.get('transport')!='physical_pedal':return
    from api.voice_selection import store,CONTROLLERS
    from api.chief_gui.native_call import call_active
    selection=store().require(session.session_id,lease.get('selection_epoch'))
    CONTROLLERS.require_ack(selection,{'controller_id':lease.get('controller_id'),'press_nonce':lease.get('press_nonce')})
    if call_active():raise PermissionError('Chief native Call custody is unavailable for Biggy audio.')

def physical_source(session,lease,body,*,selection_reader=None,chief_active=None):
    if lease.get('transport')!='physical_pedal':raise PermissionError('Physical owner lease required.')
    sid=session.session_id;press=lease.get('press_id');epoch=lease.get('selection_epoch');tid=body.get('source_turn_id')
    if (lease.get('sid')!=sid or not isinstance(press,str) or not re.fullmatch(r'[A-Za-z0-9_]{16,64}',press)
            or not isinstance(epoch,str) or not re.fullmatch(r'[a-f0-9]{32}',epoch)
            or not isinstance(tid,str) or lease.get('transferred_turn_id')!=tid):raise PermissionError('Exact physical press, selection and transferred turn required.')
    if selection_reader is None:
        physical_current(session,lease)
        from api.voice_selection import store
        selection_reader=store().require
    selection_reader(sid,epoch)
    if chief_active is None:
        from api.chief_gui.native_call import call_active
        chief_active=call_active
    if chief_active():raise PermissionError('Chief native Call custody is unavailable for Biggy work.')
    rows=[r for r in session.messages if (r.get('biggy_realtime') or {}).get('turn_id')==tid]
    users=[r for r in rows if r.get('role')=='user'];answers=[r for r in rows if r.get('role')=='assistant']
    if len(users)!=1 or len(answers)!=1 or str(users[0].get('content','')).strip()!=str(body.get('text','')).strip():raise PermissionError('Exact retained physical owner transcript required.')
    for row in (users[0],answers[0]):
        meta=row.get('biggy_realtime') or {}
        if meta.get('transport')!='physical_pedal' or meta.get('physical_press_id')!=press or meta.get('selection_epoch')!=epoch:raise PermissionError('Physical source receipt does not match current custody.')
    meta=answers[0]['biggy_realtime']
    if (meta.get('state')!='transferred' or meta.get('provider_response_status')!='completed'
            or meta.get('provider_output_types')!=['function_call'] or meta.get('provider_tool_handoff')!='handoff_to_pa_core'):
        raise PermissionError('Completed model-selected tool-only transfer required.')
    disposition=meta.get('handoff_disposition')
    if disposition and disposition.get('request_id')!=body.get('request_id'):raise PermissionError('Source turn belongs to another handoff.')
    return answers[0]

def handoff_authority(session,body,lease,*,owner):
    rid=body.get('request_id')
    if (lease.get('sid')!=session.session_id or lease.get('token')!=body.get('lease')
            or owner.clock()>=lease.get('expires',0) or lease.get('handoff')!=rid):raise PermissionError('Voice handoff custody changed.')
    origin=owner.handoff_origins.get((session.session_id,rid)) or {}
    if origin.get('transport')!=lease.get('transport','browser'):raise PermissionError('Handoff transport identity changed.')
    if lease.get('transport')=='physical_pedal':
        if origin.get('press_id')!=lease.get('press_id') or origin.get('selection_epoch')!=lease.get('selection_epoch') or origin.get('source_turn_id')!=body.get('source_turn_id'):raise PermissionError('Physical handoff identity changed.')
        physical_source(session,lease,body)
    elif lease.get('transport','browser')!='browser':raise PermissionError('Unsupported read transport.')

def result_authority(session,body,lease,*,owner):
    """Result requests cannot supply a different origin; recover server receipt."""
    origin=owner.handoff_origins.get((session.session_id,body.get('request_id'))) or {}
    original={**body,'source_turn_id':origin.get('source_turn_id'),'text':origin.get('text')}
    handoff_authority(session,original,lease,owner=owner)
