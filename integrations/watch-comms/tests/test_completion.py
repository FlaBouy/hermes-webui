import json
from api import biggy_gpt as gpt
from test_conversation import invoke

def test_direct_terminal_is_one_atomic_receipt(tmp_path,monkeypatch):
    saves=[]; original=gpt._save
    def save(path,value):
        if isinstance(value,gpt._ScopedJournal):
            row=value['requests'].get('test-request',{})
            if row.get('state')=='completed':saves.append(bool(row.get('conversation_direct')))
        return original(path,value)
    monkeypatch.setattr(gpt,'_save',save)
    result,_=invoke(tmp_path,monkeypatch,'hello')
    assert result['delivery_state']=='completed'
    assert saves==[True]
    row=json.loads((tmp_path/'conversation.json').read_text())['requests']['test-request']
    assert row['state']=='completed' and row['conversation_direct'] is True

def test_failed_terminal_save_never_returns_completed(tmp_path,monkeypatch):
    original=gpt._save
    def save(path,value):
        if value.get('requests',{}).get('test-request',{}).get('state')=='completed':raise OSError('simulated durable write failure')
        return original(path,value)
    monkeypatch.setattr(gpt,'_save',save)
    result,_=invoke(tmp_path,monkeypatch,'hello')
    assert result['delivery_state']!='completed'
    assert json.loads((tmp_path/'conversation.json').read_text())['requests']['test-request']['state']!='completed'
