"""Supplied qualified weather cache only. No filesystem, network or refresh."""
from datetime import datetime
import hashlib
import json
import math
from .pa_passive_composition import cached_adapter

# Owner-selected component-observation policy. Polling/envelope age is separate.
OBSERVATION_MAX_AGE_SECONDS = 900

def weather_observation(profile, envelope, *, station, qualified):
    if profile != 'biggy' or qualified is not True or station != 'KFLLYNNH60':
        raise ValueError('exact reviewed weather authority required')
    if not isinstance(envelope,dict) or envelope.get('schema') != 'glass_weather_v1':
        raise ValueError('weather schema required')
    if envelope.get('mock') is not False or envelope.get('demo',False) is not False or envelope.get('state') != 'ok' or envelope.get('source') != 'wu+nhc':
        raise ValueError('live qualified cache required')
    payload=envelope.get('payload'); current=payload.get('current') if isinstance(payload,dict) else None
    if not isinstance(current,dict): raise ValueError('current observation required')
    value=current.get('observed_at')
    try:
        observed=datetime.fromisoformat(value.replace('Z','+00:00'))
        built=datetime.fromisoformat(envelope['updated'].replace('Z','+00:00'))
        if observed.tzinfo is None or built.tzinfo is None or observed > built: raise ValueError()
    except (TypeError,ValueError,AttributeError,KeyError):
        raise ValueError('aware component observation and build times required') from None
    temperature=current.get('temp_f')
    if isinstance(temperature,bool) or not isinstance(temperature,(int,float)) or not math.isfinite(temperature) or not -100 <= temperature <= 150:
        raise ValueError('qualified Fahrenheit temperature required')
    evidence={'station':station,'observed_at':value,'temp_f':temperature}
    revision=hashlib.sha256(json.dumps(evidence,sort_keys=True,allow_nan=False).encode()).hexdigest()
    return {'observation_kind':'source','source_observed_at':value,'collector_built_at':envelope['updated'],
        'revision':revision,'complete':False,'collection_success':True,
        'rows':[{'kind':'fact','source_id':station,'text':f'Weather station {station}: {temperature:g}°F; observed {value}. Alert coverage and forecast issue age are unknown.'}],
        'gaps':['alert_retrieval_status_unknown','forecast_issue_time_unknown','condition_phrase_is_forecast_not_observation']}

def weather_adapter(profile,envelope,*,station,qualified,max_age_seconds=OBSERVATION_MAX_AGE_SECONDS):
    if isinstance(max_age_seconds,bool) or not isinstance(max_age_seconds,(int,float)) or not math.isfinite(max_age_seconds) or max_age_seconds <= 0:
        raise ValueError('explicit reviewed age threshold required')
    return cached_adapter(profile,'weather','weather-component-observation:v1',weather_observation(profile,envelope,station=station,qualified=qualified),max_age_seconds)
