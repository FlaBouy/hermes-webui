"""Read existing process-local Calendar evidence; never load/refresh a provider.

The caller pins the existing source module, profile home, stable calendar ID
and exact interval. Cache completion times describe provider reads, not event
changes. Earliest underlying event-cache age wins over aggregate completion.
"""
import copy
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _gap(reason):
    return {'observation_kind':'source','source_observed_at':None,
            'collection_success':False,'complete':False,'revision':None,
            'rows':[],'gaps':[reason]}


def read_calendar_cache(source, *, profile_home, profile_id, calendar_id,
                        start, end, qualified, now, monotonic_now, max_age=30):
    if qualified is not True:return _gap('calendar_authority_unqualified')
    try:
        if (profile_id!='biggy' or Path(source._hermes_home())!=Path(profile_home)
                or not isinstance(calendar_id,str) or calendar_id=='primary'
                or '|' in calendar_id or not calendar_id
                or not isinstance(now,datetime) or now.utcoffset() is None
                or not math.isfinite(monotonic_now) or not 0<max_age<=30):
            return _gap('calendar_identity_or_clock_unqualified')
        a=datetime.fromisoformat(start);b=datetime.fromisoformat(end)
        if a.utcoffset() is None or b.utcoffset() is None or not a<b:
            return _gap('calendar_range_unqualified')
        key='calendar:'+'|'.join((start,end,calendar_id))
        event_key='calendar:events:'+'|'.join((calendar_id,start,end))
        with source._LOCK:
            snapshot=copy.deepcopy(source._CACHE.get(key))
            events=copy.deepcopy(source._CACHE.get(event_key))
        if snapshot is None or events is None:return _gap('calendar_cache_missing')
        stamps=(snapshot[0],events[0])
        if any(type(s) not in (float,int) or not math.isfinite(s) or s>monotonic_now for s in stamps):
            return _gap('calendar_cache_clock_invalid')
        age=monotonic_now-min(stamps)
        if age>=max_age:return _gap('calendar_cache_stale')
        value=snapshot[1];coverage=value['coverage']
        if (value.get('schema')!='biggy.pa.calendar.v3' or value.get('profile')!=profile_id
                or value.get('connected') is not True or value.get('operational_state')!='verified_read'
                or value.get('range')!={'start':start,'end':end}
                or coverage.get('complete') is not True
                or coverage.get('requested')!=[calendar_id] or coverage.get('loaded')!=[calendar_id]
                or any(coverage.get(k) for k in ('failed','truncated','omitted'))
                or events[1].get('complete') is not True):
            return _gap('calendar_coverage_unqualified')
        supplied=value['events']
        if not isinstance(supplied,list) or len(supplied)>100:return _gap('calendar_row_limit')
        rows=[];seen=set()
        for event in supplied:
            ident=event.get('id');title=event.get('summary');begin=event.get('start');finish=event.get('end')
            if (event.get('calendar_id')!=calendar_id or not isinstance(ident,str) or not ident
                    or ident in seen or not isinstance(title,str) or len(title)>240
                    or any(ord(c)<32 for c in title)):
                return _gap('calendar_event_identity_invalid')
            seen.add(ident)
            # Preserve date-only semantics; do not manufacture midnight UTC.
            if not isinstance(begin,str) or not isinstance(finish,str):return _gap('calendar_event_time_invalid')
            if len(begin)==10 and len(finish)==10:
                from datetime import date
                if not date.fromisoformat(begin)<date.fromisoformat(finish):return _gap('calendar_event_time_invalid')
                kind='all-day, end exclusive'
            else:
                x=datetime.fromisoformat(begin);y=datetime.fromisoformat(finish)
                if x.utcoffset() is None or y.utcoffset() is None or not x<y:return _gap('calendar_event_time_invalid')
                kind='timed'
            if event.get('status')=='cancelled':continue
            rows.append({'kind':'fact','source_id':'calendar:'+ident,
                         'text':f'Calendar ({kind}): {title}; {begin} to {finish}.'})
        fetched=(now-timedelta(seconds=age)).astimezone(timezone.utc).isoformat()
        query={'calendar_ids':[calendar_id],'start':start,'end':end,'timezone':'America/Chicago'}
        if not supplied:
            rows=[{'kind':'fact','source_id':'calendar:queried-empty',
                   'text':f'No events returned for queried calendar {calendar_id}, {start} to {end} (America/Chicago); fetched {fetched}. Other calendars and intervals were not checked.'}]
        revision=hashlib.sha256(json.dumps({'rows':rows,'query':query},sort_keys=True,separators=(',',':')).encode()).hexdigest()
        return {'observation_kind':'source','source_observed_at':(now-timedelta(seconds=age)).astimezone(timezone.utc).isoformat(),
                'observation_scope':'earliest_existing_provider_cache_read_not_event_change',
                'fetched_at':fetched,'query':query,'event_count':len(supplied),
                'collection_success':True,'complete':True,'revision':revision,'rows':rows,'gaps':[]}
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):
        return _gap('calendar_cache_invalid')


def calendar_adapter(source, **binding):
    """Brief integration seam using the already qualified in-process reader.

    Binding includes explicit clocks/range/identity. No import of the live
    provider module and no cache miss loader; caller owns runtime pinning.
    """
    from .pa_brief_preview import PassiveAdapter
    profile=binding['profile_id']
    async def reader():
        value=read_calendar_cache(source,**binding)
        if not value['collection_success']:
            return {'state':'unavailable','reason':value['gaps'][0]}
        return {'state':'verified','observation_kind':'source','revision':value['revision'],
                'observed_at':datetime.fromisoformat(value['source_observed_at']),
                'coverage':{'complete':value['complete'],'collection_success':True},'rows':value['rows']}
    return PassiveAdapter('calendar',profile,'calendar-existing-cache-v1',reader,30)
