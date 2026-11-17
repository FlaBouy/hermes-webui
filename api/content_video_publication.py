"""Durable, exact-video UI dispatch to the existing dedicated actor. Staged only."""
from dataclasses import fields
import hashlib,json,math,os,threading,time,uuid
from pathlib import Path
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_execution import private_json
from api.content_publish_session import locations,request,execution_request,browser_use_gate,public_resume_package
from api.content_publish_jobs import run_job
from api.content_publish_browser import Contract
from api.content_video_browser import VideoContract,VideoAdapter
from api.content_video_jobs import Source,Jobs

ACTIONS={'one_exact_video_preview':{'open_composer','upload_video','fill'},'one_exact_video_publication':{'open_composer','upload_video','fill','post_once'}}

def contract_for(runtime,mode=None):
 value=private_json(Path(runtime)/'video-selector-contract.json')
 if not value or not value.get('evidence_reference') or not isinstance(value.get('contract'),dict):raise core.Unavailable('Real native-video controls have not been qualified')
 raw=value['contract'];base=raw.get('base');reference=raw.get('qualification_reference')
 if not isinstance(reference,str) or not reference or reference.startswith('LOCAL_') or not isinstance(base,dict) or not base.get('account_profile') or base.get('qualification_reference','').startswith('LOCAL_'):raise core.Unavailable('Fixture selectors or an unverified current-account control cannot authorize live video')
 if set(raw)-{f.name for f in fields(VideoContract)} or set(base)-{f.name for f in fields(Contract)}:raise core.Conflict('Video selector contract changed shape')
 digest=core.digest(raw)
 if value.get('sha256')!=digest or mode and mode.get('selector_contract_sha256')!=digest:raise core.Conflict('Qualified native-video contract changed')
 return VideoContract(**dict(raw,base=Contract(**base))),digest,value

def permission(runtime,item,binding,clock=time.time):
 value=private_json(Path(runtime)/'video-live-permission.json')
 if not value or value.get('enabled') is not True:raise core.Unavailable('Exact external-video permission is not active; local acceptance is separate')
 scope=value.get('scope');expires=value.get('expires_at')
 if (scope not in ACTIONS or set(value.get('allowed_actions',[]))!=ACTIONS[scope] or not value.get('source_reference')
     or value.get('package_sha256')!=item['package_sha256'] or value.get('publication_identity')!=item['publication_identity']
     or value.get('profile_binding')!=item['profile_binding'] or value.get('target')!=Publication.TARGET
     or not isinstance(value.get('session_binding'),str) or not value['session_binding']
     or type(expires) not in (int,float) or not math.isfinite(expires) or expires<=clock()):raise core.Unavailable('Fresh exact video/text/account/destination approval required')
 browser_use_gate()
 if scope=='one_exact_video_publication' and public_resume_package()!=item['package_sha256']:raise core.Unavailable('Draft-only browser permission cannot authorize video Post')
 personal=private_json(Path(runtime)/'personal-signin.json')
 if not personal or personal.get('scope')!='owner_personal_signin' or personal.get('profile')!=str(locations()[1]) or not personal.get('source_reference'):raise core.Unavailable('Retained owner sign-in confirmation unavailable')
 contract_for(runtime,value)
 if binding is not None and value['session_binding']!=binding:raise core.Conflict('Video belongs to another dedicated session')
 return value

def view(value):
 observed=[event.get('result',{}).get('observation',{}) for event in value.get('events',[])]
 url=observed[-1].get('post_url') if value['state']=='published' and observed else None
 return {'attempt_id':value['id'],'state':value['state'],'media_kind':'video','selection':value['package']['video_selection'],'package_sha256':value['package']['package_sha256'],'publication_identity':value['package']['publication_identity'],'asset_sha256':value['package']['plan']['asset_sha256'],'phase':value.get('video_phase'),'retained_phase':value.get('retained_phase'),'submission_fenced':value.get('post_fenced_at') is not None,'external_verified':value.get('external_verified',False),'automation_submission_verified':value.get('automation_submission_verified',False),'post_url':url,'can_retry':False,'remote_draft_possible':value.get('remote_draft_possible',False)}

