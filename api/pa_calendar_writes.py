"""Account-bound private Calendar writes. No invites, deletion or automatic retry."""
from __future__ import annotations
import copy
import hashlib
import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = 'biggy-calendar-write-v1'
ACCOUNT = 'google:' + hashlib.sha256(b'flabouy@gmail.com').hexdigest()[:24]
FIELDS = {'summary', 'start', 'end', 'timezone', 'all_day', 'location', 'description'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def _binding(source, target='primary'):
    from api.profiles import get_active_hermes_home
    home = Path(get_active_hermes_home()).resolve()
    profile = source._daily_profile(home)
    fence = source._daily_fence()
    account = source._daily_account()
    if account != ACCOUNT:
        raise PermissionError('Existing FlaBouy Google account required')
    service = source._google_service('calendar', 'v3')
    sources, error = source._calendar_sources(_briefing_namespace='write:' + digest([str(home), account, str(fence)]), _force_refresh=True)
    if error:
        raise PermissionError('Calendar inventory could not be verified')
    # Only existing personal destinations. A requested name/ID is never replaced by primary.
    allowed = [s for s in sources if s.get('access_role') == 'owner' and (s.get('primary') is True or s.get('summary') == 'Scheduled Chaos')]
    if not isinstance(target, str) or not target or len(target) > 512:
        raise ValueError('Exact calendar target required')
    if sum(target == s.get('summary') for s in sources) > 1:
        raise PermissionError('Calendar name is ambiguous; choose exact ID')
    matches = []
    for selected in allowed:
        metadata = service.calendarList().get(calendarId=selected['id']).execute(num_retries=0)
        canonical = metadata.get('id')
        if not isinstance(canonical, str) or not canonical or canonical == 'primary' or metadata.get('accessRole') != 'owner':
            raise PermissionError('Canonical owned calendar identity unavailable')
        if bool(metadata.get('primary')) != bool(selected.get('primary')):
            raise PermissionError('Calendar destination changed')
        if not selected.get('primary') and (canonical != selected['id'] or metadata.get('summaryOverride', metadata.get('summary')) != 'Scheduled Chaos'):
            raise PermissionError('Scheduled Chaos destination changed')
        if target in (selected.get('id'), selected.get('summary'), canonical) or (target == 'primary' and selected.get('primary') is True):
            matches.append(metadata)
    if len(matches) != 1:
        raise PermissionError('Choose one owned FlaBouy primary or Scheduled Chaos calendar; no target was redirected')
    metadata = matches[0];canonical = metadata['id']
    def bound():
        if Path(get_active_hermes_home()).resolve() != home or source._daily_profile(home) != profile or source._daily_fence() != fence or source._daily_account() != account or source._daily_fence() != fence:
            raise PermissionError('Calendar account or profile changed; read context again')
    bound()
    expected = {'binding_id': profile, 'account_id': account, 'calendar_id': canonical,
                'generation': digest([str(home), account, list(fence[1:])])}
    return home, service, expected, metadata, bound


def _get(resource, calendar, event):
    try:
        return resource.get(calendarId=calendar, eventId=event).execute(num_retries=0)
    except Exception as exc:
        if getattr(getattr(exc, 'resp', None), 'status', None) == 404:
            return None
        raise RuntimeError('Calendar readback unavailable; nothing was resent') from None


def _private(item, event_id):
    if not isinstance(item, dict) or item.get('id') != event_id or not isinstance(item.get('etag'), str) or not item['etag'] or item.get('status') == 'cancelled':
        raise ValueError('Exact current event unavailable')
    if item.get('visibility') == 'public' or item.get('attendees') or item.get('recurrence') or item.get('recurringEventId') or item.get('eventType', 'default') != 'default':
        raise PermissionError('Only a single private event without attendees can be edited; invites and recurring events need separate support')
    if item.get('organizer') and item['organizer'].get('self') is not True:
        raise PermissionError('External event is not a private owned appointment')


def _projection(item):
    return {k: copy.deepcopy(item[k]) for k in ('id', 'etag', 'summary', 'start', 'end', 'location', 'description', 'status') if k in item}


def context(source, calendar_id='primary', event_id=None):
    home, service, expected, metadata, bound = _binding(source, calendar_id)
    event = None
    if event_id is not None:
        event_id = source._safe_id(event_id, 'event_id')
        event = _get(service.events(), expected['calendar_id'], event_id)
        _private(event, event_id)
        expected.update(event_id=event_id, etag=event['etag'])
    bound()
    return {'schema': 'biggy.calendar.write-context.v1', 'ok': True, 'expected': expected,
            'calendar': {'id': expected['calendar_id'], 'summary': metadata.get('summaryOverride', metadata.get('summary', '')), 'timezone': metadata.get('timeZone', '')},
            'event': _projection(event) if event else None}


def _body(source, fields, partial):
    if not isinstance(fields, dict) or set(fields) - FIELDS or not fields:
        raise ValueError('Supported private event fields required; attendees/invites are not supported')
    body = {}
    for key, maximum in (('summary', 500), ('location', 1000), ('description', 10000)):
        if key in fields:
            body[key] = source._clean_text(fields[key], key, maximum=maximum, required=key == 'summary')
    if not partial and 'summary' not in body:
        raise ValueError('Title required')
    if ('start' in fields) != ('end' in fields):
        raise ValueError('Start and end must be supplied together')
    if not partial and 'start' not in fields:
        raise ValueError('Explicit start and end required')
    if 'start' not in fields and set(fields) & {'timezone', 'all_day'}:
        raise ValueError('Timezone/all_day require both times')
    if 'start' in fields:
        all_day = fields.get('all_day', False)
        if type(all_day) is not bool:
            raise ValueError('all_day must be boolean')
        if all_day:
            if 'timezone' in fields:
                raise ValueError('All-day dates have no timezone field')
            values = []
            for key in ('start', 'end'):
                text = fields[key]
                if not isinstance(text, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
                    raise ValueError('All-day dates must be YYYY-MM-DD; end is exclusive')
                values.append(date.fromisoformat(text));body[key] = {'date': text}
        else:
            zone_name = fields.get('timezone')
            if not isinstance(zone_name, str) or not zone_name or len(zone_name) > 100:
                raise ValueError('Explicit IANA timezone required')
            zone = ZoneInfo(zone_name);values = []
            for key in ('start', 'end'):
                text = fields[key]
                if not isinstance(text, str) or len(text) > 64 or 'T' not in text:
                    raise ValueError('RFC3339 time with explicit offset required')
                value = datetime.fromisoformat(text.replace('Z', '+00:00'))
                if value.tzinfo is None or value.utcoffset() is None:
                    raise ValueError('Explicit time offset required')
                local = value.astimezone(zone)
                if local.replace(tzinfo=None) != value.replace(tzinfo=None) or local.utcoffset() != value.utcoffset():
                    raise ValueError('Time offset does not match the timezone or daylight-saving transition')
                values.append(value);body[key] = {'dateTime': value.isoformat(), 'timeZone': zone_name}
        if values[1] <= values[0]:
            raise ValueError('End must be after start')
    return body


@contextmanager
def _directory(home):
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, 'O_NOFOLLOW', 0);fds = []
    try:
        fd = os.open(home, flags);fds.append(fd)
        for part in ('webui-state', 'calendar-operations'):
            try:os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:pass
            fd = os.open(part, flags, dir_fd=fd);fds.append(fd)
        yield fd
    finally:
        for fd in reversed(fds):os.close(fd)


def _reserved(home, operation, request_hash, reserve=False):
    with _directory(home) as root:
        try:
            fd = os.open(operation + '.json', os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0), dir_fd=root)
        except FileNotFoundError:
            if not reserve:return False
            try:fd = os.open(operation + '.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600, dir_fd=root)
            except FileExistsError:return _reserved(home, operation, request_hash)
            with os.fdopen(fd, 'w') as f:
                json.dump({'operation_id': operation, 'request_hash': request_hash, 'state': 'reserved_outcome_may_exist'}, f);f.flush();os.fsync(f.fileno())
            os.fsync(root);return False
        with os.fdopen(fd) as f:row = json.load(f)
        if row != {'operation_id': operation, 'request_hash': request_hash, 'state': 'reserved_outcome_may_exist'}:
            raise ValueError('Operation identity already used for different content; nothing was resent')
        return True


def _same(actual, wanted):
    for key, value in wanted.items():
        got = actual.get(key, '' if isinstance(value, str) else None)
        if key in ('start', 'end') and 'dateTime' in value:
            if not isinstance(got, dict) or got.get('timeZone') != value.get('timeZone'):return False
            try:
                if datetime.fromisoformat(got['dateTime'].replace('Z', '+00:00')) != datetime.fromisoformat(value['dateTime']):return False
            except (ValueError, KeyError, TypeError):return False
        elif got != value:return False
    return True


def action(source, payload, action_name, authority_check=None):
    if not isinstance(payload, dict) or set(payload) != {'schema', 'operation_id', 'expected', 'fields', 'mode'} or payload['schema'] != SCHEMA or payload['mode'] not in ('save', 'check'):
        raise ValueError('Bound Calendar write contract required')
    operation = str(uuid.UUID(payload['operation_id']))
    if operation != payload['operation_id']:raise ValueError('Canonical operation UUID required')
    expected = payload['expected'];keys = {'binding_id', 'account_id', 'calendar_id', 'generation'} | ({'event_id', 'etag'} if action_name == 'update' else set())
    if not isinstance(expected, dict) or set(expected) != keys or any(not isinstance(v, str) or not v or len(v) > 512 for v in expected.values()):
        raise ValueError('Exact current calendar/event context required')
    body = _body(source, payload['fields'], action_name == 'update')
    home, service, current, metadata, bound = _binding(source, expected['calendar_id'])
    account_bound = bound
    def bound():
        if authority_check is not None:authority_check()
        account_bound()
    bound()
    if current != {k: expected[k] for k in current}:raise PermissionError('Calendar binding changed; read context again')
    source._require_scope(source.CALENDAR_EVENTS_SCOPE)
    event_id = source._safe_id(expected['event_id'], 'event_id') if action_name == 'update' else 'bcp' + digest([operation, current])
    request_hash = digest({'action': action_name, 'expected': expected, 'fields': payload['fields']})
    marker = {'biggy_pa_operation': operation, 'biggy_pa_request': request_hash}
    resource = service.events();item = _get(resource, current['calendar_id'], event_id)
    reserved = _reserved(home, operation, request_hash)
    def success(found):
        _private(found, event_id)
        if action_name == 'create' and found.get('visibility') != 'private':raise RuntimeError('Private visibility was not verified')
        if not _same(found, body) or any((found.get('extendedProperties') or {}).get('private', {}).get(k) != v for k, v in marker.items()):
            raise RuntimeError('Calendar result differs or is unverified; do not retry')
        bound();source._daily_invalidate_calendar_cache()
        return {'schema': 'biggy.calendar.write-receipt.v1', 'ok': True, 'status': 'created' if action_name == 'create' else 'updated', 'operation_id': operation, 'calendar_id': current['calendar_id'], 'calendar_summary': metadata.get('summaryOverride', metadata.get('summary', '')), 'event': _projection(found)}
    if item and all((item.get('extendedProperties') or {}).get('private', {}).get(k) == v for k, v in marker.items()):
        return success(item)
    if reserved or payload['mode'] == 'check':
        return {'schema': 'biggy.calendar.write-receipt.v1', 'ok': False, 'status': 'unknown' if reserved else 'not_submitted', 'operation_id': operation, 'event_id': event_id, 'error': 'No verified result; nothing was resent. Check the retained operation.'}
    if action_name == 'create':
        if item is not None:raise ValueError('Event identity collision; nothing was changed')
        body['visibility'] = 'private'
        effect_body = {**body, 'id': event_id, 'extendedProperties': {'private': marker}}
    else:
        _private(item, event_id)
        if item['etag'] != expected['etag']:raise ValueError('Event changed; read current event before updating')
        # PATCH preserves all omitted provider fields and private markers.
        private = {**(item.get('extendedProperties') or {}).get('private', {}), **marker}
        effect_body = {**body, 'extendedProperties': {**item.get('extendedProperties', {}), 'private': private}}
    bound()
    if _reserved(home, operation, request_hash, reserve=True):
        return {'ok': False, 'status': 'unknown', 'operation_id': operation, 'error': 'Concurrent operation reserved; nothing was resent'}
    try:
        bound()
        if action_name == 'create':request = resource.insert(calendarId=current['calendar_id'], body=effect_body, sendUpdates='none')
        else:
            request = resource.patch(calendarId=current['calendar_id'], eventId=event_id, body=effect_body, sendUpdates='none')
            request.headers['If-Match'] = expected['etag']
        request.execute(num_retries=0)
        found = _get(resource, current['calendar_id'], event_id)
        if action_name == 'update':
            preserved = {k: v for k, v in item.items() if k not in body and k not in ('etag', 'updated', 'sequence', 'extendedProperties')}
            if any(found.get(k) != v for k, v in preserved.items()):raise RuntimeError('Omitted event fields changed during update')
        return success(found)
    except Exception as exc:
        if getattr(getattr(exc, 'resp', None), 'status', None) == 412:
            return {'schema': 'biggy.calendar.write-receipt.v1', 'ok': False, 'status': 'conflict', 'operation_id': operation, 'event_id': event_id, 'error': 'Event changed before the patch; modification was rejected. Read the current event before a new edit.'}
        return {'schema': 'biggy.calendar.write-receipt.v1', 'ok': False, 'status': 'unknown', 'operation_id': operation, 'event_id': event_id, 'error': 'Calendar outcome is uncertain; use check for this exact operation. Never repeat with a new operation ID.'}
