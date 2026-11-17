"""Explicit-collection public source reads; fixed endpoints, no scheduler/writes.

Station observation age and direct point alert retrieval are independent clocks.
No cache envelope can assert alert all-clear or true spot quote freshness.
"""
import asyncio
from datetime import datetime,timezone
import hashlib
import json
import math
import urllib.request
from .pa_brief_preview import PassiveAdapter

WEATHER_CACHE='http://192.168.0.13:8088/HAL_HA_Glass/fixtures/cache/weather_last_good.json'
POINT_ALERTS='https://api.weather.gov/alerts/active?point=30.2461,-85.6477'
AUBURN_SCHEDULE='https://site.web.api.espn.com/apis/site/v2/sports/football/college-football/teams/2/schedule?season=2026'
MAX_BYTES=1_000_000
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('source redirect rejected')

def read_json(url):
    if url not in {WEATHER_CACHE,POINT_ALERTS,AUBURN_SCHEDULE}:raise ValueError('fixed source only')
    request=urllib.request.Request(url,headers={'Accept':'application/geo+json,application/json','User-Agent':'DailyBrief/2 source observation'})
    with urllib.request.build_opener(NoRedirect()).open(request,timeout=6) as response:
        if response.status!=200:raise ValueError('source status rejected')
        raw=response.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError('source response oversized')
        value=json.loads(raw)
        if not isinstance(value,dict):raise ValueError('source object required')
        return value,datetime.now(timezone.utc)

def aware(value):
    if not isinstance(value,str):raise ValueError('source timestamp absent')
    d=datetime.fromisoformat(value.replace('Z','+00:00'))
    if d.tzinfo is None:raise ValueError('source timestamp timezone absent')
    return d

def revision(value):return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()

def weather(value,fetched):
    if value.get('schema')!='glass_weather_v1' or value.get('mock') is True or value.get('demo') is True:raise ValueError('real weather schema required')
    if value.get('payload',{}).get('demo') is True:raise ValueError('demo weather rejected')
    current=value['payload']['current']
    if current.get('station_id')!='KFLLYNNH60':raise ValueError('station provenance drift')
    observed=aware(current.get('observed_at'))
    if observed>fetched:raise ValueError('future station observation')
    temperature=current.get('temp')
    if type(temperature) not in (float,int) or not math.isfinite(temperature):raise ValueError('station temperature absent')
    # The configured station provenance was qualified independently on HAL.
    text=f'KFLLYNNH60 station temperature {temperature:g} F; observed {observed.isoformat()}. Cache build {value.get("updated")}; read {fetched.isoformat()}. Forecast-derived condition and forecast issue age are unqualified.'
    return {'state':'verified','observation_kind':'source','observed_at':observed,'revision':revision(value),
            'coverage':{'complete':False,'collection_success':True,'station':'KFLLYNNH60','forecast_issue_time_qualified':False,'alerts_covered_here':False},
            'rows':[{'source_id':'station:KFLLYNNH60','kind':'fact','text':text}]}

def alerts(value,fetched):
    features=value.get('features')
    if value.get('type')!='FeatureCollection' or not isinstance(features,list) or any(not isinstance(f,dict) or not isinstance(f.get('properties'),dict) for f in features):raise ValueError('full point alert response required')
    rows=[];seen=set()
    for f in features:
        p=f['properties'];ident=f.get('id') or p.get('id')
        if not isinstance(ident,str) or not ident or ident in seen:raise ValueError('unique alert identity required')
        seen.add(ident)
        fields={k:p.get(k) for k in ('event','status','messageType','sent','effective','onset','expires','ends','severity','certainty','urgency')}
        rows.append({'source_id':ident,'kind':'fact','text':'NWS point alert: '+json.dumps(fields,sort_keys=True)+'; retrieved '+fetched.isoformat()})
    if not rows:rows=[{'source_id':'nws-point:30.2461,-85.6477','kind':'fact','text':f'No active NWS alerts returned for point 30.2461,-85.6477 at {fetched.isoformat()}; full successful response, not statewide coverage.'}]
    return {'state':'verified','observation_kind':'source','observed_at':fetched,'revision':revision(value),
            'coverage':{'complete':True,'collection_success':True,'coverage':'configured_point_only','count':len(features),'provider_updated':value.get('updated'),'observation_kind':'direct_alert_retrieval'},'rows':rows}

def auburn(value,fetched):
    from zoneinfo import ZoneInfo
    events=value.get('events')
    if not isinstance(events,list) or len(events)>100:raise ValueError('bounded ESPN schedule required')
    rows=[];seen=set();gaps=[]
    for e in events:
        if not isinstance(e,dict):raise ValueError('event object required')
        ident=e.get('id');competitions=e.get('competitions')
        if not isinstance(ident,str) or not ident or ident in seen:raise ValueError('unique schedule ID required')
        seen.add(ident)
        if not isinstance(competitions,list) or not competitions or not isinstance(competitions[0],dict):raise ValueError('competition provenance required')
        competition=competitions[0];raw=e.get('date');name=e.get('name')
        if not isinstance(raw,str) or not isinstance(name,str):raise ValueError('event identity/date required')
        if competition.get('timeValid') is True:
            event_time=aware(raw);day=event_time.astimezone(ZoneInfo('America/Chicago')).date().isoformat();kickoff=event_time.isoformat()
        else:
            from datetime import date
            day=date.fromisoformat(raw[:10]).isoformat();kickoff='TBD'
        if day<fetched.astimezone(ZoneInfo('America/Chicago')).date().isoformat():continue
        rows.append({'kind':'fact','source_id':'espn:auburn:'+ident,'text':f'{name}: {day}; kickoff {kickoff}. Direct ESPN schedule read {fetched.isoformat()}; provider response clock {value.get("timestamp")!r} is not an independently qualified schedule-change timestamp.'})
    return {'state':'verified','observation_kind':'source','observed_at':fetched,'revision':revision(value),
            'coverage':{'complete':False,'collection_success':True,'observation_scope':'direct_schedule_read_not_event_change','provider_response_clock_raw':value.get('timestamp'),'underlying_schedule_change_time_qualified':False},'rows':rows}

def public_adapters(profile,transport=None):
    from .pa_brief_public_sections import auburn_schedule as auburn_schedule_project
    transport=transport or read_json
    result=[]
    for name,url,normalize,max_age in [('weather',WEATHER_CACHE,weather,900),('weather_alerts',POINT_ALERTS,alerts,900),('football',AUBURN_SCHEDULE,auburn_schedule_project,900)]:
        async def reader(url=url,normalize=normalize):
            try:
                value,fetched=await asyncio.to_thread(transport,url)
                return normalize(value,fetched)
            except Exception:return {'state':'unavailable','reason':'public_source_read_or_schema_failed'}
        result.append(PassiveAdapter(name,profile,'public-source-clock-v2',reader,max_age))
    return tuple(result)
