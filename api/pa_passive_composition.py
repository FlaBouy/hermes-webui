"""Frozen cache composition and escaped read-only HTML; no routes or clients."""
from datetime import datetime
import html
import json

from .pa_brief_preview import PassiveAdapter

CACHE_SOURCES={'planner','football','silver','weather','weather_alerts','projects_gui'}

def cached_adapter(profile,source_id,contract_revision,cache,max_age_seconds=3600):
    """Only qualified normalized caches. Poll/publication/event dates are not age.

    `source_observed_at` must be supplied by a reviewed adapter from source
    observation provenance, never inferred from the collector envelope.
    Empty alert results with an unknown/error collection remain partial.
    """
    if source_id=='oura':
        return PassiveAdapter('oura',profile,contract_revision,None,max_age_seconds)
    if source_id not in CACHE_SOURCES:raise ValueError('cache source not admitted')
    frozen=json.dumps(cache,allow_nan=False)
    async def reader():
        value=json.loads(frozen)
        if not isinstance(value,dict) or value.get('observation_kind')!='source' or not value.get('source_observed_at'):
            return {'state':'unavailable'}
        try:
            observed=datetime.fromisoformat(value['source_observed_at'].replace('Z','+00:00'))
            if observed.tzinfo is None:raise ValueError('timezone required')
        except (TypeError,ValueError,AttributeError):return {'state':'unavailable'}
        complete=value.get('complete') is True and value.get('collection_success') is True
        coverage={'complete':complete,'collection_success':value.get('collection_success') is True}
        if source_id=='planner':
            gaps=value.get('gaps',[])
            if not isinstance(gaps,list) or len(gaps)>200 or any(not isinstance(g,str) or len(g)>120 for g in gaps):
                return {'state':'unavailable'}
            coverage['gaps']=list(gaps)
        return {'state':'verified','observation_kind':'source','revision':value.get('revision'),
                'observed_at':observed,'coverage':coverage,'rows':value.get('rows',[])}
    adapter=PassiveAdapter(source_id,profile,contract_revision,reader,max_age_seconds)
    adapter.validate(profile)
    return adapter

def render_preview(preview):
    """Render supplied evidence only; never read files, collect or send."""
    esc=lambda x:html.escape(str(x),quote=True)
    if preview.get('state')!='ready':
        return '<!doctype html><meta charset="utf-8"><title>Daily Brief</title><h1>Daily Brief</h1><p>Snapshot unavailable. Review required.</p>'
    snapshot=preview['snapshot'];presentation=json.loads(snapshot['presentation_json'])
    parts=['<!doctype html><meta charset="utf-8"><title>Daily Brief preview</title>',
           '<h1>Daily Brief preview</h1>',f'<p>{esc(presentation["local_date"])} · {esc(presentation["timezone"])}</p>',
           '<p>Saved snapshot. Delivery has not started.</p>']
    for name,section in presentation['sections'].items():
        parts.append(f'<section><h2>{esc(name.replace("_"," ").title())}</h2>')
        if section.get('gap'):parts.append('<p>Coverage unavailable.</p>')
        for source in section.get('sources',[]):
            parts.append(f'<p>{esc(source.get("source",""))} · {esc(source.get("state",""))}</p>')
            if source.get('gap'):parts.append(f'<p>Coverage gap: {esc(source["gap"])}</p>')
            for row in source.get('rows',[]):
                parts.append(f'<p>{esc(row.get("kind",""))}: {esc(row.get("text",""))}</p>')
        parts.append('</section>')
    return ''.join(parts)
