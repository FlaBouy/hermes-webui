"""Server-owned Chief send binding; no I/O on import and no read-grant reuse."""
from collections import namedtuple
from types import SimpleNamespace
import copy
import hashlib
import json
import time

ROOM = '212320ea54408196a7cdc61cb03f148a'
ORIGIN = 'https://smedley.tail061f03.ts.net:8790'
WRITER_PROTOCOL = 'chief.single-flight-public.v5'
COMPLETION_CONTRACT = 'chief.public-generation.v1'
# Actual public lifecycle semantics have not been qualified on the live writer.
# A browser packet cannot change this server-owned qualification.
PUBLIC_LIFECYCLE_QUALIFICATION = None

def canonical_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)

def canonical_hash(value):
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()

def text_hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

ParentMetadata=namedtuple('ParentMetadata','session_id profile readonly read_only active_stream_id pending_user_message')

def _parent_metadata(session,sid):
    value=ParentMetadata(getattr(session,'session_id',None),getattr(session,'profile',None),
        bool(getattr(session,'readonly',False)),bool(getattr(session,'read_only',False)),
        getattr(session,'active_stream_id',None),bool(getattr(session,'pending_user_message',None)))
    if value.session_id!=sid or value.profile!='biggy' or value.readonly or value.read_only or value.active_stream_id or value.pending_user_message:
        raise ValueError('chief_parent_session_unqualified')
    return value

def load_parent_session(sid):
    from api import models
    if not models.is_safe_session_id(sid):raise ValueError('chief_parent_session_unqualified')
    agent_lock=models._get_session_agent_lock(sid)
    if not agent_lock.acquire(blocking=False):raise ValueError('chief_parent_session_busy')
    try:
        if not models.LOCK.acquire(blocking=False):raise ValueError('chief_parent_cache_busy')
        try:
            cached=models.SESSIONS.get(sid)
            if cached is not None:return _parent_metadata(cached,sid)
        finally:models.LOCK.release()
        path=models.SESSION_DIR/(sid+'.json')
        if path.is_symlink() or not path.is_file():raise ValueError('chief_parent_session_unqualified')
        prefix=models._read_metadata_json_prefix(path)
        if not prefix:raise ValueError('chief_parent_metadata_unavailable')
        fields=json.loads(prefix)
        if not isinstance(fields,dict) or not {'session_id','title','created_at','updated_at','profile'}.issubset(fields):raise ValueError('chief_parent_metadata_unavailable')
        disk=SimpleNamespace(session_id=fields['session_id'],profile=fields['profile'],
            readonly=bool(fields.get('readonly')),read_only=bool(fields.get('read_only')),
            active_stream_id=fields.get('active_stream_id'),pending_user_message=bool(fields.get('pending_user_message')))
        # A resident object created during the disk read is the current authority.
        if not models.LOCK.acquire(blocking=False):raise ValueError('chief_parent_cache_busy')
        try:
            current=models.SESSIONS.get(sid)
            return _parent_metadata(current if current is not None else disk,sid)
        finally:models.LOCK.release()
    finally:agent_lock.release()

def lifecycle_qualified(value):
    return (isinstance(value, dict) and set(value) == {'schema','room','runtime_host','writer_protocol','completion_contract','evidence_sha256'}
            and value['schema'] == 'chief.public-lifecycle.qualification.v1'
            and value['room'] == ROOM and value['runtime_host'] == 'SMEDLEY'
            and value['writer_protocol'] == WRITER_PROTOCOL and value['completion_contract'] == COMPLETION_CONTRACT
            and isinstance(value['evidence_sha256'], str) and len(value['evidence_sha256']) == 64
            and all(c in '0123456789abcdef' for c in value['evidence_sha256']))

