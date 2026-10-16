"""Pure Brief category coverage and dated order expectations. No source I/O.

Source readers retain ownership of identity, scope and provider permissions.
This module cannot turn historical mail or withheld events into current facts.
"""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


def _aware(raw):
    if not isinstance(raw, str):
        raise ValueError('aware source clock required')
    value = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    if value.utcoffset() is None:
        raise ValueError('aware source clock required')
    return value


def agenda_coverage(parts, *, expected_public_ids, queried_ids, query_start,
                    query_end, now, max_age_seconds=900):
    """Qualify public categories independently; private/milestone gaps persist.

    One part per exact bound calendar, from project_calendar. Empty complete
    full-event reads prove empty only for that calendar and interval.
    """
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError('aware current clock required')
    start, end = _aware(query_start), _aware(query_end)
    if not start < end or not 0 < max_age_seconds <= 900:
        raise ValueError('query window or freshness bound invalid')
    if not isinstance(expected_public_ids, dict) or not expected_public_ids:
        raise ValueError('exact calendar role bindings required')
    if any(not isinstance(k, str) or not k or k == 'primary' or
           v not in ('appointments', 'holidays', 'milestones')
           for k, v in expected_public_ids.items()):
        raise ValueError('invalid calendar bindings')
    if not isinstance(parts, list) or len(parts) > 12 or not isinstance(queried_ids, list):
        raise ValueError('bounded calendar parts required')
    result = {}
    for role in ('appointments', 'holidays', 'milestones'):
        expected = {k for k, v in expected_public_ids.items() if v == role}
        gaps = []
        if not expected:
            gaps.append('calendar_role_unbound')
        clocks, rows, withheld, withheld_presence = [], 0, 0, False
        for ident in sorted(expected):
            selected = [p for p in parts if isinstance(p, dict) and
                        isinstance(p.get('query'), dict) and
                        p['query'].get('calendar_ids') == [ident]]
            if ident not in queried_ids or len(selected) != 1:
                gaps.append('calendar_read_missing_or_duplicate')
                continue
            part = selected[0]
            try:
                query = part['query']
                clock = _aware(part['fetched_at'])
                if (part.get('category') != role or query.get('kind') != 'full_events'
                    or _aware(query['start']) != start or _aware(query['end']) != end
                    or part.get('collection_success') is not True
                    or part.get('provider_complete') is not True):
                    raise ValueError('scope')
                age = (now - clock).total_seconds()
                if age < 0 or age >= max_age_seconds:
                    gaps.append('calendar_read_stale_or_future')
                clocks.append(clock.astimezone(timezone.utc).isoformat())
                count = part.get('restricted_count')
                if count is not None and (type(count) is not int or count < 0):
                    raise ValueError('restricted count')
                withheld += count or 0
                withheld_presence |= part.get('restricted_presence') is True or bool(count)
                gaps.extend(g for g in part.get('gaps', [])
                            if g != 'restricted_details_omitted')
                public_rows = part.get('rows')
                if not isinstance(public_rows, list) or len(public_rows) > 200:
                    raise ValueError('rows')
                if any(not isinstance(r, dict) or r.get('calendar_id') != ident
                       or r.get('category') != role for r in public_rows):
                    raise ValueError('row scope')
                rows += len(public_rows)
            except (ValueError, TypeError, KeyError):
                gaps.append('calendar_packet_scope_or_clock_invalid')
        result[role] = {'public_read_complete': bool(expected) and not gaps,
                        'public_event_count': rows, 'withheld_count': withheld,
                        'withheld_details_present': withheld_presence,
                        'read_clocks': sorted(clocks), 'gaps': sorted(set(gaps)),
                        'owner_acceptance_proven': False,
                        'empty_scope': 'bound_calendars_and_query_interval_only'}
    return result


def project_order_expectation(row, *, now, timezone_name='America/Chicago'):
    """Preserve expectation as history; never manufacture carrier status."""
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError('aware current clock required')
    required = {'source_id', 'text', 'expected_date', 'provenance'}
    if not isinstance(row, dict) or not required <= set(row) or set(row) - required - {'source_issued_at'}:
        raise ValueError('selected expectation fields required')
    if any(not isinstance(v, str) or not v or len(v) > 1500 or
           any(ord(c) < 32 for c in v) for v in row.values()):
        raise ValueError('bounded expectation strings required')
    unknown_date = row['expected_date'].strip().casefold() in {'unknown', 'unqualified', 'not known', 'unavailable'}
    expected = None if unknown_date else date.fromisoformat(row['expected_date'])
    if expected is not None and expected.isoformat() != row['expected_date']:
        raise ValueError('canonical expected date required')
    today = now.astimezone(ZoneInfo(timezone_name)).date()
    relation = 'unknown' if expected is None else 'past' if expected < today else 'today' if expected == today else 'future'
    expected_day = expected.isoformat() if expected is not None else None
    clock = None
    if row.get('source_issued_at'):
        issued = _aware(row['source_issued_at'])
        if issued > now:
            raise ValueError('future issuance')
        clock = issued.astimezone(timezone.utc).isoformat()
    return {'kind': 'fact', 'source_id': 'history:' + row['source_id'],
            'text': (f"Historical expectation: {row['text']} Expected/referenced date "
                     f"{expected_day or 'unknown'} ({relation} relative to {today.isoformat()}, {timezone_name}). "
                     f"{row['provenance']} Current carrier status and owner receipt unknown."),
            'evidence_kind': 'historical_expectation', 'expected_date': expected_day,
            'date_relation': relation, 'source_issued_at': clock,
            'source_observed_at': None, 'carrier_status': 'unknown',
            'owner_receipt': 'unknown', 'current_delivery_verified': False}
