"""Complete exact-package draft preparation; no public submission capability."""
import hashlib,json,math,os,time,uuid
from pathlib import Path
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_jobs import package
from api.content_publish_execution import private_json
from api.content_publish_draft import Draft,DraftSurface
from api.content_publish_attachment import Attachment,create as attachment_create
KIND='publisher_draft_session'

def policy(runtime,item,binding,clock=time.time):
 root=Path(runtime);value=private_json(root/'draft-session-approval.json');hold=private_json(root/'owner-browser-hold.json')
 if (not value or value.get('scope')!='exact_draft_image_text_category_no_post'
     or value.get('package_sha256')!=item['package_sha256'] or value.get('session_binding')!=binding
     or value.get('target')!=Publication.TARGET or not value.get('source_reference')
     or type(value.get('expires_at')) not in (int,float) or not math.isfinite(value['expires_at']) or value['expires_at']<=clock()
     or value.get('allowed_actions')!=['open_composer','upload_if_missing_once','select_category','fill_title','fill_body','show_completed_draft']
     or hold and value.get('supersedes_hold_reference')!=hold.get('source_reference')):
  raise core.Unavailable('Fresh exact draft-session approval required; browser use is paused')
 return value

def write_private(path,value):
 path=Path(path);temp=path.with_name(path.name+'.draft-flow-tmp')
 if temp.exists() or path.is_symlink():raise core.Conflict('Concurrent draft authority update')
 temp.write_text(json.dumps(value,indent=2));temp.chmod(0o600);os.replace(temp,path)

