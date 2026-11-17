"""Exact typed locator receipt for admitted Phone/Watch UUID, never Core proof."""
from .ptt_contract.admission import Rejected
from .ptt_contract.backend import opencode_payload_digest

def qualify(target,rid,digest,fence,messages,*,validator=None,target_resolver=None):
 def need(value):
  if not value:raise Rejected('document_location_receipt_binding')
 need(target.profile=='biggy' and isinstance(fence,dict))
 expected={'profile':target.profile,'session_id':target.conversation,'request_id':rid,'payload_digest':digest,'state':'settled','stream_id':'argus-location-'+rid}
 need(all(fence.get(k)==v for k,v in expected.items()))
 users=[r for r in messages if r.get('role')=='user' and r.get('request_id')==rid]
 answers=[r for r in messages if r.get('role')=='assistant' and r.get('request_id')==rid]
 need(len(users)==1 and len(answers)==1)
 user,answer=users[0],answers[0]
 need(opencode_payload_digest({'session_id':target.conversation,'request_id':rid,'message':str(user.get('content','')).strip()})==digest)
 need(all(answer.get(k)==v for k,v in {'answer_mode':'document_location','backend':'argus_document_location','model_used':None,'document_route':True,'assistant_identity':'argus','delivery_state':'completed'}.items()))
 need((answer.get('voice_timing') or {}).get('request_id')==rid)
 if target_resolver is None:
  from api.rag_document_location_route import location_target
  target_resolver=lambda text:location_target(text,{})
 receipt=answer.get('retrieval_receipt') or {};need(target_resolver(user.get('content'))==receipt.get('target'))
 need(receipt.get('request_id')==rid and receipt.get('backend')=='argus_document_location' and receipt.get('model_used','missing') is None)
 if validator is None:
  from api.rag_document_location_route import validated_location_reply
  validator=validated_location_reply
 citations=answer.get('citations') or []
 payload={'answer_mode':'document_location','model_used':None,'citations':citations,'status':'LOCATED' if citations else 'NEEDS_REVIEW'}
 text,verified=validator(payload,receipt.get('target'))
 need(answer.get('content')=='**A.R.G.U.S.:** '+text and verified==citations and receipt.get('citations')==citations)
 return {'request_id':rid,'session_id':target.conversation,'input_hash':digest,'state':'complete','text':answer['content'],
         'completion_scope':'verified_document_location_only','core_admission_created':False,'retry_submit':False,'citations':citations}
