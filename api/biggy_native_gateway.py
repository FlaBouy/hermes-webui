"""Opt-in native mount: existing Biggy auth/profile/CSRF; fixed private backend."""
import os,json,http.client,re,time
from urllib.parse import urlsplit
PREFIX='/biggy-native/'
MAX_BODY=262144;MAX_RESPONSE=32*1024*1024

def _capability():
 path=os.environ['BIGGY_NATIVE_CAPABILITY_FILE']
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  st=os.fstat(fd)
  if st.st_uid!=os.getuid() or st.st_mode & 0o077:raise ValueError('Private capability permissions required')
  value=os.read(fd,129).decode('ascii').strip()
  if not re.fullmatch(r'[a-f0-9]{64}',value):raise ValueError('Invalid native capability')
  return value
 finally:os.close(fd)

def _reply(h,status,message):
 h.close_connection=True
 b=json.dumps({'error':message}).encode();h.send_response(status);h.send_header('Connection','close');h.send_header('Content-Type','application/json');h.send_header('Content-Length',str(len(b)));h.end_headers();
 if h.command!='HEAD':h.wfile.write(b)
 return True

def handle(h,parsed):
 if not parsed.path.startswith(PREFIX):return False
 from api.auth import is_auth_enabled
 from api.profiles import get_active_profile_name
 from api.routes import _check_csrf, _check_same_origin_browser_request
 # Called only after the owning Handler's unmodified check_auth.
 try:
  c=json.load(open(os.environ['BIGGY_NATIVE_CONFIG']))
  u=urlsplit(c['hostOrigin']);port=int(os.environ['BIGGY_NATIVE_BACKEND_PORT']);cap=_capability()
  assert c.get('enabled') is True and c.get('mountPath')==PREFIX and c['nativeOrigin']==c['hostOrigin']
  assert u.scheme=='https' and not u.username and not u.password and u.path=='' and not u.query and not u.fragment
  assert u.hostname in ('127.0.0.1','smedley.tail061f03.ts.net') and 1024<=port<=65535 and len(cap)>=32
 except Exception:return _reply(h,503,'Native mount is disabled or invalid')
 if not is_auth_enabled() or get_active_profile_name()!='biggy' or h.headers.get('Host')!=u.netloc:return _reply(h,403,'Native mount is unavailable for this host/profile')
 if h.headers.get('Origin') not in (None,c['hostOrigin']):return _reply(h,403,'Native origin rejected')
 if parsed.path==PREFIX+'__host/csrf':
  if h.command!='GET':return _reply(h,405,'GET required')
  from api.auth import parse_cookie,csrf_token_for_session
  value=getattr(h,'_trusted_auth_session_cookie_value',None) or parse_cookie(h)
  data=json.dumps({'csrfToken':csrf_token_for_session(value or '') or ''}).encode()
  h.send_response(200);h.send_header('Content-Type','application/json');h.send_header('Cache-Control','no-store');h.send_header('Content-Length',str(len(data)));h.end_headers();h.wfile.write(data);return True
 if re.match(r'^/biggy-native/api/route(?:[/.]|$)', parsed.path, re.I):
  if parsed.path!=PREFIX+'api/route':return _reply(h,404,'Use the canonical Mapbox route path')
  if not _check_same_origin_browser_request(h,require_provenance=True):return _reply(h,403,'Native Mapbox route requires the authenticated display origin')
  from api.biggy_native_mapbox import handle as mapbox_route
  status,payload=mapbox_route(h,parsed)
  data=json.dumps(payload,separators=(',',':'),allow_nan=False).encode()
  h.send_response(status);h.send_header('Content-Type','application/json');h.send_header('Cache-Control','no-store');h.send_header('Content-Length',str(len(data)))
  if status==429:h.send_header('Retry-After','1')
  h.end_headers()
  if h.command!='HEAD':h.wfile.write(data)
  return True
 path=parsed.path
 if '%' in path or '\\' in path or '//' in path or any(x in ('.','..') for x in path.split('/')) or parsed.scheme or parsed.netloc:return _reply(h,400,'Invalid native path')
 if h.command not in ('GET','HEAD','POST','PUT','PATCH','DELETE'):return _reply(h,405,'Unsupported native method')
 if h.command not in ('GET','HEAD') and not _check_csrf(h):return _reply(h,403,'CSRF rejected')
 try:
  if h.headers.get('Transfer-Encoding'):return _reply(h,400,'Transfer encoding rejected')
  length=int(h.headers.get('Content-Length','0'));assert 0<=length<=MAX_BODY
 except Exception:return _reply(h,413,'Native request too large')
 body=h.rfile.read(length) if length else None
 # Deliberate allowlist: no Cookie, Authorization, CSRF or forwarded identity.
 headers={k:h.headers[k] for k in ('Accept','Content-Type','Range','If-Range','If-None-Match','If-Modified-Since') if h.headers.get(k)}
 headers.update({'Host':f'127.0.0.1:{port}','X-Biggy-Native-Capability':cap,'Accept-Encoding':'identity'})
 target=path+(('?'+parsed.query) if parsed.query else '')
 connection=http.client.HTTPConnection('127.0.0.1',port,timeout=25)
 try:
  connection.request(h.command,target,body=body,headers=headers);response=connection.getresponse()
  if response.status==200 and response.getheader('Content-Type','').split(';')[0]=='text/event-stream':
   h.send_response(200);h.send_header('Content-Type','text/event-stream');h.send_header('Cache-Control','no-store');h.send_header('Connection','close');h._skip_default_csp_report_only_once=True;h.end_headers();h.close_connection=True
   deadline=time.monotonic()+60;total=0
   try:
    while time.monotonic()<deadline:
     line=response.readline(262145)
     if not line:break
     total+=len(line)
     if len(line)>262144 or total>MAX_RESPONSE:break
     # GhostMaps catalog uses IDs/versions; defensively scope native URL values.
     if line.startswith(b'data: '):line=line.replace(b'"/api/',b'"/biggy-native/api/')
     h.wfile.write(line);h.wfile.flush()
   except (OSError,http.client.HTTPException):pass
   return True
  data=response.read(MAX_RESPONSE+1)
  if len(data)>MAX_RESPONSE:return _reply(h,502,'Native response exceeded limit')
  if 300<=response.status<400 and response.status!=304:return _reply(h,502,'Native redirects are not forwarded')
  content=response.getheader('Content-Type','application/octet-stream')
  # Explicit native provider URL values emitted by upstream JSON/HLS stay mounted.
  if 'json' in content:
   def mounted(v):
    if isinstance(v,str) and v.startswith('/api/'):return PREFIX.rstrip('/')+v
    if isinstance(v,list):return [mounted(x) for x in v]
    if isinstance(v,dict):return {k:mounted(x) for k,x in v.items()}
    return v
   try:data=json.dumps(mounted(json.loads(data))).encode()
   except (ValueError,UnicodeError):pass
  elif 'mpegurl' in content.lower():data=data.replace(b'/api/cctv/',b'/biggy-native/api/cctv/')
  h.send_response(response.status)
  for key in ('Content-Type','Cache-Control','Last-Modified','Accept-Ranges','Content-Range','Content-Security-Policy','X-Content-Type-Options','Retry-After','X-Cache','X-Cache-Status','X-CCTV-Source','X-CCTV-Session','X-OpenSky-Auth','X-OpenSky-Auth-Mode-Used','X-OpenSky-Auth-Reason'):
   value=response.getheader(key)
   if value:h.send_header(key,value)
  # Native document CSP is route-scoped; host pages retain their original policy.
  h._skip_default_csp_report_only_once=True
  h.send_header('Content-Length',response.getheader('Content-Length','0') if h.command=='HEAD' else str(len(data)));h.end_headers();
  if h.command!='HEAD':h.wfile.write(data)
  return True
 except (OSError,http.client.HTTPException):return _reply(h,503,'Native backend unavailable')
 finally:connection.close()
