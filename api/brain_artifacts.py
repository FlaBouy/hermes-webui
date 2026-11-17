"""Default-disabled read-only adapter for two reviewed Temporal artifact observations."""
import copy,hashlib,json,os,re,secrets,selectors,stat,subprocess,threading,time,uuid
from pathlib import Path
from api.brain_observer import evaluate,TASKS
PATH='/temporal/brain-artifacts'
CONTROLLER=Path('/Users/rick/Library/Application Support/RickTemporal/standup-2026-11-07')
BINARY=CONTROLLER/'_runtime/.venv/bin/python';CLI=CONTROLLER/'cli.py'
PINS=json.loads(Path(__file__).with_name('brain-observer-pins.json').read_text())
ROOT=Path('/Users/rick/Documents/Codex/2026-11-15/users-rick-documents-codex-2026-11/outputs')
MANIFESTS={tid:ROOT/tid/('MANIFEST.sha256'if label=='training'else'manifest.json')for tid,label in TASKS.items()}
MAX_RESPONSE=16384
class Refused(ValueError):pass
def require(ok,why):
 if not ok:raise Refused(why)
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def principal(handler):
 """Reuse installed auth/account binding; loopback or check_auth alone cannot enroll."""
 from api.auth import parse_cookie,verify_session,get_session_info
 from api.paperclip_attention_notifications import account_scope
 cookie=parse_cookie(handler);info=get_session_info(cookie)if cookie else None
 scope=account_scope(handler)
 require(scope,'owner_account_required')
 if cookie:
  require(info and verify_session(cookie)and info.get('bound_profile')in(None,'biggy'),'signed_owner_required')
  require(info.get('auth_type')in(None,'password','trusted'),'signed_auth_type')
  return {'account':scope,'session':hashlib.sha256(cookie.encode()).hexdigest(),'expiry':info.get('expiry')}
 # Same installed Serve classifier/check_auth boundary; never loopback/LAN identity.
 from api.local_trust import classify_tailscale_serve,TAILSCALE_SERVE_ACTOR
 decision=classify_tailscale_serve(handler)
 require(decision.get('trusted')is True and decision.get('actor')==TAILSCALE_SERVE_ACTOR and decision.get('reason')=='tailscale-serve-owner-device','validated_owner_device_required')
 require(getattr(handler,'_local_trust_actor',None)==TAILSCALE_SERVE_ACTOR and getattr(handler,'_local_trust_user',None)==decision.get('user')and getattr(handler,'_local_trust_peer',None)==decision.get('peer'),'trusted_request_binding')
 return {'account':scope,'session':digest({'domain':'brain-trusted-owner-device','account':scope,'peer':decision['peer']}),'expiry':None}

class Grants:
 """Trusted service-only finite grant. No browser enroll/admin path; no persistent DB."""
 def __init__(self):self.lock=threading.RLock();self.rows={};self.epoch=0;self.revoked=set();self.derivation_disabled=False
 def issue(self,identity,*,ttl=60):
  require(type(ttl)in(int,float)and 0<ttl<=300 and isinstance(identity,dict)and set(identity)=={'account','session','expiry'},'grant_binding')
  with self.lock:
   self.rows={key:row for key,row in self.rows.items()if time.monotonic()<row['expires']}
   require(len(self.rows)<8 or identity['session']in self.rows,'grant_limit');require(self.epoch<2**53-1,'grant_generation_exhausted');self.epoch+=1;self.revoked.discard(identity['session'])
   row={'grant_id':secrets.token_hex(16),'generation':self.epoch,'identity':copy.deepcopy(identity),'tasks':list(TASKS),'expires':time.monotonic()+ttl};self.rows[identity['session']]=row;return copy.deepcopy(row)
 def revoke(self,session):
  with self.lock:
   self.epoch+=1;self.rows.pop(session,None)
   if len(self.revoked)<128:self.revoked.add(session)
   else:self.derivation_disabled=True # Fail closed rather than forget a revoked session.
 def derive_owner_read(self,identity):
  # Only the root-enabled finite read policy calls this after existing signed owner auth.
  with self.lock:
   require(not self.derivation_disabled and identity['session']not in self.revoked,'explicit_regrant_required')
   return self.issue(identity)
 def acquire(self,identity):
  with self.lock:
   row=self.rows.get(identity['session']);require(row and row['identity']==identity and time.monotonic()<row['expires'],'source_grant_required');return copy.deepcopy(row)
 def check(self,identity,grant):
  with self.lock:require(self.acquire(identity)==grant,'source_grant_revoked')
