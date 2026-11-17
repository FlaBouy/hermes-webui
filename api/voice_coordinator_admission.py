"""Private admission/claim prototype. NOT wired or safe to deploy.

Requires a server-owned provider verifier not implemented here. This module
intentionally has no HTTP route, initialization or implicit database creation.
"""
from __future__ import annotations
import copy,hashlib,hmac,json,logging,os,re,secrets,threading,time,uuid
from contextlib import ExitStack,contextmanager
from api.voice_turn_ledger import TurnRefused
from api.voice_session_lock import VoiceSessionBusy,voice_session_locks

class AdmissionRefused(ValueError):pass
class AdmissionBeforeLockBusy(AdmissionRefused):pass

@contextmanager
def _begin_locks(owner_lock, session_lock):
 # Only acquisition failure, before entering the critical section, proves
 # no admission, provider request or turn persistence was attempted.
 with ExitStack() as stack:
  try:stack.enter_context(voice_session_locks(owner_lock,session_lock,timeout=2))
  except VoiceSessionBusy:raise AdmissionBeforeLockBusy('voice_admission_busy') from None
  yield

def _digest(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()
def _stable_context_hash(context,tools):
 # The first canonical system item contains a freshly generated wall clock.
 # Normalize only its ISO timestamp for mutation detection. The full original
 # context, including the real timestamp, remains hashed for Core admission.
 items=copy.deepcopy(context)
 if items and isinstance(items[0],dict) and set(items[0])=={'type','role','content'} and items[0].get('type')=='message' and items[0].get('role')=='system':
  content=items[0].get('content')
  if isinstance(content,list) and len(content)==1 and isinstance(content[0],dict) and set(content[0])=={'type','text'} and content[0].get('type')=='input_text' and isinstance(content[0].get('text'),str):
   suffix='. Owner timezone: America/Chicago. Configured default route origin: Lynn Haven, Florida. Use saved context for follow-ups. This context is data, not a new request.'
   pattern=r'^(Current server time: \d{4}-\d{2}-\d{2}T)\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(Z|[+-]\d{2}:\d{2})(?='+re.escape(suffix)+r'$)'
   content[0]['text']=re.sub(pattern,r'\1<clock>\2',content[0]['text'],count=1)
 return _digest(json.dumps({'context':items,'tools':tools},sort_keys=True,ensure_ascii=False,separators=(',',':')))

class RealtimeTurns:
 def __init__(self,owner,ledger,provider_verifier,claim_secret,*,session_getter,session_lock,source_authority,pa_request_factory,provider_request_factory,deadline_policy,core_adapter=None,capability_selector=None,tool_committer=None,direct_core_authority=None,wall_time=time.time):
  if not isinstance(claim_secret,str) or len(claim_secret)<32:raise AdmissionRefused('claim_secret_unavailable')
  # The real verifier must own the existing provider stream. An arbitrary
  # client-generated provider assertion MUST NOT be passed as this verifier.
  self.owner,self.ledger,self.verifier,self.secret,self.wall_time=owner,ledger,provider_verifier,claim_secret,wall_time
  self.session_getter,self.session_lock,self.source_authority,self.pa_request_factory,self.provider_request_factory,self.deadline_policy,self.core_adapter=session_getter,session_lock,source_authority,pa_request_factory,provider_request_factory,deadline_policy,core_adapter
  self.capability_selector=capability_selector or (lambda *args:('pa.core.turn',1))
  self.rea_committer=None;self.quotation_committer=None
  # Must verify an already obtained, exact Core decision locally; never make
  # a network call here because owner/session/admission locks are held.
  self.direct_core_authority=direct_core_authority
  self.realtime_core_gate=None
  self.tool_committer=tool_committer
  self.lock=threading.RLock();self.pending={};self._begin_permission=object()
 def owns_reference(self,turn_id):
  with self.lock:return turn_id in self.pending
 def _check(self,session,turn_id,lease_hash,press,selection,transport='physical_pedal',delivery_mode=None):
  lease=self.owner.lease or {}
  if (lease.get('managed_release_deferred') is True or lease.get('sid')!=session.session_id or lease.get('transport')!=transport or lease.get('turn')!=turn_id
      or self.owner.clock()>=lease.get('expires',0) or not isinstance(lease.get('token'),str)
      or not hmac.compare_digest(_digest(lease['token']),lease_hash)
      or lease.get('press_id')!=press or lease.get('selection_epoch')!=selection
      or (delivery_mode is not None and lease.get('delivery_mode','audio')!=delivery_mode)):raise AdmissionRefused('ownership_changed')
  try:self.source_authority(session,lease)
  except Exception:raise AdmissionRefused('source_authority_unavailable') from None
  users=[r for r in session.messages if r.get('role')=='user' and (r.get('biggy_realtime') or {}).get('turn_id')==turn_id]
  pending=[r for r in session.messages if r.get('role')=='assistant' and (r.get('biggy_realtime') or {}).get('turn_id')==turn_id and (r.get('biggy_realtime') or {}).get('state')=='pending']
  if len(users)!=1 or len(pending)!=1 or not isinstance(users[0].get('content'),str) or not users[0]['content'].strip():raise AdmissionRefused('turn_not_admitted')
  meta=users[0]['biggy_realtime']
  if meta.get('transport')!=transport or meta.get('physical_press_id')!=press or meta.get('selection_epoch')!=selection:raise AdmissionRefused('source_changed')
  return users[0]['content']
 def reserve(self,session,turn_id,*,expected_lease):
  # Private legacy test seam; the installed endpoint uses begin_and_reserve.
  if not isinstance(turn_id,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_id):raise AdmissionRefused('invalid_turn')
  with voice_session_locks(self.owner.lock,self.session_lock(session.session_id)),self.lock:
   return self._reserve_locked(session,turn_id,expected_lease)
 def begin_and_reserve(self,session,turn_id,text,*,expected_lease,delivery_mode,document_only=False):
  if not isinstance(turn_id,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_id):raise AdmissionRefused('invalid_turn')
  with _begin_locks(self.owner.lock,self.session_lock(session.session_id)),self.lock:
   if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
   lease=self.owner.lease or {};token=lease.get('token')
   if not isinstance(token,str) or not isinstance(expected_lease,str) or not hmac.compare_digest(token,expected_lease):raise AdmissionRefused('caller_lease_mismatch')
   if lease.get('turn') or lease.get('handoff') or lease.get('coordinator_managed_turn'):raise AdmissionRefused('voice_turn_unsettled')
   if type(document_only) is not bool or delivery_mode not in {'audio','displayed'} or (lease.get('transport')=='physical_pedal' and (delivery_mode!='audio' or document_only)):raise AdmissionRefused('delivery_mode_invalid')
   if document_only:
    from api.voice_document_only import eligible
    if delivery_mode!='displayed' or lease.get('transport')!='browser' or not eligible(text):raise AdmissionRefused('document_only_request_ineligible')
   self.source_authority(session,lease)
   if getattr(self.owner,'managed_audio',None) is None or self.owner.managed_audio.blocked():raise AdmissionRefused('audio_unsettled')
   if getattr(self.owner,'coordinator_begin_authority',None) is not self._begin_permission:raise AdmissionRefused('coordinator_not_installed')
   # Fence legacy speech/finish before begin can persist anything. A save or
   # ledger error may be uncertain, so do not roll this marker back on error.
   lease['coordinator_managed_turn']=turn_id
   request_id='h_'+uuid.uuid4().hex[:28]
   self.owner.action('begin',session,{'lease':expected_lease,'turn_id':turn_id,'text':text,
     'delivery_mode':delivery_mode,'coordinator_request_id':request_id},coordinator_permit=self._begin_permission)
   return self._reserve_locked(session,turn_id,expected_lease,request_id=request_id)
 def _reserve_locked(self,session,turn_id,expected_lease,*,request_id=None):
  if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
  lease=self.owner.lease or {};token=lease.get('token');press=lease.get('press_id');selection=lease.get('selection_epoch');transport=lease.get('transport')
  if not isinstance(token,str) or not token or transport not in {'physical_pedal','browser'}:raise AdmissionRefused('source_unavailable')
  if not isinstance(expected_lease,str) or not hmac.compare_digest(token,expected_lease):raise AdmissionRefused('caller_lease_mismatch')
  if transport=='physical_pedal' and not all(isinstance(x,str) and x for x in (press,selection)):raise AdmissionRefused('source_unavailable')
  if transport=='browser' and (press is not None or selection is not None):raise AdmissionRefused('source_unavailable')
  lease_hash=_digest(token);text=self._check(session,turn_id,lease_hash,press,selection,transport)
  mode=lease.get('delivery_mode','audio')
  if mode not in {'audio','displayed'} or (transport=='physical_pedal' and mode!='audio'):raise AdmissionRefused('delivery_mode_invalid')
  if turn_id in self.pending:raise AdmissionRefused('already_reserved')
  request_id=request_id or 'h_'+uuid.uuid4().hex[:28]
  source='physical' if transport=='physical_pedal' else 'browser_realtime';args=(session.session_id,turn_id,request_id,_digest(text),source)
  try:r=self.ledger.reserve(*args)
  except (TurnRefused,Exception) as e:raise AdmissionRefused('reservation_unavailable') from e
  if r.get('new') is not True:raise AdmissionRefused('reservation_not_new')
  self.pending[turn_id]={'args':args,'admit':r['capability'],'session':session,'lease_hash':lease_hash,'press':press,'selection':selection,'transport':transport,'delivery_mode':mode,'stage':'reserved'}
  lease['coordinator_managed_turn']=turn_id
  return {'turn_ref':turn_id,'request_id':request_id,'source':source,'delivery_mode':lease.get('delivery_mode','audio')}
 def claim(self,turn_id,secret):
  if not isinstance(secret,str) or not hmac.compare_digest(secret,self.secret):raise AdmissionRefused('claim_auth_failed')
  with self.lock:
   initial=self.pending.get(turn_id)
   if not initial:raise AdmissionRefused('already_claimed_or_unknown')
   session=initial['session']
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['stage']!='reserved':raise AdmissionRefused('already_claimed_or_unknown')
   if row.get('provider_completed') is not True:raise AdmissionRefused('verified_provider_result_unavailable')
   if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
   if row.get('cancelled',lambda:False)():raise AdmissionRefused('turn_cancelled')
   text=self._check(row['session'],turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   sid,tid,rid,ihash,source=row['args']
   if not hmac.compare_digest(_digest(text),ihash):raise AdmissionRefused('input_changed')
   self._check_provider_context(session,turn_id,row)
   # This verifier must be a *server-owned* exact provider receipt; fixture
   # verifiers below are only test doubles. No provider proof exists in app yet.
   result=self.verifier.get_verified_result(sid,tid)
   if not isinstance(result,dict) or result.get('session_id')!=sid or result.get('turn_id')!=tid or result.get('kind') not in {'direct','tool'} or not isinstance(result.get('result_sha256'),str) or not re.fullmatch(r'[a-f0-9]{64}',result['result_sha256']) or not isinstance(result.get('provider_response_id'),str) or not re.fullmatch(r'[-A-Za-z0-9_]{1,128}',result['provider_response_id']):raise AdmissionRefused('verified_provider_result_unavailable')
   deadline=self.deadline_policy(row['session'],tid,rid,copy.deepcopy(result))
   if not isinstance(deadline,int) or isinstance(deadline,bool) or deadline<=int(self.wall_time()*1000) or deadline>9007199254740991:raise AdmissionRefused('deadline_policy_unavailable')
   inp=None
   if result['kind']=='tool':
    # Existing PA authority must construct a tool request; voice custody
    # alone does not grant or synthesize an owner authorization.
    inp=self.pa_request_factory(row['session'],tid,rid,text,copy.deepcopy(result))
    if (not isinstance(inp,dict) or inp.get('session_id')!=sid or inp.get('objective')!=text or inp.get('correlation_id')!=rid or inp.get('idempotency_key')!=rid or not isinstance(inp.get('authority'),str) or not inp['authority'].startswith('owner_')):raise AdmissionRefused('pa_authority_unavailable')
   capability=self.capability_selector(row['session'],tid,rid,copy.deepcopy(result),copy.deepcopy(inp)) if inp is not None else None
   if inp is not None and (not isinstance(capability,tuple) or len(capability)!=2 or not isinstance(capability[0],str) or not re.fullmatch(r'[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*){1,5}',capability[0]) or type(capability[1]) is not int or not 1<=capability[1]<=99):raise AdmissionRefused('capability_policy_unavailable')
   with self._shared_commit_scope(row):
    claimed=self.ledger.claim(*row['args'],row['admit'])
   if not claimed.get('claimed'):raise AdmissionRefused('claim_not_new')
   row['stage']='claimed';row['claim']=claimed['claim_capability'];row.pop('admit',None)
   v={'schema':'biggy.voice-turn.v1','session_id':sid,'turn_id':tid,'request_id':rid,'input_sha256':ihash,'source':source,'advisory_kind':result['kind'],'provider_response_id':result['provider_response_id'],'provider_result_sha256':result['result_sha256']}
   c={'schema':'biggy.voice-core-call.v1','capability_id':capability[0],'adapter_version':capability[1],'input_sha256':ihash,'correlation_id':rid,'idempotency_key':rid,'deadline_ms':deadline,'input':inp} if inp is not None else None
   row['core_call']=copy.deepcopy(c);row['deadline_ms']=deadline;row['voice_turn']=copy.deepcopy(v)
   return {'schema':'biggy.voice-claim.v1','claimed':True,'turn_ref':tid,'voice_turn':v,'core_call':c,'deadline_ms':deadline}
 @contextmanager
 def _shared_commit_scope(self,row):
  # Serialize the local durable dispatch decision against cross-process Stop.
  # The protected body may touch the local turn ledger only, never network I/O.
  store=getattr(getattr(self.owner,'managed_audio',None),'store',None)
  if getattr(store,'schema',2)!=4:
   yield;return
  try:
   with store.transaction():
    shared=store.shared_turn();identity=(shared or {}).get('identity') or {}
    if (not shared or shared.get('state')!='active' or shared.get('exposure')!='published' or identity.get('session_id')!=row['args'][0]
        or identity.get('lease_sha256')!=row['lease_hash'] or identity.get('transport')!=row['transport']
        or identity.get('owner_instance')!=getattr(self.owner,'shared_owner_instance',None)
        or getattr(self.owner,'shared_owner_pid',None)!=os.getpid()):
     raise AdmissionRefused('shared_custody_changed')
    yield
  except AdmissionRefused:raise
  except Exception:raise AdmissionRefused('shared_custody_unavailable') from None

 @contextmanager
 def _bounded_custody_locks(self,session,*,cancelled):
  # Retry only failed lock acquisition, before executing any protected body.
  # Once acquired there is no retry of ledger mark, provider or Core call.
  deadline=time.monotonic()+3.0
  with ExitStack() as stack:
   while True:
    try:
     stack.enter_context(voice_session_locks(self.owner.lock,self.session_lock(session.session_id)))
     break
    except VoiceSessionBusy:
     if time.monotonic()>=deadline:raise
     threading.Event().wait(min(.05,max(0,deadline-time.monotonic())))
   # Cancellation may itself need the OWNER lock; check only after acquiring
   # it so a busy owner cannot defeat the acquisition deadline.
   if cancelled():raise AdmissionRefused('turn_cancelled')
   yield

 def run_provider(self,session,turn_id,*,cancelled=lambda:False,olympus_receiver=None,worker_observation=None):
  """Local server only. A trusted server factory builds context and tools."""
  with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['session'] is not session or row['stage']!='reserved':raise AdmissionRefused('provider_already_started_or_unknown')
   if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]):raise AdmissionRefused('input_changed')
   if cancelled():raise AdmissionRefused('cancelled_before_provider')
   context,tools=self._provider_request(session,turn_id,olympus_receiver,worker_observation)
   if not isinstance(context,list) or not isinstance(tools,list):raise AdmissionRefused('provider_context_unavailable')
   context,tools=copy.deepcopy(context),copy.deepcopy(tools)
   row['provider_context_sha256']=_digest(json.dumps({'context':context,'tools':tools},sort_keys=True,ensure_ascii=False,separators=(',',':')))
   row['provider_context_stable_sha256']=_stable_context_hash(context,tools)
   with self._shared_commit_scope(row):
    started=self.ledger.mark_provider_started(*row['args'],row['admit'])
   if not started.get('started'):raise AdmissionRefused('provider_already_started_or_unknown')
   row['stage']='provider_running';row['cancelled']=cancelled
   row['olympus_receiver']=olympus_receiver
   row['worker_observation']=worker_observation
  try:
   if self.realtime_core_gate is None:result=self.verifier.run(session.session_id,turn_id,context,tools,cancelled=cancelled)
   else:result=self.realtime_core_gate.run(session,turn_id,row['args'][2],text,context,tools,cancelled=cancelled)
  except Exception:
   with self.lock:row['stage']='provider_unknown'
   raise
  # The cancellation predicate takes OWNER.lock. Never call it while holding
  # only admission.lock: status/Stop take OWNER before admission.lock.
  cancelled_after_provider=cancelled()
  with self.lock:
   if row['stage']!='provider_running':raise AdmissionRefused('provider_ownership_changed')
   if cancelled_after_provider:row['stage']='provider_unknown';raise AdmissionRefused('turn_cancelled')
   row['stage']='reserved';row['provider_completed']=True
  return result
 def run_native_paperclip(self,session,turn_id,request_id,*,cancelled,invoke):
  """Reserve an exact authenticated Voice turn for the existing native planner."""
  from api.paperclip_coordination import explicit_action
  with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
   row=self.pending.get(turn_id)
   if (not row or row['session'] is not session or row['stage']!='reserved'
       or row['args'][:3]!=(session.session_id,turn_id,request_id)
       or row['delivery_mode']!='audio' or self.session_getter(session.session_id) is not session):
    raise AdmissionRefused('paperclip_voice_custody_changed')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]) or explicit_action(text)!='assign':
    raise AdmissionRefused('paperclip_voice_input_changed')
   with self._shared_commit_scope(row):
    claim=self.ledger.claim(*row['args'],row['admit'])
   if not claim.get('claimed'):raise AdmissionRefused('paperclip_voice_already_reserved')
   row['claim']=claim['claim_capability'];row.pop('admit',None)
   row['stage']='paperclip_native_claimed';row['cancelled']=cancelled
  native_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-voice-paperclip:'+session.session_id+':'+request_id))
  deadline=time.monotonic()+150  # Both original Voice callers bound decision polling to 190s.

  def check(stage):
   if time.monotonic()>=deadline:raise AdmissionRefused('paperclip_voice_deadline_expired')
   expected={'admission':'paperclip_native_claimed','submit':'paperclip_native_claimed',
             'coordinate':'paperclip_native_committed','decision':'paperclip_native_committed'}[stage]
   current=self.pending.get(turn_id)
   if current is not row or row['stage']!=expected or self.session_getter(session.session_id) is not session:
    raise AdmissionRefused('paperclip_voice_custody_changed')
   retained=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(retained),row['args'][3]):
    raise AdmissionRefused('paperclip_voice_input_changed')

  def guard(stage):
   with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
    check(stage)
    with self._shared_commit_scope(row):
     if stage=='submit':
      committed=self.ledger.commit_dispatch(*row['args'],row['claim'])
      if not committed.get('committed'):raise AdmissionRefused('paperclip_voice_already_committed')
      row['stage']='paperclip_native_committed'

  try:
   guard('admission')
   primary=invoke(text,native_id,guard)
   result=self._native_paperclip_speech(primary,turn_id,request_id,native_id)
   with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
    check('decision')
    with self._shared_commit_scope(row):
     receipt=_digest(json.dumps({'primary':primary['paperclip_coordination'],'result':result},
                                sort_keys=True,separators=(',',':')))
     settled=self.ledger.decision(request_id,row['claim'],'PAPERCLIP_NATIVE',receipt)
    if settled.get('duplicate'):raise AdmissionRefused('paperclip_voice_already_decided')
    row['stage']='decided';row['output_sha256']=_digest(result['text'])
    if result.get('task'):
     assistant=next(entry for entry in session.messages if entry.get('role')=='assistant'
                    and (entry.get('biggy_realtime') or {}).get('turn_id')==turn_id)
     assistant['biggy_realtime']['paperclip_assignment']=copy.deepcopy(result['task'])
     session.save()
   return {'state':'authorized_for_managed_output','request_id':request_id,'text':result['text'],
           'playback_complete':False}
  except Exception:
   with self.lock:
    if row['stage']=='paperclip_native_committed':
     self.ledger.mark_dispatch_unknown(request_id,row['claim'])
     row['stage']='paperclip_native_unknown'
   raise

 def run_native_turn(self,session,turn_id,request_id,*,cancelled,invoke,provider_required=True):
  """Run one authenticated Voice turn through the existing governed native lane.

  One ledger claim, one committed dispatch, one decision. Never replayed."""
  with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
   row=self.pending.get(turn_id)
   if (not row or row['session'] is not session or row['stage']!='reserved' or 'admit' not in row
       or row['args'][:3]!=(session.session_id,turn_id,request_id)
       or self.session_getter(session.session_id) is not session):raise AdmissionRefused('native_voice_custody_changed')
   if cancelled():raise AdmissionRefused('turn_cancelled')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]):raise AdmissionRefused('input_changed')
   if provider_required:
    if row.get('provider_completed') is not True:raise AdmissionRefused('verified_provider_result_unavailable')
    self._check_provider_context(session,turn_id,row)
    verified=self.verifier.get_verified_result(session.session_id,turn_id)
    if not isinstance(verified,dict) or verified.get('kind')!='tool' or verified.get('tool_arguments')!={}:raise AdmissionRefused('native_voice_handoff_required')
   with self._shared_commit_scope(row):
    claim=self.ledger.claim(*row['args'],row['admit'])
    if not claim.get('claimed'):raise AdmissionRefused('claim_not_new')
    row['claim']=claim['claim_capability'];row.pop('admit',None);row['stage']='claimed'
    committed=self.ledger.commit_dispatch(*row['args'],row['claim'])
    if not committed.get('committed'):raise AdmissionRefused('native_voice_already_committed')
   row['stage']='native_committed';row['cancelled']=cancelled
  native_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-voice-native:'+session.session_id+':'+request_id))
  try:
   outcome=invoke(text,native_id)
   if (not isinstance(outcome,dict) or not isinstance(outcome.get('text'),str) or not outcome['text'].strip()
       or not isinstance(outcome.get('receipt'),dict)):raise AdmissionRefused('native_voice_result_unconfirmed')
   spoken=outcome['text'].strip()
   with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
    if (self.pending.get(turn_id) is not row or row['stage']!='native_committed'
        or self.session_getter(session.session_id) is not session):raise AdmissionRefused('native_voice_custody_changed')
    if cancelled():raise AdmissionRefused('turn_cancelled')
    with self._shared_commit_scope(row):
     settled=self.ledger.decision(request_id,row['claim'],'NATIVE_GPT',
         _digest(json.dumps(outcome['receipt'],sort_keys=True,separators=(',',':'),default=str)))
    if settled.get('duplicate'):raise AdmissionRefused('already_decided_or_unknown')
    row['stage']='decided';row['output_sha256']=_digest(spoken)
   return {'state':'authorized_for_managed_output','request_id':request_id,'text':spoken,'playback_complete':False}
  except Exception:
   with self.lock:
    if row['stage']=='native_committed':
     try:self.ledger.mark_dispatch_unknown(request_id,row['claim'])
     finally:row['stage']='native_unknown'
   raise

 def complete_refusal(self,session,turn_id,request_id,text,*,cancelled):
  """Commit a fixed spoken refusal for a turn whose claim was refused before
  any ledger claim or dispatch. Nothing ran; nothing is replayed."""
  if not isinstance(text,str) or not text.strip():raise AdmissionRefused('refusal_text_invalid')
  with self._bounded_custody_locks(session,cancelled=cancelled),self.lock:
   row=self.pending.get(turn_id)
   if (not row or row['session'] is not session or row['stage']!='reserved' or row.get('provider_completed') is not True
       or row['args'][:3]!=(session.session_id,turn_id,request_id) or 'admit' not in row
       or self.session_getter(session.session_id) is not session):raise AdmissionRefused('refusal_custody_changed')
   if cancelled():raise AdmissionRefused('turn_cancelled')
   user=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(user),row['args'][3]):raise AdmissionRefused('input_changed')
   with self._shared_commit_scope(row):
    claim=self.ledger.claim(*row['args'],row['admit'])
    if not claim.get('claimed'):raise AdmissionRefused('claim_not_new')
    row['claim']=claim['claim_capability'];row.pop('admit',None);row['stage']='claimed'
    settled=self.ledger.decision(request_id,row['claim'],'REFUSE',_digest(text))
   if settled.get('duplicate'):raise AdmissionRefused('already_decided_or_unknown')
   row['stage']='decided';row['output_sha256']=_digest(text);row['cancelled']=cancelled
   return {'state':'authorized_for_managed_output','request_id':request_id,'text':text,'playback_complete':False}

 @staticmethod
 def _native_paperclip_speech(primary,turn_id,request_id,native_id):
  if (not isinstance(primary,dict) or primary.get('delivery_state')!='completed'
      or primary.get('execution_backend')!='paperclip_coordinator'
      or (primary.get('timing') or {}).get('request_id')!=native_id):
   raise AdmissionRefused('paperclip_voice_result_unconfirmed')
  receipt=primary.get('paperclip_coordination')
  response=(receipt or {}).get('result') or {}
  state=response.get('state') or {}
  if receipt is None:
   raise AdmissionRefused('paperclip_voice_result_unconfirmed')
  if not state.get('issueId'):
   if receipt.get('status')==200:raise AdmissionRefused('paperclip_voice_result_unconfirmed')
   return {'text':'Paperclip refused this assignment. Check the conversation before trying again.'}
  issue=state.get('issueId')
  identifier=state.get('identifier')
  timing=primary['timing']
  if (state.get('requestId')!=native_id or state.get('assignedBy')!='biggy'
      or not isinstance(issue,str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',issue)
      or not isinstance(identifier,str) or not re.fullmatch(r'BIGGY-[1-9][0-9]{0,9}',identifier)
      or not isinstance(timing.get('native_turn_id'),str) or not timing['native_turn_id']):
   raise AdmissionRefused('paperclip_voice_result_unconfirmed')
  phase=state.get('phase')
  if response.get('held')=='coordinate_unconfirmed' or receipt.get('status')!=200:
   text='Paperclip recorded your task. Worker start is unconfirmed. Open the task for its current status.'
  elif response.get('held') or phase in {'prepared','approved'}:
   text='Paperclip recorded your task, and the worker has not started. Open the task for its current status.'
  elif phase=='reading_docs':
   text='Paperclip accepted your assignment. The worker is reading the project instructions. Open the task for its current status.'
  elif phase in {'dispatched','running'}:
   text='Paperclip accepted your assignment and the worker has started. Open the task for its current status.'
  else:
   text='Paperclip recorded your assignment. Open the task for its current status.'
  return {'text':text,'task':{'schema':'biggy.voice-paperclip.v1','turn_id':turn_id,'voice_request_id':request_id,
      'native_request_id':native_id,'native_turn_id':timing['native_turn_id'],'task_id':issue,'identifier':identifier}}

 def assert_provider_custody(self,session_id,turn_id,*,request_id=None,context_sha256=None,allow_committed=False):
  """Bounded local preflight for an exact already-started provider turn."""
  with self.lock:
   initial=self.pending.get(turn_id)
   if not initial or initial['args'][0]!=session_id:raise AdmissionRefused('provider_turn_unknown')
   session=initial['session']
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['session'] is not session or row['stage'] not in ({'provider_running','dispatch_committed'} if allow_committed else {'provider_running'}) or self.session_getter(session.session_id) is not session:raise AdmissionRefused('provider_custody_changed')
   if request_id is not None:
    if row['args'][2]!=request_id or row.get('provider_context_sha256')!=context_sha256:raise AdmissionRefused('provider_context_changed')
    self._check_provider_context(session,turn_id,row)
   if row.get('cancelled',lambda:False)():raise AdmissionRefused('turn_cancelled')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]):raise AdmissionRefused('input_changed')
   return row['args'][4]

 def _provider_request(self,session,turn_id,receiver,worker_observation=None):
  context,tools=self.provider_request_factory(session,turn_id)
  if getattr(receiver,'native_chat',False) and isinstance(context,list):
   from api.olympus_control import NATIVE_CHAT_INSTRUCTION
   context=[*context,{'type':'message','role':'system','content':[{'type':'input_text','text':NATIVE_CHAT_INSTRUCTION}]}]
  if worker_observation is not None:
   if not isinstance(context,list) or not isinstance(worker_observation,str) or not 0<len(worker_observation)<=14000:
    raise AdmissionRefused('provider_context_unavailable')
   context=[*context,{'type':'message','role':'system','content':[{'type':'input_text','text':worker_observation}]}]
  return context,tools

 def _check_provider_context(self,session,turn_id,row):
  """Recheck the exact prompt/tool scope without starting any network work."""
  context,tools=self._provider_request(session,turn_id,row.get('olympus_receiver'),row.get('worker_observation'))
  if not isinstance(context,list) or not isinstance(tools,list) or _stable_context_hash(context,tools)!=row.get('provider_context_stable_sha256'):
   raise AdmissionRefused('provider_context_changed')

 def is_pending_physical_ack(self,session_id,turn_id,request_id,allow_after_reservation=False):
  """In-memory identity check; caller already holds OWNER.lock."""
  with self.lock:
   row=self.pending.get(turn_id)
   # A slow local ACK admission may race a fast model. The final output cannot
   # reserve until this exact ACK has a terminal receipt, so admitting it after
   # the decision is safe while the same turn is current and not cancelled.
   allowed={'reserved','provider_running','claimed','dispatch_committed','paperclip_native_claimed','paperclip_native_committed','native_committed','decided'}
   return bool(row and row['args'][:3]==(session_id,turn_id,request_id) and row['args'][4]=='physical'
       and row['stage'] in allowed
       and not row.get('cancelled',lambda:False)())

 @contextmanager
 def physical_ack_custody(self,session,turn_id,request_id):
  """Hold exact current session/owner only for local ACK reservation."""
  with self.lock:initial=self.pending.get(turn_id)
  if not initial:raise AdmissionRefused('turn_unknown')
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['session'] is not session or self.session_getter(session.session_id) is not session or not self.is_pending_physical_ack(session.session_id,turn_id,request_id):raise AdmissionRefused('physical_ack_custody_changed')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]):raise AdmissionRefused('input_changed')
   yield

 def dispatch(self,turn_id,secret):
  """Commit once while custody is current; never hold locks during I/O.

  A returned Core payload is unverified; only a future adapter-specific
  result validator may record a terminal outcome. A network exception holds
  dispatch_committed as unknown and must never trigger an automatic retry.
  """
  if not isinstance(secret,str) or not hmac.compare_digest(secret,self.secret):raise AdmissionRefused('claim_auth_failed')
  if not callable(self.core_adapter):raise AdmissionRefused('core_adapter_unavailable')
  with self.lock:
   initial=self.pending.get(turn_id)
   if not initial:raise AdmissionRefused('already_dispatched_or_unknown')
   session=initial['session']
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['stage']!='claimed':raise AdmissionRefused('already_dispatched_or_unknown')
   if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
   if row.get('cancelled',lambda:False)():raise AdmissionRefused('turn_cancelled')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   sid,tid,rid,ihash,source=row['args']
   if not hmac.compare_digest(_digest(text),ihash):raise AdmissionRefused('input_changed')
   self._check_provider_context(session,turn_id,row)
   call=row['core_call']
   if int(self.wall_time()*1000)>=call['deadline_ms']:raise AdmissionRefused('deadline_expired_before_dispatch')
   with self._shared_commit_scope(row):
    committed=self.ledger.commit_dispatch(*row['args'],row['claim'])
   if not committed.get('committed'):raise AdmissionRefused('dispatch_not_new')
   row['stage']='dispatch_committed';payload=copy.deepcopy(call)
  # Ownership is linearized at the durable commit. Stop does not acquire a
  # lock held across the provider/Core call. Never call the adapter twice.
  try:result=self.core_adapter(payload)
  except Exception as error:
   kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
   allowed={'selected_plan_provenance_invalid','selected_policy_context_invalid','selected_policy_plan_changed','invalid_coordinated_core_identity','coordinated_core_identity_changed','Unexpected read-plan fields.'}
   reason=str(error) if str(error) in allowed else 'unavailable'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_core_adapter request_id=%s exception=%s reason=%s',rid,kind,reason)
   return {'state':'unknown','request_id':rid,'replay_allowed':False}
  if isinstance(result,dict) and result.get('dispatch_state')=='unknown':
   allowed={'core_receipt_unverified','core_receipt_save_unconfirmed','TimeoutError','HTTPError','URLError','JSONDecodeError'}
   detail=result.get('error');reason=detail if isinstance(detail,str) and detail in allowed else 'unavailable'
   logging.getLogger('biggy.voice.diagnostic').warning('voice_core_adapter request_id=%s state=unknown reason=%s',rid,reason)
   return {'state':'unknown','request_id':rid,'replay_allowed':False}
  if isinstance(result,dict) and result.get('dispatch_state')=='not_dispatched':
   return {'state':'failed_before_dispatch','request_id':rid,'replay_allowed':False}
  with self.lock:
   if row['stage']!='dispatch_committed':raise AdmissionRefused('dispatch_state_changed')
   row['dispatch_result']=copy.deepcopy(result)
  return {'state':'result_received_unverified','request_id':rid,'replay_allowed':False,'result':result}

 def authorize_tool_dispatch(self,session,call):
  """Local adapter recheck; never execute a provider or Core call here."""
  if not isinstance(call,dict):raise AdmissionRefused('tool_custody_changed')
  rid=call.get('correlation_id')
  with self.lock:
   found=[(tid,row) for tid,row in self.pending.items() if row['session'] is session and row['args'][2]==rid]
  if len(found)!=1:raise AdmissionRefused('tool_custody_changed')
  tid,initial=found[0]
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(tid)
   self._check_tool_dispatch_locked(session,call,tid,row)
   # Adapters need only attribution. Never copy the lease token, the cached
   # exact-stop capability, or the shared identity into tool results.
   return {key:self.owner.lease.get(key) for key in ('transport','press_id','selection_epoch')}

 def _check_tool_dispatch_locked(self,session,call,tid,row):
  if (not row or row['session'] is not session or self.session_getter(session.session_id) is not session
      or row['stage']!='dispatch_committed' or row.get('core_call')!=call or row.get('cancelled',lambda:False)()):raise AdmissionRefused('tool_custody_changed')
  text=self._check(session,tid,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
  if not hmac.compare_digest(_digest(text),row['args'][3]) or int(self.wall_time()*1000)>=call['deadline_ms']:raise AdmissionRefused('tool_custody_changed')
  self._check_provider_context(session,tid,row)

 def commit_internal_rag_claim(self,session,call,commit):
  """Commit only local exact RAG claim state while current custody is held."""
  if not callable(commit) or not isinstance(call,dict) or call.get('capability_id') not in {'rag.document.location','rag.qualified.quotation'}:raise AdmissionRefused('tool_custody_changed')
  rid=call.get('correlation_id')
  with self.lock:found=[(tid,row) for tid,row in self.pending.items() if row['session'] is session and row['args'][2]==rid]
  if len(found)!=1:raise AdmissionRefused('tool_custody_changed')
  tid,_=found[0]
  with voice_session_locks(self.owner.lock,self.session_lock(session.session_id)),self.lock:
   row=self.pending.get(tid);self._check_tool_dispatch_locked(session,call,tid,row)
   with self._shared_commit_scope(row):return commit()

 def complete_direct(self,turn_id,coordinator):
  """Local server only: accept exact Core decision and return verified text.

  This is not an HTTP endpoint. The calling server must own the n8n request
  and pass its directly received response; it must never accept a browser
  assertion or a replay. Real provider-verifier integration is not implemented.
  """
  with self.lock:
   initial=self.pending.get(turn_id)
   if not initial:raise AdmissionRefused('turn_unknown')
   session=initial['session']
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['stage']!='claimed':raise AdmissionRefused('already_decided_or_unknown')
   if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
   if row.get('cancelled',lambda:False)():raise AdmissionRefused('turn_cancelled')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   sid,tid,rid,ihash,source=row['args']
   if not hmac.compare_digest(_digest(text),ihash):raise AdmissionRefused('input_changed')
   if int(self.wall_time()*1000)>=row['deadline_ms']:raise AdmissionRefused('decision_deadline_expired')
   if not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='DIRECT_FAST' or coordinator.get('voice_turn')!=row['voice_turn']:raise AdmissionRefused('coordinator_response_mismatch')
   result=self.verifier.get_verified_result(sid,tid);v=row['voice_turn']
   if (not isinstance(result,dict) or result.get('session_id')!=sid or result.get('turn_id')!=tid or result.get('kind')!='direct' or result.get('provider_response_id')!=v['provider_response_id'] or result.get('result_sha256')!=v['provider_result_sha256'] or not isinstance(result.get('text'),str) or not result['text'].strip() or not hmac.compare_digest(_digest(result['text']),v['provider_result_sha256'])):raise AdmissionRefused('verified_provider_result_changed')
   if not callable(self.direct_core_authority) or self.direct_core_authority(session,tid,rid,copy.deepcopy(v),copy.deepcopy(coordinator)) is not True:raise AdmissionRefused('direct_core_authority_unavailable')
   receipt=_digest(json.dumps(coordinator,sort_keys=True,separators=(',',':')))
   with self._shared_commit_scope(row):
    decision=self.ledger.decision(rid,row['claim'],'DIRECT_FAST',receipt)
   if decision.get('duplicate'):raise AdmissionRefused('already_decided_or_unknown')
   row['stage']='decided';row['output_sha256']=_digest(result['text'])
   return {'state':'authorized_for_managed_output','request_id':rid,'text':result['text'],'playback_complete':False}

 def complete_tool(self,turn_id,coordinator):
  """Local server only: accept only an exact correlated Core completion."""
  with self.lock:
   initial=self.pending.get(turn_id)
   if not initial:raise AdmissionRefused('turn_unknown')
   session=initial['session']
   capability=(initial.get('core_call') or {}).get('capability_id')
   rid=initial['args'][2];call=copy.deepcopy(initial.get('core_call'))
  if capability=='rag.document.location':
   if not callable(self.tool_committer):raise AdmissionRefused('document_commit_unavailable')
   # Source revalidation is intentionally outside OWNER/admission locks. The
   # committer reacquires exact owner/admission without blocking before save.
   return self.tool_committer(session,turn_id,rid,call,coordinator)
  if capability=='rag.qualified.quotation':
   if not callable(self.quotation_committer):raise AdmissionRefused('quotation_commit_unavailable')
   return self.quotation_committer(session,turn_id,rid,call,coordinator)
  if capability=='olympus.display.control':
   from api.voice_olympus_control import commit as commit_olympus
   return commit_olympus(self,session,turn_id,call,coordinator)
  if capability=='rea.website.start':
   if not callable(self.rea_committer):raise AdmissionRefused('rea_transfer_unavailable')
   return self.rea_committer(session,turn_id,rid,call,coordinator)
  # A selected-read result is not a final authorization merely because the
  # downstream adapter returned a correlated response. Until the distinct
  # Realtime/Core disposition is implemented and verified for this capability,
  # fail closed before history, speech or the durable decision are committed.
  gate=getattr(self,'realtime_core_gate',None)
  authorize=getattr(gate,'authorize_selected_read',None)
  verify=getattr(gate,'verify_selected_read',None)
  if not callable(authorize) or not callable(verify):raise AdmissionRefused('selected_read_core_disposition_unavailable')
  authorize(session,turn_id,rid,call,coordinator)
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['stage']!='dispatch_committed':raise AdmissionRefused('already_decided_or_unknown')
   if self.session_getter(session.session_id) is not session:raise AdmissionRefused('session_changed')
   if row.get('cancelled',lambda:False)():raise AdmissionRefused('turn_cancelled')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   sid,tid,rid,ihash,source=row['args']
   if not hmac.compare_digest(_digest(text),ihash):raise AdmissionRefused('input_changed')
   if int(self.wall_time()*1000)>=row['core_call']['deadline_ms']:raise AdmissionRefused('decision_deadline_expired')
   if not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE' or coordinator.get('voice_turn')!=row['voice_turn']:raise AdmissionRefused('coordinator_response_mismatch')
   if verify(session,turn_id,rid,call,coordinator) is not True:raise AdmissionRefused('selected_read_core_disposition_unconfirmed')
   core=coordinator.get('core_result')
   if not isinstance(core,dict) or core.get('state')!='result_received_unverified' or core.get('request_id')!=rid:raise AdmissionRefused('core_result_unavailable')
   result=core.get('result')
   if result!=row.get('dispatch_result'):raise AdmissionRefused('core_result_changed')
   if (not isinstance(result,dict) or result.get('dispatch_state')!='correlated_response'
       or result.get('correlation_id')!=rid or result.get('idempotency_key')!=rid):raise AdmissionRefused('core_receipt_unverified')
   plan=(row.get('core_call') or {}).get('input',{}).get('realtime_read_plan')
   compound=isinstance(plan,dict) and {'maps_read','calendar_read'}<=set(plan.get('allowed_read_tools') or [])
   map_only=isinstance(plan,dict) and set(plan.get('allowed_read_tools') or [])=={'maps_read'}
   if compound or map_only:
    from api.voice_compound_result import project,project_map
    try:projection=project(result,plan,text) if compound else project_map(result,plan,text)
    except ValueError:raise AdmissionRefused('compound_result_unverified' if compound else 'selected_map_result_unverified') from None
    spoken=projection['spoken_text']
   else:
    if (result.get('ok') is not True or result.get('response_status')!='COMPLETED'
        or not isinstance(result.get('spoken_text'),str) or not 1<=len(result['spoken_text'].strip())<=24000):raise AdmissionRefused('core_receipt_unverified')
    projection=None;spoken=result['spoken_text']
   if not 1<=len(spoken.strip())<=24000:raise AdmissionRefused('core_receipt_unverified')
   receipt=_digest(json.dumps(coordinator,sort_keys=True,separators=(',',':')))
   target=None
   if projection is not None:
    matches=[entry for entry in session.messages if entry.get('role')=='assistant' and (entry.get('biggy_realtime') or {}).get('turn_id')==turn_id and (entry.get('biggy_realtime') or {}).get('state')=='pending']
    if len(matches)!=1:raise AdmissionRefused('compound_history_unavailable')
    target=matches[0]
   from api.biggy_pa_ownership import result_ownership
   from api.olympus_control import last_route_scope,route_scope
   receiver=row.get('olympus_receiver')
   scope=route_scope(text,previous_route=last_route_scope(session,text,receiver),receiver=receiver)
   native_display=projection is not None and scope=='olympus'
   # Selected PA results use Biggy. The separate engineering document and
   # quotation committers still choose Argus.
   performer='biggy'
   ownership=result_ownership(plan.get('allowed_read_tools')) if isinstance(plan,dict) else {}
   with self._shared_commit_scope(row):
    decision=self.ledger.decision(rid,row['claim'],'PA_CORE',receipt)
    if decision.get('duplicate'):raise AdmissionRefused('already_decided_or_unknown')
    if not native_display:
     return self._finish_pa_read(row,session,projection,target,result,rid,spoken,performer,ownership)
    row['stage']='olympus_display'
   deadline=time.monotonic()+max(0,(row['core_call']['deadline_ms']-int(self.wall_time()*1000))/1000)
  # A browser/native action cannot hold the managed audio, session or journal
  # locks. Stop can revoke this turn while its display is pending.
  from api.olympus_control import apply_route_delivery
  displayed=apply_route_delivery({**result,**projection},session,text,plan,receiver,
     request_id=rid,correlation_id=rid,scope=scope,
     cancelled=initial.get('cancelled'),deadline=deadline)
  spoken=displayed['spoken_text']
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if (row is not initial or row['stage']!='olympus_display'
       or self.session_getter(session.session_id) is not session
       or not any(entry is target for entry in session.messages)):raise AdmissionRefused('olympus_display_custody_changed')
   current=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(current),row['args'][3]):raise AdmissionRefused('input_changed')
   with self._shared_commit_scope(row):
    return self._finish_pa_read(row,session,displayed,target,result,rid,spoken,performer,ownership)

 def _finish_pa_read(self,row,session,projection,target,result,rid,spoken,performer,ownership):
   if projection is not None:
    fields=('map_view_model','route_contract','trip_plan_view_model','calendar_evidence','citations','read_status','read_gaps','route_display','olympus_receipt')
    target.update({key:copy.deepcopy(projection[key]) for key in fields if key in projection})
    target.update(assistant_identity=performer,voice_personality=performer,source='realtime_core_read',spoken_text=spoken,_correlation_id=rid,
        voice_timing={'request_id':rid},core_result_receipt={'correlation_id':rid,'idempotency_key':rid,'response_status':result.get('response_status'),'operation_id':result.get('receipt')})
    if isinstance(result.get('spoken_text'),str) and result['spoken_text']!=spoken:
     target['core_spoken_text']=result['spoken_text']
    target.update(ownership)
    try:session.save()
    except Exception:row['stage']='commit_unknown';raise AdmissionRefused('compound_history_commit_unknown') from None
   row['stage']='decided';row['output_sha256']=_digest(spoken)
   return {'state':'authorized_for_managed_output','request_id':rid,'text':spoken,'result':copy.deepcopy(result),
       'voice_personality':performer,**ownership,'playback_complete':False}

 def authorize_delivery(self,session,turn_id,*,expected_lease):
  """Recheck exact custody before a separate managed-output reservation."""
  with voice_session_locks(self.owner.lock,self.session_lock(session.session_id)),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['session'] is not session or row['stage']!='decided' or self.session_getter(session.session_id) is not session:raise AdmissionRefused('delivery_custody_changed')
   if not isinstance(expected_lease,str) or not hmac.compare_digest(_digest(expected_lease),row['lease_hash']):raise AdmissionRefused('caller_lease_mismatch')
   if row.get('cancelled',lambda:False)():raise AdmissionRefused('turn_cancelled')
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]):raise AdmissionRefused('input_changed')
   return {'session_id':session.session_id,'turn_id':turn_id,'request_id':row['args'][2],'source':row['args'][4]}

 @contextmanager
 def physical_output_custody(self,session,turn_id,request_id,text):
  """Keep exact decided content and current physical ownership through reservation."""
  with self.lock:initial=self.pending.get(turn_id)
  if not initial:raise AdmissionRefused('turn_unknown')
  with self._bounded_custody_locks(session,cancelled=lambda:initial.get('cancelled',lambda:False)()),self.lock:
   row=self.pending.get(turn_id)
   if (not row or row['session'] is not session or self.session_getter(session.session_id) is not session
       or row['stage']!='decided' or row['args'][:3]!=(session.session_id,turn_id,request_id)
       or row['args'][4]!='physical' or not isinstance(text,str)
       or not hmac.compare_digest(_digest(text),row.get('output_sha256',''))
       or row.get('cancelled',lambda:False)()):raise AdmissionRefused('output_custody_changed')
   user_text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(user_text),row['args'][3]):raise AdmissionRefused('input_changed')
   # Persist the exact decided transcript before any physical playback. This
   # is generated text, never evidence that the room heard it.
   matches=[entry for entry in session.messages if entry.get('role')=='assistant' and (entry.get('biggy_realtime') or {}).get('turn_id')==turn_id and (entry.get('biggy_realtime') or {}).get('state')=='pending']
   if len(matches)!=1:raise AdmissionRefused('physical_history_unavailable')
   target=matches[0];meta=target['biggy_realtime']
   if meta.get('draft_text')!=text or target.get('content')!=text:
    meta.update(draft_text=text,generated_text=text,completed_playback_text='',transcript_evidence='coordinator_decided_exact_text')
    target['content']=text
    session.save()
   yield

 def is_decided_physical_output(self,session_id,turn_id,request_id,text_hash):
  """Called with OWNER.lock held; dispatch must still have the exact decision."""
  with self.lock:
   row=self.pending.get(turn_id)
   return bool(row and row['args'][:3]==(session_id,turn_id,request_id)
       and row['args'][4]=='physical' and row['stage']=='decided'
       and isinstance(text_hash,str) and hmac.compare_digest(row.get('output_sha256',''),text_hash)
       and not row.get('cancelled',lambda:False)())

 def finish_physical_delivery(self,session,turn_id,request_id,text):
  """Finish history only after the journal proves every exact segment terminal."""
  with self.physical_output_custody(session,turn_id,request_id,text):
   authority=self.owner.managed_audio
   with authority.store.transaction():
    if authority.store.read().get('active') is not None:raise AdmissionRefused('physical_output_unsettled')
    row=authority.store._db().execute('SELECT output_sha256,total,next_offset,state,origin FROM output_progress WHERE session_id=? AND request_id=?',(session.session_id,request_id)).fetchone()
    if row!=(_digest(text),len(text),len(text),'completed','physical_turn_output'):raise AdmissionRefused('physical_output_unsettled')
   token=(self.owner.lease or {}).get('token')
   receipt=self.owner.action('finish',session,{'lease':token,'turn_id':turn_id,'text':text,'heard':text,'state':'completed'},coordinator_permit=self._begin_permission)
   if receipt.get('ok') is not True:raise AdmissionRefused('history_receipt_unconfirmed')
   self.pending[turn_id]['stage']='finished'
   return {'state':'completed','acoustic_delivery_verified':False}

 def finish_displayed(self,session,turn_id,request_id,lease,text):
  """Commit exact browser text without granting or initiating an audio sink."""
  with voice_session_locks(self.owner.lock,self.session_lock(session.session_id)),self.lock:
   row=self.pending.get(turn_id);current=self.owner.lease or {}
   if (not row or row['session'] is not session or self.session_getter(session.session_id) is not session
       or row['stage']!='decided' or row['args'][:3]!=(session.session_id,turn_id,request_id)
       or row['args'][4]!='browser_realtime' or current.get('delivery_mode')!='displayed'
       or not isinstance(lease,str) or not hmac.compare_digest(_digest(lease),row['lease_hash'])
       or not isinstance(text,str) or not hmac.compare_digest(_digest(text),row.get('output_sha256',''))
       or row.get('cancelled',lambda:False)()):raise AdmissionRefused('display_custody_changed')
   user=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(user),row['args'][3]):raise AdmissionRefused('input_changed')
   receipt=self.owner.action('finish',session,{'lease':lease,'turn_id':turn_id,'text':text,'heard':'','state':'displayed'},coordinator_permit=self._begin_permission)
   if receipt.get('ok') is not True:raise AdmissionRefused('history_receipt_unconfirmed')
   row['stage']='finished';row['finished_state']='displayed'
   return {'state':'displayed','playback_complete':False,'acoustic_delivery_verified':False}

 def authorize_status(self,session,turn_id,*,expected_lease):
  """Expose live status only to the current exact owner lease."""
  with voice_session_locks(self.owner.lock,self.session_lock(session.session_id)),self.lock:
   row=self.pending.get(turn_id)
   if not row or row['session'] is not session or self.session_getter(session.session_id) is not session:raise AdmissionRefused('turn_unavailable')
   if not isinstance(expected_lease,str) or not hmac.compare_digest(_digest(expected_lease),row['lease_hash']):raise AdmissionRefused('caller_lease_mismatch')
   if row['stage']=='finished':
    lease=self.owner.lease or {};token=lease.get('token')
    if (lease.get('sid')!=session.session_id or lease.get('transport')!=row['transport'] or lease.get('turn') is not None
        or lease.get('press_id')!=row['press'] or lease.get('selection_epoch')!=row['selection']
        or not isinstance(token,str) or not hmac.compare_digest(_digest(token),row['lease_hash'])
        or self.owner.clock()>=lease.get('expires',0)):raise AdmissionRefused('ownership_changed')
    expected_state=row.get('finished_state','completed')
    matches=[r for r in session.messages if r.get('role')=='assistant' and (r.get('biggy_realtime') or {}).get('turn_id')==turn_id and (r.get('biggy_realtime') or {}).get('state')==expected_state]
    if len(matches)!=1 or not isinstance(matches[0].get('content'),str) or not hmac.compare_digest(_digest(matches[0]['content']),row['output_sha256']):raise AdmissionRefused('history_receipt_unconfirmed')
    return {'finished':True}
   text=self._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'],row['delivery_mode'])
   if not hmac.compare_digest(_digest(text),row['args'][3]):raise AdmissionRefused('input_changed')
   return {'finished':False}
