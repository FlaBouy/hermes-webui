"""Private pull-coordinator prototype; explicit initialization, no live installation.

A durable offer is consumed once before the existing admission claim runs. A
crash/lost response is unknown, never an implicit re-offer. Payloads, executor
secrets and result text are deliberately not persisted in this journal.
"""
import copy,hashlib,hmac,json,logging,os,re,secrets,sqlite3,stat,threading,time
from pathlib import Path
from urllib.parse import quote

class PullRefused(ValueError):pass

def digest(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()
def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)

class PullBridge:
 @staticmethod
 def initialize(path):
  path=Path(path);parent=path.parent.stat()
  if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise PullRefused('unsafe_parent')
  fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
  try:
   db=sqlite3.connect(path,isolation_level=None)
   try:
    db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
    db.execute('CREATE TABLE pulls (turn_ref TEXT PRIMARY KEY, owner_instance TEXT NOT NULL, state TEXT NOT NULL, claim_hash TEXT, result_hash TEXT, created_ms INTEGER NOT NULL)');db.commit()
   finally:db.close()
   fd=os.open(path,os.O_RDONLY);os.fsync(fd);os.close(fd);fd=os.open(path.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
  except BaseException:path.unlink(missing_ok=True);raise
 def __init__(self,path,admission,executor_secret,*,timeout=30,wake=None):
  if not isinstance(executor_secret,str) or len(executor_secret)<32 or not 1<=timeout<=180:raise PullRefused('configuration_invalid')
  instance=getattr(getattr(admission,'owner',None),'shared_owner_instance',None);pid=getattr(getattr(admission,'owner',None),'shared_owner_pid',None)
  if not isinstance(instance,str) or not re.fullmatch(r'[a-f0-9]{32}',instance) or pid!=os.getpid():raise PullRefused('owner_process_invalid')
  if wake is not None and not callable(wake):raise PullRefused('wake_configuration_invalid')
  self.wake=wake
  self.path=Path(path);self.admission=admission;self.executor_secret=executor_secret;self.timeout=timeout;self.owner_instance=instance;self.owner_pid=pid;self.lock=threading.RLock();self.waiting={}
 def _owner(self):
  owner=getattr(self.admission,'owner',None)
  if (os.getpid()!=self.owner_pid or getattr(owner,'shared_owner_pid',None)!=self.owner_pid
      or getattr(owner,'shared_owner_instance',None)!=self.owner_instance):raise PullRefused('owner_process_changed')
 def _db(self):
  st=self.path.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1:raise PullRefused('journal_unavailable')
  db=sqlite3.connect('file:'+quote(str(self.path))+'?mode=rw',uri=True,timeout=.1,isolation_level=None);db.execute('PRAGMA synchronous=FULL');return db
 def _auth(self,secret):
  if not isinstance(secret,str) or not hmac.compare_digest(secret,self.executor_secret):raise PullRefused('executor_auth_failed')
 def status(self,turn_ref):
  """Local diagnostic only; callers must separately authorize any exposure."""
  self._owner()
  if not isinstance(turn_ref,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_ref):raise PullRefused('turn_invalid')
  with self.lock:
   db=self._db()
   try:row=db.execute('SELECT owner_instance,state FROM pulls WHERE turn_ref=?',(turn_ref,)).fetchone()
   finally:db.close()
   if not row:return {'found':False,'replay_allowed':False}
   if row[0]!=self.owner_instance:return {'found':True,'state':'other_owner_or_restart_unknown','replay_allowed':False}
   if row[1] in {'offered','claiming','claimed'} and turn_ref not in self.waiting:return {'found':True,'state':'unknown','replay_allowed':False}
   if row[1]=='returned':return {'found':True,'state':'returned_to_runtime_unverified','replay_allowed':False}
   return {'found':True,'state':row[1],'replay_allowed':False}
 def invoke(self,turn_ref):
  self._owner()
  if not isinstance(turn_ref,str) or not re.fullmatch(r'v_[a-z0-9]{28}',turn_ref):raise PullRefused('turn_invalid')
  with self.admission.lock:
   row=self.admission.pending.get(turn_ref)
   if not row or row.get('stage')!='reserved' or row.get('provider_completed') is not True:raise PullRefused('turn_not_admitted')
   cancelled=row.get('cancelled',lambda:False)
  if cancelled():raise PullRefused('turn_cancelled')
  slot={'event':threading.Event(),'result':None,'claim':None}
  if self.wake is not None:slot.update({'wake_jti':secrets.token_hex(16),'wake_exp':int(time.time())+10})
  with self.lock:
   if turn_ref in self.waiting:raise PullRefused('turn_already_offered')
   db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE');db.execute('INSERT INTO pulls VALUES (?,?,\'offered\',NULL,NULL,?)',(turn_ref,self.owner_instance,int(time.time()*1000)));db.commit();self.waiting[turn_ref]=slot
   except sqlite3.IntegrityError:db.rollback();raise PullRefused('turn_already_offered') from None
   finally:db.close()
  if self.wake is not None:
   try:self.wake(turn_ref,slot['wake_jti'],slot['wake_exp'])
   except Exception as error:
    kind=type(error).__name__;kind=kind if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',kind) else 'OtherError'
    logging.getLogger('biggy.voice.diagnostic').warning('voice_wake stage=send state=unknown exception=%s',kind)
    # Unknown delivery: the original wake is never resent.
  def settled():
   if slot.get('failure'):raise PullRefused(slot['failure'])
   return slot['result']
  deadline=time.monotonic()+self.timeout
  while time.monotonic()<deadline:
   if slot['event'].wait(.1):return settled()
   if cancelled():break
  with self.lock:
   # A callback can commit at the timeout boundary; preserve that exact result
   # instead of falsely reporting an unknown outcome after it already arrived.
   if slot['event'].is_set():return settled()
   db=self._db()
   try:db.execute('BEGIN IMMEDIATE');db.execute("UPDATE pulls SET state='unknown' WHERE turn_ref=? AND owner_instance=? AND state IN ('offered','claiming','claimed')",(turn_ref,self.owner_instance));db.commit()
   finally:db.close()
   self.waiting.pop(turn_ref,None)
  raise PullRefused('turn_cancelled_or_unknown')
 def claim_next(self,secret):
  self._auth(secret);self._owner()
  if self.wake is not None:raise PullRefused('wake_claim_required')
  with self.lock:
   db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE');row=db.execute("SELECT turn_ref FROM pulls WHERE state='offered' AND owner_instance=? ORDER BY created_ms,turn_ref LIMIT 1",(self.owner_instance,)).fetchone()
    if not row:db.commit();return {'claimed':False,'state':'empty'}
    ref=row[0];slot=self.waiting.get(ref)
    if not slot:db.execute("UPDATE pulls SET state='unknown' WHERE turn_ref=? AND owner_instance=? AND state='offered'",(ref,self.owner_instance));db.commit();return {'claimed':False,'state':'unknown'}
    if db.execute("UPDATE pulls SET state='claiming' WHERE turn_ref=? AND owner_instance=? AND state='offered'",(ref,self.owner_instance)).rowcount!=1:raise PullRefused('claim_changed')
    db.commit()
   finally:db.close()
  try:
   claim=self.admission.claim(ref,self.admission.secret)
   if not isinstance(claim,dict) or claim.get('claimed') is not True or claim.get('turn_ref')!=ref:raise PullRefused('admission_claim_invalid')
   claim_hash=digest(canonical(claim['voice_turn']))
   with self.lock:
    db=self._db()
    try:
     db.execute('BEGIN IMMEDIATE')
     if self.waiting.get(ref) is not slot or db.execute("UPDATE pulls SET state='claimed',claim_hash=? WHERE turn_ref=? AND owner_instance=? AND state='claiming'",(claim_hash,ref,self.owner_instance)).rowcount!=1:raise PullRefused('claim_changed')
     db.commit();slot['claim']=claim['voice_turn']
    finally:db.close()
   return claim
  except BaseException as error:
   with self.lock:
    db=self._db()
    try:db.execute('BEGIN IMMEDIATE');db.execute("UPDATE pulls SET state='unknown' WHERE turn_ref=? AND owner_instance=? AND state='claiming'",(ref,self.owner_instance));db.commit()
    finally:db.close()
    self._settle_refused_claim(ref,slot,error)
   raise
 def claim_exact(self,secret,ref,jti,exp):
  self._auth(secret);self._owner()
  if not isinstance(ref,str) or not re.fullmatch(r'v_[a-z0-9]{28}',ref) or not isinstance(jti,str) or not re.fullmatch(r'[a-f0-9]{32}',jti) or type(exp) is not int:raise PullRefused('wake_identity_invalid')
  with self.lock:
   db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE');row=db.execute("SELECT turn_ref FROM pulls WHERE state='offered' AND owner_instance=? AND turn_ref=?",(self.owner_instance,ref)).fetchone()
    slot=self.waiting.get(ref)
    if not row or not slot or slot.get('wake_jti')!=jti or slot.get('wake_exp')!=exp or time.time()>=exp:
     db.commit();return {'claimed':False,'state':'unavailable'}
    if db.execute("UPDATE pulls SET state='claiming' WHERE turn_ref=? AND owner_instance=? AND state='offered'",(ref,self.owner_instance)).rowcount!=1:raise PullRefused('claim_changed')
    db.commit();slot['wake_jti']=None
   finally:db.close()
  try:
   claim=self.admission.claim(ref,self.admission.secret)
   if not isinstance(claim,dict) or claim.get('claimed') is not True or claim.get('turn_ref')!=ref:raise PullRefused('admission_claim_invalid')
   claim_hash=digest(canonical(claim['voice_turn']))
   with self.lock:
    db=self._db()
    try:
     db.execute('BEGIN IMMEDIATE')
     if self.waiting.get(ref) is not slot or db.execute("UPDATE pulls SET state='claimed',claim_hash=? WHERE turn_ref=? AND owner_instance=? AND state='claiming'",(claim_hash,ref,self.owner_instance)).rowcount!=1:raise PullRefused('claim_changed')
     db.commit();slot['claim']=claim['voice_turn']
    finally:db.close()
   return claim
  except BaseException as error:
   with self.lock:
    db=self._db()
    try:db.execute('BEGIN IMMEDIATE');db.execute("UPDATE pulls SET state='unknown' WHERE turn_ref=? AND owner_instance=? AND state='claiming'",(ref,self.owner_instance));db.commit()
    finally:db.close()
    self._settle_refused_claim(ref,slot,error)
   raise
 def _settle_refused_claim(self,ref,slot,error):
  # Caller holds self.lock. Wake the waiting worker at once with a fixed
  # identifier-shaped reason; never owner text or an arbitrary message.
  if self.waiting.get(ref) is not slot or slot['event'].is_set():return
  reason=str(error) if isinstance(error,Exception) and re.fullmatch(r'[a-z][a-z0-9_]{0,63}',str(error)) else 'unavailable'
  slot['failure']='claim_refused:'+reason
  slot['event'].set()
  self.waiting.pop(ref,None)
 def dispatch_selected_read(self,secret,turn_ref):
  """Expose only a one-use opaque reference; the Core result stays local."""
  self._auth(secret);self._owner()
  with self.admission.lock:
   row=self.admission.pending.get(turn_ref)
   if not row or (row.get('core_call') or {}).get('capability_id') not in {'pa.core.turn','olympus.display.control'}:raise PullRefused('selected_read_required')
  with self.lock:
   slot=self.waiting.get(turn_ref)
   if not slot or slot.get('claim') is None or slot.get('private_dispatch_started'):raise PullRefused('dispatch_unavailable')
   slot['private_dispatch_started']=True
  # Never hold the bridge lock across adapter/network work.
  try:result=self.admission.dispatch(turn_ref,self.admission.secret)
  except Exception:
   self._fail_dispatch(turn_ref,slot,'dispatch_unknown')
   raise
  if not isinstance(result,dict) or result.get('state')!='result_received_unverified' or result.get('replay_allowed') is not False or not isinstance(result.get('result'),dict):
   before_send=(isinstance(result,dict) and result.get('state')=='failed_before_dispatch'
       and result.get('replay_allowed') is False and result.get('request_id')==slot['claim'].get('request_id'))
   self._fail_dispatch(turn_ref,slot,'failed_before_dispatch' if before_send else 'dispatch_unknown')
   raise PullRefused('dispatch_unconfirmed')
  with self.lock:
   if self.waiting.get(turn_ref) is not slot or slot['event'].is_set():raise PullRefused('dispatch_unknown')
   ref=secrets.token_urlsafe(32)
   public={'state':'result_received_unverified','request_id':result.get('request_id'),'replay_allowed':False,'result_ref':ref}
   slot['private_dispatch']={'public':copy.deepcopy(public),'result':copy.deepcopy(result)}
   return public
 def _fail_dispatch(self,turn_ref,slot,state):
  # Settle only the original locally authenticated dispatch. A timeout or a
  # competing terminal callback has already claimed the slot if it is gone.
  with self.lock:
   if self.waiting.get(turn_ref) is not slot or slot['event'].is_set():return
   db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE')
    changed=db.execute("UPDATE pulls SET state=? WHERE turn_ref=? AND owner_instance=? AND state='claimed'",(state,turn_ref,self.owner_instance)).rowcount
    db.commit()
    if changed!=1:return
    slot['failure']=state
    slot['event'].set()
    self.waiting.pop(turn_ref,None)
   finally:db.close()
 def complete(self,secret,body):
  self._auth(secret);self._owner()
  if not isinstance(body,dict) or body.get('schema')!='biggy.voice-coordinator.v1' or body.get('decision') not in {'DIRECT_FAST','PA_CORE'} or not isinstance(body.get('voice_turn'),dict):raise PullRefused('decision_invalid')
  if body['decision']=='PA_CORE' and not isinstance(body.get('core_result'),dict):raise PullRefused('decision_invalid')
  # Bound the untrusted callback envelope before resolving its opaque local
  # result reference. The retained Core payload never travelled in this body.
  if len(canonical(body).encode('utf-8'))>262144:raise PullRefused('decision_invalid')
  body=copy.deepcopy(body)
  ref=body['voice_turn'].get('turn_id')
  with self.admission.lock:
   admitted=self.admission.pending.get(ref)
   selected=(admitted.get('core_call') or {}).get('capability_id') in {'pa.core.turn','olympus.display.control'} if admitted else False
  with self.lock:
   slot=self.waiting.get(ref);private=slot.get('private_dispatch') if slot else None
   if private:
    if body.get('decision')!='PA_CORE' or body.get('core_result')!=private['public']:raise PullRefused('private_result_reference_invalid')
    body['core_result']=copy.deepcopy(private['result'])
   elif selected and body.get('decision')=='PA_CORE':raise PullRefused('private_result_unavailable')
   elif isinstance(body.get('core_result'),dict) and 'result_ref' in body['core_result']:raise PullRefused('private_result_unavailable')
  # Preserve the full hydrated-result digest and every exact reference/claim
  # check; the wire-size limit above is not a limit on privately retained evidence.
  encoded=canonical(body)
  ref=body['voice_turn'].get('turn_id');claim_hash=digest(canonical(body['voice_turn']))
  with self.lock:
   slot=self.waiting.get(ref);db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT state,claim_hash FROM pulls WHERE turn_ref=? AND owner_instance=?',(ref,self.owner_instance)).fetchone()
    if not slot or not row or row[0]!='claimed' or not row[1] or not hmac.compare_digest(row[1],claim_hash) or slot.get('claim')!=body['voice_turn']:raise PullRefused('decision_identity_changed')
    db.execute("UPDATE pulls SET state='returned',result_hash=? WHERE turn_ref=? AND owner_instance=? AND state='claimed'",(digest(encoded),ref,self.owner_instance));db.commit();slot['result']=body;slot['event'].set();self.waiting.pop(ref,None)
   finally:db.close()
  return {'ok':True,'accepted':True,'replayed':False}
