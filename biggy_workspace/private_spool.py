"""Opt-in owner filesystem handoff; hosted native tools still belong to a peer.

No HTTP auth bypass for enqueue. No thread/model API, secret, listener or daemon.
All mutations use the existing server lock and ChiefOutbox transition contract.
"""
import json,os,re,stat,threading,time,uuid
from pathlib import Path
from biggy_workspace.chief_outbox import ChiefOutbox,CHIEF_TARGET_ID
from biggy_workspace.db import open_db
from biggy_workspace.native_bridge import verified_request,prepare_native_prompt,correlated_final

UUID=re.compile(r'^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$')
MAX_BYTES=32768
MAX_PENDING=16

class SpoolConflict(ValueError):pass

class PrivateSpool:
 def __init__(self,state,directory,relay_id):
  if not UUID.fullmatch(relay_id):raise SpoolConflict('registered genuine peer UUID required')
  self.state=state;self.relay_id=relay_id;self.path=Path(directory);self.uid=os.getuid();self.stop=threading.Event();self.thread=None
  if state is not None:self.path.mkdir(mode=0o700,parents=False,exist_ok=True)
  self.dirfd=os.open(self.path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
  info=os.fstat(self.dirfd)
  if info.st_uid!=self.uid or stat.S_IMODE(info.st_mode)!=0o700:
   os.close(self.dirfd);raise SpoolConflict('spool must be owned by server UID with mode0700')
  self.closed=False;self.last_cursor=None
  if state is not None:self.write('identity.json',{'relay_id':relay_id,'target_chief_id':CHIEF_TARGET_ID,'uid':self.uid,'native_connection_verified':False})
  elif self.read('identity.json').get('relay_id')!=relay_id:
   os.close(self.dirfd);self.closed=True;raise SpoolConflict('peer registration mismatch')
 def _name(self,name):
  if not re.fullmatch(r'(?:event|identity|[a-f0-9-]{36}\.(?:command|response|used))\.json',name):raise SpoolConflict('invalid private spool filename')
  return name
 def read(self,name):
  fd=os.open(self._name(name),os.O_RDONLY|os.O_NOFOLLOW,dir_fd=self.dirfd)
  try:
   info=os.fstat(fd)
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=self.uid or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or info.st_size>MAX_BYTES:raise SpoolConflict('private file ownership/mode/type/size invalid')
   data=os.read(fd,MAX_BYTES+1)
   if len(data)>MAX_BYTES:raise SpoolConflict('private file exceeds limit')
   return json.loads(data)
  finally:os.close(fd)
 def write(self,name,data):
  name=self._name(name);encoded=json.dumps(data,sort_keys=True,separators=(',',':')).encode()
  if len(encoded)>MAX_BYTES:raise SpoolConflict('private output exceeds limit')
  temp='tmp-'+uuid.uuid4().hex
  fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.dirfd)
  try:
   os.write(fd,encoded);os.fsync(fd)
  finally:os.close(fd)
  try:os.replace(temp,name,src_dir_fd=self.dirfd,dst_dir_fd=self.dirfd);os.fsync(self.dirfd)
  finally:
   try:os.unlink(temp,dir_fd=self.dirfd)
   except FileNotFoundError:pass
 def snapshot(self):
  with self.state.lock,open_db(self.state.db_path) as conn:
   box=ChiefOutbox(conn)
   unresolved_filter="target_chief_id=? AND state IN ('claimed','submitting','ambiguous','delivered','acknowledged') AND NOT EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(receipt_evidence) THEN receipt_evidence ELSE '{}' END,'$.events') e WHERE json_extract(CASE WHEN e.type='object' THEN e.value ELSE '{}' END,'$.event')='assistant_reply')"
   count=conn.execute('SELECT count(*) FROM chief_outbox_requests WHERE '+unresolved_filter,(CHIEF_TARGET_ID,)).fetchone()[0]
   unresolved=[box.get(r['request_id']) for r in conn.execute('SELECT request_id FROM chief_outbox_requests WHERE '+unresolved_filter+' ORDER BY queued_at,request_id LIMIT 4',(CHIEF_TARGET_ID,))]
   if any(r['assistant_reply_recorded'] for r in unresolved):raise SpoolConflict('unresolved SQL/projection disagreement; reconcile')
   queued_count=conn.execute("SELECT count(*) FROM chief_outbox_requests WHERE target_chief_id=? AND state='queued'",(CHIEF_TARGET_ID,)).fetchone()[0]
   queued=[box.get(r['request_id']) for r in conn.execute("SELECT request_id FROM chief_outbox_requests WHERE target_chief_id=? AND state='queued' ORDER BY queued_at,request_id LIMIT 4",(CHIEF_TARGET_ID,))]
   # Bounded oldest-first page. Backlog is ordinary; any global unresolved row blocks prepare.
   return {'execution_target_id':CHIEF_TARGET_ID,'cursor':f'{self.state.chief_epoch}:{self.state.chief_revision}','relay_id':self.relay_id,'unresolved':unresolved,'unresolved_count':count,'requests':queued,'queued_count':queued_count,'truncated':False,'observed_at_ns':time.time_ns()}
 def prune_confirmed(self):
  """Only conclusively recorded exact permits; unresolved/legacy permits remain durable."""
  with self.state.lock,open_db(self.state.db_path) as conn:
   box=ChiefOutbox(conn)
   for name in sorted(n for n in os.listdir(self.dirfd) if n.endswith('.used.json')):
    permit=self.read(name)
    if not all(k in permit for k in ('request_id','payload_hash','target_chief_id','relay_id')):continue
    if permit['target_chief_id']!=CHIEF_TARGET_ID or permit['relay_id']!=self.relay_id:continue
    row=box.get(permit['request_id'])
    if not row['assistant_reply_recorded'] or row['state']!='acknowledged' or row['payload_hash']!=permit['payload_hash'] or row['claim_holder']!=self.relay_id or not row['native_turn_id'] or not row['response_id']:continue
    # Retire a stale positive response before its permit. DB keeps genuine final forever.
    response=name.replace('.used.json','.response.json')
    try:os.unlink(response,dir_fd=self.dirfd)
    except FileNotFoundError:pass
    os.fsync(self.dirfd);os.unlink(name,dir_fd=self.dirfd);os.fsync(self.dirfd)
 def publish(self):
  event=self.snapshot()
  if event['cursor']==self.last_cursor:return
  try:self.write('event.json',event)
  except SpoolConflict:
   self.write('event.json',{'execution_target_id':CHIEF_TARGET_ID,'relay_id':self.relay_id,'truncated':True,'error':'payload_size_requires_owner_reconciliation','unresolved':[],'requests':[]})
  self.last_cursor=event['cursor']
 def consume(self,name):
  """Peer consumes one durable send permit BEFORE native send; crash never retries."""
  result=self.read(name)
  if result.get('ok') and result.get('result',{}).get('send_allowed'):
   used=name.replace('.response.json','.used.json')
   try:fd=os.open(self._name(used),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.dirfd)
   except FileExistsError:
    return {'ok':True,'result':{'send_allowed':False,'action':'native_read_only_never_resend'}}
   try:
    row=result['result']['request'];permit={**verified_request(row),'relay_id':self.relay_id,'permit_consumed_before_native_send':True};os.write(fd,json.dumps(permit,sort_keys=True).encode());os.fsync(fd)
   finally:os.close(fd)
   os.fsync(self.dirfd)
  return result
 def consumed_permit(self,row):
  frozen=verified_request(row);matches=[]
  for name in os.listdir(self.dirfd):
   if not name.endswith('.used.json'):continue
   permit=self.read(name)
   if permit.get('request_id')!=frozen['request_id']:continue
   if any(permit.get(k)!=v for k,v in frozen.items()) or permit.get('relay_id')!=self.relay_id or permit.get('permit_consumed_before_native_send') is not True:raise SpoolConflict('consumed permit identity conflict; never resend')
   matches.append(name)
  if len(matches)!=1:raise SpoolConflict('one durable consumed permit required for recovery')
  return matches[0]
 def command(self,body):
  if body.get('relay_id')!=self.relay_id or body.get('target_chief_id')!=CHIEF_TARGET_ID:raise SpoolConflict('registered peer/target mismatch')
  action=body.get('action')
  with self.state.chief_events,open_db(self.state.db_path) as conn:
   if action in ('renew','release'):
    phase=body.get('phase','waiting')
    if phase not in ('waiting','coordinator_busy','awaiting_reply'):raise SpoolConflict('invalid reported worker phase')
    self.state.chief_worker_lease={'relay_id':self.relay_id,'deadline':time.monotonic()+5,'phase':phase} if action=='renew' else None
    return {'reported_presence':action,'verified_native_connection':False}
   box=ChiefOutbox(conn);row=box.get(body.get('request_id',''));verified_request(row)
   if body.get('payload_hash')!=row['payload_hash']:raise SpoolConflict('immutable hash mismatch')
   if action=='prepare':
    if len([n for n in os.listdir(self.dirfd) if n.endswith('.used.json')])>=32:raise SpoolConflict('bounded journal requires owner reconciliation before claim')
    # Global recovery barrier: even another row owned by this peer stops new input.
    snapshot=self.snapshot()
    if snapshot['truncated']:raise SpoolConflict('inventory truncated; reconcile first')
    blockers=[r for r in snapshot['unresolved'] if r['request_id']!=row['request_id']]
    if blockers or snapshot['unresolved_count']>len(snapshot['unresolved']):raise SpoolConflict('unresolved delivery precedes new request')
    if row['state']=='queued':row=box.claim(row['request_id'],{'relay_id':self.relay_id})
    if row['claim_holder']!=self.relay_id:raise SpoolConflict('foreign owner; never steal')
    if row['state']=='claimed':
     row=box.mark_submitting(row['request_id'],{'relay_id':self.relay_id});result={'request':row,'send_allowed':True,'prompt':prepare_native_prompt(row,self.relay_id)}
    else:result={'request':row,'send_allowed':False,'action':'native_read_only_never_resend'}
   elif action=='recover':
    if row['claim_holder']!=self.relay_id:raise SpoolConflict('foreign recovery holder')
    if row['assistant_reply_recorded']:return {'request':row,'send_allowed':False,'action':'already_recorded_no_send'}
    if row['state'] not in ('submitting','ambiguous','delivered','acknowledged'):raise SpoolConflict('recovery state invalid')
    self.consumed_permit(row)
    return {'request':row,'send_allowed':False,'action':'read_native_only_no_resend','prompt':prepare_native_prompt({**row,'state':'submitting'},self.relay_id)}
   elif action=='record':
    if body.get('recovery') is True and not row['assistant_reply_recorded']:self.consumed_permit(row)
    snapshot=body.get('native_snapshot',{})
    turns=snapshot.get('turns',[])
    if len(turns)!=1 or len(turns[0].get('items',[]))>2:raise SpoolConflict('only exact correlated user/final projection allowed; no private transcript')
    if row['assistant_reply_recorded']:
     final=correlated_final({**row,'state':'acknowledged'},self.relay_id,snapshot)
     if not final or final['native_turn_id']!=row['native_turn_id'] or final['response_id']!=row['response_id'] or final['assistant_text']!=row['assistant_reply_text']:raise SpoolConflict('recorded receipt conflict')
     return {'request':row,'already_recorded':True}
    final=correlated_final(row,self.relay_id,snapshot)
    if final is None:raise SpoolConflict('actual completed native final absent')
    if row['state'] in ('submitting','ambiguous'):row=box.mark_delivered(row['request_id'],final)
    if row['state']=='delivered':row=box.mark_acknowledged(row['request_id'],final)
    row=box.record_reply(row['request_id'],final);result={'request':row,'recorded':True}
   else:raise SpoolConflict('only prepare/recover/record/renew/release permitted')
   self.state.chief_revision+=1;self.state.chief_events.notify_all();return result
 def step(self):
  self.prune_confirmed()
  names=sorted(n for n in os.listdir(self.dirfd) if n.endswith('.command.json'))
  if len(names)>MAX_PENDING:raise SpoolConflict('pending command limit exceeded')
  for name in names:
   self._name(name);response=name.replace('.command.json','.response.json')
   try:
    self.read(response) # Durable duplicate command: return prior response, no mutation.
   except FileNotFoundError:
    try:result={'ok':True,'result':self.command(self.read(name))}
    except Exception as exc:result={'ok':False,'error':type(exc).__name__,'message':str(exc)[:200]}
    self.write(response,result)
   os.unlink(name,dir_fd=self.dirfd)
  responses=sorted(n for n in os.listdir(self.dirfd) if n.endswith('.response.json'))
  # Peer removes acknowledged responses; cap untouched responses, never silently evict.
  if len(responses)>32 or len([n for n in os.listdir(self.dirfd) if n.endswith('.used.json')])>32:raise SpoolConflict('bounded journal requires owner reconciliation')
  self.publish()
 def start(self):
  if self.thread:raise SpoolConflict('spool already running')
  def loop():
   while not self.stop.is_set():
    try:self.step()
    except Exception:
     with self.state.lock:self.state.chief_worker_lease=None;self.state.chief_worker_error='spool_processing_failed_closed'
     self.stop.set() # fail closed; no unbounded retry/no optimistic liveness
    self.stop.wait(.05)
  self.thread=threading.Thread(target=loop,name='chief-private-spool',daemon=True);self.thread.start();return self
 def close(self):
  if self.closed:return
  self.stop.set()
  if self.thread:self.thread.join(timeout=1)
  if self.state is not None:
   with self.state.lock:
    lease=self.state.chief_worker_lease
    if lease and lease['relay_id']==self.relay_id:self.state.chief_worker_lease=None
  os.close(self.dirfd);self.closed=True
