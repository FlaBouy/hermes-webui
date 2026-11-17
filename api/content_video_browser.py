"""Qualified-contract native-video execution, used only by isolated fixtures so far."""
from dataclasses import dataclass
import hashlib,time,uuid
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_browser import BrowserAdapter,Contract
from api.content_publish_diagnostic import read_editor,classify
from api.content_publish_draft import paragraph_text

@dataclass(frozen=True)
class VideoContract:
 qualification_reference:str
 base:Contract
 video_open:str|None
 file_input:str
 processing:str
 upload_error:str
 ready_video:str
 resource_attribute:str
 published_video:str
 existing_attachment:str
 attachment_commit:str|None=None
 processing_timeout_ms:int=900000
 upload_timeout_ms:int=300000

def resource_identity(control,attribute):
 if attribute not in {'src','data-video-id','data-upload-id'}:raise core.Unavailable('Public video resource attribute is not qualified')
 raw=control.get_attribute(attribute)
 if not isinstance(raw,str) or not raw:raise core.Unavailable('Processed video identity unavailable')
 if attribute=='src':
  url=urlsplit(raw)
  if url.scheme!='https' or not url.hostname or url.username or url.password:raise core.Unavailable('Expected secure public video resource reference')
  raw=urlunsplit((url.scheme,url.netloc,url.path,'','')) # Never retain signed query strings.
 return hashlib.sha256(raw.encode()).hexdigest()

class UploadFailure(Exception):pass

