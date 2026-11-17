"""Exact n8n executor callbacks; explicit install, no general WebUI grant.

Unknown dispatches are retained without replay. No audio stop waits on these
network calls. Separate pull, internal-RAG and Core-phase credentials retain
only their respective capability scopes.
"""
import json,logging,re,threading,time
from api.voice_selected_policy_http import _rate

PREFIX='/api/biggy/voice-coordinator/'
OPS={'pull-claim','pull-claim-exact','pull-dispatch','pull-dispatch-result','pull-complete','rag-claim','rag-complete','core-attest'}
PATHS=frozenset(PREFIX+op for op in OPS)
_lock=threading.RLock();_executor=None
class ExecutorRefused(ValueError):pass

class Executor:
 def __init__(self,*,pull,rag,core):
  if not all(callable(getattr(pull,k,None)) for k in ('_auth','claim_next','claim_exact','dispatch_selected_read','complete')) or not all(callable(getattr(rag,k,None)) for k in ('_auth','pending_reference','claim','complete')) or not all(callable(getattr(core,k,None)) for k in ('authenticated','claim')):raise ExecutorRefused('executor_configuration_invalid')
  if pull.executor_secret==rag.secret:raise ExecutorRefused('executor_credentials_must_be_separate')
  self.pull,self.rag,self.core=pull,rag,core;self.admission=pull.admission;self.jobs={};self.lock=threading.RLock()
 def authenticated(self,op,peer,authorization):
  if not isinstance(authorization,str) or not authorization.startswith('Bearer '):return False
  raw=authorization[7:]
  try:
   if op.startswith('pull-'):self.pull._auth(raw)
   elif op.startswith('rag-'):self.rag._auth(raw)
   elif op=='core-attest':return self.core.authenticated(peer,authorization)
   else:return False
   return True
  except Exception:return False
 def dispatch(self,op,peer,authorization,body):
  raw=authorization[7:]
  if op=='core-attest':return self.core.claim(peer=peer,authorization=authorization,body=body)
  if op=='pull-claim':
   if body!={}:raise ExecutorRefused('exact_empty_claim_required')
   return self.pull.claim_next(raw)
  if op=='pull-claim-exact':
   if not isinstance(body,dict) or set(body)!={'turn_ref','jti','exp'}:raise ExecutorRefused('exact_wake_required')
   return self.pull.claim_exact(raw,body['turn_ref'],body['jti'],body['exp'])
  if op=='pull-complete':
   result=self.pull.complete(raw,body)
   ref=(body.get('voice_turn') or {}).get('turn_id') if isinstance(body,dict) else None
   with self.lock:self.jobs.pop(ref,None)
   return result
  if op=='rag-claim':
   if not isinstance(body,dict) or set(body)!={'rag_ref'}:raise ExecutorRefused('invalid_rag_reference')
   return self.rag.claim(raw,body['rag_ref'])
  if op=='rag-complete':
   if not isinstance(body,dict) or set(body)!={'rag_ref','result'}:raise ExecutorRefused('invalid_rag_result')
   return self.rag.complete(raw,body['rag_ref'],body['result'])
  if not isinstance(body,dict) or set(body)!={'turn_ref'} or not isinstance(body.get('turn_ref'),str) or not re.fullmatch(r'v_[a-z0-9]{28}',body['turn_ref']):raise ExecutorRefused('invalid_turn_reference')
  ref=body['turn_ref']
  if op=='pull-dispatch-result':
   with self.lock:job=self.jobs.get(ref)
   if not job or not job['done'].wait(15):raise ExecutorRefused('dispatch_result_unknown')
   return job['result']
  if op!='pull-dispatch':raise ExecutorRefused('executor_operation_invalid')
  with self.admission.lock:
   row=self.admission.pending.get(ref);cap=(row.get('core_call') or {}).get('capability_id') if row else None;rid=row['args'][2] if row else None
  if cap in {'pa.core.turn','olympus.display.control'}:return self.pull.dispatch_selected_read(raw,ref)
  if cap not in {'rag.document.location','rag.qualified.quotation'}:raise ExecutorRefused('capability_not_wired')
  job={'done':threading.Event(),'result':None}
  with self.lock:
   if ref in self.jobs:raise ExecutorRefused('dispatch_already_started')
   self.jobs[ref]=job
  def work():
   try:job['result']=self.admission.dispatch(ref,self.admission.secret)
   except Exception:job['result']={'state':'unknown','replay_allowed':False}
   finally:job['done'].set()
  try:threading.Thread(target=work,daemon=True).start()
  except BaseException:job['result']={'state':'unknown','replay_allowed':False};job['done'].set();raise
  deadline=time.monotonic()+10
  while time.monotonic()<deadline and not job['done'].is_set():
   rag_ref=self.rag.pending_reference(rid)
   if rag_ref:return {'state':'rag_pending','rag_ref':rag_ref}
   time.sleep(.02)
  return job['result'] if job['done'].is_set() else {'state':'unknown','replay_allowed':False}

