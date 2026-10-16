"""Real Armory state/protocol semantics on isolated synthetic files/transports."""
import importlib.util
import json
import os
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('armory_functions',ROOT/'api/biggy_armory_connections.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
CURATED=[{'id':'cfdocs','name':'Cloudflare docs','description':'Documentation','auth_type':'none','endpoint':'https://docs.mcp.cloudflare.com/mcp','custom':False,'revision':0,'state':'saved','verification':None}]

class Remote:
    def __init__(self):self.calls=[];self.fail=False
    def __call__(self,url,payload=None,headers=None,**kwargs):
        self.calls.append((url,payload,headers,kwargs))
        if kwargs.get('registry'):
            return 200,{},json.dumps({'servers':[{'server':{'name':'org/Test','description':'Test remote','remotes':[{'url':'https://tools.example.com/mcp'}]}},{'server':None}]}).encode()
        if self.fail:return 401,{},b'{}'
        method=payload['method']
        if method=='initialize':result={'protocolVersion':'2025-06-18','capabilities':{'tools':{}},'serverInfo':{'name':'fixture','version':'1'}}
        elif method=='notifications/initialized':return 202,{},b''
        elif method=='tools/list':result={'tools':[{'name':'search_docs','inputSchema':{'type':'object'}}]}
        else:raise AssertionError('Unexpected provider operation')
        return 200,{'mcp-session-id':'fixture-session'},json.dumps({'jsonrpc':'2.0','id':payload['id'],'result':result}).encode()


def test_browse_and_save_never_probe_and_survive_reload(tmp_path):
    remote=Remote();service=m.Service(tmp_path/'armory.json',CURATED,transport=remote)
    assert len(service.catalog()['cards'])==1
    row=service.mutate('custom',{'name':'Public','description':'Fixture','endpoint':'https://tools.example.com/mcp','public_endpoint':True})
    assert not remote.calls and row['state']=='saved' and row['endpoint_redacted']=='tools.example.com' and 'endpoint' not in row
    reloaded=m.Service(tmp_path/'armory.json',CURATED,transport=remote)
    assert len(reloaded.catalog()['cards'])==2
    assert os.stat(tmp_path/'armory.json').st_mode&0o777==0o600


def test_protocol_validation_pause_disconnect_and_failed_revalidation(tmp_path):
    remote=Remote();service=m.Service(tmp_path/'armory.json',CURATED,transport=remote)
    row=service.mutate('validate',{'id':'cfdocs','revision':0})
    assert row['state']=='validated' and row['verification']['tool_count']==1
    assert [call[1]['method'] for call in remote.calls]==['initialize','notifications/initialized','tools/list']
    assert remote.calls[1][2]['Mcp-Session-Id']=='fixture-session'
    remote.fail=True
    with pytest.raises(m.Refused):service.mutate('validate',{'id':'cfdocs','revision':1})
    row=service.catalog()['cards'][0];assert row['state']=='attention' and row['verification'] is None
    row=service.mutate('pause',{'id':'cfdocs','revision':2});assert row['state']=='paused'
    before=len(remote.calls)
    with pytest.raises(m.Refused):service.mutate('validate',{'id':'cfdocs','revision':3})
    assert len(remote.calls)==before
    row=service.mutate('resume',{'id':'cfdocs','revision':3});assert row['state']=='saved'
    row=service.mutate('disconnect',{'id':'cfdocs','revision':4});assert row['verification'] is None


def test_registry_search_add_detail_persistence_and_stale_edit(tmp_path):
    remote=Remote();service=m.Service(tmp_path/'armory.json',CURATED,transport=remote)
    result=service.search('Test');assert len(result['results'])==1
    assert '/v0.1/servers?' in remote.calls[0][0] and 'version=latest' in remote.calls[0][0]
    row=service.add_search_result({'registry_id':result['results'][0]['registry_id']})
    assert row['name']=='Test' and row['state']=='saved'
    with pytest.raises(m.Refused):service.mutate('edit',{'id':row['id'],'revision':0,'name':'Changed','description':'Changed'})
    row=service.mutate('edit',{'id':row['id'],'revision':1,'name':'Changed','description':'Changed'})
    assert row['name']=='Changed'
    service.mutate('remove',{'id':row['id'],'revision':2});assert len(service.catalog()['cards'])==1
    with pytest.raises(m.Refused):service.add_search_result({'registry_id':'forged'})


@pytest.mark.parametrize('url',['http://example.com/mcp','https://127.0.0.1/mcp','https://localhost/mcp','https://u:p@example.com/mcp','https://example.com/mcp?token=secret','https://example.com/api/mcp/opaque-secret','https://example.com/mcp#secret'])
def test_reject_private_or_credential_endpoints(url):
    with pytest.raises(m.Refused):m.endpoint(url)


def test_private_dns_and_mixed_dns_refused(monkeypatch):
    monkeypatch.setattr(m.socket,'getaddrinfo',lambda *a,**k:[(2,1,6,'',('93.184.216.34',443)),(2,1,6,'',('10.0.0.1',443))])
    with pytest.raises(m.Refused):m.public_addresses('example.com')


def test_http_success_is_not_mcp_validation_and_corrupt_store_preserved(tmp_path):
    with pytest.raises(m.Refused):m.verify_mcp('https://example.com/mcp',lambda *a,**k:(200,{},b'{"ok":true}'))
    p=tmp_path/'armory.json';p.write_text('{bad')
    with pytest.raises(m.Refused):m.Service(p,CURATED).catalog()
    assert p.read_text()=='{bad'
    p.write_bytes(b'x'*1048577)
    with pytest.raises(m.Refused):m.Service(p,CURATED).catalog()
    assert p.stat().st_size==1048577


def test_http_profile_guard_and_csrf_before_body_or_operation(monkeypatch,tmp_path):
    import sys,types,ast
    profiles=types.ModuleType('api.profiles')
    profiles.get_active_profile_name=lambda:'other'
    profiles.get_active_hermes_home=lambda: (_ for _ in ()).throw(AssertionError('Other profile home accessed'))
    monkeypatch.setitem(sys.modules,'api.profiles',profiles)
    monkeypatch.setitem(sys.modules,'api.biggy_armory_connections',m)
    catalog_spec=importlib.util.spec_from_file_location('api.biggy_armory',ROOT/'api/biggy_armory.py')
    catalog=importlib.util.module_from_spec(catalog_spec);catalog_spec.loader.exec_module(catalog);monkeypatch.setitem(sys.modules,'api.biggy_armory',catalog)
    http_spec=importlib.util.spec_from_file_location('api.biggy_armory_http',ROOT/'api/biggy_armory_http.py')
    http=importlib.util.module_from_spec(http_spec);http_spec.loader.exec_module(http)
    from urllib.parse import urlparse
    respond=lambda handler,payload,status=200:(status,payload)
    assert http.handle(None,urlparse('/api/biggy/armory/catalog'),'GET',None,respond)[0]==403
    # Run actual route body until existing CSRF rejection. No body/store/network allowed.
    tree=ast.parse((ROOT/'api/routes.py').read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='handle_post')
    class Diagnostics:
        @staticmethod
        def maybe_start(*args,**kwargs):return None
    namespace={'RequestDiagnostics':Diagnostics,'logger':None,'_handle_biggy_workspace_embed':lambda *a:False,'_csrf_exempt_path':lambda p:False,'_check_csrf':lambda h:False,'_csrf_rejection_error':lambda h:'CSRF rejected','j':respond}
    exec(compile(ast.Module(body=[function],type_ignores=[]),'api/routes.py','exec'),namespace)
    status,body=namespace['handle_post'](object(),urlparse('/api/biggy/armory/custom'))
    assert status==403 and body['error']=='CSRF rejected'
