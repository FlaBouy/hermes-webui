"""Explicit Chief commands from the existing authenticated observer, never prose.

This only preserves observations. It performs no lifecycle mutation or dispatch.
The caller must first obtain observations from observe_reference_replies inside
the paired observer lock. A browser/owner HTTP packet cannot call this boundary.
"""
import hashlib
import copy
import json
import re

CHALLENGE = 'CHIEF_COORDINATION_CHALLENGE_V1 '
COMMAND = 'CHIEF_COORDINATION_COMMAND_V1 '
ACTIONS = frozenset({'plan','authority_check','progress','verify','close','escalate','dispatch','cancel','armory_read'})
HASH = re.compile(r'[a-f0-9]{64}')
ID = re.compile(r'[A-Za-z0-9_-]{1,100}')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False).encode('utf8')).hexdigest()


def pairs(items):
    result={}
    for key,value in items:
        if key in result:raise ValueError('duplicate_command_field')
        result[key]=value
    return result


def decoder():
    return json.JSONDecoder(object_pairs_hook=pairs,
        parse_constant=lambda value:(_ for _ in ()).throw(ValueError('nonfinite_command')))


def observe_lifecycle_commands(job,receipts,messages,identity,*,now_ms):
    from .reference_reply import observe_reference_replies
    observations=observe_reference_replies(job,receipts,messages,identity,now_ms=now_ms)
    return observe_commands(job,receipts.get(job.get('request_id'),{}),observations,now_ms=now_ms)


def lookup_command(relay,transport_request_id,reply_message_id,command_sha256,*,now_ms,
                   identity_loader=None):
    """Read-only private-service witness check; caller holds relay.lock.

    It rechecks current paired source, exact immutable request and current reply
    bytes. A retained record alone is not fresh permission. Any later owner input,
    changed command, truncated echo, stale observer or new request refuses use.
    No runtime/browser is started and no request is sent.
    """
    if identity_loader is None:
        from .writer_readiness import writer_identity
        identity_loader=writer_identity
    job=relay.job
    if not job or job.get('request_id')!=transport_request_id:return None
    identity=identity_loader(relay,now_ms=now_ms)
    if identity is None:return None
    rows=relay.receipts
    row=rows.get(transport_request_id,{})
    matches=[x for x in row.get('lifecycle_command_observations',[])
             if x.get('reply_message_id')==reply_message_id and x.get('command_sha256')==command_sha256]
    if len(matches)!=1:return None
    witness=matches[0]
    messages=(relay.snapshot or{}).get('messages',[])
    owner=next((i for i,m in enumerate(messages)if m.get('id')==witness['owner_message_id']),None)
    if owner is None or any(m.get('speaker')=='Rick'for m in messages[owner+1:]):return None
    current=next((m for m in messages if m.get('id')==reply_message_id),None)
    if not current or hashlib.sha256(current.get('text','').encode('utf8')).hexdigest()!=witness['reply_sha256']:return None
    check_rows=copy.deepcopy(rows)
    check_rows[transport_request_id].pop('reference_reply_observations',None)
    check_rows[transport_request_id].pop('lifecycle_command_observations',None)
    observed=observe_lifecycle_commands(job,check_rows,messages,identity,now_ms=now_ms)
    if len(observed)!=1:return None
    expected=observed[0]
    for key in witness:
        if key!='observed_at_ms'and witness[key]!=expected.get(key):return None
    result=copy.deepcopy(witness)
    result['fresh_checked_at_ms']=now_ms
    return result


def observe_commands(job,row,observations,*,now_ms):
    """Return newly observed committed commands, not completed native generations.

    Plans may propose data. Every other action must match a pre-bound exact data
    hash. The orchestrator still validates phase, owner approval and independent
    authority/artifact evidence. Repeated/ambiguous commands never auto execute.
    """
    body=job.get('text','')
    if not isinstance(body,str)or body.count(CHALLENGE)!=1 or type(now_ms)is not int:return []
    try:
        challenge,_=decoder().raw_decode(body.split(CHALLENGE,1)[1])
        if (type(challenge)is not dict or set(challenge)!={'schema','reference','request_id',
                'revision','nonce','action','data_sha256','expires_at_ms'}
                or challenge['schema']!='chief.coordination.challenge.v1'
                or not isinstance(challenge['request_id'],str)or not ID.fullmatch(challenge['request_id'])
                or type(challenge['revision'])is not int or challenge['revision']<1
                or not isinstance(challenge['nonce'],str)or not HASH.fullmatch(challenge['nonce'])
                or challenge['action']not in ACTIONS
                or type(challenge['expires_at_ms'])is not int
                or type(job.get('queued_at_ms'))is not int
                or not job['queued_at_ms']<=now_ms<challenge['expires_at_ms']<=job['queued_at_ms']+300000
                or (challenge['data_sha256']is None and challenge['action']!='plan')
                or (challenge['data_sha256']is not None and (not isinstance(challenge['data_sha256'],str)
                    or not HASH.fullmatch(challenge['data_sha256'])))):return []
        known={(x.get('reply_message_id'),x.get('command_sha256'))
               for x in row.get('lifecycle_command_observations',[])}
        if any((x.get('command')or{}).get('nonce')==challenge['nonce']
                for x in row.get('lifecycle_command_observations',[])):return []
        found=[]
        for observed in observations:
            value=observed.get('text','')
            if (observed.get('schema')!='chief.reference-reply-observation.v1'
                    or observed.get('request_id')!=job.get('request_id')
                    or observed.get('reference')!=challenge['reference']
                    or observed.get('input_hash')!=hashlib.sha256(body.encode('utf8')).hexdigest()
                    or not isinstance(value,str)or not value.startswith(COMMAND)):continue
            command,end=decoder().raw_decode(value[len(COMMAND):])
            if value[len(COMMAND)+end:].strip():continue
            if (type(command)is not dict or set(command)!={'schema','reference','request_id','revision',
                    'nonce','action','data','commit'}or command['schema']!='chief.coordination.command.v1'
                    or type(command['revision'])is not int or command['revision']<1
                    or any(command[k]!=challenge[k] for k in ['reference','request_id','revision','nonce','action'])
                    or command['commit']!=challenge['nonce']or type(command['data'])is not dict
                    or len(json.dumps(command['data'],allow_nan=False).encode('utf8'))>8000
                    or (challenge['data_sha256']is not None and digest(command['data'])!=challenge['data_sha256'])):continue
            key=(observed['reply_message_id'],digest(command))
            if key in known:continue
            found.append(dict(schema='chief.coordination.command-observation.v1',command=command,
                command_sha256=key[1],challenge_sha256=digest(challenge),
                transport_request_id=job['request_id'],owner_message_id=observed['owner_message_id'],
                reply_message_id=key[0],reply_sha256=observed['reply_sha256'],
                room=observed['room'],paired_identity_hash=observed['paired_identity_hash'],
                observed_at_ms=now_ms,native_parent_link_verified=False,
                native_generation_complete=False,executed=False))
        return found if len(found)==1 else []
    except (ValueError,TypeError,KeyError,OverflowError):return []
