"""Bounded NHC active-cyclone projection; cache build is never an NHC clock."""
from datetime import datetime, timezone
import hashlib, json, math, re

NHC_URL = 'https://www.nhc.noaa.gov/CurrentStorms.json'
RETRIEVAL_TTL = 900
ADVISORY_TTL = 7 * 3600


def stamp(value):
    if not isinstance(value, str): raise ValueError('nhc_clock_missing')
    d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if d.tzinfo is None: raise ValueError('nhc_clock_unqualified')
    return d.astimezone(timezone.utc)


def label(value, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value)>limit or any(ord(c)<32 or c==';' for c in value):
        raise ValueError('nhc_label_unqualified')
    return value.strip()


def number(value, low, high):
    if isinstance(value, bool): raise ValueError('nhc_number_unqualified')
    n = float(value)
    if not math.isfinite(n) or not low<=n<=high: raise ValueError('nhc_number_unqualified')
    return n


def summary(clock, *, qualified=False, error='nhc_source_unavailable', count=None):
    return {'kind':'fact','source_id':'glass:tropical:summary','text':
        f'Glass tropical summary: status={"unknown" if count is None else "active" if count else "quiet"}; not_expected=None; outlook_days=None; scope=active_cyclones_only; count={count}; error={error}; clock={clock or "unknown"}; ttl={RETRIEVAL_TTL}; qualified={qualified}; HAL tropical display; source {NHC_URL}.'}


def unavailable(reason='nhc_source_unavailable'):
    # Only server-selected bounded reason codes, never provider exception text.
    reason = reason if re.fullmatch(r'[a-z_]{1,80}', str(reason)) else 'nhc_source_unavailable'
    return {'rows':[summary(None,error=reason)],'coverage':{'complete':False,'tropical_covered':False,'scope':'active_cyclones_only','reason':reason},'state':'unavailable'}


def project_nhc(raw, fetched, *, checked_at=None):
    if not isinstance(fetched,datetime) or fetched.tzinfo is None: raise ValueError('nhc_fetch_clock_unqualified')
    checked = checked_at or fetched
    if not isinstance(checked,datetime) or checked.tzinfo is None or fetched>checked: raise ValueError('nhc_fetch_clock_unqualified')
    active=raw.get('activeStorms') if isinstance(raw,dict) else None
    if not isinstance(active,list) or len(active)>40: raise ValueError('nhc_full_response_required')
    fresh = 0<=(checked-fetched).total_seconds()<=RETRIEVAL_TTL
    rows=[]; seen=set(); clocks={}; stale=[]
    categories={'TD':'Tropical depression','TS':'Tropical storm','HU':'Hurricane','SD':'Subtropical depression','SS':'Subtropical storm','STS':'Subtropical storm','PTC':'Potential tropical cyclone','EX':'Extratropical cyclone','LO':'Low'}
    for storm in active:
        if not isinstance(storm,dict): raise ValueError('nhc_storm_unqualified')
        ident=label(storm.get('id'),16)
        if not re.fullmatch(r'(?:al|ep|cp)\d{6}',ident,re.I) or ident.lower() in seen: raise ValueError('nhc_storm_identity_unqualified')
        seen.add(ident.lower()); name=label(storm.get('name')); code=label(storm.get('classification'),12)
        advisory=stamp(storm.get('lastUpdate'))
        if advisory>fetched: raise ValueError('nhc_future_advisory')
        clocks[ident]=advisory.isoformat(); old=(checked-advisory).total_seconds()>ADVISORY_TTL
        if old: stale.append(ident)
        wind=number(storm.get('intensity'),0,250); lat=number(storm.get('latitudeNumeric'),-90,90);lon=number(storm.get('longitudeNumeric'),-180,180)
        direction=number(storm.get('movementDir'),0,360); speed=number(storm.get('movementSpeed'),0,150)
        basin={'al':'Atlantic','ep':'Eastern Pacific','cp':'Central Pacific'}[ident[:2].lower()]
        category=categories.get(code,code)
        rows.append({'kind':'fact','source_id':'glass:tropical:active:'+ident,'text':f'Glass tropical active: {name}; {category}; {wind:g} kt; moving {direction:g} degrees at {speed:g} kt; {lat:g}, {lon:g}; basin {basin}; advisory {advisory.isoformat()}; advisory_state={"stale" if old else "current"}; HAL tropical display; source {NHC_URL}.'})
    complete=fresh and not stale
    rows.insert(0,summary(fetched.isoformat(),qualified=fresh,error='none' if fresh else 'nhc_retrieval_stale',count=len(active)))
    coverage={'complete':complete,'tropical_covered':complete,'scope':'active_cyclones_only','nhc_source_url':NHC_URL,'nhc_fetched_at':fetched.isoformat(),'advisory_clocks':clocks,'stale_advisories':stale,'formation_covered':False,'ttl_seconds':RETRIEVAL_TTL}
    return {'rows':rows,'coverage':coverage,'state':'verified' if complete else 'stale','revision':hashlib.sha256(json.dumps(raw,sort_keys=True,allow_nan=False).encode()).hexdigest()}


def project_cache(raw, checked):
    p=raw.get('payload') if isinstance(raw,dict) else None
    t=p.get('tropical') if isinstance(p,dict) else None
    if not isinstance(t,dict): return unavailable('nhc_not_in_cache')
    if not isinstance(p.get('partial',{}),dict): return unavailable('nhc_cache_source_error')
    if t.get('error') or (p.get('partial') or {}).get('tropical_error'): return unavailable('nhc_cache_source_error')
    # Existing older HAL snapshots omit these clocks. Do not certify them using updated/refresh.last_success.
    try:
        fetched=stamp(t.get('fetched_at'))
        active=t.get('active')
        if t.get('active_source')!='NHC CurrentStorms.json' or not isinstance(active,list): raise ValueError('nhc_cache_contract_unqualified')
        storms=[]
        for s in active:
            storms.append({'id':s.get('id'),'name':s.get('loc') or s.get('name'),'classification':s.get('cat'),'intensity':s.get('kt'),'latitudeNumeric':s.get('lat'),'longitudeNumeric':s.get('lon'),'movementDir':s.get('movementDir'),'movementSpeed':s.get('movementSpeed'),'lastUpdate':s.get('lastUpdate')})
        return project_nhc({'activeStorms':storms},fetched,checked_at=checked)
    except (ValueError,TypeError,AttributeError):return unavailable('nhc_cache_source_clock_or_schema_unqualified')


def read_nhc():
    from urllib.request import Request,build_opener
    from api.pa_public_source_reads import NoRedirect
    request=Request(NHC_URL,headers={'Accept':'application/json','User-Agent':'DailyBrief/2 source observation'})
    with build_opener(NoRedirect()).open(request,timeout=6) as response:
        if response.status!=200:raise ValueError('nhc_http_status_unqualified')
        data=response.read(1_000_001)
        if len(data)>1_000_000:raise ValueError('nhc_response_oversized')
        raw=json.loads(data)
    return raw,datetime.now(timezone.utc)


def current_display():
    """Reuse the existing fixed public reader; no Core, snapshot or source writes."""
    try:
        raw, fetched = read_nhc()
        value = project_nhc(raw, fetched)
    except Exception:
        value = unavailable('nhc_current_read_unavailable')
    return {'schema':'pa.brief.nhc-display.v1',
            'authority':'existing-public-nhc-display-only-not-Core-receipt', **value}
