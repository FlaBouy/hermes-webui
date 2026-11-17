"""Owned by Biggy server startup/shutdown; owner reconnect uses normal auth+CSRF."""
import os,threading,time
from pathlib import Path
from types import SimpleNamespace
from product_bridge import ProductBridge
from remote_spool import RemoteSpool
from biggy_workspace.chief_outbox import CHIEF_TARGET_ID
from api.biggy_workspace_embed import owner_product_request

_lock=threading.RLock()
_bridge=None
class OwnedProductBridge(ProductBridge):
 def __init__(self,origin,directory):
  self.stop=threading.Event();self.thread=None;self.rpc=None;self.booted=False;self.last_renew=0
  self.request=lambda method,path,body=None:owner_product_request(method,path,body,origin=origin)
  self.state=SimpleNamespace(lock=threading.RLock(),chief_events=threading.Condition(),chief_worker_error=None,chief_product_transport={'ready':False})
  self.spool=RemoteSpool(directory,self.request);self.root=Path(directory)
 def pulse(self,phase='waiting'):
  if time.monotonic()-self.last_renew<.5:return
  self.request('POST','/api/v1/chief-outbox/bridge/product',{'action':'renew','target_chief_id':CHIEF_TARGET_ID,'relay_id':CHIEF_TARGET_ID,'phase':phase,'ready':self.state.chief_product_transport.get('ready') is True,'error':self.state.chief_worker_error})
  self.last_renew=time.monotonic()
 def loop(self):
  try:super().loop()
  finally:
   try:self.request('POST','/api/v1/chief-outbox/bridge/product',{'action':'release','target_chief_id':CHIEF_TARGET_ID,'relay_id':CHIEF_TARGET_ID,'error':self.state.chief_worker_error})
   except Exception:pass # Backend lease expires even if its owner boundary is unreachable.

def start(origin=None,directory=None):
 global _bridge
 if not os.environ.get('BIGGY_WORKSPACE_CHIEF_PRODUCT_THREAD'):return {'state':'not_configured'}
 if origin is None:
  from api.config import HOST,PORT,TLS_ENABLED
  origin=('https' if TLS_ENABLED else 'http')+'://'+('127.0.0.1' if HOST in ('0.0.0.0','::') else HOST)+':'+str(PORT)
 directory=directory or Path(__file__).resolve().parents[1]/'chief-product-state'
 with _lock:
  if _bridge is not None:_bridge.close()
  _bridge=OwnedProductBridge(origin,directory);_bridge.start()
 return {'state':'reconnecting','target_chief_id':CHIEF_TARGET_ID}
def stop():
 global _bridge
 with _lock:
  if _bridge is not None:_bridge.close();_bridge=None


def reconnect_http(handler, safe_content_length, read_body_bytes, respond):
 """Parameterless route: drain small legacy bodies, refuse them without poisoning HTTP/1.1."""
 try:
  if handler.headers.get('Transfer-Encoding'):
   handler.close_connection=True
   return respond({'error':'chief_reconnect_body_not_allowed'},400)
  safe_content_length(handler,32)
  body=read_body_bytes(handler)
 except (ValueError,OverflowError):
  handler.close_connection=True
  return respond({'error':'chief_reconnect_body_invalid'},400)
 if body:return respond({'error':'chief_reconnect_body_not_allowed'},400)
 try:return respond(start(),202)
 except Exception:return respond({'error':'chief_reconnect_failed'},503)
