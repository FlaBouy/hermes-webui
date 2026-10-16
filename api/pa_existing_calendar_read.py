"""Explicit Build uses the existing profile-scoped Google read transport only.

Raw calendar IDs and date objects survive. Unknown calendar roles and private
reminders export counts only; no private title, event ID or description is kept.
"""
import asyncio
from datetime import datetime,timedelta,timezone
import hashlib
import json
import time
from zoneinfo import ZoneInfo
from .pa_brief_preview import PassiveAdapter
from .pa_event_source_projection import CalendarBinding,project_calendar

# Exact owner calendar names already qualified by Chief. No title-based event
# or milestone classification; unnamed roles remain an explicit coverage gap.
PUBLIC_IDS={'flabouy@gmail.com':'appointments','myse69@gmail.com':'appointments',
            '1pv5gp1evujj8ceaf3d4od9ico@group.calendar.google.com':'appointments',
            'en.usa#holiday@group.v.calendar.google.com':'holidays'}
RESTRICTED_ID='mmlastingimagesphotography@gmail.com'
EXPECTED_ACCOUNT='flabouy@gmail.com'

def read_packet(config,sources,now=None):
    if sources._hermes_home()!=config.profile_home or config.profile!='biggy':raise ValueError('existing profile drift')
    # Freeze the existing reviewed role map for this read. No title inference,
    # provider-discovered role assignment, runtime override, or new authority.
    bindings=dict(PUBLIC_IDS)
    if (not bindings or RESTRICTED_ID in bindings or
        any(not isinstance(k,str) or not k or k=='primary' or
            v not in ('appointments','holidays','milestones') for k,v in bindings.items())):
        raise ValueError('qualified calendar role bindings required')
    connection=sources._connection_payload()
    if connection.get('profile')!='biggy' or connection.get('connected') is not True:raise ValueError('existing calendar connection unavailable')
    sources._require_scope(sources.CALENDAR_LIST_SCOPE)
    account=sources._google_service('gmail','v1').users().getProfile(userId='me').execute(num_retries=0).get('emailAddress')
    if account!=EXPECTED_ACCOUNT:raise ValueError('actual account identity unavailable')
    clock=now or datetime.now(timezone.utc)
    zone=ZoneInfo('America/Chicago');day=clock.astimezone(zone).date()
    start=datetime.combine(day,datetime.min.time(),zone);end=start+timedelta(days=2)
    deadline=time.monotonic()+25
    listing=sources._calendar_pages(sources._google_service('calendar','v3').calendarList(),
        {'maxResults':250,'showHidden':False},deadline=deadline)
    if (not isinstance(listing,dict) or listing.get('complete') is not True or
        not isinstance(listing.get('items'),list)):
        raise ValueError('calendar inventory incomplete')
    expected_ids=set(bindings)|{RESTRICTED_ID}
    calendars=[c for c in listing['items'] if isinstance(c,dict) and c.get('id') in expected_ids]
    inventory_ids=[c['id'] for c in calendars]
    if len(inventory_ids)!=len(set(inventory_ids)):
        raise ValueError('duplicate bound calendar inventory')
    inventory_complete=set(inventory_ids)==expected_ids
    if not calendars or len(calendars)>12:raise ValueError('calendar inventory bound')
    parts=[];restricted_count=0;unknown_roles=0;query_failures=0;covered=[]
    for c in calendars:
        ident=c.get('id');summary=c.get('summary');access=c.get('accessRole')
        if not isinstance(ident,str) or not ident or ident=='primary':raise ValueError('stable raw calendar identity missing')
        try:
            raw=sources._calendar_pages(sources._google_service('calendar','v3').events(),
                {'calendarId':ident,'timeMin':start.isoformat(),'timeMax':end.isoformat(),
                 'maxResults':250,'singleEvents':True,'orderBy':'startTime',
                 'fields':('items(id,summary,start,end,status,transparency,created,updated,visibility),nextPageToken,updated'
                           if ident in bindings else 'items(status),nextPageToken')},deadline=deadline)
        except Exception:
            query_failures+=1;continue
        if not isinstance(raw,dict) or not isinstance(raw.get('items',[]),list):
            query_failures+=1;continue
        fetched=datetime.now(timezone.utc).isoformat();covered.append(ident)
        events=raw.get('items',[])
        role=bindings.get(ident)
        if not role:
            unknown_roles+=1;restricted_count+=len(events)
            if raw.get('complete') is not True:query_failures+=1
            continue
        # Redact before projecting/hashing. Omit private event details and IDs.
        safe=[];private=0;malformed=False
        for e in events:
            if not isinstance(e,dict):
                malformed=True;continue
            if e.get('visibility')=='private':private+=1;continue
            safe.append({k:e.get(k) for k in ('id','summary','start','end','status','transparency','created','updated') if k in e})
        restricted_count+=private
        packet={'calendar_id':ident,'account':account,'summary':summary,'access_role':access,
                'covered_calendar_ids':[ident],'query_start':start.isoformat(),'query_end':end.isoformat(),
                'fetched_at':fetched,'query_kind':'full_events','events':safe[:200],
                'complete':raw.get('complete') is True and len(safe)<=200 and not malformed,
                'restricted_presence':private>0,'restricted_count':private}
        parts.append(project_calendar(CalendarBinding(ident,account,role,summary,access),packet))
    observed=datetime.now(timezone.utc)
    rows=[dict(r,text=r['text']+f" Issued {r.get('issued_at')}; provider updated {r.get('updated_at')}; full read observation, not event change."+(' Calendar presence does not establish owner acceptance.' if p['category']=='appointments' else '')) for p in parts for r in p['rows']]
    if restricted_count:rows.append({'kind':'fact','source_id':'calendar:restricted-count','text':f'{restricted_count} restricted calendar reminder(s) present in the queried interval; details withheld.'})
    if not rows and covered:rows.append({'kind':'fact','source_id':'calendar:query-coverage','text':f'No public events returned from {len(covered)} queried calendars for {start.isoformat()} through {end.isoformat()}; restricted details and unbound milestones are excluded.'})
    from .pa_brief_mail_agenda_quality import agenda_coverage
    category_coverage=agenda_coverage(parts, expected_public_ids=bindings, queried_ids=covered,
        query_start=start.isoformat(), query_end=end.isoformat(), now=observed)
    milestone_role_bound='milestones' in bindings.values()
    gaps=[]
    if not inventory_complete:gaps.append('bound_calendar_inventory_incomplete')
    if query_failures:gaps.append('calendar_query_failed_or_incomplete')
    if not milestone_role_bound:gaps.append('milestone_role_unbound')
    for role,part in category_coverage.items():
        gaps.extend(role+':'+gap for gap in part['gaps'])
    complete=(inventory_complete and not query_failures and
              all(part['public_read_complete'] is True for part in category_coverage.values()))
    coverage={'complete':complete,'collection_success':bool(covered),'query_start':start.isoformat(),'query_end':end.isoformat(),
              'category_coverage':category_coverage,
              'bound_calendar_count':len(bindings)+1,'bound_calendar_inventory_complete':inventory_complete,'queried_calendar_count':len(covered),'query_failure_count':query_failures,'restricted_count':restricted_count,
              'unbound_role_count':unknown_roles,'milestone_role_bound':milestone_role_bound,
              'gaps':sorted(set(gaps)),
              'coverage_scope':'bound_public_roles_and_query_interval_private_details_withheld',
              'observation_scope':'existing_full_event_read_not_event_change','parts':[{k:p.get(k) for k in ('category','complete','gaps','query','fetched_at')} for p in parts]}
    return {'state':'verified' if covered else 'unavailable','observation_kind':'source','observed_at':observed,
            'revision':hashlib.sha256(json.dumps({'rows':rows,'coverage':coverage},sort_keys=True).encode()).hexdigest(),
            'coverage':coverage,'rows':rows}

def calendar_adapter(config,sources=None):
    async def reader():
        try:
            source=sources
            if source is None:
                from . import biggy_pa_sources
                source=biggy_pa_sources
            return await asyncio.to_thread(read_packet,config,source)
        except Exception:return {'state':'unavailable','reason':'existing_calendar_read_or_identity_failed'}
    return PassiveAdapter('calendar',config.profile,'existing-raw-calendar-v2',reader,900)
