"""Private Argus document-location adapter; result stays uncommitted.

Uses the existing Argus transport and independently reopens the current source
through validated_location_reply. Coordinator must revalidate discovery and
source again at its atomic history/viewer commit; no result below is a receipt
of that commit or proof that the center viewer opened.
"""
import copy,hashlib,re,threading,time
from api.rag_document_location import is_location_request
from api.rag_document_location_route import validated_location_reply
from api.realtime_document_location import retained_location_row
from api.spoken_document_location import navigation_query
from api.rag_document_discovery import discovery_intent,resolve_discovery,revalidate_discovery
class DocumentAdapterRefused(ValueError):pass
class DocumentLocationAdapter:
 def __init__(self,*,session_getter,authorize,transport,correlation_factory,clock=time.monotonic,discover=resolve_discovery,revalidate=revalidate_discovery,validate=validated_location_reply):
  if not all(callable(x) for x in (session_getter,authorize,transport,correlation_factory,clock,discover,revalidate,validate)):raise DocumentAdapterRefused('document_dependencies_unavailable')
  self.get_session,self.authorize,self.transport,self.correlation,self.clock,self.discover,self.revalidate,self.validate=session_getter,authorize,transport,correlation_factory,clock,discover,revalidate,validate
  self.lock=threading.RLock();self.pending={}
 def __call__(self,call):
  if not isinstance(call,dict) or call.get('schema')!='biggy.voice-core-call.v1' or call.get('capability_id')!='rag.document.location' or call.get('adapter_version')!=1:raise DocumentAdapterRefused('document_capability_invalid')
  inp=call.get('input');rid=call.get('correlation_id')
  if (not isinstance(inp,dict) or not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',rid)
      or call.get('idempotency_key')!=rid or inp.get('correlation_id')!=rid or inp.get('idempotency_key')!=rid
      or not isinstance(inp.get('session_id'),str) or not isinstance(inp.get('objective'),str) or not inp['objective'].strip()
      or hashlib.sha256(inp['objective'].encode()).hexdigest()!=call.get('input_sha256')
      or not isinstance(inp.get('authority'),str) or not inp['authority'].startswith('owner_')):raise DocumentAdapterRefused('document_identity_invalid')
  session=self.get_session(inp['session_id']);text=inp['objective']
  if session is None or getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False):raise DocumentAdapterRefused('document_scope_invalid')
  # Exact capability comes from the verified model choice and current custody.
  # Target parsing below remains a finite document-navigation constraint.
  self.authorize(session,call);start=self.clock();deadline=start+180;discovery=None
  try:
   if discovery_intent(text):
    discovery=self.discover(text,deadline=min(deadline,self.clock()+8));target=discovery['query']
   else:target=navigation_query(text)
   if not is_location_request({'query':target}):raise DocumentAdapterRefused('document_target_invalid')
   correlation=self.correlation()
   if not isinstance(correlation,str) or not correlation:raise DocumentAdapterRefused('document_correlation_invalid')
   # Exactly one existing transport call; unknown results are never retried.
   result=self.transport('Ask Argus: '+target,correlation_id=correlation)
   if not isinstance(result,dict) or result.get('ok') is not True or result.get('answer_mode')!='document_location':raise DocumentAdapterRefused('document_transport_unconfirmed')
   if self.clock()>=deadline:raise DocumentAdapterRefused('document_deadline_expired')
   self.authorize(session,call)
   if self.get_session(inp['session_id']) is not session:raise DocumentAdapterRefused('document_session_changed')
   reply,citations=self.validate(result,target)
   if any(c.get('source_sha256')!=c.get('source_hash') for c in citations):raise DocumentAdapterRefused('document_viewer_provenance_invalid')
   if discovery:self.revalidate(text,discovery,deadline=min(deadline,self.clock()+8))
   if self.clock()>=deadline:raise DocumentAdapterRefused('document_deadline_expired')
   authority=self.authorize(session,call)
   if not isinstance(authority,dict) or authority.get('transport') not in {'browser','physical_pedal'}:raise DocumentAdapterRefused('document_custody_invalid')
   row=retained_location_row(rid,correlation,target,discovery,None,result,reply,citations,authority,owner_text=text)
   with self.lock:
    key=(session.session_id,rid)
    if key in self.pending:raise DocumentAdapterRefused('document_already_observed')
    self.pending[key]={'call':copy.deepcopy(call),'text':text,'target':target,'discovery':copy.deepcopy(discovery),'payload':copy.deepcopy(result),'row':copy.deepcopy(row)}
   return {'state':'observed_uncommitted','request_id':rid,'content':row['content'],'spoken_text':row['spoken_text'],'citations':row['citations'],'retrieval_receipt':row['retrieval_receipt'],'source':row['source'],'backend':row['backend'],'assistant_identity':'argus','document_route':True,'answer_mode':'document_location','model_used':None,'final_answer':False,'replay_allowed':False,'viewer_opened':False}
  except DocumentAdapterRefused:raise
  except Exception:raise DocumentAdapterRefused('document_result_unconfirmed') from None

 def revalidate_for_commit(self,session,rid,call,*,deadline):
  """Rerun existing full discovery/source validation; caller owns writer lock.

  This does not append a row. The caller must perform a final nonblocking
  OWNER/admission recheck before saving, and must never resend on save failure.
  """
  with self.lock:pending=copy.deepcopy(self.pending.get((session.session_id,rid)))
  if not pending or pending['call']!=call or self.get_session(session.session_id) is not session:raise DocumentAdapterRefused('document_observation_changed')
  if self.clock()>=deadline:raise DocumentAdapterRefused('document_deadline_expired')
  try:
   if pending['discovery']:self.revalidate(pending['text'],pending['discovery'],deadline=deadline)
   reply,citations=self.validate(pending['payload'],pending['target'])
   if any(c.get('source_sha256')!=c.get('source_hash') for c in citations):raise DocumentAdapterRefused('document_viewer_provenance_invalid')
   if self.clock()>=deadline or ('**A.R.G.U.S.:** '+reply)!=pending['row']['content'] or citations!=pending['row']['citations']:raise DocumentAdapterRefused('document_source_changed')
   return pending['row']
  except DocumentAdapterRefused:raise
  except Exception:raise DocumentAdapterRefused('document_source_changed') from None