def build_submission_binding(data, owner_scope, relay, *, now_ms, session_loader=load_parent_session,
                             lifecycle=PUBLIC_LIFECYCLE_QUALIFICATION):
    """Call under relay.lock. All seven checks derive from server state."""
    session = session_loader(data['session_id'])
    if (session.session_id != data['session_id'] or getattr(session, 'profile', None) != 'biggy'
            or getattr(session,'readonly',False) or getattr(session,'read_only',False) or getattr(session,'active_stream_id',None)
            or getattr(session,'pending_user_message',None)):
        raise ValueError('chief_parent_session_unqualified')
    snapshot = relay.snapshot or {}
    rows = copy.deepcopy(snapshot.get('messages', [])[-62:])
    observed = getattr(relay, 'snapshot_received_at_ms', None)
    age = now_ms - observed if type(observed) is int else -1
    if not rows or len(rows) > 62 or any(set(r) != {'id','speaker','text'} for r in rows):
        raise ValueError('chief_baseline_unqualified')
    if not isinstance(owner_scope, str) or not owner_scope:
        raise ValueError('chief_owner_scope_unqualified')
    if __package__:
        from .writer_readiness import writer_readiness
    else:
        from writer_readiness import writer_readiness
    readiness = writer_readiness(relay,now_ms=now_ms)
    qualified = readiness is not None
    binding = dict(schema='chief.owner-send.admission.v2', source='chief_gui', authority='owner_chief',
                   action='chief_send_once', profile='biggy', session_id=session.session_id,
                   request_id=data['request_id'], room=ROOM, runtime_host='SMEDLEY', gui_origin=ORIGIN,
                   owner_scope_hash=text_hash(owner_scope), input_hash=text_hash(data['text']),
                   baseline_hash=canonical_hash(rows),
                   observer_binding_hash=(readiness['binding_hash'] if readiness else text_hash('unready-observer')),
                   baseline_observed_at_ms=observed, requested_at_ms=now_ms)
    checks = dict(owner_scope_verified=True, parent_session_verified=True,
                  owner_action_retained=bool(relay.receipts.get(data['request_id'], {}).get('owner_action')),
                  observer_bound=bool(relay.owner), baseline_fresh=0 <= age <= 5000,
                  writer_readiness_verified=qualified,
                  submission_consumer_ready=qualified and snapshot.get('writer_protocol') == WRITER_PROTOCOL)
    qualification = dict(schema='chief.owner-send.qualification.v2', binding_hash=canonical_hash(binding), checks=checks)
    return binding, qualification

def authorize_submission(binding, *, qualification):
    """The real Core producer owns both phases over its existing endpoint."""
    from api.core_owner_chief_send import authorize_owner_chief_send
    return authorize_owner_chief_send(copy.deepcopy(binding), qualification=copy.deepcopy(qualification))

def validate_send_grant(result, binding, qualification, *, now_ms):
    """Admission alone never grants Send. Recheck exact retained input and expiry."""
    if not isinstance(result, dict) or result.get('send_authorized') is not True:
        raise ValueError('chief_core_send_not_authorized')
    if (result.get('phase') != 'disposition' or result.get('status') != 'accepted'
            or result.get('permitted') is not True or any(result.get(k) != v for k,v in binding.items())
            or result.get('binding_hash') != canonical_hash(binding)
            or result.get('qualification_hash') != canonical_hash(qualification)
            or result.get('correlation_id') != binding['request_id']
            or result.get('session_id') != binding['session_id']):
        raise ValueError('chief_core_grant_binding_mismatch')
    issued, expires = result.get('issued_at_ms'), result.get('expires_at_ms')
    if (type(issued) is not int or type(expires) is not int
            or not binding['requested_at_ms'] <= issued <= now_ms < expires
            or expires > binding['baseline_observed_at_ms'] + 5000
            or not all(qualification['checks'].values())
            or result.get('operation_id') != 'chief-send-' + canonical_hash(binding)
            or result.get('decision_kind') != 'chief_send' or result.get('max_submissions') != 1
            or result.get('native_rpc_allowed') is not False or result.get('named_agent_node_executed') is not False
            or result.get('final_answer') is not False or result.get('coreControlReturn') is not True
            or result.get('requestedTools') != []
            or not isinstance(result.get('core_execution_id'),str) or not result['core_execution_id'].isdigit()
            or not isinstance(result.get('admission_execution_id'),str) or not result['admission_execution_id'].isdigit()
            or result['admission_execution_id'] == result['core_execution_id']):
        raise ValueError('chief_core_grant_stale_or_unqualified')
    return copy.deepcopy(result)
