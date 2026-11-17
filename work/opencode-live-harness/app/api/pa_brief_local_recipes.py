"""Lazy fixed local Brief recipes; parent grant before existing project readers."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path

from api.pa_daily_brief import SourceSpec
from api.pa_project_progress_read import read_progress

CONTRACT = 'brief-current-v1'
UNAVAILABLE_CONTRACTS = {
    'phone': 'communications_read_contract_unqualified',
    'subscriptions': 'subscription_account_renewal_read_contract_unqualified',
}


def make_projects_spec(config, *, session_id, request_id, operation_id,
                       verify_parent_grant, clock=lambda: datetime.now(timezone.utc)):
    """No read until parent projects_gui recipe grant is verified.

    Reuse existing saved registry + explicit Office Planner project link reader.
    This recipe does not assert a new Core project capability or production
    milestone source. Config is server qualified, never a model/client object.
    """
    home = getattr(config, 'profile_home', None)
    root = getattr(config, 'state_root', None)
    if (getattr(config, 'profile', None) != 'biggy' or not isinstance(home, Path)
            or not home.is_absolute() or home.name != 'biggy' or root != home/'webui-state'
            or any(not isinstance(x,str) or not x for x in (session_id,request_id,operation_id))
            or not callable(verify_parent_grant) or not callable(clock)):
        raise ValueError('projects_recipe_binding_unqualified')
    expected = {'source':'projects_gui', 'source_contract':CONTRACT, 'profile':'biggy',
                'session_id':session_id,'request_id':request_id,'operation_id':operation_id}

    async def reader():
        if verify_parent_grant(dict(expected)) is not True:
            raise ValueError('daily_brief_projects_grant_unverified')
        # Existing helper performs only fixed saved projects/Office link reads;
        # it already leaves milestone/production coverage unqualified.
        cache = read_progress(config)
        observed = cache.get('source_observed_at')
        try:
            if not isinstance(observed,str):raise ValueError('clock absent')
            observed_at=datetime.fromisoformat(observed.replace('Z','+00:00'))
            now=clock()
            if (observed_at.tzinfo is None or not isinstance(now,datetime) or now.tzinfo is None
                    or not 0 <= (now-observed_at).total_seconds() <= 3600):
                raise ValueError('clock invalid')
        except (ValueError,TypeError):
            return {'state':'unavailable','reason':'source_refresh_unavailable',
                    'contract_gap':'projects_registry_source_clock_unqualified'}
        if cache.get('collection_success') is not True:
            return {'state':'unavailable','reason':'source_refresh_unavailable',
                    'contract_gap':'projects_registry_read_unqualified'}
        return {'state':'verified','observation_kind':'source','observed_at':observed_at,
                'revision':cache['revision'],'rows':cache['rows'],
                'coverage':{'complete':False,'collection_success':True,
                            'registry_read_qualified':True,'gaps':cache.get('gaps',[]),
                            'project_progress':'unqualified','accepted_milestones':'unqualified',
                            'worker_lifecycle_used':False,
                            'source_clock_meaning':'saved_state_read_not_project_change'}}
    return SourceSpec('projects_gui','projects_gui',reader,max_age_seconds=3600)


def make_unavailable_local_specs():
    """Fixed gaps, no device/account/provider access or absence inference.

    The existing normalizer currently reduces unknown reason enums to generic
    source_unavailable. Preserve contract_gap in coordinator evidence and extend
    its existing reason allowlist in integration if exact UI wording is needed.
    """
    specs=[]
    for name,gap in UNAVAILABLE_CONTRACTS.items():
        async def reader(reason=gap):
            return {'state':'unavailable','reason':reason,'contract_gap':reason,
                    'source_contract':CONTRACT,'coverage':{'complete':False},'rows':[]}
        specs.append(SourceSpec(name,'owner_feeds',reader))
    return tuple(specs)
