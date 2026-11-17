"""Dated read-only contribution overlay. Never edits/recollects Core receipts."""
import copy
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from api.daily_goal import GoalStore,canonical,digest,instant,tracking_rows,valid_day

HOSTS=('SMEDLEY','HAL','TD','PROMETHEUS','PLATO')
LAYERS=('ssh','nats','glass_http','publisher','card','nas')
OWNER_CONFIRMATION={'at':'2026-10-23T09:59:09Z','source':'Sentinel_7eccb7c50e648191919dd593e7ef9cd1','text':'Owner reports all machines are on COMS. This is owner confirmation, not a new per-machine probe.'}

def normalize_fleet(packet,day,now):
    valid_day(day);result=[]
    if packet is None: packet={'schema':'fleet-readiness-result-v1','source_ref':'no_scheduled_result_supplied','machines':[]}
    if not isinstance(packet,dict) or packet.get('schema')!='fleet-readiness-result-v1' or not isinstance(packet.get('source_ref'),str) or not 0<len(packet['source_ref'])<=500 or not isinstance(packet.get('machines'),list) or len(packet['machines'])>5: raise ValueError('Invalid existing fleet report')
    machines={}
    for machine in packet['machines']:
        host=machine.get('host')
        if host not in HOSTS or host in machines: raise ValueError('Invalid or duplicate fleet host')
        machines[host]=machine
    for host in HOSTS:
        supplied=machines.get(host,{});layers={}
        availability=supplied.get('availability','unverified')
        if availability not in {'online','offline','unverified'}: raise ValueError('Invalid fleet availability')
        for name in LAYERS:
            item=copy.deepcopy(supplied.get(name,{'state':'unverified','observed_at':None}))
            if not isinstance(item,dict) or item.get('state') not in {'verified','failed','unverified','not_applicable','offline'}: raise ValueError('Invalid fleet evidence layer')
            observed=item.get('observed_at');fresh=False
            if observed is not None:
                at=instant(observed);fresh=at.astimezone(ZoneInfo('America/Chicago')).date().isoformat()==day and 0<=(now-at).total_seconds()<=3600
            if item['state'] in {'verified','failed'} and (not observed or not isinstance(item.get('evidence_ref'),str) or not item['evidence_ref']): raise ValueError('Dated fleet evidence reference required')
            if name=='nats' and item['state']=='verified':
                if item.get('terminal_state')!='COMPLETED' or item.get('sender')!=host or not item.get('task_id') or not item.get('receipt_id'): raise ValueError('Correlated NATS endpoint completion required')
            if name=='card' and item['state']=='verified' and (item.get('physical_primary_verified') is not True or not item.get('capture_ref')): raise ValueError('Fresh physical primary-card evidence required')
            if name in {'ssh','nats','card'} and item['state']=='not_applicable' and not (host=='PLATO' and name in {'nats','card'}): raise ValueError('Role does not exempt this communications check')
            if host=='PLATO' and name in {'nats','card'}: item={'state':'not_applicable','observed_at':None,'reason':'NAS role; no NATS/worker-card requirement'};fresh=True
            item['fresh']=fresh
            item['display_state']=item['state'] if fresh or item['state'] in {'not_applicable','unverified'} else 'stale'
            layers[name]=item
        availability_at=supplied.get('availability_observed_at')
        availability_fresh=False
        if availability_at:
            at=instant(availability_at)
            availability_fresh=at.astimezone(ZoneInfo('America/Chicago')).date().isoformat()==day and 0<=(now-at).total_seconds()<=3600
        disconnected=host=='PROMETHEUS' and availability=='offline'
        # Endpoint/card outcomes remain separate. Owner confirmation never changes them.
        result.append({'host':host,'availability':availability if availability_fresh else 'unverified','last_reported_availability':availability,'availability_observed_at':availability_at,'expected_offline':disconnected,'alarm':'none_expected_offline' if disconnected else 'not_inferred','layers':layers})
    return {'schema':'smedley.fleet.display.v1','source_ref':packet['source_ref'],'owner_confirmation':OWNER_CONFIRMATION,'machines':result,'scope':'existing_readiness_results_not_new_probes'}

def task_rows(tasks):
    rows={r['source_id']:r for r in tracking_rows(tasks)}
    seen={}
    for task in tasks:
        if task.get('synthetic') is not False or task['status'] in {'done','archived','cancelled'}: continue
        ref=task['ref'];key=canonical(ref)
        if key in seen and seen[key]!=task: raise ValueError('Conflicting contribution task identity')
        seen[key]=task
        prefix={'workspace_task':'workspace_task','office_planner_task':'office_planner'}.get(ref['namespace'])
        if not prefix: continue
        sid=prefix+':biggy:'+ref['id']
        if sid in rows: raise ValueError('Conflicting display task identity')
        priority=task.get('priority','normal');due=task.get('due','')
        if priority not in {'high','normal','low'}: raise ValueError('Invalid source priority')
        if due: valid_day(due)
        rows[sid]={'kind':'fact','source_id':sid,'namespace':prefix,'record_id':ref['id'],'source_reference':ref,'status':task['status'],'source_status':task['status'],'priority':priority,'due':due,'native_revision':task.get('revision'),'held':task.get('held') is True,'source_updated_at':task.get('updated_at'),'source_observed_at':task['observed_at'],'text':task['title']+' | '+task['status']+' | '+priority}
    return list(rows.values())

def compose(preview,home,*,now=None,refresh_tasks=False):
    """Return a copy with a separate dated display object; original receipt is intact."""
    now=now or datetime.now(timezone.utc)
    if preview.get('profile')!='biggy' or not isinstance(preview.get('snapshot'),dict): return preview
    day=preview['snapshot'].get('local_date')
    if not day: return preview
    record=GoalStore(home).read(valid_day(day));generated=record.get('generated')
    if not generated: return preview
    observed=instant(generated['observed_at'])
    if observed.astimezone(ZoneInfo('America/Chicago')).date().isoformat()!=day: return preview
    age=(now-observed).total_seconds()
    if age<0: raise ValueError('Contribution source clock is in the future')
    stale=age>3600;out=copy.deepcopy(preview)
    out['smedley_contribution']={'schema':'smedley.brief.display.v1','profile':'biggy','local_date':day,'author':'smedley','contributed_at':generated.get('contributed_at',record['updated_at']),'source_observed_at':generated['observed_at'],'collection_evidence_cutoff':preview['snapshot'].get('evidence_cutoff'),'state':'stale' if stale else 'verified','revision':record['revision'],'content_hash':generated['content_hash'],'owner_edit_present':record['owner_edit_present'],'goal_text':record['display_text'],'generated_suggestion':generated['text'] if record['owner_edit_present'] else None,'replace_native_tasks':False,'coverage':generated['coverage'],'task_rows':[],'fleet':normalize_fleet(generated['coverage'].get('fleet_report'),day,now),'authority':'dated-display-overlay-not-Core-collection-receipt'}
    if refresh_tasks and day==now.astimezone(ZoneInfo('America/Chicago')).date().isoformat():
        from api.daily_goal_http import collect_sources
        current=collect_sources(home,now)
        out['smedley_contribution']['task_rows']=[]
        out['smedley_contribution']['task_observed_at']=current['observed_at']
        out['smedley_contribution']['replace_native_tasks']=False
        out['smedley_contribution']['task_coverage']=current['coverage']
    return out
