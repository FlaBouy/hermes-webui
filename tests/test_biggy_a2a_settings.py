"""A2A settings API for the Biggy GUI (A2A build step 7). No node is called: the command line is faked."""
import io
import json
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from api import biggy_a2a_settings as mod

ORIGIN = 'https://owner.example:8790'
STATUS = {'node': 'td', 'host': 'ThunderDome', 'platform': 'Windows 11 AMD64', 'time': 'now',
          'toggles': {'ask': True, 'status': True, 'seats': True, 'exec': False, 'headless': False},
          'disk_home_free_gb': 10.5, 'disk_home_total_gb': 20.0, 'lm_studio': {'reachable': True, 'models': ['a']}}


class FakeCli:
    def __init__(self):
        self.toggles = {'ask': True, 'status': True, 'seats': True, 'exec': False, 'headless': False}
        self.down = set()
        self.status_off = set()
        self.seen = []

    def __call__(self, args, timeout=10):
        self.seen.append(list(args))
        if args == ['nodes']:
            return {'smedley': {'url': 'http://127.0.0.1:9900'}, 'td': {'url': 'http://192.168.0.20:9900'}}
        if args[0] == 'call':
            if args[1] in self.status_off:
                return {'state': 'rejected', 'note': 'status is switched off on this node', 'artifacts': {}}
            if args[1] in self.down:
                return {'error': 'no answer in 8 seconds'}
            return {'state': 'completed', 'artifacts': {'status.json': json.dumps(dict(STATUS, node=args[1]))}}
        if args[0] == 'inbox':
            return {'seat': args[1], 'waiting': [{'task_id': 't1', 'from': 'td', 'text': 'hello'}] if args[1] == 'claude' else []}
        if args[0] == 'audit':
            return {'calls': [{'ts': '2026-11-19T09:00:00-0600', 'peer': 'td', 'skill': 'ask', 'result': 'ok', 'secs': 1.2},
                              {'ts': '2026-11-19T09:01:00-0600', 'peer': 'local', 'skill': 'status', 'result': 'ok', 'secs': 0.1}]}
        if args[0] == 'toggles':
            if len(args) == 3:
                self.toggles[args[1]] = args[2] == 'on'
            return dict(self.toggles)
        return {'error': 'unexpected'}


class FakeHandler:
    def __init__(self, method, body=None, headers=None):
        raw = json.dumps(body).encode() if body is not None else b''
        self.command = method
        self.headers = {'Host': 'owner.example:8790'}
        if body is not None:
            self.headers.update({'Origin': ORIGIN, 'Content-Length': str(len(raw))})
        self.headers.update(headers or {})
        self.rfile = io.BytesIO(raw)
        self.wfile = io.BytesIO()
        self.status = None
        self.server = SimpleNamespace(server_port=8790)

    def send_response(self, status):
        self.status = status

    def send_header(self, *_):
        pass

    def end_headers(self):
        pass

    def json(self):
        return json.loads(self.wfile.getvalue())


@pytest.fixture
def cli(monkeypatch):
    fake = FakeCli()
    monkeypatch.setattr(mod, '_run', fake)
    monkeypatch.setattr(mod, '_mount_ok', lambda h: True)
    monkeypatch.setattr(mod, '_owner', lambda h: True)
    monkeypatch.setattr(mod, '_origin', lambda: ORIGIN)
    mod._cache.update(at=0.0, data=None)
    return fake


def call(method, route, body=None, headers=None):
    handler = FakeHandler(method, body, headers)
    handled = mod.handle(handler, urlparse(route))
    return handled, handler


def test_other_paths_are_left_alone(cli):
    handled, handler = call('GET', '/api/sessions')
    assert handled is False and handler.status is None