class VideoAPI:
 def __init__(self,store,session=request,transport=execution_request,runtime=None,policy=None,contract_loader=contract_for,clock=time.time,dispatch_runner=None):
  self.store=store;self.source=Source(store);self.runtime=Path(runtime) if runtime else locations()[0];self.session=session;self.transport=transport;self.clock=clock;self.policy=policy or (lambda item,binding=None:permission(self.runtime,item,binding,clock));self.contract_loader=contract_loader;self.dispatch_runner=dispatch_runner or self._thread
  self.pending={};self.jobs=Jobs(self.source,self.grant,clock)
 def grant(self,attempt,digest):
  value=self.pending.get(attempt)
  if value is None:
   with self.store.db() as db:value=Jobs._get(db,attempt)
  item=value['package'];binding=value['approval']['session_binding'];mode=self.policy(item,binding)
  if item['package_sha256']!=digest or self.source.reported(item):return None
  return {'source_reference':mode['source_reference'],'expires_at':mode['expires_at'],'session_binding':binding,'package_sha256':digest,'purpose':'external_video_publication' if mode['scope']=='one_exact_video_publication' else 'video_preview'}
 def current(self,selection):return self.source.current(selection)[0]
 def raw(self,attempt):
  value=self.jobs.read(attempt)
  if value['profile_binding']!=self.source.intake.binding or value['package']['plan'].get('media_kind')!='video':raise core.Conflict('Video attempt belongs to another workflow/profile')
  return value
 def capabilities(self,selection):
  item=self.current(selection)
  try:
   if self.source.reported(item):raise core.Conflict('Owner reports this exact video/text manually published; duplicate publication is blocked')
   mode=self.policy(item,None);self.contract_loader(self.runtime,mode)
   status=self.session('status')['result']
   if status.get('video_protocol_version')!=1 or status.get('session_binding')!=mode['session_binding'] or status.get('profile')!=str(locations()[1]):raise core.Unavailable('Dedicated actor needs a controlled video-capable upgrade and read-only qualification')
   return {'available':True,'can_prepare':True,'can_post':mode['scope']=='one_exact_video_publication','selection':selection,'package_sha256':item['package_sha256'],'provider_max_bytes':None,'provider_formats':None}
  except (core.Unavailable,core.Conflict,RuntimeError,KeyError,ValueError,TypeError,OSError) as error:return {'available':False,'can_prepare':False,'can_post':False,'selection':selection,'package_sha256':item['package_sha256'],'reason':str(error)[:240],'provider_max_bytes':None,'provider_formats':None}
 def _thread(self,command,attempt,dispatch):
  def run():
   try:
    result=self.transport(command,attempt,dispatch,timeout=2100)['result'];expected=self.raw(attempt)
    if result.get('operation_id')!=attempt or result.get('dispatch_id')!=dispatch or result.get('package_sha256')!=expected['package']['package_sha256']:raise core.Conflict('Uncorrelated video actor reply')
   except Exception:self.jobs.record_transport_loss(attempt)
  threading.Thread(target=run,daemon=True,name='exact-video-'+attempt[:8]).start()
 def begin(self,operation,values,preview=False):
  core.exact(values,'selection package_sha256 confirmed execution_protocol')
  if str(uuid.UUID(operation))!=operation or values['confirmed'] is not True or type(values['execution_protocol']) is not int or values['execution_protocol']!=1:raise core.Conflict('Explicit current video protocol/package confirmation required')
  item=self.current(values['selection'])
  if item['package_sha256']!=values['package_sha256']:raise core.Conflict('Accepted video/text changed')
  mode=self.policy(item,None)
  if not preview and mode['scope']!='one_exact_video_publication':raise core.Unavailable('Video preview approval cannot authorize public publication')
  self.contract_loader(self.runtime,mode)
  if self.source.reported(item):raise core.Conflict('Owner reports this exact video/text manually published; no duplicate')
  with self.store.db() as db:exists=db.execute('select 1 from jobs where id=?',(operation,)).fetchone()
  if exists:
   old=self.raw(operation)
   if old['package']!=item:raise core.Conflict('Publication operation belongs to another exact video package')
   return view(old)
  status=self.session('status')['result']
  if status.get('video_protocol_version')!=1 or status.get('session_binding')!=mode['session_binding'] or status.get('profile')!=str(locations()[1]):raise core.Unavailable('Qualified dedicated video actor unavailable')
  self.pending[operation]={'package':item,'approval':{'session_binding':status['session_binding']}}
  try:
   value=self.jobs.prepare(operation,item)
   with self.store.db() as db,db:
    saved=Jobs._get(db,operation);saved.update(video_execution_mode='preview' if preview else 'public',selector_contract_sha256=mode['selector_contract_sha256']);Jobs._save(db,saved)
  finally:self.pending.pop(operation,None)
  dispatch=self.jobs.claim_dispatch(operation)
  if dispatch is not None:
   try:self.dispatch_runner('video_execute',operation,dispatch['dispatch_id'])
   except Exception:self.jobs.record_transport_loss(operation)
  return view(self.raw(operation))
 def post_preview(self,operation,values):
  core.exact(values,'attempt_id package_sha256 confirmed')
  if values['confirmed'] is not True:raise core.Conflict('Approve public Post of this exact video/text')
  value=self.raw(values['attempt_id']);item=value['package']
  if values['package_sha256']!=item['package_sha256']:raise core.Conflict('Video package changed')
  mode=self.policy(item,value['approval']['session_binding'])
  if mode['scope']!='one_exact_video_publication':raise core.Unavailable('Fresh exact public-video permission required')
  execution=self.jobs.claim_preview_post(value['id'])
  if execution is not None:
   try:self.dispatch_runner('video_post_prepared',value['id'],execution['post_dispatch_id'])
   except Exception:self.jobs.record_transport_loss(value['id'])
  return view(self.raw(value['id']))
 def stop(self,attempt):
  self.raw(attempt)
  with self.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=Jobs._get(db,attempt)
   if value.get('post_fenced_at') or value['state'] in {'published','owner_reported'}:return view(self.jobs.read(attempt))
   value.update(state='blocked_before_post',reason='Owner stopped before Post; retained draft preserved',external_verified=False);Jobs._save(db,value)
  return view(value)
 def reconcile(self,attempt):
  value=self.raw(attempt)
  if value['state']=='unknown':self.transport('video_reconcile',attempt,value.get('post_dispatch_id') or value.get('dispatch_id'),timeout=30)
  return view(self.raw(attempt))
 def dispatch(self,name,values,operation):
  if name=='publication_capabilities':core.exact(values,'selection');return self.capabilities(values['selection'])
  if name=='publish_preview':return self.begin(operation,values,preview=True)
  if name=='publish':return self.begin(operation,values)
  if name=='publish_prepared':return self.post_preview(operation,values)
  if name in {'publication_status','publication_stop','publication_reconcile'}:
   core.exact(values,'attempt_id');return view(self.raw(values['attempt_id'])) if name=='publication_status' else self.stop(values['attempt_id']) if name=='publication_stop' else self.reconcile(values['attempt_id'])
  if name=='manual_report':core.exact(values,'selection confirmed');return self.source.report(values['selection'],operation,values['confirmed'])
  raise ValueError('Unknown video publication action')