class FixedController:
 """Exactly four owned reads maximum: initial/egress status for each fixed task."""
 def __init__(self,audit_dir,*,seconds=6):
  self.audit=Path(audit_dir);self.audit.mkdir(parents=True,exist_ok=True);self.deadline=time.monotonic()+seconds;self.used=set();self.records=[]
 def command(self,task):return [str(BINARY),str(CLI),'status',task]
 def fetch(self,task,slot,check):
  require(task in TASKS and slot in ['initial','egress']and(task,slot)not in self.used,'fixed_status_scope_or_replay');check();self.used.add((task,slot))
  attempt=uuid.uuid4().hex;record={'attempt_id':attempt,'task_id':task,'slot':slot,'command':self.command(task),'planned_at':time.time(),'stdout':str(self.audit/(attempt+'.stdout')),'stderr':str(self.audit/(attempt+'.stderr')),'pid':None};record_path=self.audit/(attempt+'.json');record_path.write_text(json.dumps(record,indent=2));result=bytearray();counts={'stdout':0,'stderr':0};p=None
  try:
   with open(record['stdout'],'wb')as out,open(record['stderr'],'wb')as err:
    p=subprocess.Popen(record['command'],cwd=str(CONTROLLER),stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'})
    record.update(pid=p.pid,started_at=time.time());record_path.write_text(json.dumps(record,indent=2));selector=selectors.DefaultSelector()
    try:
     for stream,name,log in [(p.stdout,'stdout',out),(p.stderr,'stderr',err)]:os.set_blocking(stream.fileno(),False);selector.register(stream,selectors.EVENT_READ,(name,log))
     while selector.get_map():
      check();require(time.monotonic()<self.deadline,'controller_deadline')
      for key,_ in selector.select(.02):
       data=os.read(key.fileobj.fileno(),8192)
       if not data:selector.unregister(key.fileobj);continue
       name,log=key.data;counts[name]+=len(data);require(counts[name]<=(131072 if name=='stdout'else 8192),'controller_byte_bound');log.write(data)
       if name=='stdout':result.extend(data)
     code=p.wait(timeout=max(.001,self.deadline-time.monotonic()));require(code==0,'controller_status_unconfirmed');require(time.monotonic()<self.deadline,'controller_deadline')
    finally:selector.close()
  finally:
   if p is not None:
    if p.poll()is None:
     p.terminate()
     try:p.wait(timeout=.5)
     except subprocess.TimeoutExpired:p.kill();p.wait()
    else:p.wait()
    for stream in [p.stdout,p.stderr]:
     if stream:stream.close()
    record.update(exit_code=p.returncode,final_wait_at=time.time(),cleanup_joined=True,bytes=counts);record_path.write_text(json.dumps(record,indent=2));self.records.append(record)
  check();value=json.loads(result);require(isinstance(value,dict),'controller_json');return value

def file_bytes(path,maximum):
 path=Path(path);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  info=os.fstat(fd);require(stat.S_ISREG(info.st_mode)and info.st_uid==os.getuid()and info.st_nlink==1 and info.st_size<=maximum,'source_file_identity')
  raw=b''
  while len(raw)<=maximum:
   part=os.read(fd,min(8192,maximum+1-len(raw)))
   if not part:break
   raw+=part
  identity=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns,x.st_uid,x.st_mode,x.st_nlink)
  require(len(raw)<=maximum and identity(os.fstat(fd))==identity(info),'source_file_changed');return raw
 finally:os.close(fd)
