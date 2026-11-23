"""Phantom capability catalog and runner for the voice route (api/pa_phone_use.py). No phone is touched."""
from types import SimpleNamespace

import pytest

from api import pa_phone_agent, pa_phone_look
from api import pa_phone_use as U


@pytest.fixture
def phone(monkeypatch):
    calls = []

    def run(action, query=''):
        calls.append((action, query))
        if action == 'phone_tap' and not pa_phone_look.tap_unlocked():
            raise pa_phone_look.TapLocked('phone_tap_locked')
        return {'labels': ['Deal of the day', '$5 off'], 'direction': 'down', 'found': True, 'label': query}

    monkeypatch.setattr(pa_phone_look, 'run', run)
    monkeypatch.setattr(pa_phone_look, 'answer', lambda q, labels, timeout=9.0: 'I see ' + ', '.join(labels) + '.')
    monkeypatch.setattr(pa_phone_look, 'tap_unlocked', lambda: False)
    monkeypatch.setattr(pa_phone_agent, 'open_app', lambda name: calls.append(('open', name)) or {'ok': True, 'opened': 'DoorDash'})
    monkeypatch.setattr(pa_phone_look, 'close_app', lambda q='': calls.append(('close', q)) or {'closed': 'DoorDash'})
    return calls


def test_catalog_lists_builtins_and_what_is_not_installed(phone):
    cat = U.catalog()
    names = [row['name'] for row in cat['capabilities']]
    assert names == ['read', 'scroll', 'find', 'tap', 'open_app', 'close_app', 'home', 'back', 'recents']
    tap = next(row for row in cat['capabilities'] if row['name'] == 'tap')
    assert tap['owner_locked'] and tap['locked_now']
    assert {'pin_entry', 'phone_unlock', 'text_typing', 'calls', 'sms'} <= set(cat['not_installed'])
    assert all(row['source'] == 'builtin' for row in cat['capabilities'])


def test_read_answers_from_screen(phone):
    out = U.run('read', 'any deals?')
    assert out == {'ok': True, 'capability': 'read', 'say': 'I see Deal of the day, $5 off.'}
    assert phone == [('phone_read', 'any deals?')]


def test_tap_stays_locked(phone):
    out = U.run('tap', 'Place order')
    assert out['ok'] is False and out['code'] == 'phone_tap_locked'
    assert 'locked' in out['say']


def test_open_and_close_app(phone):
    assert U.run('open_app', 'doordash')['say'] == 'DoorDash is open on your phone.'
    assert U.run('close_app', '')['say'] == 'DoorDash is closed on your phone.'


def test_unknown_or_missing_target_never_touches_phone(phone):
    for bad in ('type_text', 'enter_pin', 'call', '', None):
        assert U.run(bad, 'x')['ok'] is False
    assert U.run('open_app', '')['code'] == 'target_required'
    assert U.run('find', '  ')['code'] == 'target_required'
    assert phone == []


def test_locked_phone_and_no_link_are_plain_sentences(monkeypatch, phone):
    def locked(action, query=''):
        raise PermissionError('locked')
    monkeypatch.setattr(pa_phone_look, 'run', locked)
    assert U.run('read')['code'] == 'phone_locked'

    def gone(action, query=''):
        raise ValueError('The phone is not connected.')
    monkeypatch.setattr(pa_phone_look, 'run', gone)
    out = U.run('scroll')
    assert out['code'] == 'phone_not_connected' and "isn't connected" in out['say']


def test_handle_refuses_non_loopback():
    sent = {}

    def fake_j(handler, payload, status=200, **kw):
        sent.update(payload=payload, status=status)

    import api.helpers
    original = api.helpers.j
    api.helpers.j = fake_j
    try:
        U.handle(SimpleNamespace(client_address=('192.168.0.40', 5000), headers={}), None, post=True)
    finally:
        api.helpers.j = original
    assert sent['status'] == 403
