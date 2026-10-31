"""Isolated actual-function checks; no application import, real auth or requests."""
import ast,json,hashlib,ipaddress,sys,types
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
class Headers(dict):
 def get_content_type(self):return 'application/json'
def handler(raw='superseded',replacement='current',csrf='csrf:current'):
 h=types.SimpleNamespace(raw=raw,headers=Headers(Origin='https://fixture',**{'X-Hermes-CSRF-Token':csrf}))
 if replacement is not None:h._trusted_auth_session_cookie_value=replacement
 return h
def auth_modules(enabled=True):
 a=types.ModuleType('api.auth');a.is_auth_enabled=lambda:enabled;a.parse_cookie=lambda h:h.raw;a.verify_session=lambda c:c in {'current','password'};a.get_session_info=lambda c:{'auth_type':'trusted'}if a.verify_session(c)else None;a.csrf_token_for_session=lambda c:'csrf:'+c;a.verify_csrf_token=lambda c,t:a.verify_session(c)and t=='csrf:'+c
 local=types.ModuleType('api.local_trust');local.anonymous_local_browser_allowed=lambda _:False;local.classify_tailscale_serve=lambda _:{'trusted':False};local.classify_local_trust=lambda _:{'trusted':False,'peer':'203.0.113.2'}
 return {'api':types.ModuleType('api'),'api.auth':a,'api.local_trust':local}
def function(rel,name,scope):
 tree=ast.parse((ROOT/rel).read_text());node=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name==name);exec(compile(ast.Module(body=[node],type_ignores=[]),rel,'exec'),scope);return scope[name]
def run():
 checks=[]
 with patch.dict(sys.modules,auth_modules()):
  chief=function('api/chief_gui/proxy.py','owner_context',{'hashlib':hashlib,'json':json,'ipaddress':ipaddress,'ORIGIN':'https://fixture','LOCAL_ORIGINS':set()})
  brief=function('api/pa_brief_http.py','session_csrf_token',{})
  assert chief(handler())==hashlib.sha256(b'current').hexdigest();assert brief(handler())=='csrf:current';checks.append('current middleware session takes precedence over superseded cookie')
  assert brief(handler(raw='password',replacement=None))=='csrf:password';checks.append('ordinary valid cookie still works')
  assert brief(handler(raw='password',replacement='invalid'))=='';assert brief(handler(raw=None,replacement=None))=='';checks.append('invalid and absent identity remain refused')
  for h in [handler(csrf='bad'),handler(replacement='invalid'),handler(raw=None,replacement=None)]:
   try:chief(h)
   except PermissionError:pass
   else:raise AssertionError('unqualified Chief request accepted')
  checks.append('invalid CSRF and missing/invalid identity remain refused')
  for rel,name in [('api/content_poc.py','view'),('api/content_runtime.py','owner_view')]:
   tree=ast.parse((ROOT/rel).read_text());node=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name==name);stop=next(i for i,n in enumerate(node.body)if isinstance(n,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='path'for t in n.targets));node.body=node.body[:stop]+[ast.Return(value=ast.Name(id='token',ctx=ast.Load()))];ast.fix_missing_locations(node);scope={'Unavailable':RuntimeError,'core':types.SimpleNamespace(Unavailable=RuntimeError)};exec(compile(ast.Module(body=[node],type_ignores=[]),rel,'exec'),scope);assert scope[name](handler(),None)=='csrf:current';checks.append(rel+' actual token prefix')
  tree=ast.parse((ROOT/'api/routes.py').read_text());node=next(n for n in ast.walk(tree)if isinstance(n,ast.If)and isinstance(n.test,ast.Call)and isinstance(n.test.func,ast.Name)and n.test.func.id=='is_auth_enabled'and any(isinstance(x,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='csrf_token'for t in x.targets)for x in ast.walk(n))and any(isinstance(x,ast.Call)and isinstance(x.func,ast.Name)and x.func.id=='parse_cookie'for x in ast.walk(n)));scope={k:getattr(sys.modules['api.auth'],k)for k in ['is_auth_enabled','parse_cookie','verify_session','csrf_token_for_session']};scope.update(handler=handler(),csrf_token='');exec(compile(ast.Module(body=[node],type_ignores=[]),'index-prefix','exec'),scope);assert scope['csrf_token']=='csrf:current';checks.append('actual index-shell token selection')
 with patch.dict(sys.modules,auth_modules(enabled=False)):
  brief=function('api/pa_brief_http.py','session_csrf_token',{});assert brief(handler())=='';checks.append('auth-disabled shell does not fabricate token')
 print(json.dumps({'passed':len(checks),'checks':checks,'live_requests':0,'real_sessions':0},indent=2))
if __name__=='__main__':run()
