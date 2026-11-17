"""One-shot RS256 wake for a pre-admitted local voice offer. No startup side effects."""
import os,re,stat,time,urllib.parse,urllib.request
from pathlib import Path
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

class WakeRefused(ValueError):pass
class _NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):raise WakeRefused('wake_redirect_refused')
class Wake:
 def __init__(self,key_path,url):
  path=Path(key_path)
  if not path.is_absolute():raise WakeRefused('wake_key_invalid')
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
  try:
   st=os.fstat(fd)
   if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or not 1<=st.st_size<=16384:raise WakeRefused('wake_key_invalid')
   with os.fdopen(fd,'rb') as f:fd=None;raw=f.read(16385)
  finally:
   if fd is not None:os.close(fd)
  try:self._key=serialization.load_pem_private_key(raw,password=None)
  except Exception:raise WakeRefused('wake_key_invalid') from None
  if not isinstance(self._key,rsa.RSAPrivateKey) or self._key.key_size<2048:raise WakeRefused('wake_key_invalid')
  del raw
  parsed=urllib.parse.urlsplit(url)
  if (parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1') or parsed.port!=5680
      or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path!='/webhook/biggy-voice-wake-v1'):
   raise WakeRefused('wake_url_invalid')
  self._url=url;self._opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect())
 def __call__(self,turn_ref,jti,exp):
  now=int(time.time())
  if (not isinstance(turn_ref,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_ref) or not isinstance(jti,str)
      or not re.fullmatch(r'[a-f0-9]{32}',jti) or type(exp) is not int or not now<exp<=now+10):raise WakeRefused('wake_expired_or_invalid')
  token=jwt.encode({'iss':'biggy-voice-wake-v1','turn_ref':turn_ref,'jti':jti,'iat':now,'exp':exp},self._key,algorithm='RS256')
  req=urllib.request.Request(self._url,data=b'{}',method='POST',headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json'})
  # Only one send. An exception may occur after n8n accepted it; caller waits
  # for the original claim and must never resend it.
  with self._opener.open(req,timeout=2) as response:
   if response.status!=200:raise WakeRefused('wake_unconfirmed')
   response.read(4097)
