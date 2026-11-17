"""Paperclip installed app: existing Biggy owner auth -> private Unix socket.
No new credentials, TCP listener, provider dispatch or scope authority.
"""
from __future__ import annotations
import http.client,json,socket,threading,subprocess,os,re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
SOCKET='/tmp/paperclip-rick-t_e87709d4/application.sock'
_START_LOCK=threading.Lock()
_START_SCRIPT='/Users/rick/Documents/Codex/2026-10-29/task/outputs/install/start_application.py'
def ensure_application():
 if Path(SOCKET).exists():return
 with _START_LOCK:
  if Path(SOCKET).exists():return
  # The same installed application only; no request fields, credentials or worker launcher.
  subprocess.run(['/usr/bin/python3',_START_SCRIPT],cwd=str(Path(_START_SCRIPT).parent),env={'PATH':'/usr/bin:/bin','HOME':str(Path(_START_SCRIPT).parent/'application/home'),'LANG':'C'},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=40,check=True)
class UnixConnection(http.client.HTTPConnection):
 def connect(self):
  self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.settimeout(self.timeout);self.sock.connect(SOCKET)
def handle(handler,parsed,method):
 from api.auth import check_auth,is_auth_enabled
 from api.profiles import get_active_profile_name
 from api.routes import j,_check_csrf,_csrf_rejection_error
 from api.paperclip_attention_notifications import PATH as attention_path, handle as attention_handle
 if parsed.path==attention_path:
  if not is_auth_enabled():return j(handler,{'error':'Existing Biggy owner authentication required'},status=403)
  if not check_auth(handler,parsed):return True
  if get_active_profile_name()!='biggy':return j(handler,{'error':'Existing Biggy owner authentication required'},status=403)
  return attention_handle(handler,parsed,method,respond=j,connection=UnixConnection)
 if not is_auth_enabled() or not check_auth(handler,parsed) or get_active_profile_name()!='biggy':return j(handler,{'error':'Existing Biggy owner authentication required'},status=403)
 if method not in {'GET','HEAD','POST','PATCH','DELETE','PUT'}:return j(handler,{'error':'Unsupported method'},status=405)
 if method not in {'GET','HEAD'} and not _check_csrf(handler):return j(handler,{'error':_csrf_rejection_error(handler)},status=403)
 p=parsed.path
 if p=='/paperclip':
  handler.send_response(302);handler.send_header('Location','/paperclip/');handler.send_header('Content-Length','0');handler.end_headers();return True
 if p.startswith('/paperclip/internal/'):return j(handler,{'error':'Unknown application path'},status=404)
 if not p.startswith('/paperclip/') or '\\' in p or any(v in p.lower() for v in ['%2f','%5c','%2e']):return j(handler,{'error':'Invalid application path'},status=400)
 target=p[len('/paperclip'):]+('?' + parsed.query if parsed.query else '')
 try:length=int(handler.headers.get('Content-Length','0'))
 except ValueError:return j(handler,{'error':'Invalid body length'},status=400)
 if not 0<=length<=262144:return j(handler,{'error':'Body too large'},status=413)
 body=handler.rfile.read(length) if length else None
 headers={k:handler.headers[k] for k in ['Host','Origin','Referer','Accept','Content-Type','If-None-Match','If-Modified-Since'] if handler.headers.get(k)}
 headers['X-Biggy-Existing-Owner']='biggy-owner';headers['Connection']='close'
 signed_release_route=(p.startswith('/paperclip/api/biggy-coordinator/tasks/') and p.endswith('/release/decide')) or re.fullmatch(r'/paperclip/api/approvals/[0-9a-f-]{36}/(?:approve|reject|request-revision)',p)
 if method=='POST' and signed_release_route:
  from api.auth import parse_cookie,verify_session
  cookie=parse_cookie(handler)
  if not cookie or not verify_session(cookie):return j(handler,{'error':'A signed owner session is required for a significant release decision'},status=403)
  headers['X-Biggy-Release-Decision']='authenticated-owner'
 role_action=re.fullmatch(r'/paperclip/api/(?:agents/[0-9a-f-]{36}/(?:pause|resume)|biggy-coordinator/roles/[a-z-]+/enable)',p)
 settings_action=re.fullmatch(r'/paperclip/api/agents/[A-Za-z0-9-]{1,96}',p)
 if method=='POST' and role_action:
  from api.auth import parse_cookie,verify_session
  cookie=parse_cookie(handler)
  if cookie and verify_session(cookie):
   headers['X-Biggy-Owner-Action']='authenticated-owner'
 if method=='PATCH' and settings_action:
  from api.auth import get_session_info,parse_cookie,verify_session
  from api.local_trust import TAILSCALE_SERVE_ACTOR
  from api.paperclip_attention_notifications import account_scope
  cookie=parse_cookie(handler);info=get_session_info(cookie) if cookie else None
  signed=bool(info and verify_session(cookie) and info.get('bound_profile') in (None,'biggy'))
  named_serve=(not cookie and getattr(handler,'_local_trust_actor',None)==TAILSCALE_SERVE_ACTOR and
               handler.headers.get('Sec-Fetch-Site')=='same-origin')
  if (not account_scope(handler) or not (signed or named_serve) or
      handler.headers.get('Origin')!='https://smedley.tail061f03.ts.net:8790'):
   return j(handler,{'error':'The authenticated Biggy owner is required to edit agent settings'},status=403)
  headers['X-Biggy-Owner-Action']='authenticated-owner'
 native_owner_operation=(
  (method=='POST' and re.fullmatch(r'/paperclip/api/companies/[0-9a-fA-F-]{36}/(?:inbox-dismissals|audit/agent-actions[.]csv|routines|environments/probe-config|metadata-export(?:/preview)?|exports(?:/preview)?)',p))
  or (method=='DELETE' and re.fullmatch(r'/paperclip/api/companies/[0-9a-fA-F-]{36}/inbox-dismissals/[^/]+',p))
  or (method=='PATCH' and re.fullmatch(r'/paperclip/api/(?:auth/profile|routines/[0-9a-fA-F-]{36})',p))
 )
 if native_owner_operation:
  from api.auth import CSRF_HEADER_NAME,get_session_info,parse_cookie,verify_csrf_token,verify_session
  from api.paperclip_attention_notifications import account_scope
  cookie=parse_cookie(handler);info=get_session_info(cookie) if cookie else None
  submitted=handler.headers.get(CSRF_HEADER_NAME) or handler.headers.get('X-CSRF-Token')
  if not (account_scope(handler) and info and verify_session(cookie) and info.get('bound_profile') in (None,'biggy') and verify_csrf_token(cookie,submitted or '')):
   return j(handler,{'error':'Signed Biggy owner operation required'},status=403)
  headers['X-Biggy-Native-Operation']='authenticated-owner'
 disposition_route=re.fullmatch(r'/paperclip/api/biggy-coordinator/dispositions/[A-Za-z0-9-]{1,36}(?:/operations/[0-9a-f-]{36})?',p)
 if disposition_route:
  from api.auth import get_session_info,parse_cookie,verify_session
  from api.paperclip_attention_notifications import account_scope
  cookie=parse_cookie(handler);info=get_session_info(cookie) if cookie else None
  owner=account_scope(handler)
  signed=bool(owner and cookie and info and verify_session(cookie) and info.get('bound_profile') in (None,'biggy'))
  if not owner or (method=='POST' and (not signed or handler.headers.get('Origin')!='https://smedley.tail061f03.ts.net:8790')):
   return j(handler,{'error':'Signed Biggy owner disposition required'},status=403)
  if signed:headers['X-Biggy-Owner-Disposition']='authenticated-owner'
 c=UnixConnection('localhost',timeout=20)
 try:
  if method=='GET':ensure_application()
  c.request(method,target,body=body,headers=headers);r=c.getresponse();payload=r.read(33554433)
  if len(payload)>33554432:raise ValueError('Application response too large')
  owner_ui=(not p.startswith('/paperclip/api/') and not p.startswith('/paperclip/worker-review/') and
            str(r.getheader('Content-Type','')).lower().startswith('text/html'))
  if owner_ui and method=='GET' and r.status==200 and b'<meta name="biggy-csrf" content="">' in payload:
   from api.auth import csrf_token_for_session,parse_cookie,verify_session
   cookie=parse_cookie(handler)
   if cookie and verify_session(cookie):
    csrf=escape(csrf_token_for_session(cookie) or '',quote=True).encode()
    payload=payload.replace(b'<meta name="biggy-csrf" content="">',b'<meta name="biggy-csrf" content="'+csrf+b'">',1)
  artifact_content=(method in {'GET','HEAD'} and r.status in {200,206} and
                    re.fullmatch(r'/paperclip/api/attachments/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}/content',p))
  handler.send_response(r.status)
  for k,v in r.getheaders():
   if k.lower() in {'content-type','etag','last-modified','cache-control'}:handler.send_header(k,v)
   elif artifact_content and k.lower() in {'content-disposition','x-biggy-content-review','x-biggy-artifact-sha256'}:handler.send_header(k,v)
   elif k.lower()=='content-disposition' and native_owner_operation and p.endswith('/audit/agent-actions.csv'):handler.send_header(k,v)
   elif k.lower()=='location' and v.startswith('/') and not v.startswith('//'):handler.send_header('Location','/paperclip'+v)
  handler.send_header('Content-Length',str(len(payload)));handler.send_header('X-Content-Type-Options','nosniff');handler.end_headers()
  if method!='HEAD':handler.wfile.write(payload)
  return True
 except (OSError,http.client.HTTPException,ValueError,subprocess.SubprocessError):return j(handler,{'error':'Paperclip application unavailable; request was not retried','dispatch':False},status=503)
 finally:c.close()
