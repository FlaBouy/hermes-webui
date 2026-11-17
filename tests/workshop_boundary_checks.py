import io,json,os,sys,tempfile,threading,time,types,unittest,uuid
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from api import workshop_gateway as g
from api.workshop_service import Store
from api.workshop_scene import fixture,LIMITS

class Handler:
 command='GET'
 def __init__(self,path='',body=None,headers=None):
  self.command='POST' if body is not None else 'GET';self.path=path;raw=json.dumps(body,separators=(',',':')).encode() if body is not None else b''
  self.headers={'Host':'127.0.0.1:8790','Content-Length':str(len(raw)),**({'Origin':'http://127.0.0.1:8790','Content-Type':'application/json'} if body is not None else {}),**(headers or {})};self.rfile=io.BytesIO(raw);self.wfile=io.BytesIO();self.out={};self.server=types.SimpleNamespace(server_port=8790)
 def send_response(self,s):self.status=s
 def send_header(self,k,v):self.out[k]=v
 def end_headers(self):pass

class Auth(unittest.TestCase):
 def setUp(self):
  self.info={'bound_profile':'biggy'}
  self.auth=types.SimpleNamespace(parse_cookie=lambda h:'signed-test',get_session_info=lambda c:self.info,is_auth_enabled=lambda:True,verify_csrf_token=lambda c,t:t=='yes')
  self.profile=types.SimpleNamespace(get_active_profile_name=lambda:'biggy')
  self.owner=types.SimpleNamespace(account_scope=lambda h:'owner-a')
  self.routes=types.SimpleNamespace(_check_csrf=lambda h:h.headers.get('X-Test-CSRF')=='yes')
  self.patch=patch.dict(sys.modules,{'api.auth':self.auth,'api.profiles':self.profile,'api.paperclip_attention_notifications':self.owner,'api.routes':self.routes});self.patch.start()
 def tearDown(self):self.patch.stop()
 def test_signed_owner(self):self.assertEqual(g.principal(Handler())[:2],('owner-a','biggy'))
 def test_missing_signed_session(self):
  self.info=None
  with self.assertRaises(PermissionError):g.principal(Handler())
 def test_cross_profile(self):
  self.info={'bound_profile':'other'}
  with self.assertRaises(PermissionError):g.principal(Handler())
 def test_origin_host_null_and_csrf(self):
  for headers in [{'Origin':'null'},{'Origin':'https://evil.invalid'},{'Host':'evil.invalid'},{'Sec-Fetch-Site':'cross-site'}]:
   with self.assertRaises(PermissionError):g.principal(Handler(headers=headers))
  with self.assertRaises(PermissionError):g.principal(Handler(body={}))
  self.assertEqual(g.principal(Handler(body={},headers={'X-Hermes-CSRF-Token':'yes'}))[:2],('owner-a','biggy'))

