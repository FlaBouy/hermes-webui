"""Private REA report link into the original chat, no speech or auto-retry.

The final authority callback must be bounded and local while the session writer
is held. It must revalidate the captured principal without waiting for OWNER or
network locks. This module is not wired to a production watcher or route.
"""
import copy,hashlib,json,time

class ReaReportRefused(ValueError):pass
def _hash(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def commit_report(*,session,principal,journal,session_getter,session_lock,final_authority,context_append,clock=time.time):
 if not all(callable(x) for x in (session_getter,session_lock,final_authority,context_append,clock)):raise ReaReportRefused('report_dependencies_unavailable')
 observed=principal.observe_report()
 if (not isinstance(observed,dict) or observed.get('state')!='report_observed_uncommitted' or observed.get('chat_session_id')!=getattr(session,'session_id',None)
     or not isinstance(observed.get('report'),str) or not observed['report'].strip() or not isinstance(observed.get('core_disposition_receipt'),dict)):raise ReaReportRefused('report_observation_unavailable')
 sid=observed['chat_session_id'];tid=observed.get('turn_id');rid=observed.get('request_id');job=observed.get('job_request_id');internal=observed.get('internal_session_id');receipt=observed['core_disposition_receipt']
 if receipt.get('session_id')!=internal or receipt.get('request_id')!='rea-report-'+str(job) or receipt.get('conversation_reply')!=observed['report'] or receipt.get('status')!='COMPLETED' or receipt.get('permitted') is not True or receipt.get('final_answer') is not True:raise ReaReportRefused('report_provenance_changed')
 report_hash=_hash(observed['report']);receipt_hash=_hash(receipt);lock=session_lock(sid)
 if not lock.acquire(blocking=False):raise ReaReportRefused('report_writer_busy')
 try:
  if session_getter(sid) is not session or getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False):raise ReaReportRefused('report_session_changed')
  # This callback must fail closed on expired/revoked auth or changed scope; it
  # cannot perform network I/O or block on OWNER while the writer is held.
  if final_authority(session,principal,copy.deepcopy(observed)) is not True:raise ReaReportRefused('report_authority_unavailable')
  if any(isinstance(r,dict) and r.get('rea_source_job_id')==job for r in session.messages):raise ReaReportRefused('report_already_retained')
  journal.reserve_report(sid,tid,rid,job,report_hash,receipt_hash)
  journal.report_transition(sid,tid,rid,job,report_hash,receipt_hash,'reserved','saving')
  row={'role':'assistant','content':observed['report'],'timestamp':int(clock()),'source':'rea_website_link','rea_source_job_id':job,'rea_source_internal_session_id':internal,'rea_handoff_request_id':rid,'rea_source_disposition_receipt':copy.deepcopy(receipt),'final_answer':False,'suppress_speech':True}
  before=list(session.messages);context_before=copy.deepcopy(getattr(session,'context_messages',None))
  session.messages.append(row)
  try:
   context_append(session,row);session.save()
   journal.report_transition(sid,tid,rid,job,report_hash,receipt_hash,'saving','committed')
  except Exception:
   session.messages[:]=before
   if context_before is not None:session.context_messages=context_before
   raise ReaReportRefused('report_save_unknown_no_replay') from None
  return {'state':'report_link_committed','session_id':sid,'job_request_id':job,'internal_session_id':internal,'acoustic_delivery_verified':False,'replay_allowed':False}
 finally:lock.release()
