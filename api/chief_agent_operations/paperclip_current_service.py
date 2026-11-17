"""One current-card composition over the existing canonical Codex service.
No HTTP route, new signer, OpenCode driver, global _SERVICE replacement or fallback.
Loading is inert. RPC construction happens only after canonical execution admission.
"""
import threading
import hashlib
from pathlib import Path
from .exact_task_adapter import Refused
from .journal_bridge import JournalBridge
from .source_attestation import sign_journal_call
_CACHE=None
_LOCK=threading.RLock()
def is_current_state(state):
 ref=((state or {}).get('plan') or {}).get('assignment_ref') or {}
 return isinstance(ref,dict) and ref.get('card_id')=='t_e87709d4'
class ModelBoundRpc:
 def __init__(self,expected_model,expected_binary_sha256):
  from api.biggy_gpt_rpc import Rpc,CODEX
  if hashlib.sha256(Path(CODEX).read_bytes()).hexdigest()!=expected_binary_sha256:raise Refused('existing_codex_binary_changed')
  self.rpc=Rpc();self.expected_model=expected_model;self.observed_model=None;self.turn_attempted=False;self.thread_attempted=False
  try:
   config=self.rpc.call('config/read',{'includeLayers':False},8).get('config') or {}
   if config.get('model')!=expected_model:raise Refused('configured_default_model_unavailable_or_changed')
  except BaseException:self.rpc.close();raise
 def __getattr__(self,name):return getattr(self.rpc,name)
 def call(self,method,params,seconds=10):
  if method=='thread/start':
   if self.thread_attempted or 'model' in params:raise Refused('one_default_model_thread_only')
   self.thread_attempted=True
   result=self.rpc.call(method,params,seconds)
   self.observed_model=result.get('model') or (result.get('thread') or {}).get('model')
   # Let the existing adapter retain the actual thread identity before denying
   # a turn whose model did not match. No generation occurs on a mismatch.
   return result
  if method=='turn/start':
   if self.turn_attempted or self.observed_model!=self.expected_model or 'model' in params:raise Refused('one_model_bound_turn_only')
   self.turn_attempted=True
  if method not in {'account/read','config/read','thread/read','turn/start','turn/interrupt'}:raise Refused('existing_bounded_codex_transport_only')
  return self.rpc.call(method,params,seconds)
 def close(self):return self.rpc.close()
def current_service(deadline_handler):
 from .paperclip_current_qualification import qualified_package, RetainedQualification, PACKAGE_SHA
 from .service import CodexSourceService,_BiggyCodexAdapter
 package=qualified_package()
 global _CACHE
 with _LOCK:
  if _CACHE is not None:
   if _CACHE[0]!=PACKAGE_SHA:raise Refused('activated_package_changed_observe_existing_only')
   return _CACHE[1]
  class CurrentAdapter(_BiggyCodexAdapter):
   def dispatch(self,context):
    try:return super().dispatch(context)
    except BaseException:
     session=self.sessions.get(context['operation_id'])
     if session and getattr(session[0],'turn_attempted',True) is False:
      # Known pre-generation failure: close only this operation's helper.
      # Retain the fence/unknown journal; never claim a completed native turn.
      self.sessions.pop(context['operation_id'],None)
      session[0].close()
     raise
   def _record(self,c,kind,**kwargs):
    if kind=='thread_created':
     session=self.sessions.get(c['operation_id'])
     rpc=session[0] if session else None
     kwargs['payload']={'model':getattr(rpc,'observed_model',None),'model_source':'native_thread_start_response'}
    return super()._record(c,kind,**kwargs)
  class CurrentService(CodexSourceService):
   def dispatch_once(self,context,deadline_ms):
    # Same admitted turn, original adapter and deadline; never launch/retry here.
    result=super().dispatch_once(context,deadline_ms)
    import time
    stop=time.monotonic()+package['max_runtime_seconds']+2
    while time.monotonic()<stop:
     observed=self.observe(context)
     journal=observed.get('journal') or {}
     if any(e.get('kind')=='terminal' for e in journal.get('events',[])):
      result.update(observed)
      return result
     if not self._adapter(context).sessions.get(context['operation_id']):
      result.update(observed)
      return result
     time.sleep(0.05)
    # Keep actual state; timeout handler owns exact-turn cancellation.
    result.update(self.observe(context))
    return result
   def _adapter(self,context):
    if context['request_id']!=package['request_id']:raise Refused('one_current_canonical_request_only')
    with self.lock:
     if context['request_id'] not in self.adapters:
      self.adapters[context['request_id']]=CurrentAdapter(self.authority,JournalBridge(context['request_id'],sign_journal_call),lambda:ModelBoundRpc(package['model'],package['codex_binary_sha256']),package['workspace_path'],deadline_handler=self.deadline_handler)
     return self.adapters[context['request_id']]
  service=CurrentService(RetainedQualification(),deadline_handler)
  _CACHE=(PACKAGE_SHA,service)
  return service
