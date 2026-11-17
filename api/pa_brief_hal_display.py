"""Read-only GUI display of existing HAL cache files. Never Core evidence/collection."""
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
import math,re,json,time,hashlib
from urllib.parse import urlsplit
from urllib.request import build_opener,HTTPRedirectHandler
from concurrent.futures import ThreadPoolExecutor,wait
class NoRedirect(HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):raise ValueError('HAL cache redirect rejected')
def number(v,low,high):
 if type(v)not in(int,float) or not math.isfinite(v) or not low<=v<=high:raise ValueError('bounded HAL number required')
 return v
def text(v,limit=120):
 if not isinstance(v,str)or not 0<len(v)<=limit or any(ord(c)<32 or c in ';,' for c in v):raise ValueError('bounded HAL label required')
 return v
def stamp(v):
 d=datetime.fromisoformat(v.replace('Z','+00:00'))
 if d.tzinfo is None:raise ValueError('aware HAL clock required')
 return d.astimezone(timezone.utc)
def envelope(raw,schema,now):
 if not isinstance(raw,dict)or raw.get('schema')!=schema or raw.get('state')!='ok' or raw.get('mock')is not False or raw.get('error')not in(None,''):raise ValueError('real healthy HAL cache required')
 p=raw.get('payload');built=stamp(raw['updated']);ttl=number(raw['stale_after_s'],1,300)
 if not isinstance(p,dict)or p.get('demo')is not False or not 0<=(now-built).total_seconds()<=ttl:raise ValueError('fresh real HAL payload required')
 return p,built

def _weather_links(p):
 rows=[]
 for key,label,url in [('wunderground_10day','Wunderground 10-day forecast','https://www.wunderground.com/forecast/us/fl/lynn-haven/32444'),('wunderground_radar','Wunderground radar map','https://www.wunderground.com/wundermap?lat=30.2461&lon=-85.6477&zoom=8'),('wunderground_pws','Wunderground PWS dashboard','https://www.wunderground.com/dashboard/pws/KFLLYNNH60')]:
  if isinstance(p.get('links'),dict)and p['links'].get(key)==url:rows.append({'kind':'fact','source_id':'glass:link:'+key,'text':f'Glass weather link: {label}; {url}.'})
 return rows

def _pws_weather(raw,now):
 p,built=envelope(raw,'glass_weather_v1',now);c=p['current']
 if raw.get('source')!='wu+nhc' or not isinstance(c,dict)or c.get('source')!='Weather Underground PWS':raise ValueError('exact HAL weather provider required')
 if not isinstance(c,dict)or c.get('station_id')!='KFLLYNNH60' or p.get('location')!='Lynn Haven, FL':raise ValueError('exact local station required')
 if p.get('partial',{}).get('local_error')not in(None,'')or p.get('refresh',{}).get('status')!='ok':raise ValueError('healthy local cache required')
 observed=stamp(c['observed_at'])
 if observed>built:raise ValueError('station clock exceeds cache clock')
 temp=number(c['temp'],-100,150);bits=[f'{temp:g} F',text(c['cond'])]
 for key,low,high,prefix,suffix in [('wind_mph',0,200,'wind ',' mph'),('humidity',0,100,'humidity ','%'),('heat_index',-100,150,'heat index ',' F')]:
  if c.get(key)is not None:
   value=f'{number(c[key],low,high):g}';bits.append(prefix+value+suffix+(' '+text(c['wind_dir'],3)if key=='wind_mph'and c.get('wind_dir')else''))
 rows=[{'kind':'fact','source_id':'glass:location','text':f'Glass weather location: Lynn Haven, FL; HAL glass_weather_v1 cache build {built.isoformat()}.'},{'kind':'fact','source_id':'glass:current','text':f'Glass current observation: {", ".join(bits)}; station Lynn Haven (KFLLYNNH60); observed {observed.isoformat()}; source Weather Underground PWS; HAL glass_weather_v1 cache build {built.isoformat()}.'}]
 forecast=p.get('forecast')
 if not isinstance(forecast,list)or len(forecast)<5:raise ValueError('same-cache five days required')
 for row in forecast[:5]:
  day=text(row['day'],20);hi=number(row['hi'],-100,150);lo=number(row['lo'],-100,150);pop=number(row['pop'],0,100);short=text(row['short'],80)
  rows.append({'kind':'fact','source_id':'glass:forecast:'+day,'text':f'Glass daily forecast {day}: hi {hi:g} F, lo {lo:g} F, {pop:g}% precip, {short}; HAL glass_weather_v1 cache build {built.isoformat()}.'})
 rows.extend(_weather_links(p))
 from api.pa_brief_tropical import project_cache
 tropical=project_cache(raw,now);rows.extend(tropical['rows'])
 return {'source':'weather','state':'verified','observation_kind':'source','observed_at':observed.isoformat(),'fetched_at':now.isoformat(),'coverage':{'scope':'hal_gui_weather_display_only','tropical_covered':tropical['coverage']['tropical_covered'],'tropical':tropical['coverage'],'display_only':True,'cache_updated':built.isoformat(),'station_id':'KFLLYNNH60','ttl_seconds':raw['stale_after_s']},'rows':rows}
