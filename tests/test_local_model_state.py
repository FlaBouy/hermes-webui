import json
from api import local_model_state as state

def test_only_loaded_language_instances_and_failure_clears(monkeypatch):
    payload={'models':[{'type':'llm','loaded_instances':[{'id':'120b'}]},{'type':'llm','loaded_instances':[]},{'type':'embedding','loaded_instances':[{'id':'embed'}]}]}
    class Response:
        status=200
        def read(self,*args):return json.dumps(payload).encode()
    class Connection:
        def __init__(self,*args,**kwargs):pass
        def request(self,*args):pass
        def getresponse(self):return Response()
        def close(self):pass
    monkeypatch.setattr(state.http.client,'HTTPConnection',Connection)
    monkeypatch.setattr(state,'_cached',None)
    assert state.observe_loaded_models()['loaded_models']==['120b']
    Response.status=503;monkeypatch.setattr(state,'_at',0)
    assert state.observe_loaded_models()=={'available':False,'loaded_models':[],'observed_at_ms':state._cached['observed_at_ms']}
