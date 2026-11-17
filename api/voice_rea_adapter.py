"""Staged one-attempt REA dispatch, with no final-answer or playback claim.

Only a trusted registry may call this after the ledger's dispatch commitment.
The returned metadata is not a Core completion, report or chat publication.
"""
import hashlib,re,time

class ReaAdapterRefused(ValueError):pass

class ReaStartAdapter:
 def __init__(self,*,session_getter,principal_for_request,authorize,clock=time.time):
  if not all(callable(x) for x in (session_getter,principal_for_request,authorize,clock)):raise ReaAdapterRefused('rea_dependencies_unavailable')
  self.session_getter=session_getter;self.principal_for_request=principal_for_request;self.authorize=authorize;self.clock=clock
 def __call__(self,call):
  if not isinstance(call,dict) or call.get('schema')!='biggy.voice-core-call.v1' or call.get('capability_id')!='rea.website.start' or call.get('adapter_version')!=1:raise ReaAdapterRefused('rea_contract_invalid')
  inp=call.get('input');rid=call.get('correlation_id');deadline=call.get('deadline_ms')
  if (not isinstance(inp,dict) or not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',rid)
      or call.get('idempotency_key')!=rid or inp.get('correlation_id')!=rid or inp.get('idempotency_key')!=rid
      or not isinstance(inp.get('session_id'),str) or not isinstance(inp.get('objective'),str) or not inp['objective'].strip()
      or hashlib.sha256(inp['objective'].encode()).hexdigest()!=call.get('input_sha256')
      or not isinstance(inp.get('authority'),str) or not inp['authority'].startswith('owner_')
      or not isinstance(inp.get('rea_request'),dict) or type(deadline) is not int or deadline<=int(self.clock()*1000)):raise ReaAdapterRefused('rea_identity_invalid')
  session=self.session_getter(inp['session_id'])
  if session is None or getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False):raise ReaAdapterRefused('rea_session_invalid')
  try:
   self.authorize(session,call);principal=self.principal_for_request(session,rid);principal.check_request(inp['rea_request']);self.authorize(session,call)
   result=principal.start()
   self.authorize(session,call)
   if self.session_getter(inp['session_id']) is not session or int(self.clock()*1000)>=deadline:raise ReaAdapterRefused('rea_custody_changed')
   if (not isinstance(result,dict) or result.get('state')!='rea_start_observed' or result.get('request_id')!=rid or result.get('replay_allowed') is not False or result.get('final_answer') is not False
       or not isinstance(result.get('job_request_id'),str) or not isinstance(result.get('internal_session_id'),str)
       or not isinstance(result.get('core_action_receipt_sha256'),str) or not re.fullmatch(r'[a-f0-9]{64}',result['core_action_receipt_sha256'])):raise ReaAdapterRefused('rea_result_unconfirmed')
   return result
  except Exception:raise ReaAdapterRefused('rea_dispatch_unconfirmed_no_replay') from None