def _nws_weather(raw,now):
 p,built=envelope(raw,'glass_weather_v1',now)
 if raw.get('source')!='nws+nhc' or p.get('sources',{}).get('local')!='NWS api.weather.gov':raise ValueError('exact HAL NWS provider required')
 if p.get('location')!='Lynn Haven, FL' or p.get('lat')!=30.2461 or p.get('lon')!=-85.6477:raise ValueError('exact local NWS point required')
 if p.get('partial',{}).get('local_error')not in(None,'')or p.get('refresh',{}).get('status')!='ok':raise ValueError('healthy local cache required')
 rows=[{'kind':'fact','source_id':'glass:location','text':f'Glass weather location: Lynn Haven, FL; HAL glass_weather_v1 cache build {built.isoformat()}.'}]
 current_state='unavailable';observed=None;c=p.get('current')
 try:
  if not isinstance(c,dict):raise ValueError('observation missing')
  observed=stamp(c['observed_at'])
  if observed>built:raise ValueError('observation exceeds cache clock')
  bits=[f"{number(c['temp'],-100,150):g} F"]
  if c.get('cond'):bits.append(text(c['cond']))
  for key,low,high,prefix,suffix in [('wind_mph',0,200,'wind ',' mph'),('humidity',0,100,'humidity ','%'),('heat_index',-100,150,'heat index ',' F')]:
   if c.get(key)is not None:bits.append(prefix+f'{number(c[key],low,high):g}'+suffix+(' '+text(c['wind_dir'],3)if key=='wind_mph'and c.get('wind_dir')else''))
  current_state='verified'if 0<=(now-observed).total_seconds()<=900 else'stale'
  rows.append({'kind':'fact','source_id':'glass:current','text':f'Glass current observation: {", ".join(bits)}; station NWS local observation (station not supplied); observed {observed.isoformat()}; source National Weather Service; HAL glass_weather_v1 cache build {built.isoformat()}.'})
 except (ValueError,TypeError,KeyError,AttributeError):observed=None
 forecast=p.get('forecast');count=0;partial=0;seen=set();base=built.astimezone(ZoneInfo('America/Chicago')).date();weekdays=['mon','tue','wed','thu','fri','sat','sun']
 if isinstance(forecast,list)and len(forecast)<=16:
  for entry in forecast:
   try:
    day=text(entry['day'],20);short=text(entry['short'],80)
    if day.lower()=='today':date=base
    elif day[:3].lower()in weekdays:date=base+timedelta(days=(weekdays.index(day[:3].lower())-base.weekday())%7)
    else:partial+=1;continue # Overnight/partial periods are not complete daily cards.
    if date in seen:raise ValueError('duplicate forecast day')
    def value(key,low,high):return 'unknown'if entry.get(key)is None else f'{number(entry[key],low,high):g}'
    hi=value('hi',-100,150);lo=value('lo',-100,150);pop=value('pop',0,100)
    seen.add(date);detail=json.dumps({'date':date.isoformat(),'provider':'NWS'},separators=(',',':'))
    rows.append({'kind':'fact','source_id':'glass:forecast:'+date.isoformat(),'text':f'Glass daily forecast {day}: hi {hi} F, lo {lo} F, {pop}% precip, {short}; detail {detail}; HAL glass_weather_v1 cache build {built.isoformat()}.'});count+=1
    if count==5:break
   except (ValueError,TypeError,KeyError,AttributeError):partial+=1
 rows.extend(_weather_links(p))
 from api.pa_brief_tropical import project_cache
 tropical=project_cache(raw,now);rows.extend(tropical['rows'])
 coverage={'complete':False,'scope':'hal_gui_weather_display_only','provider':'NWS','current_state':current_state,'forecast_count':count,'partial_periods':partial,'forecast_issue_time_known':False,'display_only':True,'cache_updated':built.isoformat(),'ttl_seconds':raw['stale_after_s'],'tropical_covered':tropical['coverage']['tropical_covered'],'tropical':tropical['coverage']}
 return {'source':'weather','state':'verified','observation_kind':'source','observed_at':(observed or built).isoformat(),'fetched_at':now.isoformat(),'coverage':coverage,'rows':rows}

