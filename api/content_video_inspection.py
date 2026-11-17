"""Future separately approved empty-video-control inspection. No file selection."""
import json,math,time,uuid
from pathlib import Path
from api import content_poc as core
from api.content_publish_execution import private_json
from api.content_publish_session import locations,browser_use_gate,GROUP
from api.content_publish_diagnostic import read_editor,classify
from api.content_publication import Publication

def inspect(page,ready,runtime,clock=time.time):
 runtime=Path(runtime);browser_use_gate();grant=private_json(runtime/'video-inspection-approval.json')
 if (not grant or grant.get('scope')!='empty_video_controls_no_text_upload_post' or not grant.get('source_reference')
     or grant.get('profile')!=str(locations()[1]) or grant.get('session_binding')!=ready['session_binding']
     or grant.get('target')!=Publication.TARGET or type(grant.get('expires_at')) not in (int,float)
     or not math.isfinite(grant['expires_at']) or grant['expires_at']<=clock()):raise core.Unavailable('Fresh bounded video-control inspection permission required')
 if page.url.rstrip('/')!=GROUP:raise core.Conflict('Dedicated group page required; no navigation permitted')
 populated=[]
 for node in page.locator('input:not([type="hidden"]):not([type="password"]):not([type="file"]),textarea,[contenteditable="true"]').all():
  if not node.is_visible():continue
  editable=node.evaluate('e=>e.isContentEditable')
  text=node.inner_text() if editable else node.input_value()
  if editable and classify(read_editor(node))=='structural_empty':text=''
  if text:populated.append(True)
 if populated:raise core.Conflict('Existing owner draft preserved; inspection stopped before any click')
 title=page.locator('input[placeholder="Title"]')
 if title.count()!=1 or not title.is_visible():
  if any(n.is_visible() for n in page.locator('textarea,[contenteditable="true"],[role="dialog"]').all()):raise core.Conflict('Existing editor/dialog preserved')
  record=private_json(runtime/'composer-inspection-approval.json')
  if not record or not isinstance(record.get('observed_open_button'),str):raise core.Unavailable('Previously observed composer opener descriptor required')
  opener=page.get_by_text(record['observed_open_button'],exact=True) if record.get('open_control_kind')=='text' else page.get_by_role('button',name=record['observed_open_button'],exact=True)
  if opener.count()!=1 or not opener.is_visible() or opener.inner_text().strip().lower() not in {'write something','write something...','write something…'}:raise core.Conflict('Composer opener changed; no click')
  opener.click();page.wait_for_timeout(200)
 # Never open an attachment picker over retained media, even when text is empty.
 if page.locator('input[type="file"]').evaluate_all('nodes=>nodes.some(e=>e.files&&e.files.length)'):raise core.Conflict('Existing selected attachment preserved')
 if title.count()==1 and title.is_visible():
  avatars=page.locator('button:has(img[alt="Rick Messer"]) img[alt="Rick Messer"]').evaluate_all("nodes=>nodes.map(n=>{try{const u=new URL(n.currentSrc||n.src,location.href);return u.origin+u.pathname;}catch{return null;}}).filter(Boolean)")
  media=title.evaluate("""(e,avatars)=>{for(let p=e.parentElement;p;p=p.parentElement){if(p.querySelector('[contenteditable="true"]')&&[...p.querySelectorAll('button')].some(b=>b.innerText.trim().toLowerCase()==='post'))return [...p.querySelectorAll('video,iframe,img,[style]')].some(n=>{const s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden')return false;if(n.tagName==='IMG'){const r=n.getBoundingClientRect();let key='';try{const u=new URL(n.currentSrc||n.src,location.href);key=u.origin+u.pathname;}catch{}return !(avatars.includes(key)&&r.width>0&&r.height>0&&r.width<=64&&r.height<=64);}return n.tagName==='VIDEO'||n.tagName==='IFRAME'||s.backgroundImage!=='none';});}return true;}""",avatars)
  if media:return {'state':'existing_media_or_unqualified_structure_preserved','opened':False,'text_entries':0,'uploads':0,'posts':0,'reason':'Composer media differs from the currently verified small account avatar; nothing selected or cleared.'}
 button=page.get_by_role('button',name='Add video',exact=True)
 if button.count()!=1 or not button.is_visible():raise core.Unavailable('Observed Add video control unavailable')
 chooser=[]
 def filechooser(value):chooser.append(value.element)
 page.on('filechooser',filechooser)
 try:button.click();page.wait_for_timeout(250)
 finally:page.remove_listener('filechooser',filechooser)
 # File chooser interception deliberately selects NO file and creates no upload.
 controls=[]
 for node in page.locator('input[type="file"],[role="dialog"],input[type="url"],button').all():
  if node.get_attribute('type')!='file' and not node.is_visible():continue
  controls.append(node.evaluate("e=>({tag:e.tagName.toLowerCase(),role:e.getAttribute('role'),label:e.getAttribute('aria-label'),text:e.tagName==='BUTTON'?e.innerText:null,type:e.getAttribute('type'),accept:e.getAttribute('accept'),multiple:e.multiple===true,maxSize:e.getAttribute('data-max-size'),maxFileSize:e.getAttribute('data-max-file-size'),id:e.id,testid:e.getAttribute('data-testid')})"))
 for node in chooser:
  controls.append(node.evaluate("e=>({tag:e.tagName.toLowerCase(),type:e.type,accept:e.accept,multiple:e.multiple,maxSize:e.getAttribute('data-max-size'),maxFileSize:e.getAttribute('data-max-file-size'),source:'intercepted_filechooser'})"))
 visible_text=[n.inner_text()[:2000] for n in page.locator('[role=\"dialog\"]').all() if n.is_visible()]
 identity=str(uuid.uuid4());snapshot=runtime/('video-controls-'+identity+'.json');picture=runtime/('video-controls-'+identity+'.png')
 payload={'state':'empty_video_controls_observed','source_reference':grant['source_reference'],'session_binding':ready['session_binding'],'controls':controls,'visible_dialog_text':visible_text,'intercepted_filechooser_count':len(chooser),'file_selection':False,'text_entries':0,'uploads':0,'posts':0,'provider_limits':'Only visible/declared constraints observed; processing and public result unqualified'};snapshot.write_text(json.dumps(payload,indent=2));snapshot.chmod(0o600);page.screenshot(path=str(picture),mask=[page.locator('input[type="password"]')]);picture.chmod(0o600)
 result={k:v for k,v in payload.items() if k!='controls'};result.update(snapshot_reference=str(snapshot),screenshot_reference=str(picture))
 if grant.get('minimize_when_done') is True:
  from api.content_publish_window import control
  result['window_control']=control(page,'minimize')
 return result
