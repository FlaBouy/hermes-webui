"""Read-only Health display. Reuses HAL's existing Oura cache; no collection/storage."""
from datetime import date, datetime, timezone, timedelta
import math
import time

SCHEMA = 'biggy.health-display.v1'
SOURCE = 'hal_oura_summary'


def clock(value):
    if not isinstance(value, str):
        raise ValueError('aware clock required')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('aware clock required')
    return result.astimezone(timezone.utc)


def finite(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def observation(metric, value, unit, observed_at, state, *, measured_at=None, source=SOURCE):
    return {'metric': metric, 'source_id': source, 'value': value, 'unit': unit,
            'measured_at': measured_at, 'observed_at': observed_at,
            'derivation': 'source', 'state': state}


def blood_pressure_observation(systolic, diastolic, measured_at, observed_at, *, source):
    """Future adapter boundary: one atomic paired source measurement, never a join."""
    if (not finite(systolic, 1, 500) or not finite(diastolic, 1, 500)
            or clock(measured_at) > clock(observed_at) or not isinstance(source, str) or not source):
        raise ValueError('paired source BP with valid clocks required')
    return observation('blood_pressure', {'systolic': systolic, 'diastolic': diastolic},
                       'mmHg', observed_at, 'available', measured_at=measured_at, source=source)


def empty(now, reason='cache_unavailable'):
    return {'schema': SCHEMA, 'generated_at': now.isoformat(), 'observations': [],
            'sources': [{'id': SOURCE, 'label': 'Oura · existing HAL cache', 'state': 'unavailable',
                         'observed_at': None, 'last_sync_at': None, 'age_seconds': None,
                         'stale_after_seconds': None, 'reason': reason},
                        {'id': 'health_connect', 'label': 'Health Connect', 'state': 'not_exposed',
                         'observed_at': None, 'last_sync_at': None, 'age_seconds': None,
                         'stale_after_seconds': None, 'reason': 'dashboard_adapter_not_exposed'}],
            'blood_pressure_trend': [],
            'gaps': ['blood_pressure_adapter_not_exposed', 'hrv_not_in_existing_summary']}


EXTRA_OURA = {
    'sleep_lowest_hr': ('bpm', 1, 300, {'sleep.lowest_heart_rate'}),
    'sleep_average_hrv': ('ms', 0, 1000, {'sleep.average_hrv'}),
    'sleep_average_breath': ('breaths/min', 1, 100, {'sleep.average_breath'}),
    'temperature_deviation': ('°C', -100, 100, {'daily_readiness.temperature_deviation', 'sleep.readiness.temperature_deviation'}),
}


def append_health_details(result, data, observed, state):
    """Optional same-cache additions. One malformed field cannot hide other metrics."""
    details = data.get('health_details')
    if not isinstance(details, dict):
        return
    for metric, (unit, low, high, fields) in EXTRA_OURA.items():
        item = details.get(metric)
        try:
            if not isinstance(item, dict) or set(item) != {'value', 'unit', 'source_field', 'source_day', 'period_end_at'}:
                continue
            if item['unit'] != unit or item['source_field'] not in fields or not finite(item['value'], low, high):
                continue
            day = item['source_day']
            if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
                continue
            if date.fromisoformat(day) > clock(observed).date() + timedelta(days=1):
                continue
            ended = item['period_end_at']
            if ended is not None and (not isinstance(ended, str) or clock(ended) > clock(observed)):
                continue
            row = observation(metric, item['value'], unit, observed, state)
            row.update(source_day=day, period_end_at=ended, source_field=item['source_field'])
            result['observations'].append(row)
            if metric == 'sleep_average_hrv':
                result['gaps'] = [gap for gap in result.get('gaps', []) if gap != 'hrv_not_in_existing_summary']
        except (ValueError, TypeError, KeyError, OverflowError):
            continue


def project_oura(raw, now):
    """Use the Brief's source qualification; retain source values, not rendered prose."""
    from api.pa_brief_hal_sections import project_hal_oura
    from api.pa_oura_summary_contract import valid_summary
    from api.pa_brief_hal_display import number
    admitted = project_hal_oura(raw, fetched_at=now)
    if not valid_summary(admitted['coverage'], admitted['rows']):
        raise ValueError('existing Oura summary rejected')
    observed = admitted['coverage']['cache_observed_at']
    age = (now - clock(observed)).total_seconds()
    ttl = number(raw.get('stale_after_s'), 1, 300)
    if age < 0:
        raise ValueError('future cache rejected')
    state = 'stale' if not admitted['coverage']['complete'] or age > ttl else 'available'
    result = empty(now)
    result['sources'][0].update(state=state, observed_at=observed, last_sync_at=observed,
                                age_seconds=int(age), stale_after_seconds=ttl, reason=None)
    data = raw['payload']['data']
    for key, unit, low, high in [('current_hr', 'bpm', 1, 300), ('sleep_score', 'score / 100', 0, 100),
                                 ('readiness_score', 'score / 100', 0, 100),
                                 ('total_sleep_duration', 's', 0, 172800)]:
        value = data.get(key)
        if finite(value, low, high):
            result['observations'].append(observation(key, value, unit, observed, state))
    # Same existing cache aliases, source-literal enum only; no new Oura request.
    resilience = data.get('resilience_level')
    if resilience in ('limited', 'adequate', 'solid', 'strong', 'exceptional'):
        result['observations'].append(observation('resilience_level', resilience, None, observed, state))
    append_health_details(result, data, observed, state)
    if not result['observations']:
        result['sources'][0].update(state='empty', reason='summary_fields_missing')
    return result


def read_display(now=None):
    from api.pa_brief_hal_display import fetch_cache
    explicit_now = now
    now = now or datetime.now(timezone.utc)
    try:
        raw, _ = fetch_cache('oura', time.monotonic() + 2.5)
        result = project_oura(raw, explicit_now or datetime.now(timezone.utc))
    except Exception:
        # No readings, source IDs, raw payload or exception bodies in logs/reports.
        result = empty(now)
    from api.biggy_health_history import attach_history
    checked = explicit_now or datetime.now(timezone.utc)
    result['generated_at'] = checked.isoformat()
    return attach_history(result, now=checked)


def handle(handler, parsed, *, responder=None, reader=None, profile=None):
    """Existing authenticated GET router only. No writes, OAuth or device actions."""
    if parsed.path != '/api/biggy/health/display':
        return False
    if responder is None:
        from api.helpers import j
        responder = j
    if profile is None:
        from api.profiles import get_active_profile_name
        profile = get_active_profile_name()
    headers = {'Cache-Control': 'no-store', 'Pragma': 'no-cache'}
    if profile != 'biggy':
        return responder(handler, {'error': 'Health is available in the Biggy profile'}, status=403,
                         extra_headers=headers)
    if parsed.query:
        return responder(handler, {'error': 'Health display query overrides rejected'}, status=400,
                         extra_headers=headers)
    from api.phone_health import attach_phone_history
    display = attach_phone_history(handler, (reader or read_display)())
    return responder(handler, display, extra_headers=headers)
