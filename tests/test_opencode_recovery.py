import os
from types import SimpleNamespace

import pytest

from api import opencode_recovery as recovery


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, '_directory', lambda profile: tmp_path)
    recovery._LIVE.clear()
    monkeypatch.setattr(recovery, '_restore_history', lambda row, evidence: None)
    yield tmp_path
    recovery._LIVE.clear()


class Native:
    def __init__(self):
        self.status = {'native': {'type': 'busy'}}
        self.tool = 'running'
        self.available = True
        self.abort_calls = []
        self.complete = True

    def request(self, method, path, body=None):
        if not self.available:
            raise OSError('offline')
        if path == '/session/status':
            return self.status
        if path.endswith('/children'):
            return [{'id': 'child'}] if path == '/session/native/children' else []
        if path.endswith('/abort'):
            self.abort_calls.append(path)
            return True
        if path.endswith('/message'):
            if path == '/session/child/message':
                return []
            messages = [{'info': {'id': 'new-user', 'role': 'user'}, 'parts': []}]
            if self.complete:
                messages.append({'info': {'id': 'new-assistant', 'role': 'assistant', 'time': {'completed': 1}},
                                 'parts': [{'type': 'tool', 'state': {'status': self.tool}}]})
            return messages
        raise AssertionError(path)

    def close(self):
        pass


def start():
    assert recovery.reserve('biggy', 'gui', 'stream', '/tmp')
    recovery.update('biggy', 'stream', native_id='native', before=['old'],
                    settings={'profile_home': '/tmp'}, phase='submitted')


def test_connection_loss_restart_and_native_tools_keep_admission_held(isolated, monkeypatch):
    start()
    assert not recovery.reserve('biggy', 'other', 'other', '/tmp')
    native = Native()
    monkeypatch.setattr('api.opencode_transport.OpenCodeProcess', lambda **kw: native)
    recovery.worker_finished('stream')  # Same durable state after WebUI restart.
    assert recovery.reconcile('biggy')['held']
    native.status = {}
    assert recovery.reconcile('biggy')['held']  # idle status cannot hide a running tool
    native.tool = 'unknown'
    assert recovery.reconcile('biggy')['held']  # unknown tool state is not completion
    native.available = False
    with pytest.raises(OSError):
        recovery.reconcile('biggy', stop=True)
    assert recovery.status('biggy')['held']
    native.available = True
    native.tool = 'completed'
    assert not recovery.reconcile('biggy', stop=True)['held']
    assert set(native.abort_calls) == {'/session/native/abort', '/session/child/abort'}
    assert not recovery.status('biggy')['held']
    assert (isolated / 'resolved-stream.json').exists()
    assert recovery.reserve('biggy', 'other', 'other', '/tmp')


def test_no_terminal_confirmation_and_live_worker_never_release(isolated, monkeypatch):
    start()
    native = Native()
    native.status = {}
    native.tool = 'completed'
    monkeypatch.setattr('api.opencode_transport.OpenCodeProcess', lambda **kw: native)
    assert recovery.reconcile('biggy')['held']
    recovery.worker_finished('stream')
    native.complete = False
    assert recovery.reconcile('biggy')['held']
    assert recovery.status('biggy')['held']


def test_completion_needs_all_children_idle_and_history_saved(isolated):
    start()
    native = Native()
    native.status = {'child': {'type': 'busy'}}
    native.tool = 'completed'
    assert not recovery.finish('biggy', 'stream', native)
    native.status = {}
    assert recovery.finish('biggy', 'stream', native)
    assert not recovery.status('biggy')['held']


def test_recovered_result_is_saved_once(monkeypatch):
    from contextlib import nullcontext
    from api import config, models, helpers
    session = SimpleNamespace(messages=[], save=lambda: None)
    monkeypatch.setattr(config, '_get_session_agent_lock', lambda sid: nullcontext())
    monkeypatch.setattr(models, 'get_session', lambda sid: session)
    monkeypatch.setattr(helpers, '_redact_text', lambda text: text)
    row = {'session_id': 'gui', 'stream_id': 's', 'native_id': 'n', 'before': ['old']}
    evidence = {'n': [{'info': {'id': 'old', 'role': 'assistant'}, 'parts': [{'type': 'text', 'text': 'old'}]},
                      {'info': {'id': 'new', 'role': 'assistant'}, 'parts': [{'type': 'text', 'text': 'recovered'}]}]}
    recovery._restore_history(row, evidence)
    recovery._restore_history(row, evidence)
    assert len(session.messages) == 1
    assert 'recovered' in session.messages[0]['content']
    assert 'old' not in session.messages[0]['content']


def test_restore_failure_keeps_hold(isolated, monkeypatch):
    start()
    recovery.worker_finished('stream')
    native = Native()
    native.status = {}
    native.tool = 'completed'
    monkeypatch.setattr('api.opencode_transport.OpenCodeProcess', lambda **kw: native)
    def failed_save(row, evidence):
        raise OSError('conversation save failed')
    monkeypatch.setattr(recovery, '_restore_history', failed_save)
    with pytest.raises(OSError):
        recovery.reconcile('biggy')
    assert recovery.status('biggy')['held']
    assert recovery.status('biggy')['phase'] == 'unresolved'