class Reader:
 def __init__(self,controller):self.controller=controller;self.snapshots={};self.observed={};self.files={}
 def source_files(self,task):return PINS[task]['report_path'],MANIFESTS[task]
 def read(self,check):
  events=[]
  for task in TASKS:
   check();status=self.controller.fetch(task,'initial',check);observed=time.time();report_path,manifest_path=self.source_files(task);report=file_bytes(report_path,65536);manifest=file_bytes(manifest_path,131072);check()
   proposal=evaluate(status,report,manifest,PINS,observed_at=observed,now=time.time());require(proposal.get('artifact_verified')is True,'artifact_source_refused')
   self.snapshots[task]=digest(status);self.files[task]=(hashlib.sha256(report).hexdigest(),hashlib.sha256(manifest).hexdigest());self.observed[task]=observed
   events.append({'task_id':task,'artifact_id':proposal['proposal_id'],'source_state':'VERIFIED','execution_outcome':'staged_partial','artifact_verified':True,'evidence':proposal['evidence'],'observed_at':observed,'owner_disposition':'not_projected','pending_decisions':'not_projected','meaning':'Verified staged artifacts only; not learning, action success or owner approval.'})
  return events
 def recheck(self,check):
  for task in TASKS:
   check();require(digest(self.controller.fetch(task,'egress',check))==self.snapshots[task],'status_changed_before_egress');require(0<=time.time()-self.observed[task]<=30,'source_expired')
   report_path,manifest_path=self.source_files(task);report=file_bytes(report_path,65536);manifest=file_bytes(manifest_path,131072);require((hashlib.sha256(report).hexdigest(),hashlib.sha256(manifest).hexdigest())==self.files[task],'source_changed_before_egress');check()
class Connector:
 def __init__(self,*,enabled=False,owner_read_policy=False,production_mapping=False,grants=None,reader_factory=None):self.enabled=enabled;self.owner_read_policy=owner_read_policy;self.production_mapping=production_mapping is True;self.grants=grants or Grants();self.reader_factory=reader_factory;self.lock=threading.RLock()
 def serve(self,h,parsed):
  from api.temporal_gateway import owner_reply
  try:
   require(h.command in ['GET','HEAD'],'method_refused');require(not parsed.query and not parsed.scheme and not parsed.netloc and not parsed.fragment and parsed.path==PATH,'exact_route_required')
   require(len(h.headers.get_all('Host')or[])==1 and len(h.headers.get_all('Origin')or[])<=1,'host_origin_framing')
   require(not h.headers.get('Transfer-Encoding')and h.headers.get_all('Content-Length')in(None,['0'])and len(h.headers.get_all('Cookie')or[])<=1,'read_framing')
   identity=principal(h);require(self.enabled and callable(self.reader_factory),'connector_disabled')
   try:grant=self.grants.acquire(identity)
   except Refused:
    require(self.owner_read_policy is True,'source_grant_required');grant=self.grants.derive_owner_read(identity)
   def check():require(principal(h)==identity,'principal_changed');self.grants.check(identity,grant)
   check();reader=self.reader_factory();events=reader.read(check);check()
   receipt={'schema':'biggy.brain.artifact-receipt.v1','kind':'artifact_verification','receipt_id':secrets.token_hex(16),'principal_ref':digest({'domain':'brain-artifacts','account':identity['account'],'session':identity['session']}),'grant_ref':grant['grant_id'],'grant_generation':grant['generation'],'issued_at':time.time(),'max_age_seconds':30,'events':events,'mapping':'tasks_artifact_evidence_v1'if self.production_mapping else'proposed_tasks_only','node_ids':['tasks']if self.production_mapping else[],'renderer_admissible':self.production_mapping,'skill_qualification':False,'lesson_delivered':False,'action_success':False,'owner_approval':False,'publish':False}
   require(len(json.dumps(receipt).encode())<=MAX_RESPONSE,'receipt_bound');reader.recheck(check)
   # Grant revocation is serialized through response write; auth is freshly checked at this boundary.
   with self.grants.lock:check();return owner_reply(h,receipt)
  except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError)as exc:
   self.last_refusal=type(exc).__name__+':'+str(exc)
   return owner_reply(h,{'schema':'biggy.brain.artifact-refusal.v1','artifact_verified':False,'error':'Artifact source unavailable or scope refused','publish':False},403)
CONNECTOR=Connector()

def trusted_bootstrap(*,enabled=False,audit_dir=None,production_mapping=False):
 # Explicit root-owned service startup hook, never a request/body/admin endpoint.
 global CONNECTOR
 if not enabled:
  CONNECTOR=Connector();return CONNECTOR
 require(isinstance(audit_dir,Path)and audit_dir.is_absolute(),'trusted_audit_directory_required')
 CONNECTOR=Connector(enabled=True,owner_read_policy=True,production_mapping=production_mapping,reader_factory=lambda:Reader(FixedController(audit_dir/uuid.uuid4().hex)))
 return CONNECTOR
