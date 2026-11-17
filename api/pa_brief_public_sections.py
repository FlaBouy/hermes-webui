"""Pure projection of existing governed public-source receipts. No I/O or authority.

The caller must first validate its retained Core source disposition. These helpers
accept source response bytes as decoded objects; they never fetch or infer values.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import hashlib
import json
import math

ZONE = ZoneInfo('America/Chicago')


def stamp(value):
    if not isinstance(value, str):
        raise ValueError('source clock required')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('aware source clock required')
    return parsed.astimezone(timezone.utc)


def text(value, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('bounded source text required')
    return value


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('finite source number required')
    return value


def source_url(value):
    text(value)
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('public source URL required')
    return value


def envelope(raw, fetched, observed, rows, coverage, *, max_age):
    if not isinstance(fetched, datetime) or fetched.tzinfo is None:
        raise ValueError('aware fetch clock required')
    fetched = fetched.astimezone(timezone.utc)
    if observed > fetched:
        raise ValueError('future source clock rejected')
    if type(max_age) is not int or max_age <= 0:
        raise ValueError('freshness bound required')
    stale = (fetched-observed).total_seconds() > max_age
    return {'state': 'stale' if stale else 'verified', 'observation_kind': 'source',
            'observed_at': observed, 'revision': hashlib.sha256(json.dumps(raw, sort_keys=True, allow_nan=False).encode()).hexdigest(),
            'coverage': dict(coverage, collection_success=True, fetched_at=fetched.isoformat(), source_stale=stale), 'rows': rows}


def weather_station(raw, fetched):
    if not isinstance(raw, dict) or raw.get('schema') != 'glass_weather_v1' or raw.get('state') != 'ok' or raw.get('mock') is not False or raw.get('demo', False) is not False:
        raise ValueError('real station cache required')
    payload = raw.get('payload')
    if not isinstance(payload, dict) or payload.get('demo', False) is not False:
        raise ValueError('real weather payload required')
    current = payload.get('current')
    if not isinstance(current, dict) or current.get('station_id') != 'KFLLYNNH60':
        raise ValueError('station binding required')
    # HAL glass uses temp, qualified component packets use temp_f; conflicts fail.
    keys = [k for k in ('temp', 'temp_f') if k in current]
    if not keys:
        raise ValueError('Fahrenheit station temperature absent')
    temp = number(current[keys[0]], -100, 150)
    if any(number(current[k], -100, 150) != temp for k in keys):
        raise ValueError('conflicting station units rejected')
    observed = stamp(current.get('observed_at')); built = stamp(raw.get('updated'))
    if not observed <= built <= fetched:
        raise ValueError('station/build/fetch clocks inconsistent')
    rows = [{'kind': 'fact', 'source_id': 'station:KFLLYNNH60',
             'text': f'KFLLYNNH60 station temperature {temp:g} F; observed {observed.astimezone(ZONE).isoformat()}. Cache build {built.isoformat()}; read {fetched.isoformat()}. Forecast and alert coverage are separate sources.'}]
    forecast_days = payload.get('forecast')
    glass_forecast = 0
    if isinstance(forecast_days, list):
        for index, day_row in enumerate(forecast_days[:5]):
            if not isinstance(day_row, dict):
                continue
            label = text(day_row.get('day'), 40)
            hi = number(day_row.get('hi'), -100, 150)
            lo = number(day_row.get('lo'), -100, 150)
            pop = number(day_row.get('pop'), 0, 100)
            short = text(day_row.get('short'), 120)
            rows.append({'kind': 'fact', 'source_id': f'glass:forecast:{index}',
                         'text': f'Glass daily forecast {label}: hi {hi:g} F, lo {lo:g} F, {pop:g}% precip, {short}; HAL glass_weather_v1 cache build {built.isoformat()}.'})
            glass_forecast += 1
    from .pa_brief_tropical import project_cache
    tropical = project_cache(raw, fetched)
    rows.extend(tropical['rows'])
    coverage = {'tropical_covered': tropical['coverage']['tropical_covered'], 'tropical': tropical['coverage'], 'complete': glass_forecast >= 1 and tropical['coverage']['complete'], 'scope': 'station_and_glass_daily_forecast' if glass_forecast else 'station_temperature_only',
                'forecast_covered': glass_forecast >= 1, 'glass_forecast_days': glass_forecast, 'alerts_covered': False}
    return envelope(raw, fetched, observed, rows, coverage, max_age=900)


def nws_forecast(raw, fetched, *, url):
    source_url(url)
    if urlsplit(url).hostname != 'api.weather.gov':
        raise ValueError('existing NWS source required')
    properties = raw.get('properties') if isinstance(raw, dict) else None
    if not isinstance(properties, dict):
        raise ValueError('NWS forecast properties required')
    issued = stamp(properties.get('updateTime') or properties.get('updated'))
    periods = properties.get('periods')
    if not isinstance(periods, list) or not 1 <= len(periods) <= 30:
        raise ValueError('bounded forecast periods required')
    rows=[]; seen=set()
    for period in periods:
        if not isinstance(period, dict): raise ValueError('forecast period object required')
        ident=period.get('number')
        if type(ident) is not int or ident in seen: raise ValueError('unique forecast period required')
        seen.add(ident)
        start=stamp(period.get('startTime')); end=stamp(period.get('endTime'))
        if end <= start: raise ValueError('forecast period bounds required')
        if period.get('temperatureUnit') != 'F': raise ValueError('forecast Fahrenheit unit required')
        temperature=number(period.get('temperature'), -100, 150)
        summary=text(period.get('shortForecast'), 500)
        if end <= fetched: continue
        rows.append({'kind':'fact','source_id':f'{url}#period-{ident}', 'text':f'{text(period.get("name"),100)}: {temperature:g} F, {summary}; forecast period {start.astimezone(ZONE).isoformat()}–{end.astimezone(ZONE).isoformat()}; issued {issued.isoformat()}. Source {url}.'})
    if not rows: raise ValueError('no current forecast periods')
    return envelope(raw,fetched,issued,rows,{'complete':True,'scope':'forecast_periods_only','forecast_issue_time_qualified':True,'alerts_covered':False},max_age=21600)


def auburn_schedule(raw, fetched):
    events=raw.get('events') if isinstance(raw,dict) else None
    if not isinstance(events,list) or len(events)>100: raise ValueError('bounded schedule required')
    rows=[]; seen=set()
    today=fetched.astimezone(ZONE).date()
    recent_cutoff=today - timedelta(days=21)
    for event in events:
        if not isinstance(event,dict): raise ValueError('schedule event required')
        ident=text(event.get('id'),100)
        if ident in seen: raise ValueError('duplicate game identity')
        seen.add(ident)
        comps=event.get('competitions')
        if not isinstance(comps,list) or len(comps)!=1 or not isinstance(comps[0],dict): raise ValueError('one competition required')
        competition=comps[0]; competitors=competition.get('competitors')
        if not isinstance(competitors,list) or not any(isinstance(c,dict) and isinstance(c.get('team'),dict) and c['team'].get('id')=='2' for c in competitors): raise ValueError('Auburn team binding required')
        when=stamp(event.get('date')); local=when.astimezone(ZONE)
        day=local.date() if competition.get('timeValid') is True else when.date()
        status=(competition.get('status') or {}).get('type') or {}
        status_name=text(status.get('name'),64) if isinstance(status,dict) else ''
        kickoff=local.strftime('%I:%M %p %Z').lstrip('0') if competition.get('timeValid') is True else 'TBD (time unconfirmed)'
        name=text(event.get('name'),300)
        if status_name == 'STATUS_FINAL' and recent_cutoff <= day < today:
            auburn_score=None; opp_score=None
            for comp in competitors:
                if not isinstance(comp,dict): continue
                score=comp.get('score')
                display=score.get('displayValue') if isinstance(score,dict) else None
                if comp.get('team',{}).get('id')=='2':
                    auburn_score=display
                else:
                    opp_score=display
            outcome='score unqualified'
            if auburn_score and opp_score:
                try:
                    outcome='W' if int(auburn_score)>int(opp_score) else 'L' if int(auburn_score)<int(opp_score) else 'T'
                except ValueError:
                    outcome='score unqualified'
            rows.append({'kind':'fact','source_id':'espn:auburn:final:'+ident,
                         'text':f'RESULT {name}: {day.isoformat()}; final Auburn {auburn_score or "?"} – opponent {opp_score or "?"} ({outcome}); status {status_name}. Direct ESPN schedule read {fetched.isoformat()}.'})
            continue
        if day < today:
            continue
        rows.append({'kind':'fact','source_id':'espn:auburn:'+ident,'text':f'UPCOMING {name}: {day.isoformat()}; kickoff {kickoff} America/Chicago. Direct ESPN schedule read {fetched.isoformat()}; schedule-change time unqualified.'})
    if not rows:
        raise ValueError('no qualified Auburn schedule rows')
    return envelope(raw,fetched,fetched,rows,{'complete':True,'scope':'recent_results_and_upcoming','underlying_schedule_change_time_qualified':False},max_age=900)


def news_items(raw, fetched):
    if not isinstance(raw,dict) or type(raw.get('complete')) is not bool:
        raise ValueError('qualified news coverage required')
    items=raw.get('items')
    if not isinstance(items,list) or not 1<=len(items)<=20: raise ValueError('bounded news items required')
    rows=[]; seen=set(); clocks=[]
    for item in items:
        if not isinstance(item,dict): raise ValueError('news item required')
        url=source_url(item.get('url'))
        if url in seen: raise ValueError('duplicate news URL')
        seen.add(url); published=stamp(item.get('published_at'))
        if published>fetched: raise ValueError('future news timestamp')
        clocks.append(published)
        rows.append({'kind':'fact','source_id':url,'text':f'{text(item.get("title"),500)} — {text(item.get("publisher"),150)}; published {published.astimezone(ZONE).isoformat()}; source {url}. Retrieved {fetched.isoformat()}.'})
    coverage={'complete':raw['complete'],'scope':'returned_news_items_only','all_news_covered':False}
    if 'source_feed_url' in raw:coverage['source_feed_url']=source_url(raw['source_feed_url'])
    if 'publisher' in raw:
        coverage['publisher']=text(raw['publisher'],150)
        if any(item['publisher']!=raw['publisher'] for item in items):raise ValueError('feed publisher binding drift')
    for key in ('rejected_items','older_items_omitted','source_items','qualified_items','selected_headlines','headline_limit','omitted_headlines'):
        if key in raw:
            if type(raw[key]) is not int or not 0<=raw[key]<=100:raise ValueError('bounded headline coverage count required')
            coverage[key]=raw[key]
    if 'selected_headlines' in coverage and coverage['selected_headlines']!=len(items):raise ValueError('selected headline count drift')
    return envelope(raw,fetched,min(clocks),rows,coverage,max_age=86400)


def silver_spot(raw, fetched):
    if not isinstance(raw,dict) or raw.get('instrument')!='XAG/USD' or raw.get('quote_kind')!='spot' or raw.get('currency')!='USD' or raw.get('unit')!='troy_ounce':
        raise ValueError('true XAG/USD USD per troy-ounce spot required; futures/proxy rejected')
    url=source_url(raw.get('source_url')); quoted=stamp(raw.get('quoted_at'))
    price=number(raw.get('price'),0.000001,1_000_000)
    rows=[{'kind':'fact','source_id':url,'text':f'Silver spot XAG/USD: {price:g} USD per troy ounce; quoted {quoted.astimezone(ZONE).isoformat()}; source {url}; read {fetched.isoformat()}.'}]
    return envelope(raw,fetched,quoted,rows,{'complete':True,'instrument':'XAG/USD','unit':'USD/troy_ounce','quote_kind':'spot'},max_age=900)


def nws_point_alerts(raw, fetched):
    """Full successful existing fixed-point response, never statewide all-clear."""
    if not isinstance(raw,dict) or raw.get('type')!='FeatureCollection' or not isinstance(raw.get('features'),list) or len(raw['features'])>100:
        raise ValueError('bounded full NWS point response required')
    rows=[];seen=set()
    for feature in raw['features']:
        if not isinstance(feature,dict) or not isinstance(feature.get('properties'),dict): raise ValueError('alert properties required')
        properties=feature['properties'];ident=source_url(feature.get('id') or properties.get('id'))
        if ident in seen: raise ValueError('duplicate alert ID')
        seen.add(ident);sent=stamp(properties.get('sent'));expires=stamp(properties.get('expires'))
        if sent>fetched or expires<=sent or properties.get('status')!='Actual': raise ValueError('actual alert clocks required')
        event=text(properties.get('event'),200)
        rows.append({'kind':'fact','source_id':ident,'text':f'NWS point alert: {event}; sent {sent.astimezone(ZONE).isoformat()}; expires {expires.astimezone(ZONE).isoformat()}; retrieved {fetched.isoformat()}. Source {ident}.'})
    if not rows:
        rows=[{'kind':'fact','source_id':'nws-point:30.2461,-85.6477','text':f'No active NWS alerts returned for point 30.2461,-85.6477 at {fetched.isoformat()}; full successful response, not statewide coverage.'}]
    return envelope(raw,fetched,fetched,rows,{'complete':True,'scope':'configured_point_only','count':len(raw['features'])},max_age=900)
