"""Presentation-only dispositions bound to an existing voice turn and handoff.

Caller holds the existing owner/session locks and owns admission. These helpers
grant no tools, release no work fence, and never resend/cancel a native request.
"""
from copy import deepcopy

def source_turn(session,lease,body):
    turn_id=body.get('source_turn_id')
    if turn_id is None:return None
    if (not isinstance(turn_id,str) or not turn_id.isascii() or len(turn_id)>32
            or not turn_id.replace('_','').isalnum() or lease.get('transferred_turn_id')!=turn_id):
        raise ValueError('Voice handoff source does not match this transferred turn.')
    rows=[r for r in session.messages if (r.get('biggy_realtime')or{}).get('turn_id')==turn_id]
    users=[r for r in rows if r.get('role')=='user'];answers=[r for r in rows if r.get('role')=='assistant']
    if (len(users)!=1 or len(answers)!=1 or str(users[0].get('content','')).strip()!=str(body.get('text','')).strip()
            or answers[0].get('biggy_realtime',{}).get('state')!='transferred'):
        raise ValueError('Voice handoff source is not the exact retained owner turn.')
    old=answers[0]['biggy_realtime'].get('handoff_disposition')
    if old and old.get('state') in {'not_admitted','completed'}:
        raise ValueError('Voice source disposition is already terminal; use a fresh owner turn.')
    if old is not None and old.get('request_id')!=body['request_id']:
        raise ValueError('Voice source already belongs to another work identity.')
    return answers[0]

def for_request(session,request_id):
    rows=[r for r in session.messages if r.get('role')=='assistant'
          and (r.get('biggy_realtime')or{}).get('handoff_disposition',{}).get('request_id')==request_id]
    return rows[0] if len(rows)==1 else None

def record(session,row,request_id,state,*,reason=None,audio_state=None):
    if row is None:return False
    if not any(r is row for r in session.messages):raise ValueError('Foreign voice source row.')
    if state not in {'reserved_uncertain','not_admitted','unknown','completed'}:raise ValueError('Invalid handoff disposition.')
    meta=row.get('biggy_realtime')or{}
    if meta.get('state')!='transferred':raise ValueError('Disposition requires a retained tool transfer.')
    old=meta.get('handoff_disposition')
    if old and old.get('request_id')!=request_id:raise ValueError('Disposition request identity changed.')
    if old and old.get('state') in {'not_admitted','completed'} and old.get('state')!=state:
        raise ValueError('Terminal handoff disposition cannot be rewritten.')
    before=deepcopy(row)
    d={'session_id':session.session_id,'turn_id':meta['turn_id'],'request_id':request_id,'state':state}
    if reason:d['reason_code']=reason
    if audio_state:d['audio_state']=audio_state
    meta['handoff_disposition']=d
    row['biggy_realtime']=meta
    row['content']={
        'reserved_uncertain':'ARGUS received this request; its result is not yet confirmed.',
        'not_admitted':'ARGUS did not accept this request. No work was executed.',
        'unknown':'The ARGUS result is still unconfirmed. Check this request before sending it again.',
        'completed':'ARGUS returned a result in this conversation.' if audio_state in {'completed','muted'} else 'ARGUS returned a result, but its playback is unconfirmed.',
    }[state]
    try:session.save()
    except Exception:
        row.clear();row.update(before)
        raise
    return True
