"""Explicit one-new-read audit in existing journal; never an execution queue."""
import copy
import hashlib
import json
from pathlib import Path
import re
import time
import uuid
from api.original_directory_review_diagnostics import stage as diagnostic_stage

QUESTION='Read the original V8 Tool Armory provider directory through Core. Do not connect, probe, install or invoke tools.'
SNAPSHOT={'task_id':'workspace_general','revision':0,'title':'Original V8 Tool Armory',
          'notes':'{"namespace":"original_armory","operation":"directory"}','provenance':'owner'}
SECTION='original_directory_recovery_authorizations'
PINS={'loader':'ba849fe399f65ef03b221c1324a8f0d8b8200c5a852d3334549ad825cc92510c',
      'derived':'4bd459481dbc6cd8f43fcd21fb88ca52636faa01bf152793fae7b23c7ee4521d',
      'registration':'b28304cb2b82c4a505f59f3b709a041534325a4b3e37aa4e6ad52a6d251eea3e',
      'acceptance':'b9402414ab1b6fd27c3b102c57d01e0179bec0835809bf43bb5ad7db11293b85'}
_CLAIM_TOKEN=object()


class DispatchClaim:
    def __init__(self,receipt,token):
        if token is not _CLAIM_TOKEN:raise RecoveryRefused('recovery_claim_not_server_issued')
        self.receipt=copy.deepcopy(receipt);self.token=token;self.spent=False


class RecoveryRefused(ValueError):pass


def canonical(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False)
def digest(v):return hashlib.sha256(canonical(v).encode()).hexdigest()
def repair_id():return digest(PINS)
def key(scope,repair):return digest({'scope_hash':scope,'repair_identity':repair,'operation':{'namespace':'original_armory','operation':'directory'}})


def audits(store):
    value=store.get(SECTION,{})
    if not isinstance(value,dict):raise RecoveryRefused('recovery_malformed_audit_map')
    return value


def principal(handler):
    from api.auth import ensure_trusted_auth_session,parse_cookie,verify_session,is_auth_enabled,is_trusted_auth_enabled
    if getattr(handler,'_trusted_auth_session_rejected',False):raise RecoveryRefused('recovery_authentication_required')
    actor=getattr(handler,'_local_trust_actor',None)
    if actor is not None:
        # Only check_auth -> admit_trusted_local establishes these per-request
        # attributes. Recompute the same unchanged trust policy; do not admit,
        # widen a whitelist, consume browser claims or create an auth session.
        from api.local_trust import LOCAL_ACTOR,TAILSCALE_SERVE_ACTOR,local_access_view,classify_local_trust,classify_tailscale_serve
        view=local_access_view(handler)
        decision=classify_local_trust(handler) if actor==LOCAL_ACTOR else classify_tailscale_serve(handler) if actor==TAILSCALE_SERVE_ACTOR else {}
        if (decision.get('trusted') is not True or decision.get('actor')!=actor
            or view.get('local_access') is not True or view.get('auth_type')!=actor
            or view.get('trust_peer')!=getattr(handler,'_local_trust_peer',None)
            or view.get('trust_reason')!=getattr(handler,'_local_trust_reason',None)
            or decision.get('peer')!=view.get('trust_peer') or decision.get('reason')!=view.get('trust_reason')
            or (actor==TAILSCALE_SERVE_ACTOR and (decision.get('user')!=view.get('user')
                or view.get('user')!=getattr(handler,'_local_trust_user',None)))):
            raise RecoveryRefused('recovery_server_transport_not_admitted')
        return digest({'principal_kind':'existing_server_transport','actor':actor,
            'peer':view['trust_peer'],'reason':view['trust_reason'],'user':view['user']})
    info=ensure_trusted_auth_session(handler)
    if getattr(handler,'_trusted_auth_session_rejected',False):raise RecoveryRefused('recovery_authentication_required')
    if isinstance(info,dict) and isinstance(info.get('username'),str) and info['username'].strip():
        if info.get('auth_type') not in {'trusted','password'} or info.get('bound_profile') not in {None,'','biggy'}:
            raise RecoveryRefused('recovery_session_identity_mismatch')
        return digest({'username':info['username'],'auth_type':info['auth_type'],'bound_profile':info.get('bound_profile')} )
    # Existing password sessions can have no named-user metadata. Use the actual
    # verified session principal, not an invented username/owner or body boolean.
    cookie=parse_cookie(handler)
    if is_auth_enabled() and not is_trusted_auth_enabled() and cookie and verify_session(cookie):
        return hashlib.sha256(('existing_password_session:'+cookie).encode()).hexdigest()
    raise RecoveryRefused('recovery_authenticated_principal_unavailable')


