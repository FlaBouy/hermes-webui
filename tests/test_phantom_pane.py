"""Phantom pane status snapshot (api/phantom_pane.py): read only, each part independent. No phone is touched."""
from api import pa_phone_agent, pa_phone_link, pa_phone_look, pa_phone_reader
from api import phantom_pane as P

BATTERY = """Current Battery Service state:
  AC powered: false
  USB powered: true
  Wireless powered: false
  status: 2
  level: 87
"""


def _fake_adb(device, *args):
    joined = ' '.join(args)
    if 'battery' in joined:
        return BATTERY
    if 'stay_on_while_plugged_in' in joined:
        return '2'
    if 'dumpsys package' in joined:
        return 'Packages:\n  versionCode=3 minSdk=31\n  versionName=0.2.0\n'
    if 'enabled_accessibility_services' in joined:
        return pa_phone_reader.COMPONENT
    raise AssertionError('unexpected adb call: ' + joined)


def test_snapshot_reads_everything(monkeypatch):
    monkeypatch.setattr(P, '_adb', _fake_adb)
    monkeypatch.setattr(P, '_voice', lambda: {'enrolled_device': 'phantom-s26', 'phone_reachable': True, 'last_request_s': 30})
    monkeypatch.setattr(pa_phone_agent, '_device', lambda: 'adb-S26')
    monkeypatch.setattr(pa_phone_link, 'status', lambda: {'mode': 'wifi', 'endpoint': '192.168.0.189:5555'})
    monkeypatch.setattr(pa_phone_look, 'tap_unlocked', lambda: False)
    s = P.status()
    assert s['connected'] and s['device'] == 'adb-S26'
    assert s['battery'] == {'level': 87, 'state': 'charging', 'plugged': ['USB']}
    assert s['stay_awake'] == {'value': 2, 'while_plugged': ['USB']}
    assert s['app'] == {'installed': True, 'version': '0.2.0'}
    assert s['reader']['enabled_on_phone'] is True
    assert s['tap'] == {'owner_locked': True, 'unlocked': False}
    assert [c['name'] for c in s['capabilities']['capabilities']][:2] == ['read', 'scroll']


def test_one_failed_part_does_not_hide_the_rest(monkeypatch):
    def broken(device, *args):
        if 'battery' in ' '.join(args):
            raise ValueError('adb hiccup')
        return _fake_adb(device, *args)
    monkeypatch.setattr(P, '_adb', broken)
    monkeypatch.setattr(P, '_voice', lambda: (_ for _ in ()).throw(OSError('down')))
    monkeypatch.setattr(pa_phone_agent, '_device', lambda: 'adb-S26')
    s = P.status()
    assert s['battery'] == {'error': 'ValueError'}
    assert s['voice'] == {'error': 'OSError'}
    assert s['app']['installed'] is True


def test_no_phone_connected(monkeypatch):
    monkeypatch.setattr(P, '_voice', lambda: {})
    def none():
        raise ValueError('The phone is not connected.')
    monkeypatch.setattr(pa_phone_agent, '_device', none)
    s = P.status()
    assert s['connected'] is False and s['device'] == ''
    assert 'battery' not in s


def test_post_is_refused():
    sent = {}
    import api.helpers
    original = api.helpers.j
    api.helpers.j = lambda handler, payload, status=200, **kw: sent.update(status=status)
    try:
        P.handle(None, None, post=True)
    finally:
        api.helpers.j = original
    assert sent['status'] == 405
