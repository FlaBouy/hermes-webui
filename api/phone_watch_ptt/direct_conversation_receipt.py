"""Exact saved ordinary-discussion proof. Does not synthesize Core admission."""
import hashlib,re
from .ptt_contract.backend import opencode_payload_digest
from .ptt_contract.admission import Rejected

def qualify_direct_receipt(target,rid,chat_digest,row,user,assistant,*,requires_plan):
 def need(condition):
  if not condition:raise Rejected('direct_discussion_receipt_binding')
 scope=hashlib.sha256((target.profile+':'+target.conversation).encode()).hexdigest()
 need(isinstance(row,dict)and row.get('request_id')==rid and row.get('scope_hash')==scope)
 need(row.get('state')=='completed'and row.get('conversation_first')is True and row.get('conversation_direct')is True and row.get('history_acknowledged')is True)
 need(row.get('core_admission')is None and not row.get('governed_plan')and not row.get('core_phases')and not row.get('receipt_disposition'))
 need(all(isinstance(row.get(k),str)and 0<len(row[k])<=256 for k in ['native_thread_id','native_turn_id','response_id']))
 need(isinstance(row.get('input_hash'),str)and re.fullmatch('[0-9a-f]{64}',row['input_hash'])is not None)
 reply=row.get('reply');need(isinstance(reply,str)and 0<len(reply.strip())and len(reply.encode())<=10000)
 need(callable(requires_plan)and requires_plan(reply)is False)
 need(isinstance(user,dict)and user.get('role')=='user'and isinstance(user.get('content'),str))
 need(opencode_payload_digest({'session_id':target.conversation,'request_id':rid,'message':user['content'].strip()})==chat_digest)
 need(isinstance(assistant,dict)and assistant.get('role')=='assistant'and assistant.get('backend')=='gpt'and assistant.get('delivery_state')=='completed'and assistant.get('content')==reply)
 timing=assistant.get('voice_timing');need(isinstance(timing,dict)and timing.get('request_id')==rid)
 need(all(timing.get(k)==row[k]for k in ['native_thread_id','native_turn_id']))
 return {'owner':target.owner,'profile':target.profile,'conversation':target.conversation,'request_id':rid,'chat_digest':chat_digest,'input_hash':row['input_hash'],'native_thread_id':row['native_thread_id'],'native_turn_id':row['native_turn_id'],'response_id':row['response_id'],'reply':reply,'completion_scope':'discussion_only_not_governed_action'}

def direct_receipt_result(target,rid,snapshot):
 proof=snapshot.get('direct_receipt');row=snapshot.get('row')
 expected={'owner':target.owner,'profile':target.profile,'conversation':target.conversation,'request_id':rid,'completion_scope':'discussion_only_not_governed_action'}
 if not isinstance(proof,dict)or any(proof.get(k)!=v for k,v in expected.items())or not isinstance(row,dict):raise Rejected('direct_discussion_proof_missing')
 if snapshot.get('input_hash')!=proof.get('input_hash')or any(row.get(k)!=proof.get(k)for k in ['request_id','input_hash','native_thread_id','native_turn_id','response_id','reply']):raise Rejected('direct_discussion_proof_changed')
 return {'request_id':rid,'state':'complete','submission_accepted':True,'retry_submit':False,'text':proof['reply'],'completion_scope':proof['completion_scope'],'core_admission_created':False}