class Flow:
 def __init__(self,workflow,page,ready,runtime,qualify,open_composer,window,observer_factory=None,sleeper=None,clock=time.time):
  self.w=workflow;self.page=page;self.ready=ready;self.runtime=Path(runtime);self.qualify=qualify;self.open=open_composer;self.window=window;self.clock=clock
  self.observer_factory=observer_factory or (lambda:Attachment(workflow,page,ready,runtime))
  self.sleeper=sleeper or (lambda:page.wait_for_timeout(200))
 def current(self,selection):
  review=Publication(self.w).review(selection);raw,_=self.w.store.artifact(selection['job_id']);return package(review,raw,self.w.content.binding_id),raw
 def create(self,operation,selection,review_hash,dispatch):
  if str(uuid.UUID(operation))!=operation or str(uuid.UUID(dispatch))!=dispatch:raise ValueError('Canonical draft identities required')
  item,_=self.current(selection)
  if item['review_hash']!=review_hash:raise core.Conflict('Accepted draft package changed')
  grant=policy(self.runtime,item,self.ready['session_binding'],self.clock)
  value={'id':operation,'dispatch_id':dispatch,'kind':KIND,'package':item,'session_binding':self.ready['session_binding'],'state':'prepared','phase':'prepared','source_reference':grant['source_reference'],'created_at':self.clock(),'post_clicks':0}
  with self.w.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');row=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
   if row:
    old=json.loads(row[0])
    if old.get('kind')!=KIND or old.get('package')!=item:raise core.Conflict('Draft request belongs to another package')
    return old
   for (payload,) in db.execute('select payload from jobs'):
    old=json.loads(payload)
    if old.get('kind')==KIND and old.get('package')==item and old.get('state') in {'running','unknown','draft_ready'}:raise core.Conflict('Existing draft session needs read-only reconciliation')
   db.execute('insert into jobs values(?,?,NULL)',(operation,core.canonical(value).decode()))
  return value
 def load(self,operation,dispatch):
  with self.w.store.db() as db:row=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
  if not row:raise core.Conflict('Draft session not found')
  value=json.loads(row[0]);item,raw=self.current(value['package']['plan']['selection'])
  if value.get('kind')!=KIND or value.get('dispatch_id')!=dispatch or value.get('session_binding')!=self.ready['session_binding'] or value['package']!=item:raise core.Conflict('Draft package/dispatch/session changed')
  grant=policy(self.runtime,item,self.ready['session_binding'],self.clock);return value,raw,grant
 def save(self,value,phase=None):
  if phase:value['phase']=phase
  with self.w.store.db() as db,db:db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),value['id']))
 def run(self,operation,dispatch,readonly=False):
  value,raw,grant=self.load(operation,dispatch)
  observer=self.observer_factory()
  surface=DraftSurface(self.page,observer.root,lambda:self.draft_scope(value,observer),self.runtime/'draft-flow-evidence'/operation,avatar_witness=self.ready.get('account_witness_sha256'))
  if (not readonly and value['state']=='unknown' and value.get('phase')=='attachment_upload'
      and not value.get('text_operation') and grant.get('continue_text_from_operation_id')==operation):
   # Explicit recovery after read-only attachment reconciliation. This path has
   # no upload call and cannot reissue an uncertain attachment operation.
   view=surface.inspect(raw)
   if not view['preview_verified'] or not view['category_verified'] or view.get('body_has_media') or view['title'] not in ('',value['package']['plan']['headline']) or view['body'] not in ('',value['package']['plan']['copy']):raise core.Conflict('Verified existing image/category and unchanged text required')
   return self.prepare_text(value,grant,observer,raw)
  if readonly or value['state']!='prepared':
   # No launch, open, upload, fill or restore during reconciliation.
   try:
    view=surface.inspect(raw);value['readback']=view;plan=value['package']['plan']
    if view['title']==plan['headline'] and view['body']==plan['copy'] and view['category_verified'] and view['preview_verified'] and not view.get('body_has_media'):value.update(state='draft_ready',readback=view)
    elif value['state'] in {'running','draft_ready'}:value.update(state='unknown',reason='Actual draft changed or no longer verifies; preserve it without replay')
   except Exception:value['state']='unknown'
   self.save(value);return value
  with self.w.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');old=json.loads(db.execute('select payload from jobs where id=?',(operation,)).fetchone()[0])
   if old['state']!='prepared':return old
   value.update(state='running');db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),operation))
  try:
   self.window('minimize');self.save(value,'qualifying')
   if self.page.locator('input[placeholder="Title"]').count()==0:
    proof=self.qualify()
    if not all(proof.get(k) is True for k in ['account_verified','group_verified','category_verified']):raise core.Conflict('Exact account/destination qualification failed')
    self.load(operation,dispatch);self.open()
   observer.scope();view=surface.inspect(raw);plan=value['package']['plan']
   if view.get('body_has_media') or view['body']=='' and not view.get('body_structurally_empty'):raise core.Conflict('Unexpected editor structure/media preserved')
   if view['title'] not in ('',plan['headline']) or view['body'] not in ('',plan['copy']):raise core.Conflict('Unexpected owner draft preserved')
   if not view['preview_verified']:
    # Any existing unmatched attachment is preserved, never replaced.
    root=observer.root();backgrounds=[e for e in root.locator('div').all() if e.is_visible() and e.evaluate("e=>getComputedStyle(e).backgroundImage!=='none'")]
    if view.get('unmatched_attachments') or backgrounds or root.locator('input#file-upload-input-post').evaluate('e=>e.files.length')>0:raise core.Conflict('Unexpected or uncertain existing attachment preserved')
    child=str(uuid.uuid5(uuid.UUID(operation),'attachment'));child_dispatch=str(uuid.uuid5(uuid.UUID(operation),'attachment-dispatch'))
    authority={'scope':'exact_attachment_category_preview_no_text_post','source_reference':grant['source_reference'],'session_binding':self.ready['session_binding'],'graphic_sha256':plan['graphic_sha256'],'record_id':plan['record_id'],'record_version':plan['record_version'],'package_sha256':value['package']['package_sha256'],'target':Publication.TARGET,'expires_at':grant['expires_at'],'observed_category_option_selector':grant['observed_category_option_selector']}
    write_private(self.runtime/'attachment-qualification-approval.json',authority)
    if grant.get('restore_from_operation_id'):
     write_private(self.runtime/'draft-restoration-approval.json',{'scope':'recreate_only_known_test_draft','source_reference':grant['source_reference'],'operation_id':child,'from_operation_id':grant['restore_from_operation_id'],'package_sha256':value['package']['package_sha256'],'expires_at':grant['expires_at']})
    attachment_create(self.w,plan['selection'],self.runtime,self.ready['session_binding'],child,child_dispatch)
    value.update(attachment_operation=child);self.save(value,'attachment_prepare')
    observer.handle('attachment_prepare',child,child_dispatch)
    self.load(operation,dispatch);self.save(value,'attachment_upload')
    uploaded=observer.handle('attachment_upload',child,child_dispatch)
    if uploaded.get('uploads')!=1:raise core.Unavailable('Attachment outcome is not verified; no replay')
    view=surface.inspect(raw)
    if not view['preview_verified'] or not view['category_verified']:raise core.Unavailable('Attachment/category preview did not verify; preserve draft')
   elif not view['category_verified']:raise core.Conflict('Existing attachment has unexpected category; preserve draft')
   return self.prepare_text(value,grant,observer,raw)
  except Exception as error:
   value.update(state='unknown' if value['phase'] in {'attachment_upload','text_preparation'} else 'blocked',error_type=type(error).__name__,reason=str(error)[:300],post_clicks=0);self.save(value);return value

 def draft_scope(self,value,observer):
  # A retained, already-uploaded draft must not navigate to renew an identity
  # timer. Verify current UI continuity in the SAME qualified actor instead.
  # This scope grants no upload or Post action; those retain their own guards.
  self.load(value['id'],value['dispatch_id'])
  if self.ready.get('qualification_observed_at') is None or self.clock()-self.ready['qualification_observed_at']<=180:return observer.scope()
  from urllib.parse import urlsplit
  url=urlsplit(self.page.url)
  witnesses={__import__('hashlib').sha256((image.get_attribute('src') or '').encode()).hexdigest() for image in self.page.locator('button:has(img[alt="Rick Messer"]) img[alt="Rick Messer"]').all() if image.is_visible()}
  if (self.ready.get('authenticated_account_id')!='rick-messer-2585' or self.ready.get('account_verified') is not True
      or self.ready.get('session_binding')!=value['session_binding']
      or url.hostname!='www.skool.com' or url.path.rstrip('/')!='/aiworkshop'
      or witnesses!={self.ready.get('account_witness_sha256')}):raise core.Conflict('Retained draft identity continuity failed; preserve draft')
  category=self.page.locator('#chip-filter-chip-'+Publication.TARGET['category_id'])
  if category.count()!=1 or category.inner_text().strip()!='Local AI/Setup 🤖':raise core.Conflict('Retained draft category changed')
  value['identity_continuity']={'original_profile_link_verified_at':self.ready['qualification_observed_at'],'observed_at':self.clock(),'same_actor_binding':self.ready['session_binding'],'avatar_witness_unchanged':True,'no_navigation':True}

 def prepare_text(self,value,grant,observer,raw):
  operation=value['id'];dispatch=value['dispatch_id'];plan=value['package']['plan']
  surface=DraftSurface(self.page,observer.root,lambda:self.draft_scope(value,observer),self.runtime/'draft-flow-evidence'/operation,avatar_witness=self.ready.get('account_witness_sha256'))
  self.load(operation,dispatch);child=str(uuid.uuid5(uuid.UUID(operation),'text'));child_dispatch=str(uuid.uuid5(uuid.UUID(operation),'text-dispatch'))
  write_private(self.runtime/'draft-preparation-approval.json',{'scope':'exact_draft_text_no_post','source_reference':grant['source_reference'],'session_binding':self.ready['session_binding'],'package_sha256':value['package']['package_sha256'],'target':Publication.TARGET,'allowed_actions':['fill_title','fill_body'],'expires_at':grant['expires_at'],'supersedes_hold_reference':grant.get('supersedes_hold_reference')})
  draft=Draft(self.w,surface,self.runtime,self.ready['session_binding'],self.clock);draft.create(child,plan['selection'],child_dispatch)
  value['text_operation']=child;self.save(value,'text_preparation');result=draft.run(child)
  if result['state']!='draft_ready':raise core.Unavailable('Exact draft text readback did not verify')
  value.update(state='draft_ready',readback=result['readback'],screenshot=result['screenshot'],phase='complete',post_clicks=0);self.save(value)
  self.load(operation,dispatch);self.window('restore');return value


def acknowledgement(value):
 return {'id':value['id'],'dispatch_id':value['dispatch_id'],'package_sha256':value['package']['package_sha256'],'state':value['state']}
