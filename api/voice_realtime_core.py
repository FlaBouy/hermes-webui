"""Staged distinct Realtime/Core contract; no network or runtime auto-wiring.

This requires a reviewed Core Realtime admission/disposition adapter. It never
labels a Realtime result as native GPT. No Core callback runs under audio locks.
"""
import copy,hashlib,hmac,json,logging,re,threading

class RealtimeCoreRefused(ValueError):pass
def _canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def _hash(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()
def _id(value):return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value) is not None

class RealtimeCoreTurns:
 def __init__(self,*,journal,provider,admission,disposition,authorize,selected_read_policy=None):
  if not all(callable(x) for x in (admission,disposition,authorize)) or not all(callable(getattr(provider,k,None)) for k in ('run','get_verified_result')):raise RealtimeCoreRefused('core_dependencies_unavailable')
  self.journal=journal;self.provider=provider;self.admission=admission;self.disposition=disposition;self.authorize=authorize;self.selected_read_policy=selected_read_policy;self.lock=threading.RLock();self.proofs={};self.tool_pending={};self.document_proofs={};self.selected_read_proofs={};self.quotation_proofs={};self.olympus_proofs={}
 def run(self,session,turn_id,request_id,objective,context,tools,*,cancelled=lambda:False):
  sid=getattr(session,'session_id',None)
  if (not all(_id(x) for x in (sid,turn_id,request_id)) or getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False)
      or not isinstance(objective,str) or not objective.strip() or not isinstance(context,list) or not isinstance(tools,list)):raise RealtimeCoreRefused('realtime_identity_invalid')
  frozen_context,frozen_tools=copy.deepcopy(context),copy.deepcopy(tools)
  context_hash=_hash(_canonical({'context':frozen_context,'tools':frozen_tools}));scope_hash=_hash('biggy:'+sid)
  binding={'schema':'core.voice-realtime.binding.v1','request_id':request_id,'session_id':sid,'turn_id':turn_id,'conversation_scope_hash':scope_hash,'input_hash':context_hash,'module_context_hash':_hash('null'),'module_context':None,'inference_tier':'ordinary','objective':objective,'source_kind':'realtime_voice_v1'}
  identity=(sid,turn_id,request_id,context_hash)
  def current():
   if cancelled():raise RealtimeCoreRefused('turn_cancelled')
   self.authorize(session,turn_id,request_id,context_hash)
  def receipt_valid(value,phase):
   if not isinstance(value,dict) or value.get('schema')!='core.voice-realtime.'+phase+'.v1' or value.get('phase')!=phase or value.get('permitted') is not True:raise RealtimeCoreRefused('core_'+phase+'_unconfirmed')
   for k in ('request_id','session_id','turn_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier'):
    if value.get(k)!=binding[k]:raise RealtimeCoreRefused('core_'+phase+'_binding_changed')
   if not _id(value.get('operation_id')):raise RealtimeCoreRefused('core_operation_invalid')
  current();self.journal.reserve(*identity);self.journal.transition(*identity,'reserved','admission_started')
  accepted=self.admission(copy.deepcopy(binding));receipt_valid(accepted,'admission')
  if accepted.get('status')!='accepted' or accepted.get('realtime_rpc_allowed') is not True:raise RealtimeCoreRefused('core_admission_unconfirmed')
  try:current()
  except Exception as error:
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_core stage=post_admission_custody phase=admission exception=%s',kind)
   raise
  self.journal.transition(*identity,'admission_started','admitted',admission=_hash(_canonical(accepted)))
  self.journal.transition(*identity,'admitted','provider_started');current()
  self.provider.run(sid,turn_id,copy.deepcopy(frozen_context),copy.deepcopy(frozen_tools),cancelled=cancelled)
  current();result=self.provider.get_verified_result(sid,turn_id)
  if (not isinstance(result,dict) or result.get('session_id')!=sid or result.get('turn_id')!=turn_id or result.get('kind') not in {'direct','tool'}
      or not _id(result.get('provider_response_id')) or not isinstance(result.get('result_sha256'),str)):raise RealtimeCoreRefused('realtime_output_unconfirmed')
  if result['kind']=='tool':
   arguments=result.get('tool_arguments')
   if not isinstance(arguments,dict) or not hmac.compare_digest(result['result_sha256'],_hash(_canonical({'name':'handoff_to_pa_core','arguments':arguments}))):raise RealtimeCoreRefused('realtime_output_unconfirmed')
   self.journal.transition(*identity,'provider_started','provider_completed',response=result['provider_response_id'],output=result['result_sha256'])
   with self.lock:self.tool_pending[(sid,turn_id,request_id)]={'binding':copy.deepcopy(binding),'accepted':copy.deepcopy(accepted),'provider':copy.deepcopy(result),'current':current}
   return {'state':'tool_pending_core','request_id':request_id,'provider_response_id':result['provider_response_id'],'final_answer':False,'playback_complete':False}
  if not isinstance(result.get('text'),str) or not result['text'].strip() or not hmac.compare_digest(result['result_sha256'],_hash(result['text'])):raise RealtimeCoreRefused('realtime_output_unconfirmed')
  output_hash=result['result_sha256'];response_id=result['provider_response_id']
  self.journal.transition(*identity,'provider_started','provider_completed',response=response_id,output=output_hash)
  proof={'schema':'core.voice-realtime.output.v1','request_id':request_id,'session_id':sid,'turn_id':turn_id,'conversation_scope_hash':scope_hash,'input_hash':context_hash,'provider_response_id':response_id,'output_sha256':output_hash,'provenance':'server_verified_realtime_v1'}
  output={'decision_kind':'conversation','module_context':None,'conversation_reply':result['text'],'realtime_output_receipt':proof}
  current();self.journal.transition(*identity,'provider_completed','disposition_started')
  decision=self.disposition(copy.deepcopy(binding),copy.deepcopy(accepted),copy.deepcopy(output));receipt_valid(decision,'disposition')
  if (decision.get('operation_id')!=accepted['operation_id'] or decision.get('status')!='COMPLETED' or decision.get('final_answer') is not True or decision.get('decision_kind')!='conversation' or decision.get('conversation_reply')!=result['text'] or decision.get('realtime_output_receipt')!=proof):raise RealtimeCoreRefused('core_disposition_unconfirmed')
  current();self.journal.transition(*identity,'disposition_started','decided',disposition=_hash(_canonical(decision)))
  with self.lock:self.proofs[(sid,turn_id,request_id)]={'context_hash':context_hash,'response_id':response_id,'output_hash':output_hash,'decision_hash':_hash(_canonical(decision))}
  return {'state':'core_disposed','request_id':request_id,'text':result['text'],'realtime_output_receipt':copy.deepcopy(proof),'core_disposition_receipt':copy.deepcopy(decision),'playback_complete':False}
 def authorize_document(self,session,turn_id,request_id,call,coordinator):
  """Submit one exact observed document result to Core before local commit."""
  sid=getattr(session,'session_id',None);key=(sid,turn_id,request_id)
  with self.lock:
   pending=self.tool_pending.get(key)
   if not pending or pending.get('attempted'):raise RealtimeCoreRefused('document_disposition_unavailable')
   pending['attempted']=True;binding=copy.deepcopy(pending['binding']);accepted=copy.deepcopy(pending['accepted']);provider=copy.deepcopy(pending['provider']);current=pending['current']
  voice=coordinator.get('voice_turn') if isinstance(coordinator,dict) else None
  core=coordinator.get('core_result') if isinstance(coordinator,dict) else None
  result=core.get('result') if isinstance(core,dict) and core.get('state')=='result_received_unverified' else None
  if (not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE' or not isinstance(core,dict) or core.get('request_id')!=request_id or core.get('replay_allowed') is not False
      or not isinstance(call,dict) or call.get('capability_id')!='rag.document.location' or call.get('correlation_id')!=request_id
      or not isinstance(voice,dict) or voice.get('session_id')!=sid or voice.get('turn_id')!=turn_id or voice.get('request_id')!=request_id
      or voice.get('provider_response_id')!=provider['provider_response_id'] or voice.get('provider_result_sha256')!=provider['result_sha256']
      or not isinstance(result,dict) or result.get('state')!='observed_uncommitted' or result.get('request_id')!=request_id
      or result.get('document_route') is not True or result.get('final_answer') is not False or not isinstance(result.get('citations'),list) or not result['citations']):raise RealtimeCoreRefused('document_result_unconfirmed')
  document_json=_canonical(result);digest=_hash(document_json);proof={'schema':'core.voice-realtime.document-output.v1','request_id':request_id,'session_id':sid,'turn_id':turn_id,'conversation_scope_hash':binding['conversation_scope_hash'],'input_hash':binding['input_hash'],'provider_response_id':provider['provider_response_id'],'tool_sha256':provider['result_sha256'],'document_result_sha256':digest,'provenance':'server_verified_realtime_tool_v1'}
  output={'decision_kind':'document_location','module_context':None,'document_result_json':document_json,'realtime_output_receipt':proof};identity=(sid,turn_id,request_id,binding['input_hash'])
  current();self.journal.transition(*identity,'provider_completed','disposition_started')
  decision=self.disposition(copy.deepcopy(binding),accepted,output)
  if (not isinstance(decision,dict) or decision.get('schema')!='core.voice-realtime.disposition.v1' or decision.get('phase')!='disposition' or decision.get('permitted') is not True or decision.get('status')!='COMPLETED' or decision.get('final_answer') is not True or decision.get('decision_kind')!='document_location' or decision.get('operation_id')!=accepted.get('operation_id') or decision.get('realtime_output_receipt')!=proof):raise RealtimeCoreRefused('document_core_disposition_unconfirmed')
  for k in ('request_id','session_id','turn_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier'):
   if decision.get(k)!=binding[k]:raise RealtimeCoreRefused('document_core_binding_changed')
  current();self.journal.transition(*identity,'disposition_started','decided',disposition=_hash(_canonical(decision)))
  with self.lock:self.document_proofs[key]={'result_hash':digest,'decision_hash':_hash(_canonical(decision))}
  return {'state':'document_core_authorized','request_id':request_id,'document_result_sha256':digest,'final_answer':False}
 def verify_document(self,session,turn_id,request_id,call,coordinator):
  with self.lock:proof=copy.deepcopy(self.document_proofs.get((getattr(session,'session_id',None),turn_id,request_id)))
  result=((coordinator.get('core_result') or {}).get('result') if isinstance(coordinator,dict) else None)
  if not proof or not isinstance(call,dict) or call.get('capability_id')!='rag.document.location' or call.get('correlation_id')!=request_id or not isinstance(result,dict):return False
  row=self.journal.status(request_id)
  return bool(row and row['state']=='decided' and row['disposition_sha256']==proof['decision_hash'] and hmac.compare_digest(_hash(_canonical(result)),proof['result_hash']))
 def authorize_quotation(self,session,turn_id,request_id,call,coordinator):
  """Attest the exact server-verified quotation result; not claim entailment."""
  sid=getattr(session,'session_id',None);key=(sid,turn_id,request_id)
  with self.lock:
   pending=self.tool_pending.get(key)
   if not pending or pending.get('attempted'):raise RealtimeCoreRefused('quotation_disposition_unavailable')
   pending['attempted']=True;binding=copy.deepcopy(pending['binding']);accepted=copy.deepcopy(pending['accepted']);provider=copy.deepcopy(pending['provider']);current=pending['current']
  voice=coordinator.get('voice_turn') if isinstance(coordinator,dict) else None
  core=coordinator.get('core_result') if isinstance(coordinator,dict) else None
  result=core.get('result') if isinstance(core,dict) and core.get('state')=='result_received_unverified' else None
  if (not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE' or not isinstance(core,dict) or core.get('request_id')!=request_id or core.get('replay_allowed') is not False
      or not isinstance(call,dict) or call.get('capability_id')!='rag.qualified.quotation' or call.get('correlation_id')!=request_id
      or not isinstance(voice,dict) or voice.get('session_id')!=sid or voice.get('turn_id')!=turn_id or voice.get('request_id')!=request_id
      or voice.get('provider_response_id')!=provider['provider_response_id'] or voice.get('provider_result_sha256')!=provider['result_sha256']
      or not isinstance(result,dict) or result.get('state')!='observed_uncommitted' or result.get('request_id')!=request_id
      or result.get('answer_mode')!='source_quotations' or result.get('model_used') is not None or result.get('final_answer') is not False or result.get('replay_allowed') is not False
      or result.get('original_input_sha256')!=call.get('input_sha256') or result.get('original_input_sha256')!=voice.get('input_sha256') or result.get('normalization')!='address-prefix-v1' or result.get('scope')!='engineering-quotation-v1' or not isinstance(result.get('normalized_query_sha256'),str) or not re.fullmatch('[a-f0-9]{64}',result['normalized_query_sha256'])
      or not isinstance(result.get('answer_plain'),str) or not result['answer_plain'].strip() or not isinstance(result.get('citations'),list) or len(result['citations'])>3):raise RealtimeCoreRefused('quotation_result_unconfirmed')
  result_json=_canonical(result);digest=_hash(result_json)
  proof={'schema':'core.voice-realtime.quotation-output.v1','request_id':request_id,'session_id':sid,'turn_id':turn_id,'conversation_scope_hash':binding['conversation_scope_hash'],'input_hash':binding['input_hash'],'provider_response_id':provider['provider_response_id'],'tool_sha256':provider['result_sha256'],'quotation_result_sha256':digest,'provenance':'server_verified_realtime_tool_v1'}
  output={'decision_kind':'source_quotation_receipt','module_context':None,'quotation_result_json':result_json,'realtime_output_receipt':proof};identity=(sid,turn_id,request_id,binding['input_hash'])
  current();self.journal.transition(*identity,'provider_completed','disposition_started')
  decision=self.disposition(copy.deepcopy(binding),accepted,output)
  if (not isinstance(decision,dict) or decision.get('schema')!='core.voice-realtime.disposition.v1' or decision.get('phase')!='disposition' or decision.get('permitted') is not True or decision.get('status')!='RECEIPTED' or decision.get('final_answer') is not False or decision.get('policy_authorized') is not False or decision.get('decision_kind')!='source_quotation_receipt' or decision.get('operation_id')!=accepted.get('operation_id') or decision.get('realtime_output_receipt')!=proof):raise RealtimeCoreRefused('quotation_core_disposition_unconfirmed')
  for k in ('request_id','session_id','turn_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier'):
   if decision.get(k)!=binding[k]:raise RealtimeCoreRefused('quotation_core_binding_changed')
  current();self.journal.transition(*identity,'disposition_started','decided',disposition=_hash(_canonical(decision)))
  with self.lock:self.quotation_proofs[key]={'result_hash':digest,'decision_hash':_hash(_canonical(decision))}
  return {'state':'quotation_core_receipted','request_id':request_id,'quotation_result_sha256':digest,'final_answer':False}
 def verify_quotation(self,session,turn_id,request_id,call,coordinator):
  with self.lock:proof=copy.deepcopy(self.quotation_proofs.get((getattr(session,'session_id',None),turn_id,request_id)))
  result=((coordinator.get('core_result') or {}).get('result') if isinstance(coordinator,dict) else None)
  if not proof or not isinstance(call,dict) or call.get('capability_id')!='rag.qualified.quotation' or call.get('correlation_id')!=request_id or not isinstance(result,dict):return False
  row=self.journal.status(request_id)
  return bool(row and row['state']=='decided' and row['disposition_sha256']==proof['decision_hash'] and hmac.compare_digest(_hash(_canonical(result)),proof['result_hash']))
 def authorize_selected_read(self,session,turn_id,request_id,call,coordinator):
  """Submit the exact server-observed selected-read result for Core disposition."""
  sid=getattr(session,'session_id',None);key=(sid,turn_id,request_id)
  with self.lock:
   pending=self.tool_pending.get(key)
   if not pending or pending.get('attempted'):raise RealtimeCoreRefused('selected_read_disposition_unavailable')
   pending['attempted']=True;binding=copy.deepcopy(pending['binding']);accepted=copy.deepcopy(pending['accepted']);provider=copy.deepcopy(pending['provider']);current=pending['current']
  voice=coordinator.get('voice_turn') if isinstance(coordinator,dict) else None
  core=coordinator.get('core_result') if isinstance(coordinator,dict) else None
  result=core.get('result') if isinstance(core,dict) and core.get('state')=='result_received_unverified' else None
  if (not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE' or not isinstance(core,dict) or core.get('request_id')!=request_id or core.get('replay_allowed') is not False
      or not isinstance(call,dict) or call.get('capability_id')!='pa.core.turn' or call.get('correlation_id')!=request_id
      or not isinstance(voice,dict) or voice.get('session_id')!=sid or voice.get('turn_id')!=turn_id or voice.get('request_id')!=request_id
      or voice.get('provider_response_id')!=provider['provider_response_id'] or voice.get('provider_result_sha256')!=provider['result_sha256']
      or not isinstance(result,dict) or result.get('dispatch_state')!='correlated_response' or result.get('correlation_id')!=request_id or result.get('idempotency_key')!=request_id):raise RealtimeCoreRefused('selected_read_result_unconfirmed')
  # The receipt records correlation, not policy. Policy authority must be
  # independently verified locally and must not be inferred from an echo.
  if not callable(self.selected_read_policy) or self.selected_read_policy(session,turn_id,request_id,copy.deepcopy(call),copy.deepcopy(coordinator)) is not True:raise RealtimeCoreRefused('selected_read_policy_unconfirmed')
  digest=_hash(_canonical(result))
  proof={'schema':'core.voice-realtime.selected-read-output.v1','request_id':request_id,'session_id':sid,'turn_id':turn_id,'conversation_scope_hash':binding['conversation_scope_hash'],'input_hash':binding['input_hash'],'provider_response_id':provider['provider_response_id'],'tool_sha256':provider['result_sha256'],'selected_result_sha256':digest,'provenance':'server_verified_realtime_tool_v1'}
  facts={'result_ok':result.get('ok') is True,'response_completed':result.get('response_status')=='COMPLETED','has_map':isinstance(result.get('map_view_model'),dict),'has_calendar':isinstance(result.get('calendar_evidence'),dict)}
  output={'decision_kind':'selected_read_receipt','module_context':None,'validation_facts':facts,'realtime_output_receipt':proof};identity=(sid,turn_id,request_id,binding['input_hash'])
  current();self.journal.transition(*identity,'provider_completed','disposition_started')
  decision=self.disposition(copy.deepcopy(binding),accepted,output)
  if (not isinstance(decision,dict) or decision.get('schema')!='core.voice-realtime.disposition.v1' or decision.get('phase')!='disposition' or decision.get('permitted') is not True or decision.get('status')!='RECEIPTED' or decision.get('final_answer') is not False or decision.get('policy_authorized') is not False or decision.get('decision_kind')!='selected_read_receipt' or decision.get('operation_id')!=accepted.get('operation_id') or decision.get('realtime_output_receipt')!=proof or decision.get('validation_facts')!=facts):raise RealtimeCoreRefused('selected_read_core_disposition_unconfirmed')
  for k in ('request_id','session_id','turn_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier'):
   if decision.get(k)!=binding[k]:raise RealtimeCoreRefused('selected_read_core_binding_changed')
  current();self.journal.transition(*identity,'disposition_started','decided',disposition=_hash(_canonical(decision)))
  with self.lock:self.selected_read_proofs[key]={'result_hash':digest,'decision_hash':_hash(_canonical(decision))}
  return {'state':'selected_read_core_authorized','request_id':request_id,'selected_result_sha256':digest,'final_answer':False}
 def verify_selected_read(self,session,turn_id,request_id,call,coordinator):
  with self.lock:proof=copy.deepcopy(self.selected_read_proofs.get((getattr(session,'session_id',None),turn_id,request_id)))
  result=((coordinator.get('core_result') or {}).get('result') if isinstance(coordinator,dict) else None)
  if not proof or not isinstance(call,dict) or call.get('capability_id')!='pa.core.turn' or call.get('correlation_id')!=request_id or not isinstance(result,dict):return False
  row=self.journal.status(request_id)
  return bool(row and row['state']=='decided' and row['disposition_sha256']==proof['decision_hash'] and hmac.compare_digest(_hash(_canonical(result)),proof['result_hash']))
 def authorize_olympus(self,session,turn_id,request_id,call,coordinator):
  """Attest a bounded current native display outcome, separate from PA reads."""
  from api.voice_olympus_control import CAPABILITY
  sid=getattr(session,'session_id',None);key=(sid,turn_id,request_id)
  with self.lock:
   pending=self.tool_pending.get(key)
   if not pending or pending.get('attempted'):raise RealtimeCoreRefused('olympus_disposition_unavailable')
   pending['attempted']=True
   binding,accepted,provider=(copy.deepcopy(pending[k]) for k in ('binding','accepted','provider'))
   current=pending['current']
  core=coordinator.get('core_result') if isinstance(coordinator,dict) else None
  voice=coordinator.get('voice_turn') if isinstance(coordinator,dict) else None
  result=core.get('result') if isinstance(core,dict) else None
  receipt=result.get('native_receipt') if isinstance(result,dict) else None
  if (not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE'
      or not isinstance(core,dict) or core.get('request_id')!=request_id or core.get('state')!='result_received_unverified' or core.get('replay_allowed') is not False
      or not isinstance(call,dict) or call.get('capability_id')!=CAPABILITY or call.get('correlation_id')!=request_id
      or not isinstance(voice,dict) or voice.get('session_id')!=sid or voice.get('turn_id')!=turn_id or voice.get('request_id')!=request_id
      or voice.get('provider_response_id')!=provider['provider_response_id'] or voice.get('provider_result_sha256')!=provider['result_sha256']
      or not isinstance(result,dict) or result.get('schema')!='biggy.voice.olympus-result.v1' or result.get('session_id')!=sid
      or result.get('request_id')!=request_id or result.get('replay_allowed') is not False
      or result.get('action')!=(call.get('input',{}).get('olympus_request') or {}).get('action')
      or not isinstance(receipt,dict) or receipt.get('state')!=result.get('state')
      or result.get('state') not in {'committed','failed','rejected','outcome_unknown'}):
   raise RealtimeCoreRefused('olympus_native_receipt_unconfirmed')
  if result['state']=='committed' and (receipt.get('action')!=result['action'] or receipt.get('request_id')!=request_id
      or not re.fullmatch(r'[a-f0-9]{32}',str(receipt.get('command_id') or ''))
      or not re.fullmatch(r'[a-f0-9]{64}',str(receipt.get('generation') or ''))):
   raise RealtimeCoreRefused('olympus_native_receipt_unconfirmed')
  result_hash=_hash(_canonical(result))
  proof={'schema':'core.voice-realtime.olympus-output.v1','request_id':request_id,'session_id':sid,'turn_id':turn_id,
         'conversation_scope_hash':binding['conversation_scope_hash'],'input_hash':binding['input_hash'],
         'provider_response_id':provider['provider_response_id'],'tool_sha256':provider['result_sha256'],
         'olympus_result_sha256':result_hash,'provenance':'server_verified_realtime_tool_v1'}
  facts={'action':result['action'],'state':result['state']}
  output={'decision_kind':'olympus_control_receipt','module_context':None,'validation_facts':facts,'realtime_output_receipt':proof}
  identity=(sid,turn_id,request_id,binding['input_hash'])
  current();self.journal.transition(*identity,'provider_completed','disposition_started')
  decision=self.disposition(copy.deepcopy(binding),accepted,output)
  if (not isinstance(decision,dict) or decision.get('schema')!='core.voice-realtime.disposition.v1'
      or decision.get('phase')!='disposition' or decision.get('permitted') is not True or decision.get('status')!='RECEIPTED'
      or decision.get('final_answer') is not False or decision.get('policy_authorized') is not False
      or decision.get('decision_kind')!='olympus_control_receipt' or decision.get('operation_id')!=accepted.get('operation_id')
      or decision.get('realtime_output_receipt')!=proof or decision.get('validation_facts')!=facts):
   raise RealtimeCoreRefused('olympus_core_disposition_unconfirmed')
  for k in ('request_id','session_id','turn_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier'):
   if decision.get(k)!=binding[k]:raise RealtimeCoreRefused('olympus_core_binding_changed')
  current();decision_hash=_hash(_canonical(decision))
  self.journal.transition(*identity,'disposition_started','decided',disposition=decision_hash)
  with self.lock:self.olympus_proofs[key]={'result_hash':result_hash,'decision_hash':decision_hash}

 def verify_olympus(self,session,turn_id,request_id,call,coordinator):
  from api.voice_olympus_control import CAPABILITY
  with self.lock:proof=copy.deepcopy(self.olympus_proofs.get((session.session_id,turn_id,request_id)))
  result=(coordinator.get('core_result') or {}).get('result')
  if not proof or call.get('capability_id')!=CAPABILITY or call.get('correlation_id')!=request_id or not isinstance(result,dict):
   return False
  row=self.journal.status(request_id)
  return bool(row and row['state']=='decided' and row['disposition_sha256']==proof['decision_hash']
              and hmac.compare_digest(_hash(_canonical(result)),proof['result_hash']))

 def verify_direct(self,session,turn_id,request_id,voice_turn,coordinator):
  """Bounded local proof check for the existing output gate; no network."""
  with self.lock:proof=copy.deepcopy(self.proofs.get((getattr(session,'session_id',None),turn_id,request_id)))
  if not proof or not isinstance(voice_turn,dict) or not isinstance(coordinator,dict):return False
  row=self.journal.status(request_id)
  return bool(row and row['state']=='decided' and row['provider_response_id']==proof['response_id'] and row['output_sha256']==proof['output_hash'] and row['disposition_sha256']==proof['decision_hash'] and voice_turn.get('session_id')==session.session_id and voice_turn.get('turn_id')==turn_id and voice_turn.get('request_id')==request_id and voice_turn.get('provider_response_id')==proof['response_id'] and voice_turn.get('provider_result_sha256')==proof['output_hash'])