def install(executor):
 global _executor
 if not isinstance(executor,Executor):raise ValueError('executor_invalid')
 with _lock:
  if _executor is not None and _executor is not executor:raise RuntimeError('executor_already_installed')
  _executor=executor

def handle(handler,parsed,*,respond):
 if parsed.path not in PATHS:return False
 if handler.command!='POST' or parsed.query or parsed.fragment:
  handler.close_connection=True;return respond(handler,{'error':'Executor callback refused.'},status=405)
 if any(handler.headers.get_all(k) for k in ('Origin','Referer','Sec-Fetch-Site','Transfer-Encoding')):
  handler.close_connection=True;return respond(handler,{'error':'Executor callback refused.'},status=403)
 auth=handler.headers.get_all('Authorization') or [];length=handler.headers.get_all('Content-Length') or []
 if len(auth)!=1 or len(auth[0])>512 or len(length)!=1 or not length[0].isascii() or not length[0].isdigit():
  handler.close_connection=True;return respond(handler,{'error':'Executor callback refused.'},status=403)
 size=int(length[0]);op=parsed.path[len(PREFIX):]
 # RAG results can contain a source response; all other bodies are bounded.
 limit=1048576 if op=='rag-complete' else 262144 if op=='pull-complete' else 4096
 if not 1<=size<=limit:
  handler.close_connection=True;return respond(handler,{'error':'Executor callback refused.'},status=413)
 with _lock:executor=_executor
 if executor is None:
  handler.close_connection=True;return respond(handler,{'error':'Executor callback unavailable.'},status=503)
 peer=str(handler.client_address[0]);allowed=executor.authenticated(op,peer,auth[0])
 if not _rate(peer,authenticated=allowed):
  handler.close_connection=True;return respond(handler,{'error':'Executor callback unavailable.'},status=429)
 if not allowed:
  handler.close_connection=True;return respond(handler,{'error':'Executor callback refused.'},status=403)
 if (handler.headers.get('Content-Type') or '').split(';',1)[0].strip().lower()!='application/json':
  handler.close_connection=True;return respond(handler,{'error':'Executor callback refused.'},status=415)
 try:
  handler.connection.settimeout(3);data=handler.rfile.read(size)
  if len(data)!=size:raise ValueError('incomplete')
  result=executor.dispatch(op,peer,auth[0],json.loads(data.decode('utf-8')))
  return respond(handler,result,status=200)
 except Exception as error:
  if op in ('pull-claim','pull-claim-exact'):
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   allowed={'voice_session_busy','claim_auth_failed','already_claimed_or_unknown','verified_provider_result_unavailable','session_changed','turn_cancelled','input_changed','provider_context_changed','deadline_policy_unavailable','pa_authority_unavailable','capability_policy_unavailable','shared_custody_changed','shared_custody_unavailable','claim_not_new','ownership_changed','source_authority_unavailable','turn_not_admitted','source_changed','owner_process_changed','journal_unavailable','claim_changed','admission_claim_invalid','turn_invalid','executor_auth_failed','unsupported_tool_capability','tool_request_unavailable','provider_context_unavailable','provider_custody_changed','voice_turn_unsettled','caller_lease_mismatch','source_unavailable','pa_authority_changed','selected_plan_changed','selected_read_plan_invalid','selected_read_plan_required','read_request_authority_invalid','travel_calendar_date_unresolved','requested_assistant_mismatch','deadline_expired_before_dispatch','core_adapter_unavailable','core_gate_custody_changed','realtime_core_gate_required','unsafe_parent','invalid_turn','configuration_invalid','wake_identity_invalid','wake_claim_required'}
   reason=str(error) if str(error) in allowed else 'unavailable'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_executor operation=%s exception=%s reason=%s',op,kind,reason)
  elif op in ('pull-dispatch','pull-dispatch-result','pull-complete'):
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   allowed={'selected_read_required','dispatch_unavailable','dispatch_unconfirmed','dispatch_unknown','dispatch_result_unknown','private_result_reference_invalid','private_result_unavailable','decision_invalid','decision_identity_changed','already_decided_or_unknown','selected_read_core_disposition_unavailable','selected_read_core_disposition_unconfirmed','compound_result_unverified','core_receipt_unverified','compound_history_unavailable','compound_history_commit_unknown','turn_cancelled','session_changed','input_changed','decision_deadline_expired'}
   reason=str(error) if str(error) in allowed else 'unavailable'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_executor operation=%s exception=%s reason=%s',op,kind,reason)
  handler.close_connection=True;return respond(handler,{'error':'Executor callback unavailable or unconfirmed. Nothing was resent.'},status=409)