class Gateway(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);g._leases.clear();self.env=patch.dict(os.environ,{'BIGGY_WORKSHOP_ENABLED':'1'});self.env.start();self.st=patch.object(g,'store',return_value=self.store);self.st.start();self.pr=patch.object(g,'principal',return_value=('owner-a','biggy','signed-session'));self.pr.start()
 def tearDown(self):self.pr.stop();self.st.stop();self.env.stop();self.tmp.cleanup()
 def call(self,path,body=None,headers=None):
  from urllib.parse import urlsplit
  h=Handler(g.PREFIX+path,body,headers);g.handle(h,urlsplit(h.path));return h,json.loads(h.wfile.getvalue()) if h.out.get('Content-Type')=='application/json' else h.wfile.getvalue()
 def test_stale_lease_rejected_after_open_and_close(self):
  _,first=self.call('open',{});_,second=self.call('open',{})
  h,_=self.call('jobs',headers={'X-Workshop-Lease':first['lease']});self.assertEqual(h.status,403)
  h,_=self.call('jobs',headers={'X-Workshop-Lease':second['lease']});self.assertEqual(h.status,200)
  self.call('close',{},headers={'X-Workshop-Lease':second['lease']});h,_=self.call('jobs',headers={'X-Workshop-Lease':second['lease']});self.assertEqual(h.status,403)
 def test_quota_and_spoofed_fields(self):
  _,lease=self.call('open',{});headers={'X-Workshop-Lease':lease['lease']}
  h,_=self.call('jobs',{'kind':'machine','operation':uuid.uuid4().hex,'owner':'other'},headers);self.assertEqual(h.status,400)
  h,_=self.call('jobs',{'kind':'machine','operation':uuid.uuid4().hex},{**headers,'Content-Length':'9999999'});self.assertEqual(h.status,400)
  h,_=self.call('jobs',{'kind':'machine','operation':uuid.uuid4().hex},{**headers,'Transfer-Encoding':'chunked'});self.assertEqual(h.status,400)
 def test_default_off(self):
  with patch.dict(os.environ,{'BIGGY_WORKSHOP_ENABLED':'0'}):h,_=self.call('capabilities');self.assertEqual(h.status,404)
 def test_renderer_headers(self):
  from urllib.parse import urlsplit
  h=Handler('/static/workshop/renderer.html');g.handle(h,urlsplit(h.path));self.assertEqual(h.status,200)
  c=h.out['Content-Security-Policy'];self.assertIn("connect-src 'none'",c);self.assertIn('sandbox allow-scripts',c);self.assertNotIn('allow-same-origin',c);self.assertNotIn('unsafe-eval',c)

class FakeConnection:
 blocking=False;malformed=False;calls=[]
 def __init__(self,*a,**kw):self.sock=self;self.stop=threading.Event();self.step=0
 def request(self,method,path,**kw):self.step+=1;self.calls.append((method,path,kw.get('headers',{})))
 def getresponse(self):return self
 @property
 def status(self):return 200
 def read(self,n):
  if self.step==1:return json.dumps({'data':[{'id':'local-test','state':'loaded','type':'llm'}]}).encode()
  if self.blocking:
   self.stop.wait(3)
   if self.stop.is_set():raise OSError('closed')
  text='bad JSON' if self.malformed else json.dumps(fixture('machine'))
  return json.dumps({'choices':[{'message':{'content':text},'finish_reason':'stop'}],'model':'local-test','usage':{'total_tokens':100}}).encode()
 def shutdown(self,*a):self.stop.set()
 def close(self):self.stop.set()

class ModelBoundary(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.s=Store(self.tmp.name,'local-test');self.p=('owner','biggy','session');FakeConnection.calls=[];FakeConnection.blocking=False;FakeConnection.malformed=False;self.patch=patch('api.workshop_service.http.client.HTTPConnection',FakeConnection);self.patch.start()
 def tearDown(self):self.patch.stop();self.tmp.cleanup()
 def create(self):return self.s.create(self.p,{'kind':'generate','prompt':'synthetic','operation':uuid.uuid4().hex})
 def wait(self,r):
  for _ in range(100):
   r=self.s.get(self.p,r['id'])
   if r['state'] not in ('queued','running','cancel_requested'):return r
   time.sleep(.02)
  self.fail('did not settle')
 def test_malformed_no_retry_or_fallback(self):
  FakeConnection.malformed=True;r=self.wait(self.create());self.assertEqual(r['state'],'failed');self.assertEqual(len(FakeConnection.calls),2);self.assertTrue(all('Authorization' not in h for _,_,h in FakeConnection.calls))
 def test_active_quota_cancel_transport_unknown(self):
  FakeConnection.blocking=True;r=self.create()
  for _ in range(100):
   if len(FakeConnection.calls)==2:break
   time.sleep(.01)
  with self.assertRaises(ValueError):self.create()
  self.s.action(self.p,r['id'],{'action':'cancel','revision':1});r=self.wait(r);self.assertEqual(r['state'],'interrupted');self.assertIsNone(r['scene']);self.assertIn('unverified',r['error'])
 def test_deadline(self):
  FakeConnection.blocking=True
  with patch.dict(LIMITS,{'generation_seconds':.1}):r=self.wait(self.create())
  self.assertEqual(r['state'],'interrupted');self.assertLess(r['elapsed_seconds'],1)
if __name__=='__main__':unittest.main(verbosity=2)
