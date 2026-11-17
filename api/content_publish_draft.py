"""Exact-package draft preparation. No submit, upload, close or navigation action.

Manual-publication markers are preserved and continue to govern the separate
Post path. They do not revoke the owner's separately authorized draft writing.
"""
import hashlib,io,json,math,re,time
from pathlib import Path
from PIL import Image,ImageChops,ImageOps,ImageStat
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_jobs import package
from api.content_publish_execution import private_json
from api.content_publish_browser import BrowserAdapter
from api.content_publish_diagnostic import read_editor,classify
KIND='publisher_draft_preparation'

def authority(runtime,item,binding,clock=time.time):
 v=private_json(Path(runtime)/'draft-preparation-approval.json');hold=private_json(Path(runtime)/'owner-browser-hold.json')
 if (not v or v.get('scope')!='exact_draft_text_no_post' or v.get('session_binding')!=binding
     or v.get('package_sha256')!=item['package_sha256'] or v.get('target')!=Publication.TARGET
     or not v.get('source_reference') or v.get('allowed_actions')!=['fill_title','fill_body']
     or hold and v.get('supersedes_hold_reference')!=hold.get('source_reference')
     or type(v.get('expires_at')) not in (int,float) or not math.isfinite(v['expires_at']) or v['expires_at']<=clock()):
  raise core.Unavailable('Exact draft-only text authority unavailable')
 return v

def cropped_visual_match(rendered,raw,cover=False):
 """Verify a visible derivative; never claim the remote file has source hash."""
 with Image.open(io.BytesIO(raw)) as source:
  source=source.convert('RGBA');white=Image.new('RGBA',source.size,'white');white.alpha_composite(source);source=white.convert('RGB')
 rendered=rendered.convert('RGB')
 if min(rendered.size)<24:return False
 if cover:expected=ImageOps.fit(source,rendered.size,Image.Resampling.LANCZOS,centering=(.5,.5))
 else:
  if abs(rendered.width-source.width/source.height*rendered.height)>2:return False
  expected=source.resize(rendered.size,Image.Resampling.LANCZOS)
 # Rounded thumbnail corners are outside the visible image derivative.
 margin=max(1,int(min(rendered.size)*.08)) if cover else 1
 box=(margin,margin,rendered.width-margin,rendered.height-margin)
 mean=sum(ImageStat.Stat(ImageChops.difference(rendered.crop(box),expected.crop(box))).mean)/3
 if mean<=5:return True
 if not cover:return False
 # A bordered CSS tile and provider thumbnail recompression alter fine detail.
 # Check the same center crop at two spatial scales, allowing at most one
 # CSS border pixel on each edge. Source bytes remain bound independently.
 for left,top,right,bottom in __import__("itertools").product((0,1),repeat=4):
  sample=rendered.crop((left,top,rendered.width-right,rendered.height-bottom))
  expected=ImageOps.fit(source,sample.size,Image.Resampling.LANCZOS,centering=(.5,.5))
  scores=[]
  for size in (32,64):
   a=sample.resize((size,size),Image.Resampling.LANCZOS);b=expected.resize((size,size),Image.Resampling.LANCZOS)
   # Ignore only the rounded thumbnail corners, as above.
   edge=max(1,int(size*.08));box=(edge,edge,size-edge,size-edge)
   scores.append(sum(ImageStat.Stat(ImageChops.difference(a.crop(box),b.crop(box))).mean)/3)
  if scores[0]<=4 and scores[1]<=6:return True
 return False

def paragraph_text(dom):
 """Exact plain paragraph serialization independent of CSS innerText gaps."""
 shape=dom.get('shape',[])
 if not shape or any(n.get('tag')!='p' for n in shape):return None
 lines=[]
 for node in shape:
  children=node.get('children',[])
  if not children or len(children)==1 and children[0].get('tag')=='br':lines.append('');continue
  parts=[]
  for child in children:
   if child.get('tag')=='#text':parts.append(child.get('text',''))
   elif child.get('tag')=='br':parts.append('\n')
   else:return None
  lines.append(''.join(parts))
 return '\n'.join(lines)

