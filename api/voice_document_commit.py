"""Private exact document history commit; never invokes Argus or opens a viewer.

Caller supplies a real locally-verifiable Core authority check. Validation
reopens the original selected source while the session writer is held, without
holding OWNER. Final OWNER/admission acquisition is nonblocking; an uncertain
save leaves the already-consumed ledger fence and is never retried.
"""
import copy,hashlib,time
class DocumentCommitRefused(ValueError):pass
class _DocumentLockBusy(DocumentCommitRefused):pass

def commit_document(*,admission,adapter,session,turn_id,request_id,call,coordinator,core_authority,clock=time.monotonic,sleep=time.sleep):
 # Only lock contention before ledger decision/save can be repeated. Every
 # attempt releases all locks, then reopens and revalidates the source. Never
 # repeat a remote request, ledger decision, save or uncertain save outcome.
 deadline=clock()+2.0
 for attempt in range(101):
  try:return _commit_once(admission=admission,adapter=adapter,session=session,turn_id=turn_id,request_id=request_id,call=call,coordinator=coordinator,core_authority=core_authority,clock=clock)
  except _DocumentLockBusy as exc:
   if attempt==100 or clock()>=deadline or int(admission.wall_time()*1000)>=call['deadline_ms']:raise DocumentCommitRefused(str(exc)) from None
   sleep(min(.02,max(0,deadline-clock())))
 raise DocumentCommitRefused('commit_busy')

def _commit_once(*,admission,adapter,session,turn_id,request_id,call,coordinator,core_authority,clock):
 if not callable(core_authority):raise DocumentCommitRefused('core_authority_unavailable')
 # This check must be local/receipt-only; no network while any lock is held.
 if core_authority(session,turn_id,request_id,call,coordinator) is not True:raise DocumentCommitRefused('core_authority_unavailable')
 writer=admission.session_lock(session.session_id)
 if not writer.acquire(blocking=False):raise _DocumentLockBusy('session_writer_busy')
 owner_held=False;admission_held=False
 try:
  if admission.session_getter(session.session_id) is not session:raise DocumentCommitRefused('session_changed')
  row=adapter.revalidate_for_commit(session,request_id,call,deadline=clock()+8)
  if not admission.owner.lock.acquire(blocking=False):raise _DocumentLockBusy('owner_busy')
  owner_held=True
  if not admission.lock.acquire(blocking=False):raise _DocumentLockBusy('admission_busy')
  admission_held=True
  pending=admission.pending.get(turn_id)
  if (not pending or pending['session'] is not session or pending['stage']!='dispatch_committed'
      or pending['args'][:3]!=(session.session_id,turn_id,request_id) or pending.get('core_call')!=call
      or admission.session_getter(session.session_id) is not session or pending.get('cancelled',lambda:False)()):raise DocumentCommitRefused('document_custody_changed')
  original=admission._check(session,turn_id,pending['lease_hash'],pending['press'],pending['selection'],pending['transport'])
  if hashlib.sha256(original.encode()).hexdigest()!=pending['args'][3]:raise DocumentCommitRefused('document_input_changed')
  if (not isinstance(coordinator,dict) or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE' or coordinator.get('voice_turn')!=pending.get('voice_turn')):raise DocumentCommitRefused('coordinator_decision_changed')
  result=coordinator.get('core_result');observed=pending.get('dispatch_result')
  if (not isinstance(result,dict) or result.get('state')!='result_received_unverified' or result.get('request_id')!=request_id or result.get('result')!=observed
      or not isinstance(observed,dict) or observed.get('state')!='observed_uncommitted' or observed.get('request_id')!=request_id
      or any(observed.get(k)!=row.get(v) for k,v in (('content','content'),('spoken_text','spoken_text'),('citations','citations'),('retrieval_receipt','retrieval_receipt')))):raise DocumentCommitRefused('document_observation_changed')
  if int(admission.wall_time()*1000)>=call['deadline_ms']:raise DocumentCommitRefused('document_deadline_expired')
  if core_authority(session,turn_id,request_id,call,coordinator) is not True:raise DocumentCommitRefused('core_authority_changed')
  if any((r.get('voice_timing') or {}).get('request_id')==request_id and r.get('source')=='realtime_document_location' for r in session.messages):raise DocumentCommitRefused('document_already_committed')
  # Fence before persistence. A failure after this point is unknown, never a
  # license to repeat the Argus request or append another viewer row.
  import json
  proof=hashlib.sha256(json.dumps(coordinator,sort_keys=True,separators=(',',':')).encode()).hexdigest()
  decision=admission.ledger.decision(request_id,pending['claim'],'PA_CORE',proof)
  if decision.get('duplicate'):raise DocumentCommitRefused('document_already_decided')
  row['voice_source_binding']={'schema':'biggy.voice-source-binding.v1','session_id':session.session_id,
   'turn_id':turn_id,'request_id':request_id,'decision_sha256':proof}
  if pending['transport']=='physical_pedal':
   row['biggy_coordinator_binding']={'schema':'biggy.voice-document-binding.v1','session_id':session.session_id,
    'turn_id':turn_id,'request_id':request_id,'physical_press_id':pending['press'],
    'selection_epoch':pending['selection'],'decision_sha256':proof}
  before=list(session.messages);context=copy.deepcopy(getattr(session,'context_messages',None))
  try:
   session.messages.append(row);admission.owner._context_append(session,row);session.save()
  except Exception:
   session.messages[:]=before
   if context is not None:session.context_messages=context
   pending['stage']='commit_unknown'
   raise DocumentCommitRefused('document_commit_unknown') from None
  pending['stage']='decided';pending['output_sha256']=hashlib.sha256(row['spoken_text'].encode()).hexdigest()
  return {'state':'authorized_for_managed_output','request_id':request_id,'text':row['spoken_text'],'document_committed':True,'voice_personality':'argus','viewer_opened':False,'playback_complete':False}
 finally:
  if admission_held:admission.lock.release()
  if owner_held:admission.owner.lock.release()
  writer.release()
