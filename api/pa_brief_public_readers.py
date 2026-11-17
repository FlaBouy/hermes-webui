"""Lazy existing public clients, invoked only after retained daily_brief grant.

No constructor reads provider/config/credentials. Root's durable source reservation
owns cross-process at-most-once execution; this factory additionally prevents a
second invocation of a callback in one attempt. Unknown failures never retry.
"""
import asyncio
import copy
from datetime import datetime,timezone
import hashlib
import json
import re
from urllib.parse import urlsplit
try:
    from .pa_brief_public_sections import weather_station,nws_forecast,nws_point_alerts,auburn_schedule,news_items,silver_spot
except ImportError:
    from pa_brief_public_sections import weather_station,nws_forecast,nws_point_alerts,auburn_schedule,news_items,silver_spot

PUBLIC_NAMES={'weather','weather_alerts','football','news','silver'}
POINT='https://api.weather.gov/points/30.2461,-85.6477'


def _nws_json(url, *, opener=None):
    # Same public JSON pattern/NoRedirect as existing read_json. Restrict the
    # existing points->grid forecast flow, cap bytes, and never follow redirects.
    if url!=POINT and (not isinstance(url,str) or not re.fullmatch(r'https://api\.weather\.gov/gridpoints/[A-Z]{3}/-?\d+,-?\d+/forecast',url)):
        raise ValueError('fixed NWS source URL required')
    from urllib.request import Request,build_opener
    if opener is None:
        from api.pa_public_source_reads import NoRedirect
        opener=build_opener(NoRedirect())
    request=Request(url,headers={'Accept':'application/geo+json,application/json','User-Agent':'DailyBrief/2 source observation'})
    with opener.open(request,timeout=6) as response:
        if response.status!=200:raise ValueError('NWS HTTP status rejected')
        raw=response.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError('NWS response oversized')
        value=json.loads(raw)
        if not isinstance(value,dict):raise ValueError('NWS source object required')
        return value


def existing_clients():
    """Server-owned existing functions only, imported after retained permission."""
    from api.pa_public_source_reads import read_json,WEATHER_CACHE,POINT_ALERTS,AUBURN_SCHEDULE
    from .pa_brief_news_feed import read_news_feed
    from .pa_brief_tropical import read_nhc
    def forecast():
        point=_nws_json(POINT)
        properties=point.get('properties')
        url=properties.get('forecast') if isinstance(properties,dict) else None
        if not isinstance(url,str) or not re.fullmatch(r'https://api\.weather\.gov/gridpoints/[A-Z]{3}/-?\d+,-?\d+/forecast',url):
            raise ValueError('existing NWS forecast URL not qualified')
        raw=_nws_json(url)
        return {'raw':raw,'source_url':url},datetime.now(timezone.utc)
    return {'station':lambda:read_json(WEATHER_CACHE),
            'forecast':forecast,'tropical':read_nhc,'weather_alerts':lambda:read_json(POINT_ALERTS),
            'football':lambda:read_json(AUBURN_SCHEDULE),'news':read_news_feed}
    # Optional Firecrawl stays unbound; fixed official RSS requires no keys.
    # No true-spot getter exists to substitute.


def _binding(request,profile,session_id):
    if not isinstance(request,dict) or request.get('namespace')!='daily_brief' or request.get('operation')!='current_refresh' or request.get('profile')!=profile or profile!='biggy' or request.get('session_id')!=session_id or request.get('timezone')!='America/Chicago' or not request.get('request_id') or request.get('refresh_id')!=request.get('request_id') or not request.get('operation_id'):
        raise ValueError('exact retained daily_brief scope required')
    from .core_brief_source import SOURCE_CONTRACTS, LEGACY_SOURCE_CONTRACTS, ACCEPTED_SOURCE_CONTRACTS
    if request.get('source_contracts') not in ACCEPTED_SOURCE_CONTRACTS:
        raise ValueError('exact server recipes required')


