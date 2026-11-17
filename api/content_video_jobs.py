"""Exact local-video approval -> existing publication fences. No provider access."""
import hashlib,json,math,os,time,uuid
from pathlib import Path
from api import content_poc as core
from api.content_video import VideoIntake
from api.content_publication import Publication
from api.content_publish_jobs import Jobs as PublicationJobs
VIDEO_MANUAL='video_owner_reported_publication'

class Source:
 def __init__(self,store):self.store=store;self.intake=VideoIntake(store)
 def current(self,selection):
  core.exact(selection,'upload_id approval_id');uuid.UUID(selection['upload_id']);uuid.UUID(selection['approval_id'])
  with self.store.db() as db:value=self.intake.load(db,selection['upload_id'])
  if value['state']!='accepted_local' or not value['approvals'] or value['approvals'][-1]['approval_id']!=selection['approval_id']:raise core.Conflict('Current accepted video/text pair required')
  approved=value['approvals'][-1];p=approved['package']
  if (approved['scope']!='local_video_and_text_only' or core.digest(p)!=approved['review_hash'] or p['binding_id']!=self.intake.binding or p['asset_sha256']!=value['sha256']):raise core.Conflict('Local video approval changed')
  Publication.validate_target(p['target'])
  path=self.intake.asset(value)
  plan={'media_kind':'video','record_id':value['id'].replace('-',''),'record_version':p['version'],'asset_sha256':value['sha256'],'asset_bytes':value['expected_bytes'],'mime':value['mime'],'headline':p['title'],'copy':p['body'],'selection':{'job_id':value['id'],**p['target'],'timing':'now','when':None,'timezone':'America/Chicago'}}
  item={'profile_binding':self.intake.binding,'plan':plan,'video_selection':dict(selection),'local_review_hash':approved['review_hash'],'headline_sha256':hashlib.sha256(p['title'].encode()).hexdigest(),'copy_sha256':hashlib.sha256(p['body'].encode()).hexdigest()}
  item['publication_identity']=core.digest({'profile_binding':item['profile_binding'],'asset_sha256':plan['asset_sha256'],'headline':plan['headline'],'copy':plan['copy'],'target':p['target']})
  return item|{'package_sha256':core.digest(item)},path
 def reported(self,item):
  with self.store.db() as db:
   for (raw,) in db.execute('select payload from jobs'):
    value=json.loads(raw)
    if value.get('kind')==VIDEO_MANUAL and value.get('publication_identity')==item['publication_identity'] and value.get('profile_binding')==item['profile_binding']:return value
  return None
 def report(self,selection,operation,confirmed):
  if confirmed is not True:raise core.Conflict('Explicit owner report required')
  if str(uuid.UUID(operation))!=operation:raise ValueError('Canonical report identity required')
  item,_=self.current(selection);value={'id':operation,'kind':VIDEO_MANUAL,'package_sha256':item['package_sha256'],'publication_identity':item['publication_identity'],'profile_binding':item['profile_binding'],'selection':selection,'state':'owner_reported','external_verified':False,'automation_success':False}
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');old=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
   if old:
    if json.loads(old[0])!=value:raise core.Conflict('Manual report identity belongs to another record')
   else:db.execute('insert into jobs values(?,?,NULL)',(operation,core.canonical(value).decode()))
  return value
 def consumer(self,item):
  current,path=self.current(item['video_selection'])
  if current!=item:raise core.Conflict('Video package changed')
  digest=hashlib.sha256()
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(fd,'rb') as f:
   for chunk in iter(lambda:f.read(1024*1024),b''):digest.update(chunk)
  if digest.hexdigest()!=item['plan']['asset_sha256']:raise core.Conflict('Video source bytes changed')
  ext={'video/mp4':'.mp4','video/quicktime':'.mov','video/webm':'.webm'}[item['plan']['mime']];target=path.with_name('approved-'+digest.hexdigest()[:12]+ext)
  if target.exists():
   if target.is_symlink() or not os.path.samestat(path.stat(),target.stat()):raise core.Conflict('Consumer video alias changed; no overwrite')
  else:os.link(path,target,follow_symlinks=False)
  return target