def weather(raw,now):
 if isinstance(raw,dict)and raw.get('source')=='nws+nhc':return _nws_weather(raw,now)
 result=_pws_weather(raw,now)
 result['coverage']['provider']='Weather Underground PWS'
 result['coverage']['current_state']='verified'if 0<=(now-stamp(result['observed_at'])).total_seconds()<=900 else'stale'
 return result

def oura(raw,now):
 p,built=envelope(raw,'glass_oura_v1',now)
 if raw.get('source')!='oura' or p.get('source')!='oura':raise ValueError('exact Oura source required')
 if p.get('authorized')is not True or p.get('available')is not True or p.get('connect_required')is not False or p.get('mode')!='live' or not isinstance(p.get('scopes_granted'),list)or not {'extapi:daily','extapi:heartrate','extapi:stress'}<=set(p['scopes_granted']):raise ValueError('existing authorized Oura scopes required')
 if stamp(p['observed_at'])!=built:raise ValueError('Oura cache clock mismatch')
 metrics=[];rows=[]
 for key,label,prefix,low,high,suffix in [('readiness','Readiness','Oura readiness score',0,100,''),('sleep_score','Sleep score','Oura sleep score',0,100,''),('current_hr','HR','Oura current HR sample',1,300,' bpm')]:
  value=number(p[key],low,high);literal=f'{value:g}';metrics.append({'label':label,'value':literal+suffix});ident='readiness_score'if key=='readiness'else key;rows.append({'kind':'fact','source_id':'hal:oura:'+ident,'text':f'{prefix}: {literal}{suffix}; metric sample clock unknown; cache observed {built.isoformat()}.'})
 sleep=p.get('total_sleep');resilience=p.get('resilience_level')
 if not isinstance(sleep,str)or not re.fullmatch(r'(?:[0-9]|[1-3][0-9]|4[0-8])h [0-5][0-9]m',sleep)or resilience not in('limited','adequate','solid','strong','exceptional'):raise ValueError('source-literal sleep/resilience required')
 for key,label,value,prefix in [('total_sleep','Total Sleep',sleep,'Oura total sleep'),('resilience_level','Resilience',resilience,'Oura resilience')]:
  metrics.append({'label':label,'value':value});rows.append({'kind':'fact','source_id':'hal:oura:'+key,'text':f'{prefix}: {value}; metric sample clock unknown; cache observed {built.isoformat()}.'})
 return {'summary':{'metrics':metrics,'observed':built.isoformat(),'stale':False},'source':{'source':'oura','state':'verified','observed_at':built.isoformat(),'coverage':{'scope':'hal_gui_oura_display_only','display_only':True,'cache_authorized':True,'cache_mock':False,'metric_sample_clocks_known':False},'rows':rows}}

