"""Pure supplied MIME -> announced community events. No I/O or acceptance."""
import base64
import hashlib
import html
import json
import re
from datetime import datetime, date, time, timezone
from zoneinfo import ZoneInfo


def instant(value):
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.utcoffset() is None:
        raise ValueError('aware timestamp required')
    return stamp.astimezone(timezone.utc)


def text(value, limit=240):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError('invalid selected text')
    return value.strip()


def mime_texts(payload, *, max_bytes=100000):
    """Keep both alternatives. Attachments/scripts/links are never followed."""
    plain, markup = [], []
    budget = 0
    parts_seen = 0
    def walk(part, depth=0):
        nonlocal budget, parts_seen
        parts_seen += 1
        if depth > 8 or parts_seen > 100 or not isinstance(part, dict):
            raise ValueError('MIME tree limit or malformed part')
        if part.get('filename') or part.get('body', {}).get('attachmentId'):
            return
        mime = part.get('mimeType', '').lower()
        if mime in ('text/plain', 'text/html'):
            encoded = part.get('body', {}).get('data', '')
            if not isinstance(encoded, str) or len(encoded) > max_bytes * 2:
                raise ValueError('MIME byte limit')
            raw = base64.b64decode(encoded + '=' * (-len(encoded) % 4), altchars=b'-_', validate=True)
            budget += len(raw)
            if budget > max_bytes:
                raise ValueError('MIME byte limit')
            decoded = raw.decode('utf-8', errors='strict')
            (plain if mime == 'text/plain' else markup).append(decoded)
        children = part.get('parts', [])
        if not isinstance(children, list):
            raise ValueError('malformed MIME children')
        for child in children:
            walk(child, depth + 1)
    walk(payload)
    raw_html = '\n'.join(markup)
    clean = re.sub(r'<!--.*?-->|<(script|style|head)\b.*?</\1\s*>', '', raw_html, flags=re.I | re.S)
    clean = re.sub(r'<\s*(br|/p|/div|/li|/tr|/h[1-6])\b[^>]*>', '\n', clean, flags=re.I)
    clean = html.unescape(re.sub(r'<[^>]+>', '', clean))
    return {'text/plain': '\n'.join(plain).strip(), 'text/html': clean.strip()}


MONTHS = {name.lower(): i for i, name in enumerate(('January','February','March','April','May','June','July','August','September','October','November','December'), 1)}
MONTHS.update({name[:3]: number for name, number in list(MONTHS.items())})


def _fields(body, *, event_year, timezone_name):
    """Bounded explicit labelled event layout; free-form prose is not interpreted."""
    fields = {}
    for key, pattern in {
        'title': r'(?im)^\s*(?:Event|Title)\s*:\s*([^\n]{1,240})\s*$',
        'date': r'(?im)^\s*Date\s*:\s*([^\n]{1,100})\s*$',
        'time': r'(?im)^\s*Time\s*:\s*([^\n]{1,100})\s*$',
        'zone': r'(?im)^\s*(?:Timezone|Time zone)\s*:\s*([^\n]{1,80})\s*$',
    }.items():
        values = re.findall(pattern, body)
        if len(set(v.strip() for v in values)) > 1:
            return None, 'conflicting_fields'
        fields[key] = values[0].strip() if values else None
    # Existing Skool announcement layout: title/date/time may be unlabelled.
    # Admit only this explicit event title; never interpret arbitrary prose.
    if not fields['title'] and re.search(r'(?im)^\s*Weekly\s+Tech\s+Support\s*$', body):
        fields['title'] = 'Weekly Tech Support'
    if fields['title'] == 'Weekly Tech Support':
        for key, pattern in {
            'date': r'(?im)^\s*((?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s*,?\s*[A-Za-z]+\s+\d{1,2}(?:,?\s+\d{4})?)\s*$',
            'time': r'(?im)^\s*(\d{1,2}:\d{2}\s*(?:AM|PM)?\s*[-–—]\s*\d{1,2}:\d{2}\s*(?:AM|PM)?)\s*$',
        }.items():
            if fields[key]:
                continue
            found = re.findall(pattern, body)
            if len(set(found)) > 1:
                return None, 'conflicting_fields'
            fields[key] = found[0].strip() if found else None
    if not all(fields[k] for k in ('title', 'date', 'time')):
        return None, 'incomplete_event_fields'
    raw_date = fields['date']
    weekday = re.match(r'(?i)^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s*,?\s*', raw_date)
    if weekday:
        raw_date = raw_date[weekday.end():]
    year_basis = 'explicit_event_year'
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw_date):
            day = date.fromisoformat(raw_date)
        else:
            match = re.fullmatch(r'([A-Za-z]+)\s+(\d{1,2})(?:,?\s+(\d{4}))?', raw_date)
            if not match or match[1].lower() not in MONTHS:
                return None, 'unqualified_event_date'
            year = int(match[3]) if match[3] else event_year
            if type(year) is not int:
                return None, 'event_year_missing'
            year_basis = 'explicit_event_year' if match[3] else 'caller_qualified_event_year'
            day = date(year, MONTHS[match[1].lower()], int(match[2]))
        if weekday and weekday[1].lower() != day.strftime('%A').lower():
            return None, 'weekday_date_conflict'
        match = re.fullmatch(r'(\d{1,2}):(\d{2})\s*(AM|PM)?\s*[-–—]\s*(\d{1,2}):(\d{2})\s*(AM|PM)?', fields['time'], re.I)
        if not match:
            return None, 'unqualified_event_time'
        def hour(h, meridiem):
            h = int(h)
            if meridiem:
                if not 1 <= h <= 12:
                    raise ValueError()
                return h % 12 + (12 if meridiem.lower() == 'pm' else 0)
            return h
        if bool(match[3]) != bool(match[6]):
            return None, 'ambiguous_meridiem'
        zone_name = fields['zone'] or timezone_name
        if not zone_name or (fields['zone'] and timezone_name and fields['zone'] != timezone_name):
            return None, 'unqualified_event_timezone'
        zone = ZoneInfo(zone_name)
        start = datetime.combine(day, time(hour(match[1], match[3]), int(match[2])), zone)
        end = datetime.combine(day, time(hour(match[4], match[6]), int(match[5])), zone)
        for stamp in (start, end):
            if stamp.replace(fold=0).utcoffset() != stamp.replace(fold=1).utcoffset() or stamp.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != stamp.replace(tzinfo=None):
                return None, 'ambiguous_or_nonexistent_local_time'
        if not start < end:
            return None, 'event_end_not_after_start'
        return {'title': text(fields['title']), 'start': start.isoformat(), 'end': end.isoformat(), 'timezone': zone_name, 'year_basis': year_basis}, None
    except (ValueError, KeyError):
        return None, 'invalid_event_fields'


