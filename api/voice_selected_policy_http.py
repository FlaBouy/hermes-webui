"""Exact, dedicated selected-policy callback; no general session grant.

Explicit install only. The executor credential is never a WebUI session cookie
or a general API bearer; this handler is reachable only on its one POST path.
"""
import ipaddress,json,threading,time
from collections import OrderedDict

PATH='/api/biggy/voice-coordinator/selected-policy-attest'
_lock=threading.RLock();_policy=None;_buckets=OrderedDict()
_MAX_PEERS=1024;_CAPACITY=30.;_PER_SECOND=1.

def install(policy):
 global _policy
 if not callable(getattr(policy,'authenticated',None)) or not callable(getattr(policy,'claim',None)):raise ValueError('invalid_selected_policy')
 with _lock:
  if _policy is not None and _policy is not policy:raise RuntimeError('selected_policy_already_installed')
  _policy=policy

def _rate(peer,*,authenticated,clock=time.monotonic):
 # Separate unauthenticated/credentialed budgets prevent an unauthenticated
 # caller on the same NAT from consuming the legitimate executor's allowance.
 try:ip=str(ipaddress.ip_address(peer))
 except ValueError:return False
 key=(ip,authenticated);now=clock()
 with _lock:
  tokens,previous=_buckets.pop(key,(_CAPACITY,now))
  tokens=min(_CAPACITY,tokens+max(0.,now-previous)*_PER_SECOND)
  if len(_buckets)>=_MAX_PEERS:_buckets.popitem(last=False)
  _buckets[key]=(tokens-1. if tokens>=1. else tokens,now)
  return tokens>=1.

def handle(handler,parsed,*,respond):
 if parsed.path!=PATH:return False
 # No browser context is permitted, even if it has a valid user session.
 if handler.command!='POST' or parsed.query or parsed.fragment:
  handler.close_connection=True;return respond(handler,{'error':'Policy callback refused.'},status=405)
 if any(handler.headers.get_all(k) for k in ('Origin','Referer','Sec-Fetch-Site','Transfer-Encoding')):
  handler.close_connection=True;return respond(handler,{'error':'Policy callback refused.'},status=403)
 auth=handler.headers.get_all('Authorization') or [];length=handler.headers.get_all('Content-Length') or []
 if len(auth)!=1 or len(auth[0])>512 or len(length)!=1 or not length[0].isascii() or not length[0].isdigit():
  handler.close_connection=True;return respond(handler,{'error':'Policy callback refused.'},status=403)
 count=int(length[0])
 if not 1<=count<=4096:
  handler.close_connection=True;return respond(handler,{'error':'Policy callback refused.'},status=413)
 with _lock:policy=_policy
 if policy is None:
  handler.close_connection=True;return respond(handler,{'error':'Policy callback unavailable.'},status=503)
 allowed=policy.authenticated(auth[0])
 if not _rate(str(handler.client_address[0]),authenticated=allowed):
  handler.close_connection=True;return respond(handler,{'error':'Policy callback unavailable.'},status=429)
 if not allowed:
  handler.close_connection=True;return respond(handler,{'error':'Policy callback refused.'},status=403)
 if (handler.headers.get('Content-Type') or '').split(';',1)[0].strip().lower()!='application/json':
  handler.close_connection=True;return respond(handler,{'error':'Policy callback refused.'},status=415)
 try:
  handler.connection.settimeout(3)
  data=handler.rfile.read(count)
  if len(data)!=count:raise ValueError('incomplete')
  body=json.loads(data.decode('utf-8'))
  result=policy.claim(authorization=auth[0],body=body)
  return respond(handler,result,status=200)
 except Exception:
  handler.close_connection=True;return respond(handler,{'error':'Policy callback unavailable or unconfirmed.'},status=409)
