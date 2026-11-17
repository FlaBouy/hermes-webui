"""Durable no-resend product journal + existing owner-authenticated API adapter."""
import json,os,re,stat,time,uuid
from pathlib import Path
from biggy_workspace.native_bridge import verified_request,correlated_final
from biggy_workspace.chief_outbox import CHIEF_TARGET_ID

class RemoteSpool:
 def __init__(self,directory,request):
  self.path=Path(directory);self.request=request;self.path.mkdir(mode=0o700,parents=True,exist_ok=True)
  info=self.path.lstat()
  if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:raise RuntimeError('private product journal ownership invalid')
  self.fd=os.open(self.path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 def filename(self,row):return verified_request(row)['request_id']+'.json'
 def read(self,row):
  fd=os.open(self.filename(row),os.O_RDONLY|os.O_NOFOLLOW,dir_fd=self.fd)
  try:
   info=os.fstat(fd)
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or info.st_size>32768:raise RuntimeError('private product receipt invalid')
   return json.loads(os.read(fd,32769))
  finally:os.close(fd)
 def save(self,row,obj):
  payload=json.dumps(obj).encode()
  if len(payload)>32768:raise RuntimeError('product receipt too large')
  name='tmp-'+uuid.uuid4().hex;fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
  try:os.write(fd,payload);os.fsync(fd)
  finally:os.close(fd)
  os.replace(name,self.filename(row),src_dir_fd=self.fd,dst_dir_fd=self.fd);os.fsync(self.fd)
 def snapshot(self):
  event=self.request('GET','/api/v1/chief-outbox/events?wait_ms=1000')
  if event.get('execution_target_id')!=CHIEF_TARGET_ID or event.get('truncated'):raise RuntimeError('remote identity/backlog requires reconciliation')
  return event
 def command(self,body):
  action=body['action'];row=self.request('GET','/api/v1/chief-outbox/'+body['request_id'])['request'];frozen=verified_request(row)
  if any(body.get(k)!=v for k,v in frozen.items()) or body.get('relay_id')!=CHIEF_TARGET_ID:raise RuntimeError('frozen remote command mismatch')
  if action=='prepare':
   # Durable intent BEFORE remote preparation. A lost HTTP result is never permission to resend.
   try:self.read(row)
   except FileNotFoundError:pass
   else:raise RuntimeError('existing product intent; reconcile without resend')
   self.save(row,{'frozen':frozen,'relay_id':CHIEF_TARGET_ID,'send_attempt_reserved':True})
   return self.request('POST','/api/v1/chief-outbox/bridge/product',body)
  proof=self.read(row)
  if proof.get('frozen')!=frozen or proof.get('relay_id')!=CHIEF_TARGET_ID or proof.get('send_attempt_reserved') is not True:raise RuntimeError('durable product intent mismatch')
  if row['claim_holder']!=CHIEF_TARGET_ID:raise RuntimeError('foreign product holder')
  if action=='recover':return {'request':row,'send_allowed':False}
  if action!='record':raise RuntimeError('unsupported journal command')
  if row['assistant_reply_recorded']:return {'request':row,'already_recorded':True}
  snapshot=body['native_snapshot'];final=correlated_final(row,CHIEF_TARGET_ID,snapshot)
  if not final:raise RuntimeError('exact actual terminal required')
  prior=proof.get('terminal')
  if prior:
   existing=correlated_final(row,CHIEF_TARGET_ID,prior)
   if not existing or (existing['native_turn_id'],existing['assistant_text'])!=(final['native_turn_id'],final['assistant_text']):raise RuntimeError('native terminal conflict; no resend')
   # Actual stream/read item IDs may normalize differently; retain actual durable stream identity.
   snapshot=prior
  else:
   proof['terminal']=snapshot;self.save(row,proof)
  return self.request('POST','/api/v1/chief-outbox/bridge/product',{**body,'native_snapshot':snapshot})
 def write(self,name,obj):
  self.prepared=obj
 def consume(self,name):
  # Preparation is reserved durably before its API call. Exactly one loop reaches here.
  return self.prepared
 def prune_confirmed(self):
  for name in os.listdir(self.fd):
   if not re.fullmatch(r'cobx_[a-f0-9]{16,64}\.json',name):continue
   row=self.request('GET','/api/v1/chief-outbox/'+name[:-5])['request'];proof=self.read(row)
   if row['assistant_reply_recorded'] and row['claim_holder']==CHIEF_TARGET_ID and proof.get('frozen')==verified_request(row):
    os.unlink(name,dir_fd=self.fd);os.fsync(self.fd)
 def close(self):os.close(self.fd)