def actor_handle(page,ready,runtime,workflow_factory,command,operation,dispatch):
 workflow=workflow_factory();api=VideoAPI(workflow.store,runtime=runtime);value=api.raw(operation);binding=ready['session_binding'];item=value['package']
 if value['approval'].get('session_binding')!=binding:raise core.Conflict('Video job belongs to another dedicated actor')
 expected=value.get('post_dispatch_id') if command=='video_post_prepared' else (value.get('post_dispatch_id') or value.get('dispatch_id')) if command=='video_reconcile' else value.get('dispatch_id')
 if expected!=dispatch:raise core.Conflict('Video dispatch correlation changed')
 mode=None if command=='video_reconcile' else api.policy(item,binding)
 contract,digest,_=contract_for(runtime,mode)
 if digest!=value.get('selector_contract_sha256'):raise core.Conflict('Video contract changed since dispatch')
 def authorize(execution,phase):
  if phase in {'read_only','reconcile_readonly'}:return True
  current=api.policy(item,binding)
  return current['scope']=='one_exact_video_publication' if phase=='post' else True
 driver=VideoAdapter(page,contract,api.jobs,api.source,authorize,workflow.root/'video-publication-evidence'/operation,binding)
 if command=='video_reconcile':
  result=driver.reconcile(value);api.jobs.record_result(operation,dict(result,attempt_id=operation,execution_id=value.get('execution_id'),package_sha256=item['package_sha256']))
 elif command=='video_post_prepared':
  if value['state']=='submit_intent':
   result=driver.post_prepared(value);api.jobs.record_result(operation,dict(result,attempt_id=operation,execution_id=value['execution_id'],package_sha256=item['package_sha256']))
 elif command=='video_execute':
  if value['video_execution_mode']=='preview':
   class PreviewDriver:
    readonly_check=driver.readonly_check
    def submit(self,execution):return driver.submit(execution,allow_post=False)
   run_job(api.jobs,operation,PreviewDriver())
  else:run_job(api.jobs,operation,driver)
 else:raise ValueError('Unsupported video actor command')
 saved=api.raw(operation);return {'operation_id':operation,'dispatch_id':dispatch,'package_sha256':item['package_sha256'],'state':saved['state']}