USAGE_SOURCE='https://chatgpt.com/backend-api/wham/usage'
def gpt_usage(main,extras,now):
 for raw in(main,extras):
  if not isinstance(raw,dict)or raw.get('schema')!='glass_usage_meters_v1'or raw.get('mock')is not False:raise ValueError('real HAL usage meter document required')
  updated=stamp(raw['updated'])
  if not 0<=(now-updated).total_seconds()<=900:raise ValueError('fresh HAL usage source clock required')
 if main['updated']!=extras['updated']or extras.get('provider')!='gpt'or extras.get('source')!=USAGE_SOURCE or main.get('stale_after_s')!=900:raise ValueError('same-revision primary usage pair required')
 selected={}
 for raw,ids in[(main,{'gpt_weekly'}),(extras,{'codex_credits','codex_reset_credits'})]:
  meters=raw.get('meters')
  if not isinstance(meters,list)or len(meters)>30:raise ValueError('bounded usage meters required')
  for meter in meters:
   if not isinstance(meter,dict)or meter.get('id')not in ids:continue
   ident=meter['id']
   if ident in selected or meter.get('provider')!='gpt'or meter.get('contractor')!='gpt'or meter.get('schema')!='glass_usage_v1'or meter.get('mock')is not False or meter.get('state')!='ok'or meter.get('source')!=USAGE_SOURCE or meter.get('updated')!=main['updated']:raise ValueError('exact GPT usage meter binding required')
   selected[ident]=meter
 if set(selected)!={'gpt_weekly','codex_credits','codex_reset_credits'}:raise ValueError('three GPT meters required')
 weekly=selected['gpt_weekly'];credit=selected['codex_credits'];reset=selected['codex_reset_credits']
 remaining=number(weekly.get('remaining_percent'),0,100);used=number(weekly.get('used_percent'),0,100)
 if abs(remaining+used-100)>0.001 or weekly.get('limit_window_seconds')!=604800 or weekly.get('window_path')not in('rate_limit.primary_window(weekly)','rate_limit.secondary_window(weekly)'):raise ValueError('weekly remaining identity required')
 reset_at=weekly.get('reset_at')
 if type(reset_at)is not int or not now.timestamp()<reset_at<=now.timestamp()+604800:raise ValueError('weekly reset Unix seconds required')
 if credit.get('kind')!='credits'or credit.get('unlimited')is not False or reset.get('kind')!='count':raise ValueError('balance/reset count semantics required')
 balance=number(credit.get('balance'),0,1000000000);available=reset.get('available_count')
 if type(available)is not int or not 0<=available<=100000:raise ValueError('available reset count required')
 return {'schema':'pa.brief.gpt-usage-display.v1','observed_at':stamp(main['updated']).isoformat(),'remaining_percent':remaining,'used_percent':used,'reset_at':datetime.fromtimestamp(reset_at,timezone.utc).isoformat(),'extra_credits_balance':balance,'available_resets':available}

def fetch_path(path,deadline):
 from api.pa_hal_dashboard_brief import _hal_feed_path
 allowed={'HAL_HA_Glass/fixtures/cache/weather_last_good.json','HAL_HA_Glass/fixtures/cache/oura_last_good.json','json/usage/usage_meters.json','json/usage/codex_extras.json'}
 if path not in allowed:raise ValueError('exact passive path required')
 url=_hal_feed_path(path);parsed=urlsplit(url)
 if parsed.scheme!='http'or parsed.hostname!='192.168.0.13'or parsed.port!=8088 or parsed.path!='/'+path or parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError('existing fixed HAL cache transport required')
 remaining=deadline-time.monotonic()
 if remaining<=0:raise ValueError('HAL display deadline')
 with build_opener(NoRedirect()).open(url,timeout=min(1.2,remaining))as response:
  chunks=[];size=0
  while True:
   if time.monotonic()>=deadline:raise ValueError('HAL display deadline')
   data=response.read1(min(8192,65537-size))
   if not data:break
   size+=len(data)
   if size>65536:raise ValueError('HAL cache exceeds bound')
   chunks.append(data)
  raw=b''.join(chunks)
 return json.loads(raw),hashlib.sha256(raw).hexdigest()
def fetch_cache(name,deadline):
 if name not in('weather','oura'):raise ValueError('exact passive cache name required')
 return fetch_path('HAL_HA_Glass/fixtures/cache/'+name+'_last_good.json',deadline)
