"""Private, one-use proof that the selected Core policy path actually ran.

No route, credential or peer is installed here. An injected deployment adapter
must authenticate its dedicated Core executor independently of workflow data.
All result data remains local; the callback carries only exact identifiers and
digests. A lost callback, process restart or uncertain response is never replayed.
"""
import copy,hashlib,hmac,json,re,threading

class PolicyRefused(ValueError):pass

def _canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def _hash(value):return hashlib.sha256(_canonical(value).encode()).hexdigest()
def _id(value):return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value) is not None

class SelectedPolicy:
 def __init__(self,*,secret,authorize):
  if not isinstance(secret,str) or len(secret)<32 or not callable(authorize):raise PolicyRefused('policy_configuration_invalid')
  self.__secret=secret;self.authorize=authorize;self.lock=threading.RLock();self.pending={};self.consumed_count=0
 def authenticated(self,authorization):
  return isinstance(authorization,str) and hmac.compare_digest(authorization,'Bearer '+self.__secret)
 def register(self,session,turn_id,request_id,call):
  if (not all(_id(v) for v in (getattr(session,'session_id',None),turn_id,request_id)) or not isinstance(call,dict)
      or call.get('capability_id')!='pa.core.turn' or call.get('correlation_id')!=request_id
      or call.get('idempotency_key')!=request_id or not isinstance(call.get('input'),dict)
      or call['input'].get('session_id')!=session.session_id or not isinstance(call['input'].get('realtime_read_plan'),dict)):
   raise PolicyRefused('policy_scope_invalid')
  self.authorize(session,call)
  key=(session.session_id,turn_id,request_id);plan_hash=_hash(call['input']['realtime_read_plan'])
  with self.lock:
   if key in self.pending:raise PolicyRefused('policy_already_registered')
   self.pending[key]={'session':session,'call':copy.deepcopy(call),'plan_sha256':plan_hash,'state':'available'}
  return {'session_id':session.session_id,'turn_id':turn_id,'request_id':request_id,'plan_sha256':plan_hash}
 def claim(self,*,authorization,body):
  if not self.authenticated(authorization):raise PolicyRefused('executor_unauthorized')
  required={'session_id','turn_id','request_id','plan_sha256','result_sha256','operation_id','policy_path','read_only'}
  if (not isinstance(body,dict) or set(body)!=required or not all(_id(body.get(k)) for k in ('session_id','turn_id','request_id','operation_id'))
      or any(not isinstance(body.get(k),str) or not re.fullmatch(r'[a-f0-9]{64}',body[k]) for k in ('plan_sha256','result_sha256'))
      or body.get('policy_path')!='realtime_selected_read' or body.get('read_only') is not True):raise PolicyRefused('policy_claim_invalid')
  key=(body['session_id'],body['turn_id'],body['request_id'])
  with self.lock:
   row=self.pending.get(key)
   if not row or row['state']!='available' or not hmac.compare_digest(row['plan_sha256'],body['plan_sha256']):raise PolicyRefused('policy_claim_unavailable')
   row['state']='claiming';session=row['session'];call=copy.deepcopy(row['call'])
  try:self.authorize(session,call)
  except Exception:
   with self.lock:row['state']='unknown'
   raise PolicyRefused('policy_claim_uncertain') from None
  with self.lock:
   if row['state']!='claiming':raise PolicyRefused('policy_claim_unavailable')
   row.update(state='attested',result_sha256=body['result_sha256'],operation_id=body['operation_id'])
  return {'schema':'biggy.selected-read-policy-receipt.v1','accepted':True,'request_id':body['request_id']}
 def verify(self,session,turn_id,request_id,call,coordinator):
  key=(getattr(session,'session_id',None),turn_id,request_id)
  with self.lock:
   row=self.pending.get(key)
   if not row or row['state']!='attested' or row['session'] is not session or row['call']!=call:return False
   result_hash=row['result_sha256'];operation=row['operation_id']
  result=((coordinator.get('core_result') or {}).get('result') if isinstance(coordinator,dict) else None)
  if not isinstance(result,dict) or not isinstance(result.get('_selected_core_raw_sha256'),str) or not hmac.compare_digest(result['_selected_core_raw_sha256'],result_hash) or result.get('receipt')!=operation:return False
  try:self.authorize(session,call)
  except Exception:return False
  # Durable turn admission already prevents re-registration/replay. Drop the
  # one-use in-memory proof after exact verification so completed turns do not
  # accumulate sensitive call context indefinitely.
  with self.lock:
   if self.pending.get(key) is not row or row['state']!='attested':return False
   row['state']='consumed';self.pending.pop(key,None);self.consumed_count+=1
  return True