def classify_text_announcement(alternatives, *, source_id, issued_at, fetched_at,
                               event_year=None, timezone_name=None, truncated=False):
    """Supplied normalized alternatives; caller retains original-source receipt."""
    source_id = text(source_id, 200)
    issued, fetched = instant(issued_at), instant(fetched_at)
    if issued > fetched:
        raise ValueError('future issuance')
    if type(truncated) is not bool:
        raise ValueError('explicit truncation required')
    result = {'schema': 'mail-announcement-v1', 'source_id': source_id,
              'issued_at': issued.isoformat(), 'fetched_at': fetched.isoformat(),
              'source_timestamp_kind': 'message_issuance_not_event_change',
              'classification': 'announced_community_event', 'owner_accepted': False,
              'attendance': 'unknown', 'calendar_mutation': False, 'rows': [],
              'state': 'review', 'gaps': [], 'selected_mime': None}
    if (not isinstance(alternatives, dict) or set(alternatives) != {'text/plain', 'text/html'}
            or any(not isinstance(v, str) for v in alternatives.values())
            or sum(len(v.encode()) for v in alternatives.values()) > 100000):
        raise ValueError('bounded normalized alternatives required')
    plain, p_gap = _fields(alternatives['text/plain'], event_year=event_year, timezone_name=timezone_name)
    markup, h_gap = _fields(alternatives['text/html'], event_year=event_year, timezone_name=timezone_name)
    core = lambda e: {k: e[k] for k in ('title', 'start', 'end', 'timezone')}
    if truncated or p_gap == 'conflicting_fields' or h_gap == 'conflicting_fields' or (plain and markup and core(plain) != core(markup)):
        result['gaps'] = ['truncated_source' if truncated else 'conflicting_mime_event_fields']
        return result
    event = plain or markup
    if not event:
        result['gaps'] = sorted({p_gap, h_gap})
        return result
    # Invalid explicit alternatives require review; only missing fields permit fallback.
    other_gap = h_gap if plain else p_gap
    if other_gap not in (None, 'incomplete_event_fields'):
        result['gaps'] = [other_gap]
        return result
    if instant(event['start']) < issued:
        result['gaps'] = ['event_precedes_announcement']
        return result
    result.update(state='qualified_announcement', selected_mime='text/plain' if plain else 'text/html', event=event)
    result['rows'] = [{'kind': 'fact', 'source_id': source_id + ':announcement',
                      'text': f"Announced community event: {event['title']}; {event['start']} to {event['end']} ({event['timezone']}). Owner attendance/acceptance unknown; no calendar commitment created."}]
    result['revision'] = hashlib.sha256(json.dumps({'source_id': source_id, 'issued_at': result['issued_at'], 'event': event}, sort_keys=True).encode()).hexdigest()
    return result


def classify_announcement(payload, **binding):
    return classify_text_announcement(mime_texts(payload), **binding)
