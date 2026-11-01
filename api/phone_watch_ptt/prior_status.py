"""Read only an exact older request using the current same-owner/watch/conversation link."""
from dataclasses import replace
import re,uuid

def read_prior_status(handler, body, target, *, journal, adapter, authorize, now):
    target.validate(target.peer,target.epoch,now)
    if set(body)!={'request_id','enrollment_epoch','audio_sha256','current_epoch'}:
        raise ValueError('prior status fields')
    rid=body['request_id'];epoch=body['enrollment_epoch'];sha=body['audio_sha256']
    if str(uuid.UUID(rid))!=rid or str(uuid.UUID(epoch))!=epoch or epoch==target.epoch or body['current_epoch']!=target.epoch or not re.fullmatch('[0-9a-f]{64}',sha):
        raise ValueError('prior status identity')
    if authorize(handler,target) is not True:raise ValueError('current link authorization')
    row=journal.binding(target.owner,rid)
    expected={'profile':target.profile,'conversation':target.conversation,'peer':target.peer,'epoch':epoch,'audio_hash':sha}
    if not row or any(row[k]!=v for k,v in expected.items()):raise ValueError('prior status binding')
    # Only the read/projection method is reachable. No former grant is restored;
    # there is no submit/transcribe/cancel/renew call on this path.
    result=adapter._status(handler,replace(target,epoch=epoch),rid,sha)
    if result.get('state') not in {'complete','failed','cancelled'}:
        return {'state':'uncertain','reason':'Earlier request remains unresolved; no resend','retry_submit':False}
    return result