def current_repair():
    from api.profiles import get_active_hermes_home,get_hermes_home_for_profile
    from api.rea_targets import read_bound_file
    home=Path(get_active_hermes_home()).resolve(strict=True)
    if home!=Path(get_hermes_home_for_profile('biggy')).resolve(strict=True):raise RecoveryRefused('recovery_profile_changed')
    api=Path(__file__).resolve().parent
    for name,pin in [('original_v8_directory.py','loader'),('original_v8_vendor_tools.py','derived')]:
        raw=read_bound_file(api/name,api,2097152)
        if hashlib.sha256(raw).hexdigest()!=PINS[pin]:raise RecoveryRefused('recovery_installed_source_changed')
    raw=read_bound_file(home/'webui-state/original-armory-runtime-review.json',home/'webui-state',16384)
    review=json.loads(raw)
    if (hashlib.sha256(raw).hexdigest()!=PINS['registration'] or set(review)!={'qualified','vendor_sha256','derived_sha256','review_receipt_sha256'}
        or review['qualified'] is not True or review['derived_sha256']!=PINS['derived']
        or review['vendor_sha256']!='d1a904cb6907caba817b1e4ea7e4e1567744a02d56a8b3a0808a331fc33eb8f6'
        or review['review_receipt_sha256']!=PINS['acceptance']):raise RecoveryRefused('recovery_registration_changed')
    if Path(get_active_hermes_home()).resolve(strict=True)!=home or Path(get_hermes_home_for_profile('biggy')).resolve(strict=True)!=home:
        raise RecoveryRefused('recovery_profile_changed')
    return repair_id()


def old_record(store,old_id,scope):
    row=store.get('requests',{}).get(old_id)
    if not isinstance(row,dict) or row.get('request_id')!=old_id or row.get('scope_hash')!=scope:raise RecoveryRefused('recovery_old_record_scope')
    disposition=row.get('core_disposition',{})
    binding=disposition.get('binding',{})
    context=binding.get('module_context')
    snapshot=context.get('snapshot') if isinstance(context,dict) else None
    if canonical(snapshot)!=canonical(SNAPSHOT) or row.get('governed_plan',{}).get('owner_request_verbatim')!=QUESTION:
        raise RecoveryRefused('recovery_old_context_not_original_directory')
    from api.core_disposition_journal import _validate_native,_validate_decision,_hash
    decision=disposition.get('receipt',{});admission=row.get('core_admission');output=decision.get('native_output')
    _validate_native(store,binding,admission,output)
    if _validate_decision(decision,binding,admission,output)!='source_requested':raise RecoveryRefused('recovery_old_disposition_invalid')
    slot=row.get('record_source_read',{});request=decision.get('source_request')
    if (not isinstance(request,dict) or request.get('namespace')!='original_armory' or request.get('operation')!='directory'
        or slot.get('request')!=request or slot.get('identity_hash')!=_hash({'binding':binding,'admission':admission,'output':output,'request':request})):
        raise RecoveryRefused('recovery_old_reservation_invalid')
    return row


def eligible(row):
    return (row.get('state')=='completed' and row.get('core_disposition',{}).get('state')=='source_requested'
            and row.get('record_source_read',{}).get('state')=='uncertain'
            and 'packet' not in row.get('record_source_read',{}) and not row.get('core_phases',{}).get('source_result'))


def blockers(store,scope,old_id):
    from api.biggy_gpt import _is_non_native_rea_owner_action
    for rid,row in store.get('requests',{}).items():
        if not isinstance(row,dict):raise RecoveryRefused('recovery_malformed_native_row')
        if row.get('scope_hash')!=scope or _is_non_native_rea_owner_action(row,scope):continue
        if row.get('state') not in {'completed','failed','interrupted'}:raise RecoveryRefused('recovery_native_inflight')
        if rid!=old_id and row.get('state')=='completed' and not row.get('history_acknowledged'):
            raise RecoveryRefused('recovery_other_history_unreconciled')


