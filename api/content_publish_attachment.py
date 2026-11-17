"""Exact, one-shot attachment qualification on the installed dedicated actor.
No title/copy fill or Post code exists in this path. Not a publication attempt.
"""
import hashlib,json,time,uuid,re,math
from pathlib import Path
from urllib.parse import urlsplit
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_jobs import package
from api.content_publish_browser import BrowserAdapter
from api.content_publish_diagnostic import snapshot
from api.content_publish_execution import private_json
KIND='publisher_attachment_qualification'
HASH='240c52641f109adc1611bfaf435ae116ca0bb35244bf9b8a99bc7125f7be2046'
RECORD='bc8a28ed319442358e98a0cf59d467c0'

def authority(runtime,binding):
 v=private_json(Path(runtime)/'attachment-qualification-approval.json')
 if (not v or not isinstance(v.get('source_reference'),str) or not v.get('source_reference')
     or v.get('scope')!='exact_attachment_category_preview_no_text_post'
     or v.get('session_binding')!=binding or not isinstance(v.get('graphic_sha256'),str)
     or not isinstance(v.get('record_id'),str) or type(v.get('record_version')) is not int
     or v.get('target')!=Publication.TARGET or type(v.get('expires_at')) not in (int,float) or not math.isfinite(v['expires_at']) or v['expires_at']<=time.time()):
  raise core.Unavailable('Exact attachment-only authority unavailable')
 return v

def create(workflow,selection,runtime,binding,operation,dispatch):
 permit=authority(runtime,binding)
 reviewed=Publication(workflow).review(selection);raw,_=workflow.store.artifact(selection['job_id']);item=package(reviewed,raw,workflow.content.binding_id)
 if (item['plan']['record_id']!=permit['record_id'] or item['plan']['record_version']!=permit['record_version']
     or item['plan']['graphic_sha256']!=permit['graphic_sha256'] or permit['package_sha256']!=item['package_sha256']):raise core.Conflict('Approved attachment package changed')
 value={'id':operation,'dispatch_id':dispatch,'kind':KIND,'package':item,'session_binding':binding,'state':'prepared','created_at':time.time(),'uploads':0,'posts':0,'text_entries':0,'approval_reference':permit['source_reference']}
 with workflow.store.db() as db,db:
  db.execute('BEGIN IMMEDIATE')
  previous=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
  if previous:
   old=json.loads(previous[0])
   if old.get('package')!=item or old.get('kind')!=KIND:raise core.Conflict('Operation already bound')
   return old
  for (payload,) in db.execute('select payload from jobs'):
   row=json.loads(payload)
   if row.get('kind')==KIND and row.get('package')==item and row.get('state') in {'upload_intent','unknown','uploaded_preview_verified','uploaded_preview_unverified'}:
    restoration=private_json(Path(runtime)/'draft-restoration-approval.json')
    if (not restoration or restoration.get('scope')!='recreate_only_known_test_draft'
        or not restoration.get('source_reference') or restoration.get('operation_id')!=operation
        or restoration.get('from_operation_id')!=row.get('id') or restoration.get('package_sha256')!=item['package_sha256']
        or restoration.get('expires_at',0)<=time.time() or row.get('uploads')!=1 or row.get('posts')!=0
        or row.get('state') not in {'uploaded_preview_verified','uploaded_preview_unverified'}):
     raise core.Conflict('Existing attachment upload must be reconciled; never replay')
    value['explicit_owner_restoration']={k:restoration[k] for k in ['source_reference','from_operation_id','operation_id','package_sha256']}

  db.execute('insert into jobs values(?,?,NULL)',(operation,core.canonical(value).decode()))
 return value

