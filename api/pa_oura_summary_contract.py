"""Pure exact HAL wellness-summary contract; no source access or authority minting."""
from datetime import date, datetime
import math
import re

CONTRACT = 'hal-dashboard-oura-summary-v1'
METRICS = frozenset({'sleep_score','readiness_score','current_hr','total_sleep_duration',
                    'total_sleep','resilience_level','stress_level','sleep_night_ended'})
COVERAGE_KEYS = {'complete','collection_success','scope','cache_observed_at',
                 'metric_sample_clocks','gaps','summary_contract','cache_authorized','cache_mock'}


def valid_summary(coverage, rows):
    if (not isinstance(coverage,dict) or set(coverage)!=COVERAGE_KEYS
            or type(coverage['complete']) is not bool or coverage['collection_success'] is not True
            or coverage['scope']!='hal_passive_oura_cache' or coverage['summary_contract']!=CONTRACT
            or coverage['cache_authorized'] is not True or coverage['cache_mock'] is not False
            or coverage['metric_sample_clocks']!='unknown'
            or coverage['gaps'] != ([] if coverage['complete'] else ['cache_stale'])
            or not isinstance(rows,list) or not 1<=len(rows)<=len(METRICS)):
        return False
    stamp=coverage['cache_observed_at']
    try:
        clock=datetime.fromisoformat(stamp.replace('Z','+00:00'))
        if clock.tzinfo is None or clock.utcoffset() is None:return False
    except (AttributeError,TypeError,ValueError):return False
    seen=set()
    number=r'([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)'
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'kind','source_id','text'}
                or row['kind']!='fact' or not isinstance(row['source_id'],str)
                or not isinstance(row['text'],str)):return False
        key=row['source_id'].removeprefix('hal:oura:')
        if row['source_id']!='hal:oura:'+key or key not in METRICS or key in seen:return False
        seen.add(key)
        if key=='sleep_night_ended':
            match=re.fullmatch(r'Oura sleep night ended (\d{4}-\d{2}-\d{2}); cache observed '+re.escape(stamp)+r'\.',row['text'])
            if not match:return False
            try:date.fromisoformat(match[1])
            except ValueError:return False
        else:
            if key.endswith('_score'):
                prefix='Oura '+key.replace('_',' ')+': '
                suffix='; metric sample clock unknown; cache observed '+stamp+'.'
            elif key=='current_hr':
                prefix='Oura current HR sample: '
                suffix=' bpm; sample clock unknown; cache observed '+stamp+'.'
            else:prefix='Oura '+key+': ';suffix='; cache observed '+stamp+'.'
            match=re.fullmatch(re.escape(prefix)+number+re.escape(suffix),row['text'])
            if not match or not math.isfinite(float(match[1])):return False
    return True
