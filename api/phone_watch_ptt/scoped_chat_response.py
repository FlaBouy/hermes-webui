"""Capture only this request's HTTP receipt; never retain returned GUI history."""
import io,json
from .ptt_contract.admission import Rejected
class ScopedChatBody(io.BytesIO):
 def __init__(self,session_id,request_id):super().__init__();self.session_id=session_id;self.request_id=request_id;self.written=False
 def write(self,body):
  if self.written or not isinstance(body,bytes)or len(body)>2*1024**2:raise Rejected('bounded_scoped_chat_response')
  packet=json.loads(body.decode('utf-8'));assert isinstance(packet,dict)
  result={}
  if 'reply'in packet or'answer'in packet:
   timing=packet.get('timing',packet.get('voice_timing'))
   if packet.get('session_id')!=self.session_id or not isinstance(timing,dict)or timing.get('request_id')!=self.request_id:raise Rejected('scoped_chat_response_identity')
   result={'session_id':self.session_id,'request_id':self.request_id,'timing':{k:timing[k]for k in ['request_id','native_thread_id','native_turn_id']if k in timing}}
   for key in ['reply','answer']:
    if key in packet:
     text=packet[key]
     if not isinstance(text,str)or len(text.encode())>10000:raise Rejected('bounded_scoped_chat_text')
     result[key]=text
  for key in ['delivery_state','backend','status','conversation_direct','error_code','error','accepted_request','native_journal_submission','final_answer']:
   if key in packet:result[key]=packet[key]
  grant=packet.get('core_admission_receipt')
  if isinstance(grant,dict):result['core_admission_receipt']={k:grant[k]for k in ['request_id','scope_hash','input_hash','status','native_rpc_allowed','core_execution_id','correlation_id']if k in grant}
  encoded=json.dumps(result,ensure_ascii=False).encode()
  if len(encoded)>65536:raise Rejected('bounded_scoped_chat_metadata')
  self.written=True;super().write(encoded);return len(body)