def transaction(state_dir,change,qualify,trace=None):
    from api.biggy_gpt import QUALIFIED_RECEIVER
    from api.original_directory_recovery_io import BoundJournal
    diagnostic_stage(trace,'journal_enter_begin')
    with BoundJournal(Path(state_dir),qualify_current_home=qualify,observer=trace) as lease:
        diagnostic_stage(trace,'journal_enter_complete')
        diagnostic_stage(trace,'journal_read_begin')
        store=lease.read_json()
        diagnostic_stage(trace,'journal_read_complete')
        if store.get('receiver')!=QUALIFIED_RECEIVER:raise RecoveryRefused('recovery_journal_receiver')
        result,write=change(store)
        if write:lease.replace_json(store);lease.revalidate_committed()
        else:
            diagnostic_stage(trace,'journal_revalidate_begin')
            lease.revalidate_read()
            diagnostic_stage(trace,'journal_revalidate_complete')
        return copy.deepcopy(result)


def review(old_id,sid,*,state_dir,actor,repair,trace=None):
    if not re.fullmatch('[a-f0-9]{64}',actor or ''):raise RecoveryRefused('recovery_principal_missing')
    diagnostic_stage(trace,'repair_begin')
    identity=repair()
    diagnostic_stage(trace,'repair_complete')
    if identity!=repair_id():raise RecoveryRefused('recovery_repair_unqualified')
    scope=hashlib.sha256(('biggy:'+sid).encode()).hexdigest()
    def read(store):
        diagnostic_stage(trace,'record_validation_begin')
        row=old_record(store,old_id,scope)
        diagnostic_stage(trace,'record_validation_complete')
        allowed=eligible(row);reason='eligible_completed_native_uncertain_source' if allowed else 'old_request_not_eligible'
        try:blockers(store,scope,old_id)
        except RecoveryRefused as exc:allowed=False;reason=str(exc)
        used=key(scope,identity) in audits(store)
        return {'schema':'biggy.original-directory-recovery-review.v1','session_id':sid,'old_request_id':old_id,
                'old_record_revision':digest(row),'native_state':row.get('state'),'source_state':row.get('record_source_read',{}).get('state'),
                'question':QUESTION,'snapshot':SNAPSHOT,'repair_identity':identity,'server_session_verified':True,
                'new_request_allowed':allowed and not used,'reason':'recovery_already_consumed' if used else reason},False
    def qualify():
        diagnostic_stage(trace,'repair_begin')
        if repair()!=identity:raise RecoveryRefused('recovery_repair_changed')
        diagnostic_stage(trace,'repair_complete')
    return transaction(state_dir,read,qualify,trace=trace)


def consume(body,sid,*,state_dir,actor,repair):
    auth=body.get('original_directory_recovery')
    required={'schema','old_request_id','new_request_id','repair_identity','old_record_revision','confirmation_id','owner_input'}
    if (not isinstance(auth,dict) or set(auth)!=required or auth.get('schema')!='biggy.original-directory-recovery-authorization.v1'
        or auth.get('owner_input')!='explicit_one_new_directory_read' or body.get('message')!=QUESTION
        or canonical(body.get('workspace_discussion'))!=canonical(SNAPSHOT) or body.get('session_id')!=sid
        or body.get('request_id')!=auth.get('new_request_id') or auth['old_request_id']==auth['new_request_id']):raise RecoveryRefused('recovery_authorization_shape')
    try:
        for name in ['new_request_id','old_request_id','confirmation_id']:
            if str(uuid.UUID(auth[name]))!=auth[name]:raise ValueError()
    except (ValueError,TypeError,AttributeError):raise RecoveryRefused('recovery_authorization_identity')
    if not re.fullmatch('[a-f0-9]{64}',actor or ''):raise RecoveryRefused('recovery_principal_missing')
    scope=hashlib.sha256(('biggy:'+sid).encode()).hexdigest()
    def reserve(store):
        identity=repair()
        if identity!=repair_id() or identity!=auth['repair_identity']:raise RecoveryRefused('recovery_repair_changed')
        row=old_record(store,auth['old_request_id'],scope)
        if digest(row)!=auth['old_record_revision'] or not eligible(row):raise RecoveryRefused('recovery_old_record_changed')
        blockers(store,scope,auth['old_request_id'])
        k=key(scope,identity)
        if k in audits(store) or auth['new_request_id'] in store.get('requests',{}):raise RecoveryRefused('recovery_already_consumed')
        receipt={'schema':'biggy.original-directory-recovery-audit.v1','scope_hash':scope,
            'repair_identity':identity,'old_request_id':auth['old_request_id'],'new_request_id':auth['new_request_id'],
            'old_record_revision':auth['old_record_revision'],'principal_hash':actor,'confirmation_id':auth['confirmation_id'],
            'intent_hash':digest({'question':QUESTION,'snapshot':SNAPSHOT}),'state':'consumed_before_dispatch','observed_at':time.time()}
        receipt['audit_hash']=digest(receipt)
        store.setdefault(SECTION,{})[k]=receipt
        return receipt,True
    def qualify():
        if repair()!=auth['repair_identity']:raise RecoveryRefused('recovery_repair_changed')
    receipt=transaction(state_dir,reserve,qualify)
    return DispatchClaim(receipt,_CLAIM_TOKEN)


