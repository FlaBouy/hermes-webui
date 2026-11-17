"""One-shot local authenticated gateway client; no default destination/retry."""
import ipaddress,json,re,urllib.error,urllib.request
from urllib.parse import urlsplit
class CoordinatorCallUncertain(RuntimeError):pass
class _NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
class LocalCoordinatorClient:
 def __init__(self,url,secret,*,timeout=185,opener=None):
  try:
   parsed=urlsplit(url);address=ipaddress.ip_address(parsed.hostname)
   valid=(parsed.scheme=='http' and address.is_loopback and parsed.port is not None and 1<=parsed.port<=65535 and parsed.path.startswith('/') and not parsed.query and not parsed.fragment and parsed.username is None and parsed.password is None)
  except (ValueError,TypeError):valid=False
  if not valid or not isinstance(secret,str) or len(secret)<32 or not isinstance(timeout,(int,float)) or isinstance(timeout,bool) or not 0<timeout<=190:raise CoordinatorCallUncertain('coordinator_configuration_unavailable')
  self.url,self.secret,self.timeout=url,secret,timeout
  self.opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect())
 def __call__(self,turn_id):
  if not isinstance(turn_id,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_id):raise CoordinatorCallUncertain('invalid_turn')
  payload=json.dumps({'turn_ref':turn_id},separators=(',',':')).encode()
  req=urllib.request.Request(self.url,data=payload,headers={'Content-Type':'application/json','Accept':'application/json'},method='POST')
  req.add_unredirected_header('Authorization','Bearer '+self.secret)
  try:
   with self.opener.open(req,timeout=self.timeout) as response:
    if response.status!=200:raise CoordinatorCallUncertain('coordinator_outcome_unknown')
    raw=response.read(1048577)
   if len(raw)>1048576:raise CoordinatorCallUncertain('coordinator_outcome_unknown')
   value=json.loads(raw)
   if not isinstance(value,dict) or value.get('schema')!='biggy.voice-coordinator.v1' or value.get('decision') not in {'DIRECT_FAST','PA_CORE'}:raise CoordinatorCallUncertain('coordinator_outcome_unknown')
   return value
  except Exception:raise CoordinatorCallUncertain('coordinator_outcome_unknown') from None