class VideoAdapter(BrowserAdapter):
 def __init__(self,page,contract,jobs,source,authorize,evidence_dir,binding,clock=time.time,sleeper=None,account_guard=None):
  if not isinstance(contract,VideoContract) or not isinstance(contract.base,Contract):raise core.Unavailable('Qualified native video contract required')
  if not 100<=contract.processing_timeout_ms<=1800000:raise ValueError('Bounded video-processing timeout required')
  super().__init__(page,contract.base,jobs,None,authorize,evidence_dir,binding,clock,account_guard)
  self.v=contract;self.source=source;self.sleep=sleeper or (lambda:page.wait_for_timeout(250))
 def _body(self,root):
  if not self.c.body_contenteditable:return super()._body(root)
  dom=read_editor(self._one(self.c.body,root))
  if classify(dom)=='structural_empty':return ''
  text=paragraph_text(dom);return text if text is not None else dom['inner_text']
 def _existing(self):
  roots=self.page.locator(self.c.composer)
  return roots.first if roots.count()==1 and roots.first.is_visible() else None
 def _empty_video(self,root):
  if self._one(self.c.title,root).input_value() or not self._body_empty(root):return False
  if any(node.is_visible() for node in root.locator(self.v.existing_attachment).all()):return False
  if self.page.locator(self.v.ready_video).count() or self.page.locator(self.v.processing).count():return False
  inputs=self.page.locator(self.v.file_input)
  return inputs.count()==0 or inputs.evaluate('e=>e.files.length')==0
 def _video(self):
  ready=self.page.locator(self.v.ready_video)
  if ready.count()!=1 or not ready.is_visible():return None
  active=[n for n in self.page.locator(self.v.processing).all() if n.is_visible()]
  if active:return None
  return resource_identity(ready,self.v.resource_attribute)
 def _wait_video(self,execution):
  deadline=self.clock()+self.v.processing_timeout_ms/1000
  while self.clock()<deadline:
   self._gate(execution,'processing')
   errors=[node for node in self.page.locator(self.v.upload_error).all() if node.is_visible()]
   if errors:raise UploadFailure('Provider explicitly reports video upload failure')
   result=self._video()
   if result:return result
   self.sleep()
  raise TimeoutError('Video processing outcome is uncertain; upload must not repeat')
 def published_text(self,control):
  dom=read_editor(control)
  if dom.get('media_count',0):raise core.Conflict('Published text scope contains unexpected media')
  canonical=paragraph_text(dom);return canonical if canonical is not None else control.inner_text()
 def _duplicate(self,plan):
  for post in self.page.locator(self.c.published_post).all():
   title=post.locator(self.c.published_title);body=post.locator(self.c.published_body)
   if title.count()==1 and body.count()==1 and title.inner_text()==plan['headline'] and self.published_text(body)==plan['copy']:return True
  return False
 def submit(self,execution,allow_post=True):
  phase='preflight';upload_called=False;filled=False;clicked=False;plan=execution['package']['plan']
  def stopped(state,reason,post=False):
   return {'state':state,'reason':reason,'post_clicked':post,'form_filled':filled,'remote_draft_possible':upload_called,'observation':{'evidence_reference':self._capture('video-'+phase)}}
  try:
   self._gate(execution,'open_composer');self.jobs.progress(execution,'preflight')
   if self._duplicate(plan):return stopped('blocked_before_post','Matching existing content requires owner review; no duplicate submission')
   root=self._existing()
   if root is not None and not self._empty_video(root):return stopped('blocked_before_post','Existing owner composer content preserved')
   if root is None:
    if any(n.is_visible() for n in self.page.locator('textarea,[contenteditable="true"],input[placeholder="Title"]').all()):raise core.Conflict('Unrecognized owner editor preserved')
    opener=self._one(self.c.open_composer)
    if opener.inner_text().strip().lower() not in {'write something','write something...','write something…'}:raise core.Conflict('Observed composer opener label changed')
    opener.click();root=self._one(self.c.composer)
   if not self._empty_video(root):return stopped('blocked_before_post','Unexpected owner draft preserved')
   if self.v.video_open:
    self._gate(execution,'open_video');opener=self._one(self.v.video_open,root)
    if (opener.get_attribute('aria-label') or opener.inner_text()).strip()!='Add video':raise core.Conflict('Video opener label changed; no click')
    opener.click()
   control=self.page.locator(self.v.file_input)
   if control.count()!=1 or control.get_attribute('type')!='file':raise core.Unavailable('Observed native video file input changed')
   accepted=(control.get_attribute('accept') or '').lower();suffix={'video/mp4':'.mp4','video/quicktime':'.mov','video/webm':'.webm'}[plan['mime']]
   if not set(accepted.replace(';',',').split(',')).intersection({'video/*',plan['mime'],suffix}):raise core.Unavailable('File input was not qualified for this video format')
   path=self.source.consumer(execution['package']);phase='upload';self._gate(execution,'upload')
   if not self.jobs.claim_upload(execution):return stopped('unknown','Upload was already fenced; observe existing outcome',None)
   self.jobs.progress(execution,'uploading');upload_called=True;control.set_input_files(str(path),timeout=self.v.upload_timeout_ms)
   info=control.evaluate('e=>Array.from(e.files).map(f=>({name:f.name,size:f.size,type:f.type}))')
   if len(info)!=1 or info[0]['name']!=path.name or info[0]['size']!=plan['asset_bytes']:raise core.Conflict('Native input does not match the exact approved file')
   self.source.consumer(execution['package']) # Recheck source identity after file handoff.
   phase='processing';self.jobs.progress(execution,'processing');resource=self._wait_video(execution)
   if self.v.attachment_commit:
    self._gate(execution,'commit_attachment');commit=self._one(self.v.attachment_commit)
    if commit.inner_text().strip().casefold() not in {'add video','attach video','add','attach'}:raise core.Conflict('Attachment commit label is not qualified')
    commit.click()
    if self._video()!=resource:raise core.Conflict('Processed video changed during attachment commit')
   self.jobs.bind_video(execution,resource,self._capture('video-ready'))
   self._gate(execution,'fill');phase='fill';self.jobs.progress(execution,'filling')
   if self._one(self.c.title,root).input_value() or not self._body_empty(root):raise core.Conflict('Owner text appeared during video processing; preserved')
   self._one(self.c.title,root).fill(plan['headline']);self._fill_body(root,plan['copy']);filled=True;self._set_category(root)
   self._gate(execution,'prepost_readback');self.jobs.progress(execution,'prepost_readback')
   if (self._one(self.c.title,root).input_value()!=plan['headline'] or not self._body_matches(root,plan['copy']) or not self._category_matches(root) or self._video()!=resource):raise core.Conflict('Exact title/body/category/processed video readback changed')
   if not allow_post:return {'state':'video_preview_ready','post_clicked':False,'form_filled':True,'remote_draft_possible':True,'observation':{'attachment_verified':True,'video_resource_sha256':resource,'headline':plan['headline'],'copy':plan['copy'],'category_id':Publication.TARGET['category_id'],'evidence_reference':self._capture('video-unpublished-preview')}}
   self._gate(execution,'post');button=self._one(self.c.post_button,root)
   if button.inner_text().strip().lower()!='post':raise core.Conflict('Post control label changed')
   if button.is_disabled():raise core.Unavailable('Post remains disabled')
   if not self.jobs.claim_post(execution):return stopped('unknown','Post already fenced or owner reported manual publication',None)
   phase='post_fenced';button.click();clicked=True;self.jobs.progress(execution,'verifying')
   result=self.reconcile(execution);result.update(post_clicked=True,form_filled=True,remote_draft_possible=True);return result
  except UploadFailure as error:return stopped('upload_failed',str(error),False)
  except Exception as error:
   if phase=='post_fenced':return stopped('unknown',type(error).__name__,True if clicked else None)
   if upload_called and phase in {'upload','processing'}:return stopped('unknown',type(error).__name__,False)
   return stopped('blocked_before_post',type(error).__name__,False)
 def post_prepared(self,execution):
  plan=execution['package']['plan'];clicked=False
  try:
   self._gate(execution,'post');root=self._one(self.c.composer);retained=self.jobs.read(execution['id']);resource=retained.get('video_receipt',{}).get('resource_sha256')
   if (not resource or self._video()!=resource or self._one(self.c.title,root).input_value()!=plan['headline'] or not self._body_matches(root,plan['copy']) or not self._category_matches(root)):raise core.Conflict('Prepared video/text/category changed; preserved without rewriting')
   button=self._one(self.c.post_button,root)
   if button.inner_text().strip().lower()!='post':raise core.Conflict('Post control label changed')
   if button.is_disabled():raise core.Unavailable('Post is disabled')
   if not self.jobs.claim_post(execution):return {'state':'unknown','post_clicked':None,'form_filled':True,'observation':{'evidence_reference':self._capture('video-post-already-fenced')}}
   button.click();clicked=True;result=self.reconcile(execution);result.update(post_clicked=True,form_filled=True,remote_draft_possible=True);return result
  except Exception as error:
   saved=self.jobs.read(execution['id']);fenced=saved.get('post_fenced_at') is not None
   return {'state':'unknown' if fenced else 'blocked_before_post','post_clicked':True if clicked else None if fenced else False,'form_filled':True,'remote_draft_possible':True,'reason':type(error).__name__,'observation':{'evidence_reference':self._capture('video-post-prepared-stopped')}}
 def reconcile(self,execution):
  if self.authorize(execution,'reconcile_readonly') is not True:raise core.Unavailable('Read-only video observation unavailable')
  self._scope();plan=execution['package']['plan'];retained=self.jobs.read(execution['id']);receipt=retained.get('video_receipt',{});matches=[]
  for post in self.page.locator(self.c.published_post).all():
   try:
    if self._one(self.c.published_title,post).inner_text()!=plan['headline'] or self.published_text(self._one(self.c.published_body,post))!=plan['copy']:continue
    account=urlsplit(self._one(self.c.published_account,post).get_attribute('href') or '').path
    if account!='/@rick-messer-2585' or self._one(self.c.published_category,post).inner_text()!='Local AI/Setup 🤖':continue
    resource=resource_identity(self._one(self.v.published_video,post),self.v.resource_attribute)
    if resource!=receipt.get('resource_sha256'):continue
    link=urlsplit(self._one(self.c.published_link,post).get_attribute('href') or '')
    if link.scheme!='https' or link.hostname!='www.skool.com' or link.username or link.password or link.port not in (None,443) or not link.path.startswith('/aiworkshop/'):continue
    matches.append({'authenticated_account_id':'rick-messer-2585','group_url':Publication.TARGET['group_url'],'category_id':Publication.TARGET['category_id'],'headline':plan['headline'],'copy':plan['copy'],'attachment_verified':True,'video_resource_sha256':resource,'post_url':urlunsplit((link.scheme,link.netloc,link.path,'','')),'evidence_reference':self._capture('video-public-result')})
   except Exception:continue
  if len(matches)!=1:return {'state':'unknown','post_clicked':None,'observation':{'evidence_reference':self._capture('video-result-uncertain')}}
  return {'state':'published','post_clicked':None,'observation':matches[0]}