def native_old_id(store,new_id,scope,claim=None,messages=None):
    """Narrow history exception only; live/unknown native state NEVER exempted."""
    audits=store.get(SECTION,{})
    if not isinstance(audits,dict):return None
    audit=audits.get(key(scope,repair_id()))
    if (type(claim) is not DispatchClaim or claim.token is not _CLAIM_TOKEN or claim.spent
        or claim.receipt!=audit or not isinstance(messages,list) or not messages
        or messages[-1].get('role')!='user' or messages[-1].get('content')!=QUESTION):return None
    fields={'schema','scope_hash','repair_identity','old_request_id','new_request_id','old_record_revision','principal_hash',
            'confirmation_id','intent_hash','state','observed_at','audit_hash'}
    if not isinstance(audit,dict) or set(audit)!=fields or audit.get('new_request_id')!=new_id:return None
    check=dict(audit);saved=check.pop('audit_hash')
    if (saved!=digest(check) or audit['schema']!='biggy.original-directory-recovery-audit.v1' or audit['scope_hash']!=scope
        or audit['repair_identity']!=repair_id() or audit['state']!='consumed_before_dispatch'
        or audit['intent_hash']!=digest({'question':QUESTION,'snapshot':SNAPSHOT})
        or not re.fullmatch('[a-f0-9]{64}',str(audit['principal_hash']))):return None
    try:
        row=old_record(store,audit['old_request_id'],scope)
        if digest(row)!=audit['old_record_revision'] or not eligible(row):return None
        blockers(store,scope,audit['old_request_id'])
    except (RecoveryRefused,TypeError,KeyError):return None
    return audit['old_request_id']


def validate_dispatch_context(claim,request_id,scope,question,snapshot):
    if (type(claim) is not DispatchClaim or claim.token is not _CLAIM_TOKEN or claim.spent
        or claim.receipt.get('new_request_id')!=request_id
        or claim.receipt.get('scope_hash')!=hashlib.sha256(scope.encode()).hexdigest()
        or question!=QUESTION or canonical(snapshot)!=canonical(SNAPSHOT)):
        raise RecoveryRefused('recovery_dispatch_context_mismatch')


def reject_detached_audit(state_dir,new_id,sid):
    def check(store):
        for audit in audits(store).values():
            if isinstance(audit,dict) and audit.get('new_request_id')==new_id:
                raise RecoveryRefused('recovery_consumed_without_live_dispatch_claim')
        return None,False
    # Ordinary chat checks audit descriptors only. Reading every historical native
    # message through the rare recovery adapter imposed its whole-image size cap
    # on unrelated new requests. Reuse the installed locked snapshot API and omit
    # request/admission rows; recovery review/consume retain their full transaction.
    from api.native_journal_store import snapshot
    from api.biggy_gpt import QUALIFIED_RECEIVER
    try:
        store=snapshot(Path(state_dir)/'conversation.json',request_ids=[],
                       max_bytes=64*1024*1024,nonblocking=True)
        if store.get('receiver')!=QUALIFIED_RECEIVER:
            raise RecoveryRefused('recovery_journal_receiver')
        result,_=check(store)
        return copy.deepcopy(result)
    except FileNotFoundError:return None  # No existing journal/audit; ordinary first-turn behavior.


def http_detached(handler,session,body):
    from api.config import STATE_DIR
    # Existing chat authentication/visibility still applies; no new principal granted.
    return reject_detached_audit(STATE_DIR/'biggy-gpt',body.get('request_id'),session.session_id)


def http_review(handler,session,old_id,trace=None):
    from api.config import STATE_DIR
    if session.profile!='biggy':raise RecoveryRefused('recovery_profile_mismatch')
    diagnostic_stage(trace,'principal_begin')
    actor=principal(handler)
    diagnostic_stage(trace,'principal_complete')
    return review(old_id,session.session_id,state_dir=STATE_DIR/'biggy-gpt',actor=actor,repair=current_repair,trace=trace)


def http_consume(handler,session,body):
    from api.config import STATE_DIR
    if session.profile!='biggy':raise RecoveryRefused('recovery_profile_mismatch')
    return consume(body,session.session_id,state_dir=STATE_DIR/'biggy-gpt',actor=principal(handler),repair=current_repair)
