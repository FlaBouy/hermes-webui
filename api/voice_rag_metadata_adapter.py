"""Staged read-only RAG metadata adapter; never treats source data as authority.

The returned observation is NOT a committed conversation row, a PA Core
receipt, or evidence of ingestion/retrieval health. An owning coordinator must
atomically verify current custody and retain the exact receipt/projection.
"""
import copy,hashlib,json,re,uuid
from datetime import datetime,timezone
from api.realtime_rag_read import validate_request,observe,format_result
class RagAdapterRefused(ValueError):pass
class RagMetadataAdapter:
 def __init__(self,*,session_getter,authorize,status_reader,review_reader,wall_time=lambda:datetime.now(timezone.utc)):
  if not all(callable(x) for x in (session_getter,authorize,status_reader,review_reader,wall_time)):raise RagAdapterRefused('rag_dependencies_unavailable')
  self.session_getter,self.authorize,self.status_reader,self.review_reader,self.wall_time=session_getter,authorize,status_reader,review_reader,wall_time
 def __call__(self,call):
  if not isinstance(call,dict) or call.get('schema')!='biggy.voice-core-call.v1' or call.get('capability_id')!='rag.metadata.read' or call.get('adapter_version')!=1:raise RagAdapterRefused('rag_capability_invalid')
  inp=call.get('input');rid=call.get('correlation_id')
  if (not isinstance(inp,dict) or not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',rid)
      or call.get('idempotency_key')!=rid or inp.get('correlation_id')!=rid or inp.get('idempotency_key')!=rid
      or not isinstance(inp.get('session_id'),str) or not isinstance(inp.get('objective'),str) or not inp['objective'].strip()
      or hashlib.sha256(inp['objective'].encode()).hexdigest()!=call.get('input_sha256')
      or not isinstance(inp.get('authority'),str) or not inp['authority'].startswith('owner_')):raise RagAdapterRefused('rag_identity_invalid')
  session=self.session_getter(inp['session_id'])
  if session is None:raise RagAdapterRefused('rag_session_unavailable')
  self.authorize(session,call)
  try:
   request=validate_request(inp.get('rag_request'),session,inp['objective'])
   result=observe(request,status_reader=self.status_reader,review_reader=self.review_reader,retained_messages=copy.deepcopy(session.messages),session_id=session.session_id,profile=session.profile)
   self.authorize(session,call);validate_request(request,session,inp['objective'])
   if self.session_getter(inp['session_id']) is not session:raise RagAdapterRefused('rag_session_changed')
   at=self.wall_time().isoformat();oid=str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-rag-read:'+session.profile+':'+session.session_id+':'+rid))
   receipt={'operation_id':oid,'session_id':session.session_id,'profile':session.profile,'request_id':rid,'observed_at':at,'operation':request['operation'],'source_id':request['source_id'],'source_hash':result.get('source_hash'),'status':'observed','effect':'none','input_hash':hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest()}
   display=format_result(result);spoken=display.split('\n',1)[0] if result['kind']=='rag_status' else display
   return {'state':'observed_uncommitted','request_id':rid,'result':result,'receipt':receipt,'display_text':display,'spoken_text':spoken,'source':'realtime_rag_read','final_answer':False,'untrusted_data':True,'can_instruct_executor':False,'replay_allowed':False}
  except RagAdapterRefused:raise
  except Exception:raise RagAdapterRefused('rag_observation_unavailable') from None
