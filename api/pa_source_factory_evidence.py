"""Passive factory seams for already-qualified evidence. No source acquisition.

Default Calendar uses an already-imported existing provider module's cache.
No loader/import of that module, auth refresh, HTTP, or credentials read occurs.
Server callers may inject explicit fake/qualified contexts; browser inputs cannot.
"""
from datetime import datetime,timezone
import sys
import time
from zoneinfo import ZoneInfo
from .pa_brief_preview import PassiveAdapter
from .pa_passive_composition import cached_adapter

OWNER_CALENDAR_ID='flabouy@gmail.com'  # Qualified selected-calendar read, not alias primary.

def existing_calendar_context(config):
    source=sys.modules.get('api.biggy_pa_sources')
    if source is None:return None
    now=datetime.now(timezone.utc);local_day=now.astimezone(ZoneInfo('America/Chicago')).date()
    try:
        with source._LOCK:
            entries={key:(value[0] if isinstance(value,tuple) and len(value)==2 else None)
                     for key,value in source._CACHE.items()}
        candidates=[]
        mono=time.monotonic()
        import math
        for key in entries:
            if not isinstance(key,str):continue
            bits=key.split('|')
            if len(bits)!=3 or not bits[0].startswith('calendar:20') or bits[2]!=OWNER_CALENDAR_ID:continue
            start=bits[0][len('calendar:'):];end=bits[1]
            try:a=datetime.fromisoformat(start);b=datetime.fromisoformat(end)
            except ValueError:continue
            if a.utcoffset() is None or b.utcoffset() is None:continue
            if not a.astimezone(ZoneInfo('America/Chicago')).date()<=local_day<b.astimezone(ZoneInfo('America/Chicago')).date():continue
            inner=entries.get('calendar:events:'+'|'.join((OWNER_CALENDAR_ID,start,end)))
            stamps=(entries[key],inner)
            if any(type(s) not in (float,int) or not math.isfinite(s) or not 0<=mono-s<30 for s in stamps):continue
            candidates.append((min(stamps),start,end))
        if candidates:
            _,start,end=max(candidates)
            return {'source':source,'profile_home':config.profile_home,'profile_id':config.profile,
                    'calendar_id':OWNER_CALENDAR_ID,'start':start,'end':end,'qualified':True,
                    'now':now,'monotonic_now':mono}
    except (AttributeError,TypeError,ValueError):pass
    return None

def source_evidence_adapters(config,*,calendar_context=None,owner_feed_evidence=None):
    context=calendar_context if calendar_context is not None else existing_calendar_context(config)
    if context is None:
        calendar=PassiveAdapter('calendar',config.profile,'calendar-existing-cache-v1')
    else:
        from .pa_calendar_passive_cache import calendar_adapter
        context=dict(context);source=context.pop('source')
        if context.get('profile_id')!=config.profile or context.get('profile_home')!=config.profile_home:
            raise ValueError('calendar factory profile mismatch')
        calendar=calendar_adapter(source,**context)
    evidence=owner_feed_evidence or {}
    if not isinstance(evidence,dict) or set(evidence)-{'football','silver','weather'}:
        raise ValueError('exact qualified source evidence required')
    result=[calendar]
    for name in ('football','silver','weather'):
        if name not in evidence:
            result.append(PassiveAdapter(name,config.profile,'source-clock-unqualified-v1'));continue
        if name=='weather':
            from .pa_weather_observation import weather_adapter
            result.append(weather_adapter(config.profile,evidence[name],station='KFLLYNNH60',qualified=True))
        else:
            from .pa_owner_feed_evidence import football_publication_evidence,silver_futures_evidence
            normalizer=football_publication_evidence if name=='football' else silver_futures_evidence
            result.append(cached_adapter(config.profile,name,'qualified-source-semantics-v1',normalizer(evidence[name],qualified=True)))
    result.append(PassiveAdapter('weather_alerts',config.profile,'alert-retrieval-unqualified-v1'))
    return tuple(result)
