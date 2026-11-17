"""Bounded Google Contacts read under the existing retained shared-call authority.

No caller-selected account, cached cross-profile rows, contact mutation or phone action.
The profile binding identifies the configured local source, not a verified Google email.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

SCHEMA = 'biggy.rolodex.read.v1'
MAX_MATCHES = 5
REASONS = {'incomplete', 'source_changed', 'needs_permission', 'api_disabled',
           'reconnect', 'unavailable', 'invalid_source', 'incomplete_field'}


def validate_arguments(arguments):
    if (not isinstance(arguments, dict) or set(arguments) != {'name', 'field'}
            or arguments['field'] not in ('phone', 'email')):
        raise ValueError('Rolodex lookup requires only name and field')
    name = arguments['name']
    if (not isinstance(name, str) or not 2 <= len(name) <= 80 or name != name.strip()
            or len(re.findall('[A-Za-z]', name)) < 2
            or any(c.isdigit() or c.isalpha() and not c.isascii() for c in name)
            or any(ord(c) < 32 for c in name)
            or any(c in name for c in '*?[]{}\\/')
            or name.casefold() in {'all', 'everyone', 'everybody', 'all contacts', 'contacts'}):
        raise ValueError('Rolodex lookup requires a specific supported person name')
    return arguments


def _text(value, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise ValueError('Invalid contact field')
    return value


def lookup(home, arguments):
    from api import biggy_pa_sources as src, pa_rolodex

    args = validate_arguments(arguments)
    home = Path(home)
    source = {'system': 'Google Contacts', 'profile_binding': 'profile:' + hashlib.sha256(str(home).encode()).hexdigest()[:24],
              'credential_fence': None}
    result = {'schema': SCHEMA, 'state': 'unavailable', 'field': args['field'], 'source': source,
              'source_complete': False, 'match_count': 0, 'candidates': [], 'contact': None, 'reason': 'unavailable'}
    try:
        if src._hermes_home().resolve() != home.resolve():
            result['reason'] = 'source_changed'
            return result
        before = src._daily_fence()
        if pa_rolodex.CONTACTS_SCOPE not in src._token_scopes():
            result['reason'] = 'needs_permission'
            return result
        # Never use the module's global TTL cache for an admitted identity-bound read.
        page = pa_rolodex.search(args['name'], limit=MAX_MATCHES, refresh=True, identity_read=True)
        if src._hermes_home().resolve() != home.resolve() or src._daily_fence() != before:
            result['reason'] = 'source_changed'
            return result
        source['credential_fence'] = hashlib.sha256(repr(before).encode()).hexdigest()
        if not isinstance(page, dict) or page.get('connected') is not True:
            reason = page.get('reason') if isinstance(page, dict) else None
            result['reason'] = reason if reason in REASONS else 'unavailable'
            return result
        count, total, matches = page.get('count'), page.get('total'), page.get('matches')
        if (page.get('identity_complete') is not True or page.get('source') != 'Google Contacts' or page.get('query') != args['name']
                or type(count) is not int or type(total) is not int or not 0 <= count <= total
                or not isinstance(matches, list) or len(matches) != min(count, MAX_MATCHES)):
            result['reason'] = 'invalid_source'
            return result
        result.update(source_complete=True, match_count=count, reason=None)
        if count == 0:
            result['state'] = 'not_found'
        elif count > 1:
            # Count is the complete match count, not the length of a bounded slice.
            result.update(state='ambiguous', candidates=[_text(row.get('name'), 120) for row in matches])
        else:
            row = matches[0]
            if row.get(args['field'] + '_values_complete') is not True:
                result.update(state='unavailable', source_complete=False, match_count=0, reason='incomplete_field')
                return result
            name = _text(row.get('name'), 120)
            values = row.get('phones') if args['field'] == 'phone' else row.get('emails')
            maximum = 6 if args['field'] == 'phone' else 4
            if not isinstance(values, list) or len(values) > maximum:
                raise ValueError('Invalid contact values')
            if args['field'] == 'phone':
                values = [{'label': _text(v.get('label') or 'phone', 30), 'value': _text(v.get('number'), 40)} for v in values]
            else:
                values = [{'label': 'email', 'value': _text(v, 200)} for v in values]
            result.update(state='found' if values else 'missing_field', contact={'name': name, 'values': values})
        return result
    except Exception:
        # Contact/credential contents and exception text must never enter logs or receipts.
        result.update(state='unavailable', source_complete=False, match_count=0, candidates=[], contact=None, reason='unavailable')
        return result


def qualified(result):
    try:
        if not isinstance(result, dict) or set(result) != {'schema', 'state', 'field', 'source', 'source_complete', 'match_count', 'candidates', 'contact', 'reason'}:
            return False
        if result['schema'] != SCHEMA or result['field'] not in ('phone', 'email'):
            return False
        source = result['source']
        if (not isinstance(source, dict) or set(source) != {'system', 'profile_binding', 'credential_fence'}
                or source['system'] != 'Google Contacts' or not re.fullmatch(r'profile:[a-f0-9]{24}', source['profile_binding'])
                or source['credential_fence'] is not None and not re.fullmatch(r'[a-f0-9]{64}', source['credential_fence'])):
            return False
        count, state, candidates, contact = result['match_count'], result['state'], result['candidates'], result['contact']
        if type(count) is not int or count < 0 or not isinstance(candidates, list) or len(candidates) > MAX_MATCHES:
            return False
        for name in candidates:
            _text(name, 120)
        if state == 'unavailable':
            return result['source_complete'] is False and count == 0 and not candidates and contact is None and result['reason'] in REASONS
        if result['source_complete'] is not True or source['credential_fence'] is None or result['reason'] is not None:
            return False
        if state == 'not_found':
            return count == 0 and not candidates and contact is None
        if state == 'ambiguous':
            return count > 1 and len(candidates) == min(count, MAX_MATCHES) and contact is None
        if state not in ('found', 'missing_field') or count != 1 or candidates or not isinstance(contact, dict) or set(contact) != {'name', 'values'}:
            return False
        _text(contact['name'], 120)
        values = contact['values']
        if not isinstance(values, list) or len(values) > (6 if result['field'] == 'phone' else 4):
            return False
        for value in values:
            if not isinstance(value, dict) or set(value) != {'label', 'value'}:
                return False
            _text(value['label'], 30)
            _text(value['value'], 40 if result['field'] == 'phone' else 200)
        return bool(values) if state == 'found' else not values
    except (ValueError, TypeError, KeyError):
        return False


def reply(projected, confirmed):
    result = projected.get('result') if isinstance(projected, dict) else None
    if not confirmed or not isinstance(projected, dict) or projected.get('complete') is not True or not qualified(result):
        return 'The Rolodex lookup is unconfirmed. No call or text was made.'
    state = result['state']
    if state == 'found':
        contact = result['contact']
        values = '; '.join(v['label'] + ': ' + v['value'] for v in contact['values'])
        return contact['name'] + ' — Google Contacts lists ' + values + '.'
    if state == 'ambiguous':
        return 'I found ' + str(result['match_count']) + ' matching contacts. Please give a fuller name; matches include ' + ', '.join(result['candidates']) + '.'
    if state == 'not_found':
        return 'I could not find that person in Google Contacts. Please check the name.'
    if state == 'missing_field':
        return 'Google Contacts has no recorded ' + result['field'] + ' for ' + result['contact']['name'] + '.'
    return {'incomplete': 'The contact list exceeded the read limit, so I cannot safely identify that person.',
            'incomplete_field': 'That contact field exceeds the supported read bounds, so I cannot safely give its value.',
            'source_changed': 'Google Contacts authorization changed during the lookup. Please make a new lookup.',
            'needs_permission': 'Google Contacts read permission is missing.',
            'api_disabled': 'The Google Contacts API is disabled.',
            'reconnect': 'Google Contacts needs to be reconnected.'}.get(result['reason'], 'Google Contacts could not be read safely just now.')
