"""Private staged REA voice boundary. No implicit registration or live setup.

The original authenticated request must construct this object server-side.
Nothing in this module grants authentication, invokes REA during capture, or
transmits the cookie/principal through n8n. It is deliberately not wired into
the runtime until a reviewed caller and detached profile context exist. The
injected authorize callback must verify exact current custody at capture, bind
the provider-selected request, verify a durable one-use dispatch commitment
for start, and separately authorize read-only observation of this exact job. The local
attempt flag is only a process-local backstop; it is not a restart/replay fence.
"""
import copy,hashlib,hmac,json,math,re,threading,time
from api.biggy_rea_web import digest,internal_identity
from api.realtime_rea import validate_request,website_request_id

class ReaPrincipalRefused(ValueError):pass

class ReaVoicePrincipal:
 def __init__(self,*,session,turn_id,request_id,deadline,handler,read_owner,read_cookie,read_auth,session_getter,profile_current,authorize,clock=time.time,read_auth_fast=None,profile_current_fast=None,session_current_fast=None):
  if not all(callable(x) for x in (read_owner,read_cookie,read_auth,session_getter,profile_current,authorize,clock)):raise ReaPrincipalRefused('principal_dependencies_unavailable')
  if not all(isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',x) for x in (getattr(session,'session_id',None),turn_id,request_id)):raise ReaPrincipalRefused('principal_identity_invalid')
  manager,actor,owner=read_owner(handler)
  cookie=read_cookie(handler);info=read_auth(cookie) if cookie else None
  if (not isinstance(cookie,str) or not cookie or not isinstance(info,dict) or info.get('auth_type')=='trusted' or not isinstance(info.get('token'),str) or not info['token']
      or not isinstance(actor,str) or not isinstance(owner,dict) or owner.get('qualified') is not True
      or owner.get('auth_type')!='biggy_session' or owner.get('actor_hash')!=actor
      or not hmac.compare_digest(actor,digest({'server_session':info['token'],'profile':'biggy'}))):raise ReaPrincipalRefused('principal_authentication_unavailable')
  self.__cookie=cookie;self.__actor=actor;self.__manager=manager;self.__read_auth=read_auth
  self.__get_session=session_getter;self.__profile_current=profile_current;self.__authorize=authorize;self.__clock=clock
  self.__read_auth_fast=read_auth_fast;self.__profile_current_fast=profile_current_fast;self.__session_current_fast=session_current_fast
  self.__session=session;self.__turn=turn_id;self.__request=request_id;self.__lock=threading.Lock();self.__attempted=False;self.__start_receipt_hash=None
  self.__owner=copy.deepcopy(owner);self.__bound_profile=info.get('bound_profile');self.__auth_type=info.get('auth_type');self.__initial_expiry=info.get('expiry');self.__deadline=deadline
  self.__request_data=None
  self.__check('capture')

 def __repr__(self):return '<ReaVoicePrincipal private>'

 def close(self):
  """Forget the retained cookie; a racing start remains outcome-unknown."""
  with self.__lock:self.__cookie=None

 def __check(self,operation):
  info=self.__read_auth(self.__cookie)
  if (not isinstance(info,dict) or info.get('auth_type')=='trusted' or info.get('auth_type')!=self.__auth_type or not isinstance(info.get('token'),str) or not info['token']
      or type(info.get('expiry')) not in (int,float) or type(self.__initial_expiry) not in (int,float) or type(self.__deadline) not in (int,float) or not all(math.isfinite(x) for x in (info['expiry'],self.__initial_expiry,self.__deadline)) or min(info['expiry'],self.__initial_expiry)<=self.__clock()
      or (operation in {'capture','bind','start'} and self.__deadline<=self.__clock())
      or info.get('bound_profile')!=self.__bound_profile or self.__bound_profile not in (None,'biggy')
      or not hmac.compare_digest(self.__actor,digest({'server_session':info['token'],'profile':'biggy'}))
      or self.__get_session(self.__session.session_id) is not self.__session
      or getattr(self.__session,'profile',None)!='biggy' or getattr(self.__session,'read_only',False)
      or self.__profile_current() is not True):raise ReaPrincipalRefused('principal_expired_or_changed')
  self.__authorize(operation,self.__session,self.__turn,self.__request,copy.deepcopy(self.__request_data))
  owner=copy.deepcopy(self.__owner);owner['expires_at']=int(min(info['expiry'],self.__initial_expiry,self.__deadline));return owner

 def bind_request(self,request):
  """Bind the one verified provider choice after capture, before dispatch."""
  validated=validate_request(request,self.__session)
  with self.__lock:
   if self.__request_data is not None or self.__attempted:raise ReaPrincipalRefused('rea_already_bound')
   self.__request_data=validated
   try:self.__check('bind')
   except Exception:
    self.__request_data=None
    raise

 def check_request(self,request):
  with self.__lock:
   if self.__request_data is None or validate_request(request,self.__session)!=self.__request_data:raise ReaPrincipalRefused('rea_request_changed')

 def __verified_start_receipt(self,job_id,request):
  job=self.__manager.owned(job_id,internal_identity(job_id),self.__actor);receipt=job.get('authorization') if isinstance(job,dict) else None
  if (not isinstance(job,dict) or job.get('request_id')!=job_id or job.get('session_id')!=internal_identity(job_id)
      or job.get('url')!=request['url'] or job.get('question')!=request['question'] or not isinstance(receipt,dict)
      or receipt.get('schema')!='core.rea-website.disposition.v1' or receipt.get('status')!='ACTION_AUTHORIZED'
      or receipt.get('request_id')!=job_id or receipt.get('correlation_id')!='biggy-rea-web-'+job_id
      or receipt.get('execution_authorized') is not True or receipt.get('native_rpc_allowed') is not False
      or receipt.get('named_agent') is not False or receipt.get('final_answer') is not False
      or not re.fullmatch(r'[a-f0-9]{64}',str(receipt.get('input_hash') or ''))
      or not re.fullmatch(r'[1-9][0-9]{0,19}',str(receipt.get('core_execution_id') or ''))
      or not re.fullmatch(r'[1-9][0-9]{0,19}',str(receipt.get('admission_execution_id') or ''))
      or receipt['core_execution_id']==receipt['admission_execution_id']):raise ReaPrincipalRefused('rea_action_authority_unconfirmed')
  return hashlib.sha256(json.dumps(receipt,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

 def start(self):
  """One local attempt; durable dispatch fencing is the caller's obligation."""
  with self.__lock:
   if self.__attempted:raise ReaPrincipalRefused('rea_already_attempted')
   if self.__request_data is None:raise ReaPrincipalRefused('rea_request_unbound')
   validated=validate_request(self.__request_data,self.__session)
   owner=self.__check('start');self.__attempted=True
  job_id=website_request_id(self.__session.session_id,self.__request)
  try:
   result=self.__manager.start_internal(actor=self.__actor,owner=owner,rid=job_id,url=validated['url'],question=validated['question'])
   self.__check('start')
   if not isinstance(result,dict) or result.get('request_id')!=job_id or result.get('session_id')!=internal_identity(job_id):raise ValueError('job identity changed')
   receipt_hash=self.__verified_start_receipt(job_id,validated)
   with self.__lock:self.__start_receipt_hash=receipt_hash
  except Exception:raise ReaPrincipalRefused('rea_start_unknown_no_replay') from None
  return {'state':'rea_start_observed','request_id':self.__request,'job_request_id':job_id,'internal_session_id':result['session_id'],'job_status':result.get('status'),'core_action_receipt_sha256':receipt_hash,'final_answer':False,'replay_allowed':False}

 def verify_started(self,result):
  if not isinstance(result,dict):return False
  self.__check('observe');job_id=website_request_id(self.__session.session_id,self.__request)
  with self.__lock:expected=self.__start_receipt_hash;request=copy.deepcopy(self.__request_data)
  if not expected or result.get('request_id')!=self.__request or result.get('job_request_id')!=job_id or result.get('internal_session_id')!=internal_identity(job_id) or result.get('core_action_receipt_sha256')!=expected:return False
  return hmac.compare_digest(self.__verified_start_receipt(job_id,request),expected)

 def verify_local(self,session,result):
  """Nonblocking local recheck for callers already holding owner/writer locks.

  Injected fast callbacks must never wait for locks, touch disk, or do network
  I/O; an absent, busy or changed auth snapshot fails closed.
  """
  if not all(callable(x) for x in (self.__read_auth_fast,self.__profile_current_fast,self.__session_current_fast)) or session is not self.__session or not isinstance(result,dict):return False
  try:
   info=self.__read_auth_fast(self.__cookie)
   if (not isinstance(info,dict) or info.get('auth_type')!=self.__auth_type or not isinstance(info.get('token'),str)
       or type(info.get('expiry')) not in (int,float) or not math.isfinite(info['expiry']) or min(info['expiry'],self.__initial_expiry)<=self.__clock()
       or info.get('bound_profile')!=self.__bound_profile or not hmac.compare_digest(self.__actor,digest({'server_session':info['token'],'profile':'biggy'}))
       or self.__session_current_fast(session) is not True or getattr(session,'read_only',False) or self.__profile_current_fast() is not True):return False
   job_id=website_request_id(session.session_id,self.__request)
   if result.get('request_id')!=self.__request or result.get('job_request_id')!=job_id or result.get('internal_session_id')!=internal_identity(job_id):return False
   if result.get('state')=='rea_start_observed':return bool(self.__start_receipt_hash and hmac.compare_digest(str(result.get('core_action_receipt_sha256') or ''),self.__start_receipt_hash))
   if result.get('state')=='report_observed_uncommitted':
    receipt=result.get('core_disposition_receipt') or {}
    return bool(result.get('chat_session_id')==session.session_id and isinstance(receipt,dict) and receipt.get('session_id')==internal_identity(job_id) and receipt.get('request_id')=='rea-report-'+job_id and receipt.get('status')=='COMPLETED' and receipt.get('permitted') is True and receipt.get('final_answer') is True and receipt.get('conversation_reply')==result.get('report'))
   return False
  except Exception:return False

 def observe_status(self):
  """Read the exact existing job only; never start or replay analysis."""
  self.__check('observe')
  with self.__lock:
   if not self.__attempted:raise ReaPrincipalRefused('rea_not_attempted')
  job_id=website_request_id(self.__session.session_id,self.__request);internal_sid=internal_identity(job_id);job=self.__manager.owned(job_id,internal_sid,self.__actor)
  if not isinstance(job,dict) or job.get('request_id')!=job_id or job.get('session_id')!=internal_sid or job.get('status') not in {'authorizing','running','writing','cancelling','completed','partial','error','cancelled','interrupted','cleanup_uncertain'}:raise ReaPrincipalRefused('rea_job_identity_changed')
  self.__check('observe')
  return {'job_request_id':job_id,'internal_session_id':internal_sid,'status':job['status'],'final_answer':False,'replay_allowed':False}

 def observe_report(self):
  """Read internal evidence without relabeling the Core receipt as chat scope."""
  self.__check('observe')
  with self.__lock:
   if not self.__attempted:raise ReaPrincipalRefused('rea_not_attempted')
  job_id=website_request_id(self.__session.session_id,self.__request);internal_sid=internal_identity(job_id)
  job=self.__manager.owned(job_id,internal_sid,self.__actor)
  if job.get('request_id')!=job_id or job.get('session_id')!=internal_sid:raise ReaPrincipalRefused('rea_job_identity_changed')
  if job.get('status') not in {'completed','partial'} or job.get('report_available') is not True:raise ReaPrincipalRefused('rea_report_unavailable')
  internal=self.__manager.internal_session(job);report_id='rea-report-'+job_id
  for row in reversed(internal.messages):
   if not isinstance(row,dict):continue
   receipt=row.get('core_disposition_receipt') or {}
   if (isinstance(receipt,dict) and isinstance(row.get('content'),str) and bool(row['content'].strip()) and row.get('role')=='assistant' and row.get('source')=='rea_website' and row.get('rea_website_request_id')==report_id
       and receipt.get('status')=='COMPLETED' and receipt.get('permitted') is True and receipt.get('final_answer') is True
       and receipt.get('decision_kind')=='conversation' and receipt.get('conversation_reply')==row.get('content')
       and receipt.get('session_id')==internal_sid and receipt.get('request_id')==report_id):
    self.__check('observe')
    return {'state':'report_observed_uncommitted','chat_session_id':self.__session.session_id,'turn_id':self.__turn,'request_id':self.__request,'job_request_id':job_id,'internal_session_id':internal_sid,'job_status':job['status'],'report':row['content'],'core_disposition_receipt':copy.deepcopy(receipt),'final_answer':False,'replay_allowed':False}
  raise ReaPrincipalRefused('rea_verified_report_unavailable')
