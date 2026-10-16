"""Exact server-produced owner action contract; no execution or provider access."""
from __future__ import annotations
import copy,hashlib,json,re,uuid
from datetime import datetime,timezone

def canonical(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False)
def digest(v):return hashlib.sha256(canonical(v).encode()).hexdigest()
def clock():return datetime.now(timezone.utc).isoformat()
SCHEMA='biggy.rea.owner-action.v1'
LIMITS={'wall_seconds':30,'cpu_seconds':20,'max_files':128,'max_file_bytes':1048576,'max_input_bytes':8388608,'max_output_bytes':67108864,'node_budget_per_file':10000,'heap_mib':128}

def job_id(profile,sid,rid):return str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-rea:'+profile+':'+sid+':'+rid))
def owner_descriptor(info,*,profile,sid,rid,action_hash,captured_at):
    # info is returned only by existing api.auth.ensure_trusted_auth_session.
    binding=info.get('_server_owner_binding') if isinstance(info,dict) else None
    valid=(isinstance(binding,dict) and set(binding)=={'actor_id','auth_type','username','bound_profile','qualified'}
        and binding['qualified'] is True and binding['auth_type']=='trusted' and binding['bound_profile']==profile
        and isinstance(binding['actor_id'],str) and bool(binding['actor_id'])
        and isinstance(binding['username'],str) and bool(binding['username'])
        and all(info.get(k)==binding[k] for k in ['auth_type','username','bound_profile']))
    return {'schema':'biggy.rea.authenticated-owner.v1','qualified':bool(valid),
        'actor_id':digest({'actor_id':binding['actor_id'],'username':info['username'],'auth_type':info['auth_type']}) if valid else None,
        'auth_type':info['auth_type'] if valid else None,'profile':profile,'session_id':sid,'request_id':rid,
        'action_hash':action_hash,'scope_hash':hashlib.sha256((profile+':'+sid).encode()).hexdigest(),
        'retention':'existing_native_journal','retained':False,'source':'ensure_trusted_auth_session','captured_at':captured_at}

def produce_action(*,profile,sid,rid,action,target_manifest,runtime_binding,owner_info,
                   captured_at=None,parent_job=None):
    if profile!='biggy' or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',sid):raise ValueError('rea_action_scope')
    uuid.UUID(rid)
    if action not in {'start','stop'}:raise ValueError('rea_action_operation')
    if action=='stop' and not isinstance(parent_job,dict):raise ValueError('rea_stop_parent_missing')
    stamp=captured_at or clock();manifest_hash=digest(target_manifest);runtime_hash=digest(runtime_binding)
    jid=job_id(profile,sid,rid) if action=='start' else parent_job['job_id']
    owner={'schema':SCHEMA,'action':action,'profile':profile,'session_id':sid,'request_id':rid,'job_id':jid,
        'target_manifest_hash':manifest_hash,'runtime_binding_hash':runtime_hash,'captured_at':stamp,
        'owner_input':'explicit_button','parent_request_id':None if action=='start' else parent_job['request_id'],
        'reason':'owner_requested_analysis' if action=='start' else 'owner_requested_stop'}
    actor=owner_descriptor(owner_info,profile=profile,sid=sid,rid=rid,action_hash=digest(owner),captured_at=stamp)
    job={'schema':'biggy.rea.job-binding.v1','job_id':jid,'profile':profile,'session_id':sid,
        'request_id':rid if action=='start' else parent_job['request_id'],'target_id':target_manifest['target_id'],
        'target_manifest_hash':manifest_hash,'runtime_binding_hash':runtime_hash,
        'operation':'javascript_static_analysis','output_scope':runtime_binding['output_root']+'/'+jid,
        'parent_process':None if action=='start' else copy.deepcopy(parent_job['process_identity'])}
    body={'source':'owner_gui_rea','authority':'owner_local_biggy_chat','requester':'owner_gui',
        'correlation_id':'biggy-rea-'+rid,'request_id':rid,'session_id':sid,'profile':profile,
        'conversation_scope_hash':actor['scope_hash'],'core_phase':'admission',
        'owner_action':owner,'owner_action_hash':digest(owner),'owner_verification':actor,
        'owner_verification_hash':digest(actor),'target_manifest':copy.deepcopy(target_manifest),
        'target_manifest_hash':manifest_hash,'runtime_binding':copy.deepcopy(runtime_binding),
        'runtime_binding_hash':runtime_hash,'job_binding':job,'job_binding_hash':digest(job)}
    # Retention turns actor.retained true only after the owner action is saved
    # under the existing journal lock. HTTP code rehashes and saves final body.
    return body

def retained_body(body):
    b=copy.deepcopy(body);b['owner_verification']['retained']=True;b['owner_verification_hash']=digest(b['owner_verification'])
    b['input_hash']=digest({k:v for k,v in b.items() if k not in {'core_phase','input_hash','admission_receipt'}})
    return b

def phase_body(body,phase,admission=None):
    b=copy.deepcopy(body);b['core_phase']=phase
    if phase=='disposition':b['admission_receipt']=copy.deepcopy(admission)
    return b
