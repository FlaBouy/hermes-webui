"""Phantom fast screen reader: Biggy's client and the fallback in pa_phone_agent."""
import json
import socketserver
import threading

import pytest

from api import pa_phone_agent as A
from api import pa_phone_reader as R

OTHER = 'com.example.talk/com.example.talk.Service'


class _FakePhone:
    """Stands in for adb plus the reader service on the phone."""

    def __init__(self, nodes, installed=True, services=''):
        self.nodes, self.installed, self.services = nodes, installed, services
        self.requests, self.commands = [], []
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                for line in self.rfile:
                    request = json.loads(line)
                    outer.requests.append(request)
                    op = request.get('op')
                    if op == 'ping':
                        reply = {'ok': True, 'name': 'phantom-reader'}
                    elif op == 'tree':
                        reply = {'ok': True, 'package': 'x', 'nodes': outer.nodes, 'ms': 2}
                    elif op == 'wait_idle':
                        reply = {'ok': True, 'settled': True, 'waited_ms': 0}
                    else:
                        reply = {'ok': False, 'error': 'unknown_op'}
                    self.wfile.write((json.dumps(reply) + '\n').encode())
                    self.wfile.flush()

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def run(self, device, *args, check=True):
        self.commands.append(args)
        if args[:3] == ('shell', 'pm', 'path'):
            return 'package:/data/app/phantom.apk' if self.installed else ''
        if args[:3] == ('shell', 'settings', 'get'):
            return self.services or 'null'
        if args[:3] == ('shell', 'settings', 'put'):
            self.services = args[5]
            return ''
        if args[:3] == ('shell', 'settings', 'delete'):
            self.services = ''
            return ''
        if args[:2] == ('forward', 'tcp:0'):
            return str(self.server.server_address[1])
        return ''

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def phone(monkeypatch):
    made = []

    def make(nodes, **kw):
        fake = _FakePhone(nodes, **kw)
        made.append(fake)
        monkeypatch.setattr(R, '_run', fake.run)
        return fake

    R.release()
    R._down.update(device='', until=0.0, why='')
    yield make
    R.release()
    R._down.update(device='', until=0.0, why='')
    for fake in made:
        fake.close()


def _node(label, **kw):
    row = {'label': label, 'clickable': False, 'password': False, 'focused': False, 'editable': False,
           'x': 10, 'y': 20, 'area': 400}
    row.update(kw)
    return row


def test_nodes_come_back_in_the_agent_row_shape(phone):
    phone([_node('Connections', clickable=True), _node('Search', editable=True, focused=True)])
    rows = R.nodes('S26')
    assert [r['label'] for r in rows] == ['Connections', 'Search']
    assert rows[0] == {'label': 'Connections', 'clickable': True, 'password': False, 'focused': False,
                       'editable': False, 'x': 10, 'y': 20, 'area': 400}
    assert rows[1]['editable'] is True and rows[1]['focused'] is True


def test_password_text_is_dropped_even_if_the_phone_sends_it(phone):
    phone([_node('hunter2', password=True, focused=True), _node('Sign in', clickable=True)])
    rows = R.nodes('S26')
    assert rows[0]['password'] is True and rows[0]['label'] == ''
    assert 'hunter2' not in json.dumps(rows)


def test_malformed_rows_are_skipped_not_trusted(phone):
    phone([_node('Good'), {'label': 'no position'}, 'junk', _node('Zero', area=0)])
    assert [r['label'] for r in R.nodes('S26')] == ['Good']


def test_turning_on_and_off_leaves_other_accessibility_entries_alone(phone):
    fake = phone([_node('A')], services=OTHER)
    R.nodes('S26')
    assert fake.services == OTHER + ':' + R.COMPONENT
    R.release()
    assert fake.services == OTHER


def test_release_clears_the_setting_when_phantom_was_the_only_entry(phone):
    fake = phone([_node('A')])
    R.nodes('S26')
    assert fake.services == R.COMPONENT
    R.release()
    assert fake.services == ''


def test_not_installed_is_reported_once_and_not_retried_every_call(phone):
    fake = phone([_node('A')], installed=False)
    with pytest.raises(R.ReaderUnavailable):
        R.nodes('S26')
    before = len(fake.commands)
    with pytest.raises(R.ReaderUnavailable):
        R.nodes('S26')
    assert len(fake.commands) == before          # second call did not touch the phone
    assert fake.services == ''                   # and nothing was switched on


def test_settle_asks_the_phone_to_wait_for_quiet(phone):
    fake = phone([_node('A')])
    assert R.settle('S26', quiet_ms=200, timeout_ms=900, lead_ms=0) is True
    assert {'op': 'wait_idle', 'quiet_ms': 200, 'timeout_ms': 900} in fake.requests


DUMP = ('<hierarchy><node text="From dump" content-desc="" clickable="true" password="false" focused="false" '
        'class="android.widget.Button" bounds="[0,0][100,50]" /></hierarchy>')


class _DumpPhone:
    def __init__(self):
        self.calls = []

    def run(self, args, check=True):
        self.calls.append(args)
        return DUMP if 'cat' in args else ''

    def _cleanup_window_dump(self, device):
        return True


def test_agent_reads_through_the_reader_when_it_answers(phone, monkeypatch):
    phone([_node('From reader', clickable=True)])
    dump = _DumpPhone()
    monkeypatch.setattr(A, '_phone', lambda: dump)
    assert [r['label'] for r in A._nodes('S26')] == ['From reader']
    assert dump.calls == []                      # no uiautomator dump was run


def test_agent_falls_back_to_the_adb_dump_when_the_reader_is_missing(phone, monkeypatch):
    phone([], installed=False)
    dump = _DumpPhone()
    monkeypatch.setattr(A, '_phone', lambda: dump)
    assert [r['label'] for r in A._nodes('S26')] == ['From dump']
    assert any('uiautomator' in call for call in dump.calls)


def test_agent_settle_uses_the_old_pause_only_without_the_reader(phone, monkeypatch):
    slept = []
    monkeypatch.setattr(A.time, 'sleep', lambda s: slept.append(s))
    phone([], installed=False)
    A._settle('S26')
    assert slept == [.6]
    slept.clear()
    R._down.update(device='', until=0.0, why='')
    phone([_node('A')])
    monkeypatch.setattr(R.time, 'sleep', lambda s: None)
    A._settle('S26')
    assert .6 not in slept