class Jobs(PublicationJobs):
 def __init__(self,source,authorize,clock=time.time):
  self.source=source
  super().__init__(source.store,None,authorize,lambda plan:self.source.reported(self.source.current({'upload_id':plan['selection']['job_id'],'approval_id':self._approval_for_plan(plan)})[0]),clock)
 def _approval_for_plan(self,plan):
  with self.store.db() as db:value=self.source.intake.load(db,plan['selection']['job_id'])
  return value['approvals'][-1]['approval_id']
 def _current(self,item):
  current,_=self.source.current(item['video_selection'])
  if current!=item:raise core.Conflict('Accepted video/text package changed')
 def _approval(self,attempt,item):
  value=super()._approval(attempt,item)
  if not math.isfinite(value['expires_at']):raise core.Unavailable('Finite external video approval expiry required')
  return value
 def prepare(self,attempt,item):
  self._current(item);self._approval(attempt,item)
  with self.store.db() as db:
   for (raw,) in db.execute('select payload from jobs'):
    old=json.loads(raw);old_item=old.get('package',{})
    if old.get('id')!=attempt and old_item.get('plan',{}).get('media_kind')=='video' and old_item.get('publication_identity')==item['publication_identity']:raise core.Conflict('Same video/text content has a retained attempt; no retry across approval revisions')
  return super().prepare(attempt,item)
 def progress(self,execution,phase):
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self._get(db,execution['id'])
   if value.get('execution_id')!=execution['execution_id']:raise core.Conflict('Stale video execution')
   value.update(video_phase=phase,video_phase_at=self.clock());self._save(db,value)
 def claim_upload(self,execution):
  self.validate_execution(execution)
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self._get(db,execution['id'])
   if value['state']!='submit_intent' or value.get('upload_fenced_at') is not None or value.get('execution_id')!=execution['execution_id']:return False
   value['upload_fenced_at']=self.clock();self._save(db,value);return True
 def bind_video(self,execution,resource,evidence):
  self.validate_execution(execution)
  if not isinstance(resource,str) or len(resource)!=64 or not evidence:raise core.Conflict('Observed processed video identity required')
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self._get(db,execution['id'])
   if not value.get('upload_fenced_at'):raise core.Conflict('No upload was fenced')
   value['video_receipt']={'resource_sha256':resource,'source_sha256':execution['package']['plan']['asset_sha256'],'processing_ready':True,'evidence_reference':evidence};self._save(db,value)
 def claim_post(self,execution):
  if self._approval(execution['id'],execution['package']).get('purpose')!='external_video_publication':raise core.Unavailable('Preview authority can never authorize Post')
  return super().claim_post(execution)
 def claim_preview_post(self,attempt):
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=self._get(db,attempt)
   if value['state']!='video_preview_ready' or value.get('post_dispatch_id') or value.get('post_fenced_at'):return None
   self._current(value['package']);grant=self._approval(attempt,value['package'])
   if grant.get('purpose')!='external_video_publication':raise core.Unavailable('Fresh exact public video approval required')
   if self.source.reported(value['package']):raise core.Conflict('Owner reports this content manually published')
   value.update(state='submit_intent',approval=grant,execution_id=str(uuid.uuid4()),post_dispatch_id=str(uuid.uuid4()),video_phase='public_delivery_fenced');self._save(db,value);return value
 def record_result(self,attempt,result):
  value=self.read(attempt);receipt=value.get('video_receipt',{});observed=result.get('observation',{})
  if result.get('state')=='video_preview_ready':
   if (value.get('post_fenced_at') or result.get('post_clicked') is not False or not receipt.get('processing_ready') or receipt.get('resource_sha256')!=observed.get('video_resource_sha256')):raise core.Conflict('Unverified video draft cannot be marked ready')
   if result.get('attempt_id')!=attempt or result.get('execution_id')!=value.get('execution_id') or result.get('package_sha256')!=value['package']['package_sha256']:raise core.Conflict('Uncorrelated video preview receipt')
   with self.store.db() as db,db:
    current=self._get(db,attempt)
    if current['state']!='submit_intent':return current
    current.update(state='video_preview_ready',external_verified=False,external_write=False,remote_draft_possible=True,preview_observation=observed);self._save(db,current);return current
  if result.get('state')=='published' and (not receipt.get('processing_ready') or receipt.get('resource_sha256')!=observed.get('video_resource_sha256') or receipt.get('source_sha256')!=value['package']['plan']['asset_sha256']):result=dict(result,state='unknown')
  saved=super().record_result(attempt,result)
  if saved['state']=='published':
   own_click=bool(saved.get('post_fenced_at') and any(event.get('result',{}).get('post_clicked') is True for event in saved.get('events',[])))
   with self.store.db() as db,db:
    saved=self._get(db,attempt);saved.update(automation_submission_verified=own_click,publication_origin='automation_observed' if own_click else 'observed_origin_uncertain');self._save(db,saved)
  return saved