def cursor_usage(main,now):
 if not isinstance(main,dict)or main.get('schema')!='glass_usage_meters_v1'or main.get('mock')is not False or main.get('source')!='cursor_plan_and_usage+codex_wham' or main.get('stale_after_s')!=900 or type(main.get('hit_limit'))is not bool:raise ValueError('real primary Cursor usage document required')
 updated=stamp(main['updated'])
 if not 0<=(now-updated).total_seconds()<=900:raise ValueError('fresh Cursor source clock required')
 meters=main.get('meters');selected={};sample_clocks=[];ids=('cursor_auto','cursor_api','cursor_included')
 if not isinstance(meters,list)or len(meters)>30:raise ValueError('bounded primary usage meters required')
 for meter in meters:
  if not isinstance(meter,dict)or meter.get('id')not in ids:continue
  ident=meter['id']
  if ident in selected or meter.get('schema')!='glass_usage_v1'or meter.get('provider')!='cursor'or meter.get('contractor')!='cursor'or meter.get('source')!='cursor_plan_and_usage'or meter.get('mock')is not False or meter.get('state')!='ok':raise ValueError('exact Cursor meter binding required')
  if not isinstance(meter.get('updated'),str):raise ValueError('Cursor sample clock required')
  sample=stamp(meter['updated'])
  if not sample<=updated<=now or not 0<=(now-sample).total_seconds()<=900:raise ValueError('fresh Cursor sample within cache build required')
  sample_clocks.append(sample)
  remaining=number(meter.get('remaining_percent'),0,100);used=number(meter.get('used_percent'),0,100);reset=meter.get('reset_at')
  if abs(remaining+used-100)>0.001 or type(reset)is not int or not now.timestamp()<reset<=now.timestamp()+366*86400:raise ValueError('Cursor percent/reset seconds required')
  selected[ident]={'id':ident,'label':{'cursor_auto':'Auto','cursor_api':'API','cursor_included':'Included'}[ident],'remaining_percent':remaining,'used_percent':used,'reset_at':datetime.fromtimestamp(reset,timezone.utc).isoformat(),'limit_hit':ident=='cursor_included'and main['hit_limit']}
 if set(selected)!=set(ids):raise ValueError('three distinct Cursor meters required')
 if len(set(sample_clocks))!=1:raise ValueError('one common Cursor sample clock required')
 if main['hit_limit']and selected['cursor_included']['remaining_percent']!=0:raise ValueError('Cursor included hit contradicts remaining')
 rows=[selected[key]for key in ids];resets={row['reset_at']for row in rows}
 return {'schema':'pa.brief.cursor-usage-display.v1','observed_at':sample_clocks[0].isoformat(),'meters':rows,'common_reset_at':rows[0]['reset_at']if len(resets)==1 else None}

def read_hal_display(now=None):
 explicit_now=now;now=now or datetime.now(timezone.utc);deadline=time.monotonic()+2.5;pool=ThreadPoolExecutor(max_workers=4)
 jobs={pool.submit(fetch_cache,name,deadline):name for name in('weather','oura')}
 from api.pa_brief_tropical import current_display
 jobs[pool.submit(lambda:(current_display(),None))]='tropical'
 for name in('usage_meters','codex_extras'):jobs[pool.submit(fetch_path,'json/usage/'+name+'.json',deadline)]=name
 result={'schema':'pa.brief.hal-gui-display.v1','authority':'passive-HAL-display-only-not-Core-receipt','read_at':now.isoformat()};usage={}
 try:
  done,pending=wait(jobs,timeout=2.5)
  for job in done:
   name=jobs[job]
   try:
    raw,sha=job.result();checked=explicit_now or datetime.now(timezone.utc)
    if name in('usage_meters','codex_extras'):usage[name]=(raw,sha);continue
    if name=='tropical':result['tropical']=raw;continue
    result[name]=(weather if name=='weather'else oura)(raw,checked);result[name+'_cache_sha256']=sha
   except Exception:pass
  checked=explicit_now or datetime.now(timezone.utc)
  if 'usage_meters'in usage:
   main,main_sha=usage['usage_meters']
   try:result['cursor_usage']=cursor_usage(main,checked);result['cursor_usage_cache_sha256']=main_sha
   except Exception:pass
   if 'codex_extras'in usage:
    extras,extras_sha=usage['codex_extras']
    try:result['gpt_usage']=gpt_usage(main,extras,checked);result['gpt_usage_cache_sha256']={'usage_meters':main_sha,'codex_extras':extras_sha}
    except Exception:pass
  for job in pending:job.cancel()
 finally:pool.shutdown(wait=False,cancel_futures=True)
 if 'tropical' not in result:
  from api.pa_brief_tropical import unavailable
  result['tropical']={'schema':'pa.brief.nhc-display.v1','authority':'existing-public-nhc-display-only-not-Core-receipt',**unavailable('nhc_display_deadline_exceeded')}
 result['read_at']=(explicit_now or datetime.now(timezone.utc)).isoformat()
 return result
