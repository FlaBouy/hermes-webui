"""Phantom live mirror and Stop (2026-11-21). No phone, no adb: everything below the runner is faked."""
import struct

import pytest

from api import pa_phone_agent as A
from api import pa_phone_look, pa_phone_use
from api import phantom_stream as S


@pytest.fixture(autouse=True)
def running():
    A.stop(False)
    yield
    A.stop(False)


def test_stop_refuses_biggy_before_the_phone_is_touched(monkeypatch):
    touched = []
    monkeypatch.setattr(A, '_device', lambda: touched.append('device') or 'adb-S26')
    A.stop(True)
    with pytest.raises(A.PhoneStopped):
        A._ready('adb-S26')
    out = pa_phone_use.run('scroll', '')
    assert out['ok'] is False and out['code'] == 'phone_stopped'
    assert 'Resume' in out['say']


def test_stop_ends_a_long_find_between_looks(monkeypatch):
    looks = []
    monkeypatch.setattr(A, '_device', lambda: 'adb-S26')
    monkeypatch.setattr(A, '_ready', lambda device: None)
    monkeypatch.setattr(A, '_phone', lambda: type('P', (), {'run': staticmethod(lambda args: None)}))

    def labels(device):
        looks.append(1)
        if len(looks) == 2:
            A.stop(True)                  # Rick presses Stop while Biggy is scrolling and looking
        return ['row %d' % len(looks)]
    monkeypatch.setattr(pa_phone_look, '_labels', labels)
    import api.pa_phone_screen as screen
    monkeypatch.setattr(screen, 'dimensions', lambda device: (1440, 3120))
    monkeypatch.setattr(pa_phone_look.time, 'sleep', lambda s: None)
    with pytest.raises(A.PhoneStopped):
        pa_phone_look.run('phone_find', 'Sonny')
    assert len(looks) == 2


def test_note_feeds_the_pane():
    before = A.control_state()['act']
    A.note('Open DoorDash')
    state = A.control_state()
    assert state['act'] == before + 1 and state['last'] == 'Open DoorDash' and state['last_at'] > 0


def test_resume_lets_biggy_act_again(monkeypatch):
    A.stop(True)
    A.stop(False)
    A.check_stop()                         # no exception


def test_scrcpy_packet_headers():
    session = bytes([0x80, 0, 0, 0]) + struct.pack('>II', 590, 1280)
    assert S.parse_packet(session) == (S.SESSION, 0, (590, 1280))
    config = struct.pack('>QI', 1 << 62, 32)
    assert S.parse_packet(config)[:2] == (S.CONFIG, 32)
    key = struct.pack('>QI', (1 << 61) | 12345, 17269)
    assert S.parse_packet(key)[:2] == (S.KEY, 17269)
    delta = struct.pack('>QI', 12346, 682)
    assert S.parse_packet(delta)[:2] == (S.DELTA, 682)


def test_frame_wire_format():
    assert S.frame(S.KEY, b'abc') == b'\x03\x00\x00\x00\x03abc'


def test_owner_input_bounds(monkeypatch):
    sent = []
    import api.pa_phone_device as device
    monkeypatch.setattr(device, 'run', lambda args, check=True: sent.append(args) or '')
    monkeypatch.setattr(S, '_device', lambda: 'adb-S26')
    monkeypatch.setattr(S, '_dimensions', lambda d: (1440, 3120))
    A.stop(True)                           # Stop is Biggy's; Rick's own hand still works
    S.owner_input({'kind': 'tap', 'x': 0.5, 'y': 0.5})
    assert sent[-1][-3:] == ['tap', '720', '1560']
    with pytest.raises(ValueError):
        S.owner_input({'kind': 'tap', 'x': 2, 'y': 0.5})
    with pytest.raises(ValueError):
        S.owner_input({'kind': 'type', 'text': 'x'})
