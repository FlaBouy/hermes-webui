"""Closed public-generation correlation, independent of delivery receipts/IDLE."""
import copy
if __package__:
    from .core_submission import COMPLETION_CONTRACT, text_hash
else:
    from core_submission import COMPLETION_CONTRACT, text_hash

def correlate_completion(job, progress, messages, *, now_ms):
    """Return a job delta. A finish packet cannot invent an earlier active edge."""
    if job.get('phase') in ('unknown','replied'):
        return {}
    if progress['phase'] == 'unknown':
        return {'phase':'unknown','capability_gap':progress['reason'] or 'browser_outcome_unknown'}
    baseline=job.get('retained_baseline')
    binding=job.get('core_binding') or {}
    if not isinstance(baseline,list) or binding.get('input_hash') != text_hash(job['text']):
        return {'phase':'unknown','capability_gap':'retained_request_binding_missing'}
    current={r['id']:r for r in messages}
    if len(current)!=len(messages) or any(current.get(r['id'])!=r for r in baseline):
        return {'phase':'unknown','capability_gap':'baseline_changed_or_lost'}
    last=messages.index(current[baseline[-1]['id']]);added=messages[last+1:]
    owners=[r for r in added if r['speaker']=='Rick'];replies=[r for r in added if r['speaker']=='Chief']
    if len(owners)>1 or len(replies)>1 or any(r['text']!=job['text'] for r in owners):
        return {'phase':'unknown','capability_gap':'owner_or_reply_interference'}
    if not owners:
        return {'phase':'unknown','capability_gap':'reply_before_owner_echo'} if replies else {}
    owner=owners[0]
    if (owner['id']!=progress['owner_message_id'] or
            job.get('owner_message_id') not in (None,owner['id'])):
        return {'phase':'unknown','capability_gap':'owner_echo_binding_changed'}
    delta={'owner_message_id':owner['id'],'phase':'sent'}
    if not replies:return delta
    reply=replies[0]
    if (reply['id']!=progress['reply_id'] or messages.index(reply)<=messages.index(owner)
            or job.get('reply_id') not in (None,reply['id'])):
        return {'phase':'unknown','capability_gap':'reply_binding_changed'}
    delta['reply_id']=reply['id']
    generation=progress.get('generation')
    if generation is None:return delta
    if (not isinstance(generation,dict) or set(generation)!={'reply_id','active_at_ms','finished_at_ms','busy'}
            or generation['reply_id']!=reply['id'] or generation['busy'] not in ('true','false')
            or type(generation['active_at_ms']) is not int
            or not job['queued_at_ms']<=generation['active_at_ms']<=now_ms+1000):
        return {'phase':'unknown','capability_gap':'generation_binding_invalid'}
    if generation['busy']=='true':
        if generation['finished_at_ms'] is not None:
            return {'phase':'unknown','capability_gap':'generation_edge_invalid'}
        prior=job.get('generation_active')
        if prior and (prior['reply_id']!=reply['id'] or prior['active_at_ms']!=generation['active_at_ms']):
            return {'phase':'unknown','capability_gap':'generation_active_changed'}
        delta['generation_active']=prior or dict(reply_id=reply['id'],active_at_ms=generation['active_at_ms'],received_at_ms=now_ms)
        return delta
    active=job.get('generation_active');finished=generation['finished_at_ms']
    if (not active or active['reply_id']!=reply['id'] or active['active_at_ms']!=generation['active_at_ms']
            or type(finished) is not int or not active['active_at_ms']<finished<=now_ms+1000
            or now_ms-active['received_at_ms']>90000 or finished-active['active_at_ms']>90000):
        return delta # No separately retained active observation: never completion.
    edge=progress.get('edge')
    if (progress['phase']!='browser_finish_candidate' or edge!={'kind':'same_reply_aria_busy_true_to_false','reply_id':reply['id']}
            or not reply['text'].strip() or job.get('per_request_completion') != COMPLETION_CONTRACT):
        return delta
    delta.update(phase='replied',correlation=COMPLETION_CONTRACT,
                 completion_receipt=dict(schema=COMPLETION_CONTRACT,request_id=job['request_id'],
                    job_id=job['id'],owner_message_id=owner['id'],reply_id=reply['id'],
                    input_hash=binding['input_hash'],active=copy.deepcopy(active),finished_at_ms=finished,
                    received_at_ms=now_ms,validated=True))
    return delta