class Attachment:
 def __init__(self,workflow,page,ready,runtime):self.w=workflow;self.page=page;self.ready=ready;self.runtime=Path(runtime)
 def load(self,operation,dispatch):
  with self.w.store.db() as db:row=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
  if not row:raise core.Conflict('Attachment qualification absent')
  value=json.loads(row[0])
  if value.get('kind')!=KIND or value.get('dispatch_id')!=dispatch or value.get('session_binding')!=self.ready['session_binding']:raise core.Conflict('Exact qualification correlation changed')
  authority(self.runtime,self.ready['session_binding'])
  reviewed=Publication(self.w).review(value['package']['plan']['selection']);raw,_=self.w.store.artifact(value['package']['plan']['selection']['job_id'])
  if package(reviewed,raw,self.w.content.binding_id)!=value['package']:raise core.Conflict('Package changed since approval')
  return value
 def save(self,value):
  with self.w.store.db() as db,db:db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),value['id']))
 def root(self):
  title=self.page.locator('input[placeholder="Title"]')
  if title.count()!=1 or not title.is_visible():raise core.Conflict('Composer title absent or ambiguous')
  root=title
  for _ in range(9):
   root=root.locator('xpath=..')
   if root.locator('div.ProseMirror[contenteditable="true"]').count()==1 and root.get_by_role('button',name=re.compile(r'^post$',re.I)).count()==1:return root
  raise core.Conflict('Observed composer scope unavailable')
 def scope(self):
  from api.content_publish_session import current_avatar
  url=urlsplit(self.page.url)
  if url.hostname!='www.skool.com' or url.path.rstrip('/')!='/aiworkshop':raise core.Conflict('Group changed')
  if self.ready.get('authenticated_account_id')!='rick-messer-2585' or time.time()-self.ready.get('qualification_observed_at',0)>180:raise core.Conflict('Fresh exact account proof required')
  if current_avatar(self.page)[1]!=self.ready.get('account_witness_sha256'):raise core.Conflict('Account UI witness changed')
  category=self.page.locator('#chip-filter-chip-'+Publication.TARGET['category_id'])
  if category.count()!=1 or category.inner_text().strip()!='Local AI/Setup 🤖':raise core.Conflict('Group category changed')
 def picture(self,name):
  p=self.runtime/(name+'-'+uuid.uuid4().hex+'.png');self.page.screenshot(path=str(p),full_page=False,mask=[self.page.locator('input[type="password"]')]);p.chmod(0o600);return str(p)
 def observe(self,value):
  root=self.root();images=[]
  for img in root.locator('img').all():
   if img.is_visible():images.append(img.evaluate('e=>({width:e.naturalWidth,height:e.naturalHeight,complete:e.complete,src_sha_input:e.currentSrc})'))
  for img in images:img['src_sha256']=hashlib.sha256(img.pop('src_sha_input').encode()).hexdigest()
  result=dict(value,observation={'image_metadata':images,'title_characters':len(root.locator('input[placeholder="Title"]').input_value()),'body_text_characters':len(root.locator('div.ProseMirror[contenteditable="true"]').text_content()),'screenshot':self.picture('attachment-observe')})
  return result
 def handle(self,command,operation,dispatch):
  value=self.load(operation,dispatch)
  if command=='attachment_observe':return self.observe(value)
  if command=='attachment_prepare':
   if value['state']!='prepared':return value
   self.scope();diagnostic=snapshot(self.page,self.runtime)
   if diagnostic['classification']!='structural_empty':raise core.Conflict('Existing owner content preserved')
   root=self.root();control=root.get_by_role('button',name='Select a category',exact=True)
   if control.count()!=1:raise core.Conflict('Observed category opener changed')
   value.update(state='category_intent',diagnostic=diagnostic);self.save(value)
   control.click()
   options=[]
   for item in self.page.get_by_text('Local AI/Setup 🤖',exact=True).all():
    if item.is_visible():options.append(item.evaluate('e=>({tag:e.tagName.toLowerCase(),id:e.id,role:e.getAttribute("role"),classes:e.className,parent:{tag:e.parentElement.tagName.toLowerCase(),id:e.parentElement.id,role:e.parentElement.getAttribute("role"),classes:e.parentElement.className}})'))
   value.update(state='category_menu_open',category_options=options,screenshot=self.picture('category-options'));self.save(value);return value
  if command!='attachment_upload':raise ValueError('Unsupported qualification action')
  if value['state']!='category_menu_open':return value # Never replay uncertain upload.
  self.scope();diagnostic=snapshot(self.page,self.runtime)
  if diagnostic['classification']!='structural_empty':raise core.Conflict('Unexpected owner content preserved')
  root=self.root();permit=authority(self.runtime,self.ready['session_binding']);selector=permit.get('observed_category_option_selector')
  if not isinstance(selector,str) or not selector:raise core.Unavailable('Observed category option not qualified')
  option=self.page.locator(selector)
  if option.count()!=1 or not option.is_visible() or option.inner_text().strip()!='Local AI/Setup 🤖':raise core.Conflict('Observed category option changed')
  option.click()
  selected=root.get_by_role('button',name='Local AI/Setup 🤖',exact=True)
  if selected.count()!=1:raise core.Conflict('Selected category readback unavailable')
  value['selected_category']={'label':selected.inner_text(),'feed_category_id':Publication.TARGET['category_id']}
  self.scope();authority(self.runtime,self.ready['session_binding'])
  reader=lambda plan:{'bytes':self.w.store.artifact(plan['selection']['job_id'])[0],'filename':'approved-'+plan['graphic_sha256'][:12]+'.png'}
  driver=object.__new__(BrowserAdapter);driver.artifact_reader=reader
  raw,name=driver._source(value)
  file=root.locator('input#file-upload-input-post[type="file"]')
  if file.count()!=1:raise core.Conflict('Observed file input changed')
  baseline={hashlib.sha256((i.get_attribute('src') or '').encode()).hexdigest() for i in root.locator('img').all()}
  with self.w.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');current=json.loads(db.execute('select payload from jobs where id=?',(operation,)).fetchone()[0])
   if current['state']!='category_menu_open':return current
   value.update(state='upload_intent',upload_fenced_at=time.time(),source_sha256=hashlib.sha256(raw).hexdigest(),source_bytes=len(raw),filename=name)
   db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),operation))
  try:
   file.set_input_files({'name':name,'mimeType':'image/png','buffer':raw})
   value.update(uploads=1,state='uploaded_preview_unverified');self.save(value)
   deadline=time.time()+35;preview=None
   while time.time()<deadline:
    for image in root.locator('img').all():
     h=hashlib.sha256((image.get_attribute('src') or '').encode()).hexdigest()
     if h not in baseline and image.is_visible():
      metadata=image.evaluate('e=>({width:e.naturalWidth,height:e.naturalHeight,complete:e.complete})')
      if metadata['complete'] and min(metadata['width'],metadata['height'])>16:preview=image;break
    if preview is not None:break
    from api.content_publish_draft import DraftSurface
    derivative=DraftSurface(self.page,self.root,self.scope,self.runtime/'attachment-evidence',avatar_witness=self.ready.get('account_witness_sha256')).inspect(raw)
    if derivative['preview_verified']:
     value.update(preview_visually_matches=True,preview_metadata={'kind':'visible_background_derivative'},state='uploaded_preview_verified');break
    self.page.wait_for_timeout(200)
   if preview is not None:
    value['preview_metadata']=preview.evaluate('e=>({width:e.naturalWidth,height:e.naturalHeight,complete:e.complete})')
    value['preview_visually_matches']=driver._visual_image(preview,raw)
    value['state']='uploaded_preview_verified' if value['preview_visually_matches'] else 'uploaded_preview_unverified'
   value.update(screenshot=self.picture('approved-attachment-preview'),title_characters=len(root.locator('input[placeholder="Title"]').input_value()),body_text_characters=len(root.locator('div.ProseMirror[contenteditable="true"]').text_content()),post_disabled=root.get_by_role('button',name=re.compile(r'^post$',re.I)).is_disabled())
  except Exception as error:value.update(state='unknown',error_type=type(error).__name__)
  self.save(value);return value