class DraftSurface:
 """No click, Post, upload, close, navigation or arbitrary-script capability."""
 def __init__(self,page,root,scope,evidence,avatar_witness=None):self._page=page;self._root=root;self._scope=scope;self._evidence=Path(evidence);self._avatar=avatar_witness
 def inspect(self,raw):
  self._scope();root=self._root();title=root.locator('input[placeholder="Title"]');body=root.locator('div.skool-editor.ProseMirror[contenteditable="true"]')
  if title.count()!=1 or body.count()!=1:raise core.Conflict('Expected draft editors changed')
  dom=read_editor(body);canonical=paragraph_text(dom);text='' if classify(dom)=='structural_empty' else canonical if canonical is not None else body.inner_text()
  candidates=[];unmatched=0;diagnostics=[]
  for image in root.locator('img').all():
   if not image.is_visible():continue
   diagnostics.append({'kind':'img','alt':image.get_attribute('alt'),'source_hash':hashlib.sha256((image.get_attribute('src') or '').encode()).hexdigest()})
   if BrowserAdapter._visual_image(None,image,raw):candidates.append({'kind':'img'})
   elif hashlib.sha256((image.get_attribute('src') or '').encode()).hexdigest()!=self._avatar:unmatched+=1
  for tile in root.locator('div').all():
   if not tile.is_visible():continue
   style=tile.evaluate("e=>({background:getComputedStyle(e).backgroundImage,size:getComputedStyle(e).backgroundSize,position:getComputedStyle(e).backgroundPosition})")
   if style['background']!='none':diagnostics.append({'kind':'background','size':style['size'],'position':style['position'],'box':tile.bounding_box(),'resource_reference_sha256':hashlib.sha256(style['background'].encode()).hexdigest()})
   if style['background']=='none' or style['size']!='cover' or style['position'] not in ('50% 50%','center center'):continue
   if cropped_visual_match(Image.open(io.BytesIO(tile.screenshot())),raw,cover=True):candidates.append({'kind':'background_cover','resource_reference_sha256':hashlib.sha256(style['background'].encode()).hexdigest()})
   else:unmatched+=1
  category=root.get_by_role('button',name='Local AI/Setup 🤖',exact=True)
  return {'title':title.input_value(),'body':text,'category_verified':category.count()==1 and category.is_visible(),
          'body_structurally_empty':classify(dom)=='structural_empty','body_has_media':dom.get('media_count',0)>0,'preview_verified':len(candidates)==1 and unmatched==0,'unmatched_attachments':unmatched,'preview_matches':candidates,'body_dom':dom,'preview_diagnostics':diagnostics}
 def fill_title(self,text):self._root().locator('input[placeholder="Title"]').fill(text)
 def fill_body(self,text):
  driver=object.__new__(BrowserAdapter);driver.page=self._page
  from types import SimpleNamespace
  driver.c=SimpleNamespace(body='div.skool-editor.ProseMirror[contenteditable="true"]',body_contenteditable=True)
  driver._fill_body(self._root(),text)
 def capture(self):
  self._evidence.mkdir(parents=True,exist_ok=True,mode=0o700);path=self._evidence/'draft-preparation.png';self._page.screenshot(path=str(path),full_page=False,mask=[self._page.locator('input[type="password"]')]);path.chmod(0o600);return str(path)

class Draft:
 def __init__(self,workflow,surface,runtime,binding,clock=time.time):self.w=workflow;self.surface=surface;self.runtime=runtime;self.binding=binding;self.clock=clock
 def current(self,selection):
  review=Publication(self.w).review(selection);raw,_=self.w.store.artifact(selection['job_id']);return package(review,raw,self.w.content.binding_id),raw
 def create(self,operation,selection,dispatch):
  item,_=self.current(selection);grant=authority(self.runtime,item,self.binding,self.clock)
  value={'id':operation,'kind':KIND,'package':item,'session_binding':self.binding,'dispatch_id':dispatch,'state':'prepared','source_reference':grant['source_reference'],'text_writes':0,'post_clicks':0}
  with self.w.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');row=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
   if row:
    old=json.loads(row[0])
    if old.get('kind')!=KIND or old.get('package')!=item:raise core.Conflict('Draft operation belongs to another package')
    return old
   for (payload,) in db.execute('select payload from jobs'):
    old=json.loads(payload)
    if old.get('kind')==KIND and old.get('package')==item and old.get('state') in {'filling','unknown','draft_ready'}:raise core.Conflict('Existing draft preparation requires read-only reconciliation')
   db.execute('insert into jobs values(?,?,NULL)',(operation,core.canonical(value).decode()))
  return value
 def save(self,value):
  with self.w.store.db() as db,db:db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),value['id']))
 def load(self,operation):
  with self.w.store.db() as db:row=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
  if not row:raise core.Conflict('Draft operation absent')
  value=json.loads(row[0]);item,raw=self.current(value['package']['plan']['selection'])
  if value['kind']!=KIND or value['session_binding']!=self.binding or item!=value['package']:raise core.Conflict('Draft package/session changed')
  authority(self.runtime,item,self.binding,self.clock);return value,raw
 def observe(self,value,raw):
  view=self.surface.inspect(raw);plan=value['package']['plan'];matched=view['title']==plan['headline'] and view['body']==plan['copy'] and view['category_verified'] and view['preview_verified'] and not view.get('body_has_media')
  return dict(value,state='draft_ready' if matched else 'unknown' if value['state']=='draft_ready' else value['state'],readback=view,post_clicks=0,screenshot=self.surface.capture())
 def run(self,operation,readonly=False):
  value,raw=self.load(operation)
  if readonly or value['state']!='prepared':
   result=self.observe(value,raw)
   if result['state']=='draft_ready':self.save(result)
   return result
  plan=value['package']['plan'];before=self.surface.inspect(raw)
  if not before['category_verified'] or not before['preview_verified']:raise core.Conflict('Actual category and attachment preview must verify before text')
  if before.get('body_has_media') or before['body']=='' and not before.get('body_structurally_empty'):raise core.Conflict('Unexpected editor structure/media preserved')
  if before['title'] not in ('',plan['headline']) or before['body'] not in ('',plan['copy']):raise core.Conflict('Unexpected owner text preserved')
  with self.w.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');current=json.loads(db.execute('select payload from jobs where id=?',(operation,)).fetchone()[0])
   if current['state']!='prepared':return self.observe(current,raw)
   value.update(state='filling',before=before,write_fenced_at=self.clock());db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),operation))
  try:
   self.load(operation)
   if before['title']!=plan['headline']:self.surface.fill_title(plan['headline']);value['text_writes']+=1
   # Stop if an owner edit appeared between the two fields.
   current=self.surface.inspect(raw)
   if current.get('body_has_media'):raise core.Conflict('Concurrent editor media preserved')
   if current['title']!=plan['headline'] or current['body'] not in ('',plan['copy']):raise core.Conflict('Concurrent owner edit preserved')
   self.load(operation)
   if current['body']!=plan['copy']:self.surface.fill_body(plan['copy']);value['text_writes']+=1
   result=self.observe(value,raw)
   if result['state']!='draft_ready':result.update(state='unknown',reason='Draft readback differs; no automatic write replay')
  except Exception as error:result=dict(value,state='unknown',error_type=type(error).__name__)
  self.save(result);return result
