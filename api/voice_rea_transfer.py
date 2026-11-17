"""Private accepted REA handoff; never claims a completed analysis or speech."""
import hashlib,json

class ReaTransferRefused(ValueError):pass

def commit_transfer(*,admission,principal,session,turn_id,request_id,call,coordinator,final_authority):
 if not callable(final_authority):raise ReaTransferRefused('rea_authority_unavailable')
 core=coordinator.get('core_result') if isinstance(coordinator,dict) else None;result=core.get('result') if isinstance(core,dict) else None
 if not isinstance(result,dict) or result.get('job_status') not in {'running','writing','completed','partial'} or principal.verify_started(result) is not True:raise ReaTransferRefused('rea_start_unconfirmed')
 writer=admission.session_lock(session.session_id)
 if not writer.acquire(blocking=False):raise ReaTransferRefused('session_writer_busy')
 owner_held=admission_held=False
 try:
  if not admission.owner.lock.acquire(blocking=False):raise ReaTransferRefused('owner_busy')
  owner_held=True
  if not admission.lock.acquire(blocking=False):raise ReaTransferRefused('admission_busy')
  admission_held=True;row=admission.pending.get(turn_id)
  if (not row or row['session'] is not session or row['stage']!='dispatch_committed' or row['args'][:3]!=(session.session_id,turn_id,request_id)
      or row.get('core_call')!=call or admission.session_getter(session.session_id) is not session or row.get('cancelled',lambda:False)()):raise ReaTransferRefused('rea_custody_changed')
  original=admission._check(session,turn_id,row['lease_hash'],row['press'],row['selection'],row['transport'])
  if hashlib.sha256(original.encode()).hexdigest()!=row['args'][3]:raise ReaTransferRefused('rea_input_changed')
  if (call.get('capability_id')!='rea.website.start' or call.get('correlation_id')!=request_id or int(admission.wall_time()*1000)>=call['deadline_ms']
      or coordinator.get('schema')!='biggy.voice-coordinator.v1' or coordinator.get('decision')!='PA_CORE' or coordinator.get('voice_turn')!=row.get('voice_turn')
      or not isinstance(core,dict) or core.get('state')!='result_received_unverified' or core.get('request_id')!=request_id or core.get('result')!=row.get('dispatch_result')):raise ReaTransferRefused('rea_result_changed')
  # Must revalidate the captured principal locally without waiting for locks or
  # performing I/O. No fixture predicate is suitable for production use.
  if final_authority(session,principal,result) is not True:raise ReaTransferRefused('rea_authority_changed')
  proof=hashlib.sha256(json.dumps(coordinator,sort_keys=True,separators=(',',':')).encode()).hexdigest();decision=admission.ledger.decision(request_id,row['claim'],'PA_CORE',proof)
  if decision.get('duplicate'):raise ReaTransferRefused('rea_already_decided')
  try:
   token=(admission.owner.lease or {}).get('token');receipt=admission.owner.action('finish',session,{'lease':token,'turn_id':turn_id,'text':'','heard':'','state':'transferred','provider_response_status':'completed','provider_output_types':['function_call'],'provider_tool_handoff':'handoff_to_pa_core'},coordinator_permit=admission._begin_permission)
   if receipt.get('ok') is not True:raise ValueError('unconfirmed')
  except Exception:
   row['stage']='commit_unknown';raise ReaTransferRefused('rea_transfer_unknown_no_replay') from None
  row['stage']='finished';row['finished_state']='transferred';row['output_sha256']=hashlib.sha256('[ARGUS handoff requested; execution is not yet confirmed.]'.encode()).hexdigest()
  return {'state':'transferred','request_id':request_id,'job_request_id':result['job_request_id'],'analysis_completed':False,'playback_complete':False}
 finally:
  if admission_held:admission.lock.release()
  if owner_held:admission.owner.lock.release()
  writer.release()