def build_public_readers(request, *, profile, session_id, verify_disposition, clients_factory=existing_clients):
    """Returns async reader functions; neither factory nor provider called yet."""
    admitted=copy.deepcopy(request)
    _binding(admitted,profile,session_id)
    if not callable(verify_disposition) or verify_disposition(copy.deepcopy(admitted)) is not True:
        raise ValueError('retained SOURCE_REQUESTED unverified')
    if not callable(clients_factory):raise ValueError('server clients factory required')
    clients=None; attempted=set(); factory_attempted=False
    def allowed():
        _binding(admitted,profile,session_id)
        if verify_disposition(copy.deepcopy(admitted)) is not True:
            raise ValueError('retained source grant lost')
    def get_clients():
        nonlocal clients,factory_attempted
        if clients is None:
            if factory_attempted:raise ValueError("client construction uncertain; no retry")
            factory_attempted=True
            allowed()  # BEFORE imports/client construction, not only request entry.
            clients=clients_factory()
            if not isinstance(clients,dict):raise ValueError('server callbacks required')
        return clients
    async def call(name):
        allowed()  # BEFORE every provider, including previously constructed clients.
        fn=get_clients().get(name)
        if not callable(fn):raise ValueError('existing_'+name+'_source_contract_unavailable')
        result=await asyncio.to_thread(fn)
        if not isinstance(result,tuple) or len(result)!=2:raise ValueError('raw response/fetch clock required')
        return result
    async def project(name):
        allowed()
        if name in attempted:return {'state':'unavailable','reason':'source_refresh_unavailable','coverage':{'complete':False,'reason':'attempt_already_reserved_no_retry'}}
        attempted.add(name)  # Reserve before source calls; failure remains consumed.
        if name=='weather':
            parts={}; gaps=[]
            for component in ('station','forecast'):
                try:
                    raw,fetched=await call(component)
                    if component=='station':parts[component]=weather_station(raw,fetched)
                    else:
                        if not isinstance(raw,dict) or set(raw)!={'raw','source_url'}:raise ValueError('raw forecast envelope required')
                        parts[component]=nws_forecast(raw['raw'],fetched,url=raw['source_url'])
                except Exception:gaps.append(component+'_source_unavailable')
            from .pa_brief_tropical import project_nhc, unavailable
            try:
                raw,fetched=await call('tropical')
                tropical=project_nhc(raw,fetched)
            except Exception:
                tropical=unavailable()
            if not tropical['coverage']['complete']:gaps.append('tropical_source_unqualified')
            if not parts and tropical['state']=='unavailable':return {'state':'unavailable','reason':'source_refresh_unavailable','coverage':{'complete':False,'gaps':gaps}}
            clocks={component:part['observed_at'].isoformat() for component,part in parts.items()}
            digest=hashlib.sha256(json.dumps({**{key:part['revision'] for key,part in parts.items()},'tropical':tropical.get('revision',tropical['coverage'])},sort_keys=True).encode()).hexdigest()
            return {'state':'stale' if any(part['state']=='stale' for part in parts.values()) else 'verified',
                    'observation_kind':'source','observed_at':(parts.get('station') or parts.get('forecast') or {'observed_at':fetched})['observed_at'],
                    'revision':digest,'coverage':{'complete':not gaps,'collection_success':True,'component_source_clocks':clocks,'component_states':{key:part['state'] for key,part in parts.items()},'gaps':gaps,'tropical':tropical['coverage'],'tropical_covered':tropical['coverage']['complete'],'alerts_separate':True},
                    'rows':[row for part in parts.values() for row in part['rows'] if not row['source_id'].startswith('glass:tropical:')]+tropical['rows']}
        try:
            raw,fetched=await call(name)
            return {'weather_alerts':nws_point_alerts,'football':auburn_schedule,'news':news_items,'silver':silver_spot}[name](raw,fetched)
        except Exception:
            reason={'news':'public_news_feed_read_or_publication_clock_unqualified','silver':'true_spot_instrument_unit_original_quote_clock_unqualified'}.get(name,'public_source_read_or_schema_failed')
            return {'state':'unavailable','reason':reason,'coverage':{'complete':False,'reason':reason}}
    return {name:(lambda name=name:project(name)) for name in sorted(PUBLIC_NAMES)}


def public_source_specs(request, *, profile, session_id, verify_disposition, clients_factory=existing_clients):
    """Root adapter_factory closure calls this only inside read_current_brief."""
    readers=build_public_readers(request,profile=profile,session_id=session_id,
        verify_disposition=verify_disposition,clients_factory=clients_factory)
    from api.pa_daily_brief import SourceSpec
    # Weather validates temperature age=900 and forecast issue age=21600 within
    # each component. Do not accidentally age the forecast as station temperature.
    ages={'weather':21600,'weather_alerts':900,'football':900,'news':86400,'silver':900}
    return tuple(SourceSpec(name,'weather' if name.startswith('weather') else 'owner_feeds',reader,ages[name])
                 for name,reader in readers.items())
