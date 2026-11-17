from email.message import Message
from http.cookies import SimpleCookie
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlsplit
import json
import pytest
from api.security_gate import http
from tests.test_security_gate_local_runtime import login,prepare,ORIGIN,expected

@pytest.fixture
def gate_http(local_gate,monkeypatch):
    e=local_gate;monkeypatch.setattr(http,'runtime',lambda:e.runtime)
    responses=[]
    def reply(handler,payload,status=200,extra_headers=None,**kwargs):responses.append((status,payload,extra_headers or {}))
    monkeypatch.setattr('api.helpers.j',reply)
    def call(path,*,method='GET',data=None,cookie='',csrf='',origin=ORIGIN,extra_headers=None):
        headers=Message();headers['Host']='127.0.0.1:8790'
        if cookie:headers['Cookie']=http.COOKIE+'='+cookie
        if csrf:headers['X-Biggy-Gate-CSRF']=csrf
        raw=b''
        if method=='POST':
            raw=json.dumps(data).encode();headers['Content-Type']='application/json';headers['Content-Length']=str(len(raw))
            if origin is not None:headers['Origin']=origin
        for key,value in extra_headers or []:headers[key]=value
        handler=SimpleNamespace(headers=headers,rfile=BytesIO(raw));http.handle(handler,urlsplit('/api/biggy/security-gate/'+path),method);return responses.pop()
    return e,call

def test_access_has_no_private_content_or_provider_acquisition(gate_http):
    e,call=gate_http;status,body,headers=call('access')
    assert status==200 and body['signed_in'] is False and body['csrf'] is None and body['external_export'] is False
    assert not e.calls and not e.scans

@pytest.mark.parametrize('origin',[None,'null','https://foreign.example.invalid'])
def test_login_requires_exact_origin_before_verifier_or_provider(gate_http,origin):
    e,call=gate_http;status,_,_=call('session',method='POST',data={'password':'synthetic-only-fixture-password'},origin=origin)
    assert status==403 and not e.calls

@pytest.mark.parametrize('key,value',[('Origin',ORIGIN),('Host','127.0.0.1:8790'),('Content-Length','2')])
def test_duplicate_security_headers_are_refused(gate_http,key,value):
    e,call=gate_http;status,_,_=call('session',method='POST',data={'password':'synthetic-only-fixture-password'},extra_headers=[(key,value)])
    assert status==403 and not e.calls

@pytest.mark.parametrize('path',['export','send','payment','activate'])
def test_no_external_effect_route_exists(gate_http,path):
    e,call=gate_http
    for method in ['GET','POST']:
        status,body,_=call(path,method=method,data={});assert status==403 and body['external_export'] is False
    assert not e.calls and not e.scans

def test_login_creates_separate_bound_cookie_and_logout_revokes_it(gate_http):
    e,call=gate_http;status,body,headers=call('session',method='POST',data={'password':'synthetic-only-fixture-password'})
    assert status==200 and body['signed_in'] and 'HttpOnly' in headers['Set-Cookie'] and 'SameSite=Strict' in headers['Set-Cookie'] and 'Max-Age=900' in headers['Set-Cookie']
    c=SimpleCookie();c.load(headers['Set-Cookie']);cookie=c[http.COOKIE].value
    assert call('access',cookie=cookie)[1]['signed_in']
    assert call('logout',method='POST',data={},cookie=cookie,csrf=body['csrf'])[0]==200
    assert not call('access',cookie=cookie)[1]['signed_in']

def test_prepare_requires_gate_csrf_not_only_main_session(gate_http):
    e,call=gate_http;cookie,csrf=login(e);e.calls.clear()
    status,_,_=call('prepare',method='POST',data={'thread':'thread1','expected':expected(e)},cookie=cookie)
    assert status==403 and not e.calls

@pytest.mark.parametrize('reviewed',[None,False,'true',1])
def test_explicit_review_acknowledgment_is_required(gate_http,reviewed):
    e,call=gate_http;cookie,csrf=login(e);candidate=prepare(e,cookie,csrf)
    data={'id':candidate['id'],'preview_hash':candidate['preview_hash'],'password':'synthetic-only-fixture-password'}
    if reviewed is not None:data['reviewed']=reviewed
    status,_,_=call('review',method='POST',data=data,cookie=cookie,csrf=csrf)
    assert status==403 and e.runtime.store.preview(candidate['id'])['state']=='STAGED'

def test_complete_http_prepare_review_has_no_transmission(gate_http):
    e,call=gate_http;cookie,csrf=login(e)
    status,candidate,_=call('prepare',method='POST',data={'thread':'thread1','expected':expected(e)},cookie=cookie,csrf=csrf)
    assert status==200 and 'alice@' not in candidate['payload'] and not candidate['external_export']
    status,body,_=call('review',method='POST',data={'id':candidate['id'],'preview_hash':candidate['preview_hash'],'password':'synthetic-only-fixture-password','reviewed':True},cookie=cookie,csrf=csrf)
    assert status==200 and body=={'state':'reviewed_locally','external_export':False}
    assert e.monitor.snapshot()['counts']['sent']==0

# Explicit fixture re-export is required for pytest and preserved by lint.
from tests.test_security_gate_local_runtime import local_gate as local_gate
