"""Private server-entry candidate for one coordinated Realtime turn.

Construction is explicit. Real n8n ingress, managed ACK and managed output
adapters are not wired. No network, credentials, service or DB is initialized
by importing this module. Never enable without reviewed adapter configuration.
"""
from __future__ import annotations
import contextlib,copy,hmac,logging,re,threading,time
from api.voice_session_lock import voice_session_locks

class CoordinatorUnavailable(RuntimeError):pass

class VoiceCoordinatorRuntime:
 worker_observations=True
 def __init__(self,admission,invoke_coordinator,reserve_output,*,start_physical_ack=None,physical_ack_status=None,thread_factory=None,supported_sources=('physical_pedal',),browser_output=None,capture_rea=None,watch_rea=None,worker_scope=None):
  if not callable(invoke_coordinator) or not callable(reserve_output):raise CoordinatorUnavailable('coordinator_configuration_unavailable')
  self.admission,self.invoke,self.reserve_output,self.ack,self.ack_status=admission,invoke_coordinator,reserve_output,start_physical_ack,physical_ack_status
  self.supported_sources=frozenset(supported_sources)
  self.browser_output=browser_output
  if capture_rea is not None and not callable(capture_rea):raise CoordinatorUnavailable('rea_capture_unavailable')
  if watch_rea is not None and not callable(watch_rea):raise CoordinatorUnavailable('rea_watch_unavailable')
  self.capture_rea=capture_rea
  self.watch_rea=watch_rea
  if worker_scope is not None and not callable(worker_scope):raise CoordinatorUnavailable('worker_scope_unavailable')
  self.worker_scope=worker_scope or contextlib.nullcontext
  if 'browser' in self.supported_sources and browser_output is None:raise CoordinatorUnavailable('browser_output_unavailable')
  self.thread_factory=thread_factory or (lambda fn:threading.Thread(target=fn,daemon=True,name='biggy-voice-coordinator'))
  self.lock=threading.RLock();self.jobs={};self.verify_quotation_delivery=None;self.forget_quotation_content=None
 def ready(self,session,*,lease):
  """Readiness is a preflight only; it never starts or reserves a turn."""
  owner=self.admission.owner
  # Read-only readiness must tolerate brief local writer contention.
  with voice_session_locks(owner.lock,self.admission.session_lock(session.session_id),timeout=2):
   current=owner.lease or {};token=current.get('token');source=current.get('transport')
   if (self.admission.session_getter(session.session_id) is not session or current.get('sid')!=session.session_id
       or not isinstance(token,str) or not isinstance(lease,str) or not hmac.compare_digest(token,lease)
       or owner.clock()>=current.get('expires',0) or source not in {'physical_pedal','browser'}
       or current.get('turn') or current.get('handoff') or current.get('coordinator_managed_turn')):raise CoordinatorUnavailable('voice_custody_unavailable')
   self.admission.source_authority(session,current)
   if getattr(owner,'managed_audio',None) is None or owner.managed_audio.blocked():raise CoordinatorUnavailable('audio_unsettled')
   if source not in self.supported_sources:raise CoordinatorUnavailable('voice_output_unavailable')
   if source=='physical_pedal' and (not callable(self.ack) or not callable(self.ack_status)):raise CoordinatorUnavailable('physical_ack_unavailable')
   return {'ready':True}
 def start(self,session,turn_id,*,lease,cancelled=lambda:False):
  # This is called only after the existing authenticated Owner.begin succeeds.
  # A real physical adapter must queue an exact managed ACK without blocking.
  with self.admission.owner.lock:
   source=(self.admission.owner.lease or {}).get('transport')
  if source not in self.supported_sources:raise CoordinatorUnavailable('voice_output_unavailable')
  if source=='physical_pedal' and (not callable(self.ack) or not callable(self.ack_status)):raise CoordinatorUnavailable('physical_ack_unavailable')
  reservation=self.admission.reserve(session,turn_id,expected_lease=lease)
  return self._start_reserved(session,turn_id,source,reservation,cancelled)
 def start_new(self,session,turn_id,text,*,lease,delivery_mode,cancelled=lambda:False,request_handler=None,document_only=False):
  with self.admission.owner.lock:source=(self.admission.owner.lease or {}).get('transport')
  if source not in self.supported_sources:raise CoordinatorUnavailable('voice_output_unavailable')
  if source=='physical_pedal' and (not callable(self.ack) or not callable(self.ack_status)):raise CoordinatorUnavailable('physical_ack_unavailable')
  from api.paperclip_coordination import explicit_action
  action=explicit_action(text)
  spoken_assignment=action=='assign' and delivery_mode=='audio' and not document_only
  if spoken_assignment and source=='browser':
   from api.paperclip_attention_notifications import account_scope
   from api.routes import _check_same_origin_browser_request
   spoken_assignment=bool(request_handler and account_scope(request_handler)
       and _check_same_origin_browser_request(request_handler,require_provenance=True))
  if action and not spoken_assignment:
   raise CoordinatorUnavailable('paperclip_voice_assignment_unavailable')
  reservation=self.admission.begin_and_reserve(session,turn_id,text,expected_lease=lease,delivery_mode=delivery_mode,**({'document_only':True} if document_only else {}))
  return self._start_reserved(session,turn_id,source,reservation,cancelled,
      request_handler=request_handler,work_text=text,spoken_assignment=spoken_assignment)
 def _start_reserved(self,session,turn_id,source,reservation,cancelled,request_handler=None,work_text=None,spoken_assignment=False):
  key=(session.session_id,turn_id)
  if reservation.get('source')!=({'physical_pedal':'physical','browser':'browser_realtime'}.get(source)):raise CoordinatorUnavailable('voice_custody_changed')
  with self.lock:
   if key in self.jobs:raise CoordinatorUnavailable('turn_already_started')
   from api.olympus_control import request_ticket, selected_physical_ticket
   if source=='physical_pedal':
    selection_epoch=reservation.get('selection_epoch')
    if not selection_epoch:
     with self.admission.lock:selection_epoch=(self.admission.pending.get(turn_id) or {}).get('selection')
    receiver=selected_physical_ticket(session.session_id,selection_epoch)
   else:
    receiver=request_ticket(session.session_id)
   job={'olympus_receiver':receiver,'session':session,'turn_id':turn_id,'request_id':reservation['request_id'],'state':'accepted','source':source,'mode':reservation.get('delivery_mode','audio'),'ack_state':'pending' if source=='physical_pedal' else 'not_requested','taken':False}
   self.jobs[key]=job
  if spoken_assignment:
   job['spoken_assignment']=True
  elif isinstance(work_text,str):
   # Speed shortcut only: a whole request that is exactly one pane phrase skips
   # the Realtime provider. Any other wording goes to the model as usual.
   try:
    from api.gui_fast_path import match_action
    if match_action(work_text):job['pane_phrase']=True
   except Exception:pass
  if request_handler is not None and work_text and not spoken_assignment:
   from api.biggy_worker_awareness import names, select
   if names(work_text):
    from api.paperclip_attention_notifications import account_scope
    # Physical authority is already checked by begin_and_reserve against the
    # exact authenticated controller ACK, selected session and released capture.
    if source=='physical_pedal' or account_scope(request_handler):
     with self.lock:job['worker_read']=(work_text,select(work_text))
  if source=='physical_pedal':
   try:self.thread_factory(lambda:self._scoped(self._ack,job)).start()
   except Exception:
    with self.lock:job['ack_state']='unknown'
  # Called synchronously on the original authenticated request, without owner
  # or writer locks. It must be bounded/local; neither handler nor credentials
  # are passed to the provider or coordinator. Failure disables REA only.
  if self.capture_rea is not None and request_handler is not None and not spoken_assignment:
   try:principal=self.capture_rea(request_handler,session,turn_id,reservation['request_id'])
   except Exception:principal=None
   if principal is not None:
    with self.lock:job['rea_principal']=principal
  try:self.thread_factory(lambda:self._scoped(self._run,job,cancelled)).start()
  except Exception:
   with self.lock:job['state']='unknown'
  return {'accepted':True,'session_id':session.session_id,'turn_id':turn_id,'request_id':reservation['request_id'],'auto_resend':False}
 def _scoped(self,fn,*args):
  try:
   with self.worker_scope():return fn(*args)
  except Exception as error:
   if fn==self._run:
    logging.getLogger('biggy.voice.diagnostic').warning('voice_worker stage=worker_scope exception=%s reason=unavailable',type(error).__name__ if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',type(error).__name__) else 'OtherError')
   if args and isinstance(args[0],dict):
    with self.lock:
     if fn==self._run:args[0]['state']='unknown'
     elif fn==self._ack:args[0]['ack_state']='unknown'
 def rea_principal(self,session,turn_id,request_id):
  """Local lookup for a registered adapter; never exposed over HTTP/n8n."""
  with self.lock:
   job=self.jobs.get((session.session_id,turn_id))
   if not job or job['session'] is not session or job['request_id']!=request_id or job.get('rea_principal') is None:raise CoordinatorUnavailable('rea_principal_unavailable')
   return job['rea_principal']
 def rea_principal_for_request(self,session,request_id):
  with self.lock:
   matches=[job for job in self.jobs.values() if job['session'] is session and job['request_id']==request_id and job.get('rea_principal') is not None]
   if len(matches)!=1:raise CoordinatorUnavailable('rea_principal_unavailable')
   return matches[0]['rea_principal']
 def _ack(self,job):
  try:
   receipt=self.ack(job['session'],job['turn_id'],job['request_id'])
   state='queued' if isinstance(receipt,dict) and receipt.get('queued') is True and isinstance(receipt.get('operation_id'),str) else 'unknown'
  except Exception as error:
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_ack stage=reservation exception=%s reason=unavailable',kind)
   receipt=None;state='unknown'
  with self.lock:job['ack_state']=state;job['ack_receipt']=copy.deepcopy(receipt)
 def _record_stage(self,job,stage,started):
  # Fixed metadata only; logging cannot alter the turn's disposition.
  if stage not in {'provider_completed','coordinator_completed','decision_committed'}:return
  rid=job.get('request_id')
  rid=rid if isinstance(rid,str) and re.fullmatch(r'h_[a-z0-9]{28}',rid) else 'unavailable'
  try:logging.getLogger('biggy.voice.diagnostic').warning('voice_stage request_id=%s stage=%s elapsed_ms=%d',rid,stage,max(0,round((time.monotonic()-started)*1000)))
  except Exception:pass
 def _invoke_native_paperclip(self,job,text,native_id,guard):
  from api.routes import _request_core_voice_received
  session,turn_id=job['session'],job['turn_id']
  history=[row for row in session.messages if (row.get('biggy_realtime') or {}).get('turn_id')!=turn_id]
  return _request_core_voice_received(session,text,history=history,personality='biggy',
      conversation_request_id=native_id,structured_native_governed_plan=True,
      worker_coordination_allowed=True,paperclip_voice_dispatch=guard)

 def _invoke_native(self,job,text,native_id):
  """Empty handoff: the same governed native lane the typed composer uses."""
  from api import biggy_gui_control as gui, gui_fast_path
  from api.olympus_control import voice_receiver_scope
  log=logging.getLogger('biggy.voice.diagnostic');session,turn_id=job['session'],job['turn_id']
  rid=job['request_id'] if re.fullmatch(r'h_[a-z0-9]{28}',str(job.get('request_id'))) else 'unavailable'
  started=time.monotonic()
  with gui.pedal_scope(session.session_id,native_id) as receiver,voice_receiver_scope(job.get('olympus_receiver')):
   action=gui_fast_path.match_action(text)
   if action:
    state='not_dispatched'
    if receiver is not None:
     try:state=str((gui.COMMANDS.execute(receiver,native_id,{'action':action,'request_id':native_id}) or {}).get('state') or 'outcome_unknown')
     except Exception:state='outcome_unknown'
    log.warning('voice_native request_id=%s lane=pane action=%s state=%s elapsed_ms=%d',rid,action,state if re.fullmatch(r'[a-z_]{1,32}',state) else 'other',round((time.monotonic()-started)*1000))
    return {'text':gui_fast_path.pane_reply(action,state),'receipt':{'lane':'gui_fast_path','action':action,'state':state,'native_id':native_id}}
   try:
    from api.routes import _request_core_voice_received
    history=[row for row in session.messages if (row.get('biggy_realtime') or {}).get('turn_id')!=turn_id]
    from api.biggy_gpt_turn_model import voice_origin_scope
    with voice_origin_scope():
     primary=_request_core_voice_received(session,text,history=history,personality='biggy',
         conversation_request_id=native_id,structured_native_governed_plan=True)
   except Exception as error:
    kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
    log.warning('voice_native request_id=%s lane=native state=fault exception=%s elapsed_ms=%d',rid,kind,round((time.monotonic()-started)*1000))
    logging.getLogger(__name__).exception('voice native lane fault')
    try:
     from api.biggy_gpt import acknowledge_history
     acknowledge_history(native_id)  # Same release as an unconfirmed turn: a fault must not lock the conversation.
    except Exception:pass
    return {'text':"I couldn't confirm that finished. Check the screen before asking again.",'receipt':{'lane':'native_gpt','state':'fault','exception':kind,'native_id':native_id}}
  delivery=primary.get('delivery_state') if isinstance(primary,dict) else 'invalid'
  spoken=((primary.get('spoken_text') or primary.get('reply')) if isinstance(primary,dict) else None)
  backend=str(primary.get('backend') or '')[:40] if isinstance(primary,dict) else ''
  ok=delivery in (None,'completed') and not primary.get('agent_handoff') and isinstance(spoken,str) and bool(spoken.strip())
  log.warning('voice_native request_id=%s lane=native state=%s backend=%s elapsed_ms=%d',rid,'completed' if ok else 'unconfirmed',backend if re.fullmatch(r'[A-Za-z0-9_.:-]{0,40}',backend) else 'other',round((time.monotonic()-started)*1000))
  if ok and backend=='gpt':
   # The pedal row is this turn's saved transcript; release the journal receipt
   # so a later turn is not held for reconciliation.
   try:
    from api.biggy_gpt import acknowledge_history
    acknowledge_history(native_id)
   except Exception:logging.getLogger(__name__).exception('voice native history acknowledgment failed')
  if not ok:
   # The spoken refusal is this turn's final, saved outcome and is never replayed. Release its journal
   # receipt as well; left held, it blocks every later turn in the conversation (2026-11-12 10:37).
   try:
    from api.biggy_gpt import acknowledge_history
    acknowledge_history(native_id)
   except Exception:pass  # No completed native row for this turn: nothing is held.
   return {'text':"I couldn't finish that by voice. Nothing else was changed. Try it from the keyboard.",'receipt':{'lane':'native_gpt','state':'unconfirmed','delivery_state':str(delivery)[:40],'native_id':native_id}}
  return {'text':spoken.strip(),'receipt':{'lane':'native_gpt','state':'completed','backend':backend,'native_id':native_id}}

 def _native_lane(self,job,cancelled,started,*,provider_required):
  result=self.admission.run_native_turn(job['session'],job['turn_id'],job['request_id'],cancelled=cancelled,
      invoke=lambda text,native_id:self._invoke_native(job,text,native_id),provider_required=provider_required)
  self._record_stage(job,'decision_committed',started)
  with self.lock:job['state']='awaiting_output_authority';job['result']={**result,'voice_personality':'biggy'}

 @staticmethod
 def _empty_handoff_is_native(text):
  """An empty verified handoff belongs to native planning, regardless of words."""
  return isinstance(text,str) and bool(text.strip())

 @staticmethod
 def _refusal_text(reason):
  if reason=='unsupported_tool_capability':return "I can't do that by voice yet."
  if reason in {'voice_session_busy','shared_custody_changed','shared_custody_unavailable'}:return "I was busy and couldn't run that. Nothing was changed. Ask me again."
  return "I couldn't run that request. Nothing was changed."

 def _run(self,job,cancelled):
  stage='provider_start';started=time.monotonic()
  try:
   with self.lock:job['state']='provider_running'
   if job.get('spoken_assignment'):
    stage='paperclip_native'
    result=self.admission.run_native_paperclip(job['session'],job['turn_id'],job['request_id'],
        cancelled=cancelled,invoke=lambda text,rid,guard:self._invoke_native_paperclip(job,text,rid,guard))
    with self.lock:
     job['state']='awaiting_output_authority';job['result']={**result,'voice_personality':'biggy'}
    return
   if job.get('pane_phrase'):
    stage='native_lane'
    self._native_lane(job,cancelled,started,provider_required=False)
    return
   options={}
   if job.get('olympus_receiver'):
    options['olympus_receiver']=job['olympus_receiver']
   if job.get('worker_read') and not cancelled():
    from api.biggy_worker_awareness import prompt
    # Fetch outside audio/session locks. A single frozen projection is bound
    # to this turn and rechecked by the existing provider custody guards.
    options['worker_observation']=prompt(*job['worker_read'])
   self.admission.run_provider(job['session'],job['turn_id'],cancelled=cancelled,**options)
   if cancelled():raise CoordinatorUnavailable('turn_cancelled')
   self._record_stage(job,'provider_completed',started)
   stage='provider_result';verified=self.admission.verifier.get_verified_result(job['session'].session_id,job['turn_id'])
   if job.get('worker_read') and job['worker_read'][1] is not None and (
       not isinstance(verified,dict) or verified.get('kind')!='direct'):
    raise CoordinatorUnavailable('worker_observation_is_read_only')
   arguments=verified.get('tool_arguments') if isinstance(verified,dict) and verified.get('kind')=='tool' else None
   if isinstance(arguments,dict) and 'rea_request' in arguments:
    principal=self.rea_principal(job['session'],job['turn_id'],job['request_id'])
    principal.bind_request(copy.deepcopy(arguments['rea_request']))
    if cancelled():raise CoordinatorUnavailable('turn_cancelled')
   if isinstance(verified,dict) and verified.get('kind')=='tool' and arguments=={}:
    stage='native_scope'
    users=[r for r in list(job['session'].messages) if r.get('role')=='user' and (r.get('biggy_realtime') or {}).get('turn_id')==job['turn_id']]
    owner_text=users[0].get('content') if len(users)==1 else None
    if isinstance(owner_text,str) and self._empty_handoff_is_native(owner_text):
     with self.lock:job['state']='coordinating'
     stage='native_lane'
     self._native_lane(job,cancelled,started,provider_required=True)
     return
   with self.lock:job['state']='coordinating'
   stage='coordinator'
   try:response=self.invoke(job['turn_id'])
   except Exception as refused:
    # A claim refused before any ledger claim or dispatch ends at once with a
    # fixed spoken sentence. After a committed dispatch the turn stays unknown.
    reason=str(refused)
    if not reason.startswith('claim_refused:'):raise
    reason=reason[len('claim_refused:'):]
    logging.getLogger('biggy.voice.diagnostic').warning('voice_refusal request_id=%s reason=%s',job['request_id'] if re.fullmatch(r'h_[a-z0-9]{28}',str(job.get('request_id'))) else 'unavailable',reason if re.fullmatch(r'[a-z][a-z0-9_]{0,63}',reason) else 'unavailable')
    stage='refusal_commit'
    result=self.admission.complete_refusal(job['session'],job['turn_id'],job['request_id'],self._refusal_text(reason),cancelled=cancelled)
    self._record_stage(job,'decision_committed',started)
    with self.lock:job['state']='awaiting_output_authority';job['result']={**result,'voice_personality':'biggy'}
    return
   if not isinstance(response,dict):raise CoordinatorUnavailable('coordinator_response_unavailable')
   self._record_stage(job,'coordinator_completed',started)
   decision=response.get('decision')
   stage='decision_commit'
   if decision=='DIRECT_FAST':result=self.admission.complete_direct(job['turn_id'],response)
   elif decision=='PA_CORE':
    with self.admission.lock:capability=(self.admission.pending.get(job['turn_id'],{}).get('core_call') or {}).get('capability_id')
    if capability=='rea.website.start' and job['source']=='physical_pedal':self._await_transfer_ack(job,cancelled)
    result=self.admission.complete_tool(job['turn_id'],response)
   else:raise CoordinatorUnavailable('coordinator_refused_or_unknown')
   self._record_stage(job,'decision_committed',started)
   # Only verified commit paths supply an Argus speaker; all other paths retain Biggy.
   if result.get('voice_personality','biggy') not in {'biggy','argus'}:raise CoordinatorUnavailable('voice_speaker_unavailable')
   result.setdefault('voice_personality','biggy')
   with self.lock:job['state']='transferred' if result.get('state')=='transferred' else 'awaiting_output_authority';job['result']=copy.deepcopy(result)
   if result.get('state')=='transferred' and self.watch_rea is not None:
    try:
     principal=self.rea_principal(job['session'],job['turn_id'],job['request_id'])
     self.thread_factory(lambda:self._scoped(self.watch_rea,job['session'],job['turn_id'],job['request_id'],principal)).start()
    except Exception:pass  # Existing REA job remains authoritative; never replay.
  except Exception as error:
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   known={'voice_session_busy','cancelled_before_provider','provider_already_started_or_unknown','session_changed','input_changed','provider_context_unavailable','shared_custody_changed','shared_custody_unavailable','turn_cancelled','provider_ownership_changed','source_authority_unavailable','ownership_changed','turn_not_admitted','source_changed','coordinator_response_unavailable','coordinator_refused_or_unknown','worker_observation_is_read_only','paperclip_voice_result_unconfirmed','paperclip_voice_custody_changed','paperclip_voice_input_changed','dispatch_unknown','failed_before_dispatch','native_voice_custody_changed','native_voice_handoff_required','native_voice_already_committed','native_voice_result_unconfirmed','verified_provider_result_unavailable','provider_context_changed','refusal_custody_changed','claim_not_new','already_decided_or_unknown','refusal_text_invalid'}
   if kind=='ProviderRefused':
    known.update({'invalid_timeout','transport_unavailable','invalid_turn','turn_already_started','cancelled','provider_timeout_unknown','invalid_event','invalid_response_identity','invalid_delta','provider_incomplete','invalid_output','mixed_or_unknown_tool','multiple_tool_calls','unexpected_tool_name','tool_with_message','tool_with_unpaired_delta','tool_with_other_items','invalid_tool_arguments','invalid_message','text_receipt_mismatch','provider_error'})
   if kind=='QuotationCommitRefused':
    known.update({'quotation_admission_busy','quotation_already_committed','quotation_already_decided','quotation_citation_invalid','quotation_classification_unavailable','quotation_commit_unknown','quotation_core_authority_changed','quotation_core_authority_unavailable','quotation_custody_after_save_unknown','quotation_custody_changed','quotation_deadline_expired','quotation_decision_changed','quotation_disposition_unavailable','quotation_input_changed','quotation_observation_changed','quotation_output_invalid','quotation_owner_busy','quotation_revalidation_unavailable','quotation_session_busy','quotation_session_changed'})
   reason=str(error) if str(error) in known else 'unavailable'
   rid=job.get('request_id');rid=rid if isinstance(rid,str) and re.fullmatch(r'h_[a-z0-9]{28}',rid) else 'unavailable'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_worker request_id=%s stage=%s exception=%s reason=%s elapsed_ms=%d',rid,stage,kind,reason,round((time.monotonic()-started)*1000))
   with self.lock:job['state']='unknown'
 def _await_transfer_ack(self,job,cancelled):
  """Before releasing a physical turn, settle the exact local ACK first."""
  deadline=time.monotonic()+20
  while time.monotonic()<deadline:
   if cancelled():raise CoordinatorUnavailable('turn_cancelled')
   with self.lock:state=job['ack_state'];receipt=copy.deepcopy(job.get('ack_receipt'))
   if state=='unknown':raise CoordinatorUnavailable('acknowledgment_unsettled')
   if state=='queued':
    proof=self.ack_status(job['session'].session_id,job['turn_id'],job['request_id'],receipt['operation_id'])
    if proof.get('terminal') is True:
     if proof.get('state')!='completed':raise CoordinatorUnavailable('acknowledgment_unsettled')
     return
   threading.Event().wait(.1)
  raise CoordinatorUnavailable('acknowledgment_unsettled')
 def status(self,session,turn_id,*,lease):
  admission_status=self.admission.authorize_status(session,turn_id,expected_lease=lease)
  with self.lock:
   job=self.jobs.get((session.session_id,turn_id))
   if not job or job['session'] is not session:raise CoordinatorUnavailable('turn_unavailable')
   state='completed' if isinstance(admission_status,dict) and admission_status.get('finished') is True and job['state'] in {'output_reserved','displayed'} else job['state']
   ack_state=job['ack_state'];ack=copy.deepcopy(job.get('ack_receipt'));request_id=job['request_id'];source=job['source']
   output_completion=job.get('physical_output_completion')
  ack_terminal=False
  if source=='physical_pedal' and state=='awaiting_output_authority':
   if ack_state=='unknown':state='output_unknown'
   elif ack_state=='queued':
    try:
     proof=self.ack_status(session.session_id,turn_id,request_id,ack['operation_id'])
     if isinstance(proof,dict) and proof.get('terminal') is True:
      ack_terminal=proof.get('state')=='completed'
      if not ack_terminal:state='output_unknown'
    except Exception:pass
  if source=='physical_pedal' and state=='output_reserved' and output_completion is not None:
   # A stopped worker is not proof of playback. A successful turn still
   # needs the exact finished history receipt above.
   if output_completion.done():
    from api.voice_session_lock import VoiceSessionBusy
    try:
     finished=(output_completion.result() is True
         and self.admission.authorize_status(session,turn_id,expected_lease=lease).get('finished') is True)
    except VoiceSessionBusy:raise
    except Exception:finished=False
    state='completed' if finished else 'output_unknown'
  return {'session_id':session.session_id,'turn_id':turn_id,'request_id':request_id,'state':state,'ack_state':ack_state,'ack_terminal':ack_terminal,'auto_resend':False,'acoustic_delivery_verified':False}
 def reserve_result(self,session,turn_id,*,lease,browser=None):
  """Never return substantive output without a separate exact audio admission.

  The callback must atomically reserve the correct managed output and prove any
  prior ACK terminal; this prototype has no production callback yet.
  """
  with self.lock:
   job=self.jobs.get((session.session_id,turn_id))
   if not job or job['session'] is not session or job['state']!='awaiting_output_authority' or job['taken']:raise CoordinatorUnavailable('result_unavailable')
   if job['source']=='browser' and job['mode']=='audio':
    if not isinstance(browser,dict) or set(browser)!={'client_id','playback_id','cleanup_token'}:raise CoordinatorUnavailable('browser_cleanup_required')
   elif browser is not None:raise CoordinatorUnavailable('browser_cleanup_unexpected')
   if job['source']=='physical_pedal' and job['ack_state']!='queued':raise CoordinatorUnavailable('acknowledgment_unsettled')
   result=copy.deepcopy(job['result']);ack=copy.deepcopy(job.get('ack_receipt'))
  # Reject another browser's lease before consuming the output reservation.
  self.admission.authorize_delivery(session,turn_id,expected_lease=lease)
  if result.get('quotation_committed') is True:
   verify=self.verify_quotation_delivery
   try:verified=callable(verify) and verify(session,turn_id,job['request_id'],result) is True
   except Exception:verified=False
   if not verified:
    with self.lock:
     if job['state']=='awaiting_output_authority':job['state']='output_unknown'
    raise CoordinatorUnavailable('quotation_delivery_unavailable')
  if job['source']=='physical_pedal':
   proof=self.ack_status(session.session_id,turn_id,job['request_id'],ack['operation_id'])
   if not isinstance(proof,dict) or proof.get('terminal') is not True or proof.get('state')!='completed':raise CoordinatorUnavailable('acknowledgment_unsettled')
  with self.lock:
   if job['state']!='awaiting_output_authority' or job['taken']:raise CoordinatorUnavailable('result_already_reserved_or_unknown')
   # Fence before any output callback. Even a lost callback response cannot
   # cause another output reservation for this turn.
   job['state']='reserving_output'
  try:
   identity=self.admission.authorize_delivery(session,turn_id,expected_lease=lease)
   if job['source']=='browser' and job['mode']=='displayed':
    receipt=self.admission.finish_displayed(session,turn_id,identity['request_id'],lease,result['text'])
    if result.get('quotation_committed') is True and callable(self.forget_quotation_content):
     try:self.forget_quotation_content(session,identity['request_id'])
     except Exception:pass
    with self.lock:job['taken']=True;job['state']='displayed'
    return {'state':'displayed','request_id':identity['request_id'],'result':result,'playback_complete':False,'acoustic_delivery_verified':False}
   if browser is not None:identity['browser']=copy.deepcopy(browser)
   # The callback is the final atomic managed-output admission, not a mutable
   # browser flag; it must reject unknown/active media and pending ACK.
   receipt=self.reserve_output(identity,ack,result)
   if not isinstance(receipt,dict) or receipt.get('reserved') is not True or receipt.get('request_id')!=identity['request_id'] or not isinstance(receipt.get('operation_id'),str):raise CoordinatorUnavailable('managed_output_not_reserved')
   if result.get('quotation_committed') is True and callable(self.forget_quotation_content):
    try:self.forget_quotation_content(session,identity['request_id'])
    except Exception:pass
  except Exception:
   with self.lock:job['state']='output_unknown'
   raise
  with self.lock:
   if job['state']!='reserving_output' or job['taken']:raise CoordinatorUnavailable('result_already_reserved_or_unknown')
   job['taken']=True;job['state']='output_reserved'
   if job['source']=='physical_pedal':job['physical_output_completion']=receipt.get('physical_output_completion')
  return {'state':'output_reserved','request_id':identity['request_id'],'operation_id':receipt['operation_id'],'result':result,'playback_complete':False}

 def browser_action(self,operation,session,turn_id,*,lease,client_id,playback_id,cleanup_token,offset=None,next_offset=None,state=None,stopped=None,data=None,headers=None,write=None):
  if self.browser_output is None:raise CoordinatorUnavailable('browser_output_unavailable')
  started=time.monotonic()
  try:
   identity=self.admission.authorize_delivery(session,turn_id,expected_lease=lease)
   if identity.get('source')!='browser_realtime':raise CoordinatorUnavailable('browser_source_required')
  except Exception as error:
   import logging,re
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   status=getattr(error,'status',None);status=status if type(status) is int and 100<=status<=599 else 0
   phase=operation if operation in {'segment','render','send','receipt','complete'} else 'other'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_audio operation=%s stage=authorize_delivery exception=%s status=%d elapsed_ms=%d',phase,kind,status,round((time.monotonic()-started)*1000))
   raise
  with self.lock:
   job=self.jobs.get((session.session_id,turn_id))
   if not job or job['session'] is not session or job['state']!='output_reserved' or not job['taken']:raise CoordinatorUnavailable('result_unavailable')
   result=copy.deepcopy(job['result'])
  args=(session,turn_id,identity['request_id'],lease,result['text'])
  kw={'client_id':client_id,'playback_id':playback_id,'cleanup_token':cleanup_token}
  if operation=='segment':return self.browser_output.segment(*args,offset=offset,**kw)
  if operation=='render':return self.browser_output.render(*args,offset=offset,next_offset=next_offset,voice_personality=result.get('voice_personality'),**kw)
  if operation=='send':return self.browser_output.send(*args,data,offset=offset,next_offset=next_offset,headers=headers,write=write,**kw)
  if operation=='receipt':return self.browser_output.receipt(*args,offset=offset,next_offset=next_offset,state=state,stopped=stopped,**kw)
  if operation=='complete':return self.browser_output.complete(*args,**kw)
  raise CoordinatorUnavailable('browser_operation_unavailable')
