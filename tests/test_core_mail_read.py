from types import SimpleNamespace
from api.core_trip_tools import mail_evidence
from api import biggy_pa_sources as source

def test_mail_uses_existing_biggy_client_metadata_only(monkeypatch):
    calls=[]
    def value(data):return SimpleNamespace(execute=lambda **kw:data)
    class Messages:
        def list(self,**kw):calls.append(('list',kw));return value({'messages':[{'id':'abc123'}],'nextPageToken':'more'})
        def get(self,**kw):calls.append(('get',kw));return value({'id':'abc123','payload':{'headers':[{'name':'Subject','value':'A real subject'}]},'snippet':'Short snippet'})
    user=SimpleNamespace(getProfile=lambda **kw:value({'emailAddress':'flabouy@gmail.com'}),messages=lambda:Messages())
    monkeypatch.setattr(source,'_hermes_home',lambda:SimpleNamespace(name='biggy'))
    monkeypatch.setattr(source,'_require_scope',lambda scope:None)
    monkeypatch.setattr(source,'_google_service',lambda *args:SimpleNamespace(users=lambda:user))
    result=mail_evidence('in:inbox',3)
    assert result['outcome']=='ok' and result['bounds']['more_matches']
    assert calls[0][1]['maxResults']==3
    assert calls[1][1]['format']=='metadata'
    assert calls[1][1]['metadataHeaders']==['From','Subject','Date']
    assert result['bounds']['mutation']=='forbidden' and result['side_effect']=='none'

def test_mail_connection_failure_never_claims_empty_or_exports_error(monkeypatch):
    monkeypatch.setattr(source,'_hermes_home',lambda:SimpleNamespace(name='biggy'))
    def fail(*args):raise RuntimeError('private provider detail')
    monkeypatch.setattr(source,'_require_scope',fail)
    result=mail_evidence('in:inbox',3)
    assert result['outcome']=='unavailable'
    assert 'private provider detail' not in str(result)
