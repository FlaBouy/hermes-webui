"""Private binding of a native quick ACK to its actual accepted journal row.

The owning native entry supplies its in-memory row immediately after durable
acceptance. A future managed sink must re-read the same scoped journal before
dispatch; this module neither starts audio nor supplies a fallback.
"""
import hashlib,re,threading

class NativeAckRefused(ValueError):pass
def _id(x):return isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',x) is not None
def _hash(x):return isinstance(x,str) and re.fullmatch(r'[a-f0-9]{64}',x) is not None

def qualify(*,session_id,request_id,scope,row,allow_completed=False):
 if not _id(session_id) or not _id(request_id) or scope!='biggy:'+session_id or not isinstance(row,dict):raise NativeAckRefused('ack_identity_invalid')
 scope_hash=hashlib.sha256(scope.encode()).hexdigest();admission=row.get('core_admission')
 if (row.get('request_id')!=request_id or row.get('scope_hash')!=scope_hash or row.get('state') not in ({'accepted','completed'} if allow_completed else {'accepted'})
     or not _hash(row.get('input_hash')) or not _id(row.get('native_thread_id')) or not _id(row.get('native_turn_id'))):raise NativeAckRefused('ack_journal_unqualified')
 # Conversation-first native turns are durably accepted before the later Core
 # admission/disposition. This authorizes only a fixed local ACK; it is never
 # evidence that Core has approved a substantive reply.
 first=(admission is None and row.get('conversation_first') is True and row.get('governed_plan_lane') is True and row.get('native_governed_plan_required') is True)
 admitted=(isinstance(admission,dict) and admission.get('phase')=='admission' and admission.get('permitted') is True
     and admission.get('status')=='accepted' and admission.get('native_rpc_allowed') is True
     and admission.get('request_id')==request_id and admission.get('session_id')==session_id
     and admission.get('conversation_scope_hash')==scope_hash and admission.get('scope_hash')==scope_hash and admission.get('input_hash')==row['input_hash']
     and all(isinstance(admission.get(k),str) and admission[k].strip() for k in ('operation_id','core_execution_id','correlation_id')))
 if not (first or admitted):raise NativeAckRefused('ack_journal_unqualified')
 return {'session_id':session_id,'request_id':request_id,'scope_hash':scope_hash,'input_hash':row['input_hash'],'native_thread_id':row['native_thread_id'],'native_turn_id':row['native_turn_id'],'admission_kind':'conversation_first_pending_core' if first else 'core_admitted','core_operation_id':admission['operation_id'] if admitted else None,'core_execution_id':admission['core_execution_id'] if admitted else None,'core_correlation_id':admission['correlation_id'] if admitted else None}

def revalidate(binding,*,read_scoped):
 if not isinstance(binding,dict) or not callable(read_scoped):raise NativeAckRefused('ack_binding_unavailable')
 sid=binding.get('session_id');rid=binding.get('request_id')
 try:row=read_scoped(rid,conversation_scope='biggy:'+sid);current=qualify(session_id=sid,request_id=rid,scope='biggy:'+sid,row=row)
 except Exception:raise NativeAckRefused('ack_binding_changed') from None
 if current!=binding:raise NativeAckRefused('ack_binding_changed')
 return True

# Journal reads take an exclusive OS lock. Never wait for that lock while
# holding OWNER or a session writer, and bound stuck-reader accumulation.
_READ_SLOTS=threading.BoundedSemaphore(2)
def revalidate_bounded(binding,*,read_scoped,timeout=.25):
 if not isinstance(timeout,(int,float)) or not 0 < timeout <= 1 or not _READ_SLOTS.acquire(False):raise NativeAckRefused('ack_journal_busy')
 done=threading.Event();result={}
 def read():
  try:result['ok']=revalidate(binding,read_scoped=read_scoped)
  except Exception:pass
  finally:_READ_SLOTS.release();done.set()
 try:threading.Thread(target=read,daemon=True,name='voice-native-ack-journal').start()
 except Exception:
  _READ_SLOTS.release();raise NativeAckRefused('ack_journal_unavailable') from None
 if not done.wait(timeout) or result.get('ok') is not True:raise NativeAckRefused('ack_journal_unavailable')
 return True
