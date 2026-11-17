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
                messages.append({'info': {'id': 'new-assistant', 'role': 'assistant', 'parentID': 'new-user', 'time': {'completed': 1}},
                                 'parts': [{'type': 'tool', 'state': {'status': self.tool}}]})
            return messages
        raise AssertionError(path)

    def close(self):
        pass


def start():
    assert recovery.reserve('biggy', 'gui', 'stream', '/tmp')
    recovery.update('biggy', 'stream', session_id='gui', native_id='native', before=['old'],
                    settings={'profile_home': '/tmp'}, phase='submitted')


def test_connection_loss_restart_and_native_tools_keep_admission_held(isolated, monkeypatch):
    start()
    assert not recovery.reserve('biggy', 'gui', 'other', '/tmp')
    native = Native()
    monkeypatch.setattr('api.opencode_transport.OpenCodeProcess', lambda **kw: native)
    recovery.worker_finished('stream')  # Same durable state after WebUI restart.
    assert recovery.reconcile('biggy', session_id='gui')['held']
    native.status = {}
    assert recovery.reconcile('biggy', session_id='gui')['held']  # idle status cannot hide a running tool
    native.tool = 'unknown'
    assert recovery.reconcile('biggy', session_id='gui')['held']  # unknown tool state is not completion
    native.available = False
    with pytest.raises(OSError):
        recovery.reconcile('biggy', session_id='gui', stop=True)
    assert recovery.status('biggy','gui')['held']
    native.available = True
    native.tool = 'completed'
    assert not recovery.reconcile('biggy', session_id='gui', stop=True)['held']
    assert set(native.abort_calls) == {'/session/native/abort', '/session/child/abort'}
    assert not recovery.status('biggy','gui')['held']
    assert list(isolated.glob('sessions/*/resolved-stream.json'))
    assert recovery.reserve('biggy', 'other', 'other', '/tmp')


def test_no_terminal_confirmation_and_live_worker_never_release(isolated, monkeypatch):
    start()
    native = Native()
    native.status = {}
    native.tool = 'completed'
    monkeypatch.setattr('api.opencode_transport.OpenCodeProcess', lambda **kw: native)
    assert recovery.reconcile('biggy', session_id='gui')['held']
    recovery.worker_finished('stream')
    native.complete = False
    assert recovery.reconcile('biggy', session_id='gui')['held']
    assert recovery.status('biggy','gui')['held']


def test_completion_needs_all_children_idle_and_history_saved(isolated):
    start()
    native = Native()
    native.status = {'child': {'type': 'busy'}}
    native.tool = 'completed'
    assert not recovery.finish('biggy', 'stream', native, session_id='gui')
    native.status = {}
    assert recovery.finish('biggy', 'stream', native, session_id='gui')
    assert not recovery.status('biggy','gui')['held']


def test_recovered_result_is_saved_once(monkeypatch):
    from contextlib import nullcontext
    from api import config, models, helpers
    session = SimpleNamespace(messages=[], save=lambda: None)
    monkeypatch.setattr(config, '_get_session_agent_lock', lambda sid: nullcontext())
    monkeypatch.setattr(models, 'get_session', lambda sid: session)
    monkeypatch.setattr(helpers, '_redact_text', lambda text: text)
    row = {'session_id': 'gui', 'stream_id': 's', 'native_id': 'n', 'before': ['old']}
    evidence = {'n': [{'info': {'id': 'old', 'role': 'assistant'}, 'parts': [{'type': 'text', 'text': 'old'}]},
                      {'info': {'id': 'u', 'role': 'user'}, 'parts': [{'type':'text','text':'test'}]},
                      {'info': {'id': 'new', 'role': 'assistant', 'parentID':'u'}, 'parts': [{'type': 'text', 'text': 'recovered'}]},
                      {'info': {'id': 'comp', 'role': 'assistant', 'agent':'compaction', 'parentID':'u'}, 'parts': [{'type':'text','text':'hidden compaction'}]},
                      {'info': {'id': 'later', 'role': 'assistant', 'parentID':'another'}, 'parts': [{'type':'text','text':'unrelated reply'}]}]}
    recovery._restore_history(row, evidence)
    recovery._restore_history(row, evidence)
    assert len(session.messages) == 1
    assert 'recovered' in session.messages[0]['content']
    assert 'old' not in session.messages[0]['content']
    assert 'hidden compaction' not in session.messages[0]['content']
    assert 'unrelated reply' not in session.messages[0]['content']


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
        recovery.reconcile('biggy', session_id='gui')
    assert recovery.status('biggy','gui')['held']
    assert recovery.status('biggy','gui')['phase'] == 'unresolved'

def test_recovery_commits_pending_user_before_assistant(monkeypatch):
    from contextlib import nullcontext
    from api import config,models,helpers
    session=SimpleNamespace(messages=[],pending_user_message='original prompt',active_stream_id='stream',pending_started_at=1234,pending_user_source=None,pending_attachments=[],save=lambda:None)
    monkeypatch.setattr(config,'_get_session_agent_lock',lambda sid:nullcontext())
    monkeypatch.setattr(models,'get_session',lambda sid:session)
    monkeypatch.setattr(helpers,'_redact_text',lambda text:text)
    monkeypatch.setattr(models,'_append_recovered_pending_turn',lambda s,timestamp:s.messages.append({'role':'user','content':s.pending_user_message,'timestamp':timestamp}))
    row={'session_id':'gui','stream_id':'stream','native_id':'n','before':[]}
    evidence={'n':[{'info':{'id':'u','role':'user'},'parts':[{'type':'text','text':'original prompt'}]}, {'info':{'id':'a','role':'assistant','parentID':'u'},'parts':[{'type':'text','text':'answer'}]}]}
    recovery._restore_history(row,evidence)
    assert [m['role'] for m in session.messages]==['user','assistant']
    assert session.pending_user_message is None and session.active_stream_id is None
    recovery._restore_history(row,evidence)
    assert len(session.messages)==2