def test_overview_lists_nodes_toggles_inbox_and_calls(cli):
    handled, handler = call('GET', '/api/biggy-a2a/overview')
    data = handler.json()
    assert handled and handler.status == 200 and data['ok'] and data['schema'] == mod.SCHEMA
    assert data['this_node'] == 'smedley'
    assert [(n['name'], n['up'], n['this']) for n in data['nodes']] == [('smedley', True, True), ('td', True, False)]
    assert data['nodes'][1]['host'] == 'ThunderDome' and data['nodes'][1]['toggles']['exec'] is False
    assert data['toggles'] == cli.toggles and data['locked'] == ['exec', 'headless']
    assert data['inboxes'][0] == {'seat': 'claude', 'waiting': [{'task_id': 't1', 'from': 'td', 'text': 'hello'}]}
    assert data['inboxes'][1]['waiting'] == []
    assert [c['peer'] for c in data['calls']] == ['local', 'td']  # newest first


def test_a_node_that_does_not_answer_shows_down_with_the_reason(cli):
    cli.down.add('td')
    data = call('GET', '/api/biggy-a2a/overview?fresh=1')[1].json()
    td = data['nodes'][1]
    assert td['up'] is False and td['error'] == 'no answer in 8 seconds' and 'toggles' not in td
    assert data['nodes'][0]['up'] is True


def test_status_switched_off_is_up_and_this_machine_toggles_still_come_back(cli):
    """Rick 2026-11-19 09:19: with Status report off the card showed down and gave no way to turn it back on."""
    cli.status_off.add('smedley')
    cli.toggles['status'] = False
    data = call('GET', '/api/biggy-a2a/overview?fresh=1')[1].json()
    node = data['nodes'][0]
    assert node['up'] is True and node['status_off'] is True and node['this'] is True
    assert data['toggles']['status'] is False
    assert call('POST', '/api/biggy-a2a/toggle', {'name': 'status', 'value': True})[1].status == 200
    assert cli.toggles['status'] is True


def test_toggle_changes_this_machine_only_through_the_command_line(cli):
    handled, handler = call('POST', '/api/biggy-a2a/toggle', {'name': 'ask', 'value': False})
    assert handler.status == 200 and handler.json()['toggles']['ask'] is False
    assert ['toggles', 'ask', 'off'] in cli.seen


@pytest.mark.parametrize('name', ['exec', 'headless'])
def test_exec_and_headless_cannot_be_changed(cli, name):
    handled, handler = call('POST', '/api/biggy-a2a/toggle', {'name': name, 'value': True})
    assert handler.status == 403 and cli.toggles[name] is False
    assert not any(args[0] == 'toggles' for args in cli.seen)


@pytest.mark.parametrize('body', [{'name': 'rm', 'value': True}, {'name': 'ask', 'value': 'on'}, {'name': 'ask'}, ['ask', True]])
def test_bad_toggle_requests_are_refused(cli, body):
    handled, handler = call('POST', '/api/biggy-a2a/toggle', body)
    assert handler.status == 400 and not any(args[0] == 'toggles' for args in cli.seen)


def test_toggle_needs_the_page_origin(cli):
    assert call('POST', '/api/biggy-a2a/toggle', {'name': 'ask', 'value': False}, {'Origin': 'https://evil.example'})[1].status == 403
    assert call('POST', '/api/biggy-a2a/toggle', {'name': 'ask', 'value': False}, {'Sec-Fetch-Site': 'cross-site'})[1].status == 403
    assert cli.toggles['ask'] is True


def test_toggle_needs_the_owner(cli, monkeypatch):
    monkeypatch.setattr(mod, '_owner', lambda h: False)
    assert call('POST', '/api/biggy-a2a/toggle', {'name': 'ask', 'value': False})[1].status == 403
    assert cli.toggles['ask'] is True


def test_wrong_host_or_profile_gets_nothing(cli, monkeypatch):
    monkeypatch.setattr(mod, '_mount_ok', lambda h: False)
    handled, handler = call('GET', '/api/biggy-a2a/overview')
    assert handled and handler.status == 403 and cli.seen == []


def test_node_that_does_not_confirm_a_change_is_reported(cli, monkeypatch):
    monkeypatch.setattr(mod, '_run', lambda args, timeout=10: {'error': 'local controls only'})
    handled, handler = call('POST', '/api/biggy-a2a/toggle', {'name': 'ask', 'value': False})
    assert handler.status == 502 and handler.json()['error'] == 'local controls only'


def test_unknown_route(cli):
    assert call('GET', '/api/biggy-a2a/nope')[1].status == 404
