"""Health-only passive normalized-history reader. No OAuth, collection or storage."""
from datetime import date, datetime, timedelta, timezone
import json
import math
import time
from urllib.request import build_opener
from urllib.parse import urlsplit

PATH = 'HAL_HA_Glass/fixtures/cache/biggy_health_history.json'
MAX_BYTES = 2 * 1024 * 1024
TTL = 3600
MAX_AGE = 86400
UNITS = {'current_hr': ('bpm', 1, 300), 'sleep_score': ('score / 100', 0, 100),
         'readiness_score': ('score / 100', 0, 100), 'total_sleep_duration': ('s', 0, 172800), 'stress_high': ('s', 0, 86400), 'recovery_high': ('s', 0, 86400)}


def clock(value):
    if not isinstance(value, str):
        raise ValueError('aware history clock required')
    at = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if at.tzinfo is None:
        raise ValueError('aware history clock required')
    return at.astimezone(timezone.utc)


def project_export(raw, now):
    """Admit only existing Oura history; output excludes unqualified extra fields."""
    if not isinstance(raw, dict) or raw.get('schema') != 'biggy.health-history-export.v1':
        raise ValueError('qualified history export required')
    observed = clock(raw.get('generated_at'))
    age = (now - observed).total_seconds()
    if not 0 <= age <= MAX_AGE:
        raise ValueError('history export clock rejected')
    source = raw.get('source')
    history = raw.get('history')
    if (not isinstance(source, dict) or source.get('id') != 'oura_history'
            or clock(source.get('observed_at')) != observed
            or source.get('state') not in ('available', 'empty', 'unavailable')
            or not isinstance(history, dict) or history.get('schema') != 'biggy.health-history.v1'
            or history.get('window_days') not in (7, 30, 90)
            or type(history.get('complete')) is not bool):
        raise ValueError('history source contract rejected')
    entries = history.get('series')
    gaps = history.get('gaps')
    if (not isinstance(entries, list) or len(entries) > 6 or not isinstance(gaps, list)
            or len(gaps) > 16 or any(not isinstance(gap, str) or len(gap) > 80
                                     or not gap.replace('_', '').isalnum() for gap in gaps)):
        raise ValueError('bounded history coverage required')
    if source['state'] in ('empty', 'unavailable') and entries:
        raise ValueError('unavailable source cannot supply history')
    if history['complete'] and (gaps or source['state'] == 'unavailable'):
        raise ValueError('conflicting history coverage')
    seen = set()
    output = []
    start = observed - timedelta(days=history['window_days'])
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('history series required')
        metric = entry.get('metric')
        if metric not in UNITS or metric in seen or entry.get('source_id') != 'oura_history':
            raise ValueError('single qualified metric stream required')
        seen.add(metric)
        unit, low, high = UNITS[metric]
        basis = 'measurement' if metric == 'current_hr' else 'source_day'
        points = entry.get('points')
        if (entry.get('unit') != unit or entry.get('time_basis') != basis
                or not isinstance(points, list) or not 1 <= len(points) <= 5000):
            raise ValueError('bounded qualified points required')
        coverage=entry.get('coverage_days',history['window_days'])
        if type(coverage) is not int or coverage not in (7,30,90) or coverage>history['window_days']:
            raise ValueError('qualified source coverage window required')
        point_start=observed-timedelta(days=coverage)
        clocks, projected = set(), []
        for point in points:
            if not isinstance(point, dict):
                raise ValueError('history point required')
            value = point.get('value')
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError('source numeric unit required')
            if basis == 'measurement':
                at = clock(point.get('measured_at'))
                if not point_start <= at <= observed:
                    raise ValueError('history measurement outside window')
                key = at.isoformat()
                projected_point = {'measured_at': key, 'value': value}
            else:
                day = date.fromisoformat(point.get('day'))
                if not start.date() <= day <= observed.date():
                    raise ValueError('history day outside window')
                key = day.isoformat()
                projected_point = {'day': key, 'value': value}
            if key in clocks:
                raise ValueError('duplicate history time rejected')
            clocks.add(key)
            projected.append(projected_point)
        output.append({'metric': metric, 'source_id': 'oura_history', 'unit': unit,
                       'time_basis': basis, 'points': projected, 'coverage_days': coverage})
    state = source['state']
    if state == 'available' and not output:
        raise ValueError('available history requires supplied series')
    reason = ('history_source_unavailable' if state == 'unavailable' else
              'history_source_empty' if state == 'empty' else
              'history_coverage_incomplete' if not history['complete'] else None)
    if state=='available' and 'heart_rate_window_limited_to_7_days' in gaps:
        reason='heart_rate_history_limited_to_7_days'
    if state == 'available' and age > TTL:
        state, reason = 'stale', 'history_export_stale'
    return {'source': {'id': 'oura_history', 'label': 'Oura history', 'state': state,
                      'observed_at': observed.isoformat(), 'last_sync_at': observed.isoformat(),
                      'age_seconds': int(age), 'stale_after_seconds': TTL, 'reason': reason},
            'history': {'schema': 'biggy.health-history.v1', 'series': output,
                        'window_days': history['window_days'], 'complete': history['complete'],
                        'gaps': list(gaps)}}


def fetch_export(deadline):
    """Separate 2MiB history budget; never relax the existing scalar cache budget."""
    from api.pa_brief_hal_display import NoRedirect
    from api.pa_hal_dashboard_brief import _hal_feed_path
    url = _hal_feed_path(PATH)
    parsed = urlsplit(url)
    if (parsed.scheme != 'http' or parsed.hostname != '192.168.0.13' or parsed.port != 8088
            or parsed.path != '/' + PATH or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise ValueError('existing fixed HAL history transport required')
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError('history deadline')
    with build_opener(NoRedirect()).open(url, timeout=min(1.2, remaining)) as response:
        if response.status != 200:
            raise ValueError('history export unavailable')
        chunks, size = [], 0
        while True:
            if time.monotonic() >= deadline:
                raise ValueError('history deadline')
            chunk = response.read1(min(8192, MAX_BYTES + 1 - size))
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError('history export exceeds bound')
            chunks.append(chunk)
    return json.loads(b''.join(chunks))


def attach_history(display, *, now, reader=None):
    """Keep current Oura scalar results intact if history is absent/rejected."""
    result = {**display, 'sources': list(display['sources'])}
    try:
        export = (reader or fetch_export)(time.monotonic() + 1.5)
        projected = project_export(export, now)
        result['sources'].append(projected['source'])
        result['history'] = projected['history']
    except Exception:
        result['sources'].append({'id': 'oura_history', 'label': 'Oura history',
                                  'state': 'unavailable', 'observed_at': None,
                                  'last_sync_at': None, 'age_seconds': None,
                                  'stale_after_seconds': TTL, 'reason': 'history_export_unavailable'})
    return result
