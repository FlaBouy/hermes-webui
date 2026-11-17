import json
import sqlite3
from types import SimpleNamespace
from contextlib import nullcontext
import pytest
from api import config, models, office_planner, opencode_fleet_bridge as bridge
from api.opencode_transport import OpenCodeProcess


def test_office_planner_requires_active_biggy_native_session_and_is_read_only(tmp_path, monkeypatch):
    path = tmp_path / 'planner.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE tasks(id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        db.execute('INSERT INTO tasks VALUES (?, ?)', ('a', json.dumps({'id': 'a', 'title': 'example'})))
    agent = OpenCodeProcess.__new__(OpenCodeProcess)
    agent.native_session_id = 'ses_abc123'
    agent.session_id = 'gui'
    session = SimpleNamespace(profile='biggy', agent_runtime='opencode', active_stream_id='stream')
    monkeypatch.setattr(config, 'AGENT_INSTANCES', {'stream': agent})
    monkeypatch.setattr(config, '_get_session_agent_lock', lambda _: nullcontext())
    monkeypatch.setattr(models, 'get_session', lambda _: session)
    monkeypatch.setattr(office_planner, 'store', lambda: SimpleNamespace(path=path))
    result = bridge.office_planner_snapshot('ses_abc123')
    assert result['source'] == 'office_planner'
    assert result['tasks'] == [{'id': 'a', 'title': 'example'}]
    session.active_stream_id = 'another'
    with pytest.raises(PermissionError): bridge.office_planner_snapshot('ses_abc123')
    session.active_stream_id = 'stream'
    session.profile = 'other'
    with pytest.raises(PermissionError): bridge.office_planner_snapshot('ses_abc123')
    with pytest.raises(PermissionError): bridge.office_planner_snapshot('ses_notfound')
    session.profile = 'biggy'
    path.unlink()
    with pytest.raises(sqlite3.OperationalError): bridge.office_planner_snapshot('ses_abc123')
    assert not path.exists()



def test_office_planner_evidence_is_driven_by_the_tool_not_prompt():
    from api.opencode_runtime import office_planner_evidence
    def message(status, output, text):
        return {'info': {'id':'new', 'role':'assistant'}, 'parts': [
            {'type':'text','text':text},
            {'type':'tool','tool':'office_planner_read','state':{'status':status,'output':output}}]}
    # Fleet Planner with no Office tool must not acquire Office results.
    fleet = [{'info': {'id':'new', 'role':'assistant'}, 'parts': [{'type':'text','text':'Fleet: 9 tasks'}]}]
    assert office_planner_evidence(fleet, set()) is None
    snapshot = json.dumps({'source':'office_planner','task_count':2,'tasks':[{'status':'open'}, {'status':'waiting'}]})
    # A count-and-describe response remains present; evidence is additive.
    mixed = message('completed',snapshot,'Two tasks: inspect the pump and call Sam.')
    evidence = office_planner_evidence([mixed], set())
    assert '2 total tasks' in evidence and '1 open, 1 waiting' in evidence
    assert mixed['parts'][0]['text'] == 'Two tasks: inspect the pump and call Sam.'
    assert 'unverified' in office_planner_evidence([message('error','HTTP 403','Zero')], set())
    assert 'invalid snapshot' in office_planner_evidence([message('completed',json.dumps({'source':'office_planner','task_count':9,'tasks':[]}),'Nine')], set())
    assert office_planner_evidence([mixed], {'new'}) is None


def test_source_check_precedes_but_does_not_replace_model_response():
    from api.opencode_runtime import source_first_messages
    rows = [{'role':'assistant', 'content':'Nine tasks; details follow.', 'reasoning':'reasoning'},
            {'role':'assistant', 'content':'Task details.'}]
    result = source_first_messages(rows, 'Office Planner source check: 7 total tasks. Model response unverified.')
    assert result[0]['content'].startswith('Office Planner source check: 7 total tasks.')
    assert result[0]['content'].endswith('Nine tasks; details follow.')
    assert result[1]['content'] == 'Task details.'
    assert rows[0]['content'] == 'Nine tasks; details follow.'
    assert source_first_messages(rows, None) == rows
    assert source_first_messages([], 'Tool failed; no verified count.')[0]['content'] == 'Tool failed; no verified count.'
