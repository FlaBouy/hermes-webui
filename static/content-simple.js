'use strict';
const $=id=>document.getElementById(id);

// Read only the same-origin GUI's public theme, never storage, sessions or
// credentials. Keep Content and its own modal host on canonical GUI controls.
(function bindContentGUITheme(){
 if(!document.documentElement||typeof getComputedStyle!=='function')return;
 let owner=window;
 try{while(owner.parent&&owner.parent!==owner){if(owner.parent.location.origin!==window.location.origin)break;owner=owner.parent;}}catch{}
 if(owner===window)return;
 const root=document.documentElement,source=owner.document.documentElement;
 const tokens=['--bg','--sidebar','--surface','--surface-subtle','--surface-subtle-hover','--text','--strong','--muted','--border','--border2','--border-subtle','--border-muted','--accent','--accent-hover','--accent-bg','--accent-bg-strong','--accent-text','--input-bg','--hover-bg','--focus-ring','--focus-glow','--blue','--error','--success','--warning','--radius-sm','--radius-md','--radius-lg','--radius-card','--radius-pill','--space-1','--space-2','--space-3','--space-4','--font-ui','--font-size-xs','--font-size-sm','--font-size-md'];
 function sync(){
  root.classList.toggle('dark',source.classList.contains('dark'));
  for(const name of ['data-skin','data-font-size']){const value=source.getAttribute(name);if(value===null)root.removeAttribute(name);else root.setAttribute(name,value);}
  const style=owner.getComputedStyle(source);
  let dialog=null;try{const frame=window.frameElement;dialog=frame?.closest('#biggy-workspace-content-dialog');}catch{}
  for(const name of tokens){const value=style.getPropertyValue(name).trim();if(value){root.style.setProperty(name,value);dialog?.style.setProperty(name,value);}}
  root.style.colorScheme=source.classList.contains('dark')?'dark':'light';
  if(dialog){
   const control=$('connection-check');if(control){const values=getComputedStyle(control);dialog.style.setProperty('--content-control-bg',values.backgroundColor);dialog.style.setProperty('--content-control-radius',values.borderRadius);dialog.style.setProperty('--content-control-font',values.fontFamily);}
   dialog.querySelector('button')?.classList.add('app-dialog-btn');
   const link=dialog.ownerDocument.querySelector('link[href*="biggy-workspace-content-host.css"]');
   const href='/static/biggy-workspace-content-host.css?v=48e0b9843c17a431';if(link&&link.getAttribute('href')!==href)link.setAttribute('href',href);
  }
 }
 sync();
 const observer=new MutationObserver(sync);observer.observe(source,{attributes:true,attributeFilter:['class','style','data-skin','data-font-size']});
 window.addEventListener('pagehide',()=>observer.disconnect(),{once:true});
})();

function operationId(){if(crypto.randomUUID)return crypto.randomUUID();const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;const h=[...bytes].map(x=>x.toString(16).padStart(2,'0')).join('');return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);}
const nativeBase=document.querySelector('meta[name=content-base]')?.content||'';
const nativeBinding=document.querySelector('meta[name=content-binding]')?.content||'';
const key='content-simple:'+nativeBinding;
let savedPreview=null,historicalPreview=null,draftRecordId=null;
let typedBeforeLoad=false,initializationBusy=false,seedFailed=true,capFailed=true,seedErrorMessage='';
let preview=null,accepted=false,busy=false,loaded=false,reference='',comments=[];
let acceptedJob=null,acceptedGraphicSha=null,publicationCapabilities=null,realImages=false;
// Publication history is retained per immutable accepted artifact; the old pointer is read-only legacy evidence.
let publicationAttempt=null,publicationHistory={};
let connectionHistory={};try{connectionHistory=JSON.parse(localStorage.getItem(key+':connections:v1')||'{}');if(!connectionHistory||typeof connectionHistory!=='object'||Array.isArray(connectionHistory))connectionHistory={};}catch{}
function publicationIdentity(job){return job&&typeof job.record_id==='string'&&Number.isInteger(job.record_version)&&typeof job.accepted_job_id==='string'&&job.accepted_job_id?JSON.stringify([job.record_id,job.record_version,job.accepted_job_id]):null;}
try{const saved=JSON.parse(localStorage.getItem(key+':publications:v2')||'{}');if(saved&&typeof saved==='object'&&!Array.isArray(saved))publicationHistory=saved;const legacy=JSON.parse(localStorage.getItem(key+':publication')||'null');const identity=publicationIdentity(legacy);if(identity&&!publicationHistory[identity])publicationHistory[identity]=legacy;}catch{}
function acceptedPublicationIdentity(){return accepted&&preview&&acceptedJob&&$('headline').value===preview.headline&&$('copy').value===preview.copy&&$('stage').textContent!=='Changes need a fresh preview'?publicationIdentity({record_id:preview.id,record_version:preview.version,accepted_job_id:acceptedJob}):null;}
function currentPublication(){const identity=acceptedPublicationIdentity();const job=identity?publicationHistory[identity]:null;return identity&&job&&publicationIdentity(job)===identity&&!job.queue_archived&&(!acceptedGraphicSha||!job.graphic_sha256||job.graphic_sha256===acceptedGraphicSha)?job:null;}
function retryable(job){return !!job&&job.can_publish_again===true;}
function terminalPublication(job){return ['blocked','blocked_before_post','upload_failed','owner_reported','published','cancelled','expired'].includes(job?.state);}
const writesEnabled=document.querySelector('meta[name=content-writes]')?.content!=='0';
function syncCreation(){
 const reason=!writesEnabled?'Content editing is unavailable in this view.':!loaded?'Loading your saved draft…':editorConflict?'Resolve the shared draft conflict before saving.':!realImages?'Image creation is unavailable; retry its availability check.':pending?'Check the retained request result before starting another image.':busy?'Creating your preview…':null;
 for(const id of ['generate','revise']){$(id).disabled=!!reason;$(id).title=reason||'';}
 $('save-copy').disabled=editorConflict||!writesEnabled||!loaded||!!pending||busy||!(preview||savedPreview);
 $('history-restore').disabled=!writesEnabled||!loaded||!!pending||busy||!historicalPreview;
 $('clear-draft').disabled=!writesEnabled||!loaded||busy||initializationBusy||clearBlocked();
 $('generate').textContent='Generate preview';
 $('image-mode-note').textContent=reason||'1536 × 1024 · Image creation ready';
 $('accept').disabled=!writesEnabled||editorConflict||editorDirty||!!editorSave||!!pending||busy||!preview||accepted||$('stage').textContent==='Changes need a fresh preview';
}
let pending=null;
try{pending=JSON.parse(localStorage.getItem(key+':pending')||'null');}catch{}
function status(message){$('status').textContent=message;$('action-status').textContent=message;}
function selectedStyle(){return $('style-mode').value==='bones'?'Bones workshop':$('style-description').value.trim();}
function fields(){return {headline:$('headline').value,context:$('context').value,style:selectedStyle(),mood:$('mood').value,copy:$('copy').value||$('context').value,comment:$('comment').value,reference_png:reference};}
function target(){return {destination:$('destination').value,account_id:$('account').value,group_url:'https://www.skool.com/aiworkshop',category_id:$('category').value};}

// Shared server state is authoritative. Browser leftovers are never auto-imported.
let editorRevision=0,editorPackage=null,editorFresh=false,editorDirty=false;
let editorToken=null;
let editorReady=false,editorConflict=false,editorSave=null,editorTimer=null,editorSerial=0,editorRetries=0,seenToken=null;
function draftValues(){return {headline:$('headline').value,context:$('context').value,mood:$('mood').value,mode:$('style-mode').value,description:$('style-description').value,copy:$('copy').value,comment:$('comment').value,comments,record_id:editorFresh?null:(draftRecordId||preview?.id||savedPreview?.id||null),selection:target(),reference_png:reference};}
function retain(){
 editorDirty=true;editorSerial++;
 if(!editorReady||!writesEnabled||editorConflict)return;
 clearTimeout(editorTimer);editorTimer=setTimeout(()=>void flushEditor().catch(error=>status(error.message)),350);
}
async function flushEditor(){
 clearTimeout(editorTimer);
 if(activeRequest){editorTimer=setTimeout(()=>void flushEditor().catch(error=>status(error.message)),1000);return;}
 if(editorSave){await editorSave;if(editorDirty)return flushEditor();return;}
 if(editorConflict)throw Error('Shared draft conflict. Copy your edits, then reload to review the other window’s draft.');
 if(!editorReady)throw Error('Wait for the shared draft to load.');
 if(!editorDirty)return;
 const serial=editorSerial,values={expected_revision:editorRevision,package:editorPackage,draft:draftValues(),fresh:editorFresh};
 editorSave=(async()=>{
  const operation=operationId();
  const response=await fetch(nativeBase+'/tool',{signal:AbortSignal.timeout(20000),method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({tool:'content.simple.editor_save',operation_id:operation,binding_id:nativeBinding,values})});
  const result=await response.json();
  if(!response.ok){const failed=Error(result.error||'Shared draft save could not be confirmed. Copy your edits before reloading.');failed.conflict=response.status===409;throw failed;}
  if(result.binding_id!==nativeBinding||result.operation_id!==operation){const failed=Error('Shared draft save identity is unconfirmed. Nothing was resent.');failed.conflict=true;throw failed;}
  editorRevision=result.revision;editorDirty=editorSerial!==serial;editorRetries=0;
 })();
 const mine=editorSave;
 try{await mine;}catch(error){
  // 2026-12-16 (Rick: dead "Resolve the shared draft conflict" every morning): a stale revision on the SAME image
  // package is this owner's own earlier save (or another of his windows). The text on this screen is what he is
  // typing now, so it is saved over the newer revision; only a different image package still stops for review.
  if(error.conflict&&editorRetries<3){
   editorRetries++;
   try{const seed=await readNative('seed');
    if(seed.editor&&JSON.stringify(seed.editor.package)===JSON.stringify(editorPackage)&&!!seed.editor.fresh===!!editorFresh){
     editorRevision=seed.editor.revision;editorDirty=true;editorToken=seed.state_token;seenToken=seed.state_token;
     if(editorSave===mine)editorSave=null;return flushEditor();
    }}catch{}
  }
  if(error.conflict||++editorRetries>5){editorConflict=true;throw error;}clearTimeout(editorTimer);editorTimer=setTimeout(()=>void flushEditor().catch(later=>status(later.message)),3000);throw Error('Draft save did not go through; trying again. Your text is kept here.');}
 finally{if(editorSave===mine)editorSave=null;syncCreation();}   // never clear a newer save's handle
 if(editorDirty)return flushEditor();
}
function applyAccepted(seed){
 const a=seed.accepted_package,p=seed.saved_preview;
 if(!a||!p||editorFresh||a.id!==p.id||a.version!==p.version||a.preview_hash!==p.preview_hash)return false;
 if($('headline').value!==p.headline||$('copy').value!==p.copy||$('context').value!==seed.context||$('mood').value!==seed.mood||selectedStyle()!==seed.style)return false;
 showPreview(p);accepted=true;acceptedJob=a.job_id;acceptedGraphicSha=a.graphic_sha256;
 $('stage').textContent='Accepted';$('accepted').textContent='Image and post saved locally.';$('accepted').hidden=false;
 $('download').href=nativeBase+'/artifact?job_id='+encodeURIComponent(a.job_id);$('download').hidden=false;$('publication').hidden=false;
 $('publication-consent').checked=false;syncPublishing();return true;
}
function capacityNote(seed){
 const warnings=(seed.storage||[]).filter(x=>x.warning).map(x=>`${x.name}: ${x.used.toLocaleString()} of ${x.limit.toLocaleString()} ${x.unit}${x.full?' (at capacity)':' (80% or more)'}.`);
 if(warnings.length)status(warnings.join(' ')+' Existing packages are kept. Review storage before adding more.');
}
function applySharedSeed(seed){
 const shared=seed.editor;editorToken=seed.state_token;
 if(!shared)throw Error('Shared Content state is unavailable. Reopen after its server update.');
 editorRevision=shared.revision;editorPackage=shared.package;editorFresh=shared.fresh;editorReady=true;
 const d=shared.draft;
 draftRecordId=editorFresh?null:(d?.record_id||seed.saved_preview?.id||null);
 for(const id of ['headline','context','mood','copy'])$(id).value=d?.[id]??(editorFresh?'':seed[id]||'');
 $('style-mode').value=d?.mode??(seed.style==='Bones workshop'?'bones':'new');$('style-description').value=d?.description??(seed.style==='Bones workshop'?'':seed.style);
 $('comment').value=d?.comment||'';comments=d?.comments||[];reference=d?.reference_png||'';
 const selection=d?.selection||seed.selection;if(selection){$('destination').value=selection.destination;$('account').value=selection.account_id;$('category').value=selection.category_id;}
 $('reference-thumb').hidden=!reference;if(reference)$('reference-thumb').src='data:image/png;base64,'+reference;
 styleFields();loaded=true;preview=null;accepted=false;acceptedJob=null;acceptedGraphicSha=null;
 $('publication-consent').checked=false;for(const id of ['accepted','download','publication'])$(id).hidden=true;
 savedPreview=editorFresh?null:(seed.saved_preview||null);
 if(editorFresh){$('preview').hidden=true;$('empty').hidden=false;$('stage').textContent='Ready when you are';}
 else if(savedPreview){
  const copy=$('copy').value;showPreview(savedPreview);$('copy').value=copy;
  const visual=$('headline').value===seed.headline&&$('context').value===seed.context&&$('mood').value===seed.mood&&selectedStyle()===seed.style;
  if(!visual){$('stage').textContent='Changes need a fresh preview';$('accept').disabled=true;}
  else if(copy!==savedPreview.copy)$('stage').textContent=COPY_ONLY;   // 2026-12-16: Accept saves the edited copy with this image
  else applyAccepted(seed);
 }
 $('restore-preview').hidden=!savedPreview||editorFresh;$('check-result').hidden=!pending;
 if(seed.publication_status){const id=publicationIdentity(seed.publication_status);if(id)publicationHistory[id]=seed.publication_status;}
 syncCreation();syncPublishing();capacityNote(seed);
}
async function refreshShared(){
 if(!loaded||busy||editorSave||initializationBusy)return;
 const current=await readNative('editor_status');if(current.state_token===editorToken)return;if((editorDirty||editorConflict)&&current.state_token===seenToken)return;seenToken=current.state_token;
 const seed=await readNative('seed');
 if(editorDirty&&!editorConflict&&seed.editor.revision!==editorRevision&&JSON.stringify(seed.editor.package)===JSON.stringify(editorPackage)){editorRevision=seed.editor.revision;retain();return;}   // 2026-12-16: same image; the text being typed here is saved over it
 if(editorDirty||editorConflict){if(seed.editor.revision!==editorRevision||JSON.stringify(seed.editor.package)!==JSON.stringify(editorPackage)){editorConflict=true;status('Shared draft changed in another window. Your edits are kept here; copy them before reloading.');syncCreation();}return;}
 if(pending){await restoreCompletedPending(seed,true);return;}
 applySharedSeed(seed);
}

const COPY_ONLY='Post copy edited · Accept saves it with this image';
function copyEdited(){$('publication-consent').checked=false;if(!loaded){typedBeforeLoad=true;retain();return;}accepted=false;$('accepted').hidden=true;$('download').hidden=true;$('publication').hidden=true;if(preview&&$('stage').textContent!=='Changes need a fresh preview')$('stage').textContent=COPY_ONLY;syncCreation();retain();}
function dirty(){$('publication-consent').checked=false;if(!loaded){typedBeforeLoad=true;retain();return;}accepted=false;$('accept').disabled=true;$('accepted').hidden=true;$('download').hidden=true;$('publication').hidden=true;if(preview)$('stage').textContent='Changes need a fresh preview';retain();}
function styleFields(){const mode=$('style-mode').value;$('bones-reference').hidden=mode!=='bones';$('reference-fields').hidden=mode!=='reference';$('style-fields').hidden=mode==='bones';}
function showPreview(result){draftRecordId=result.id;preview=result;accepted=false;$('preview-kind').textContent=result.mock?'SAMPLE IMAGE · NOT GENERATED':'Generated preview';$('copy-hint').textContent=result.mock?'Your Context starts the draft copy. Edit it before accepting.':'Save post copy while keeping this image, or explicitly revise the image.';$('empty').hidden=true;$('preview').hidden=false;$('graphic').src='data:image/png;base64,'+result.png_base64;$('review-headline').textContent=result.headline;$('copy').value=result.copy;$('stage').textContent=result.mock?'Review sample preview':'Review preview';$('accept').disabled=false;$('accepted').hidden=true;$('download').hidden=true;$('comments').replaceChildren(...comments.map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));}
function offerRetainedGraphic(seed){
 const saved=seed?.saved_preview;
 if(!saved||saved.binding_id!==nativeBinding||typeof saved.id!=='string'||!Number.isInteger(saved.version)||saved.version<1||typeof saved.png_base64!=='string'||!saved.png_base64||typeof saved.preview_hash!=='string')return false;
 savedPreview=saved;draftRecordId=saved.id;$('restore-preview').hidden=false;
 // Restore pixels independently of request reconciliation, without assigning form fields.
 const sameReview=!preview||(preview.id===saved.id&&preview.version===saved.version&&preview.preview_hash===saved.preview_hash);
 if(sameReview&&($('preview').hidden||!$('graphic').getAttribute('src'))){
  if(!preview){accepted=false;acceptedJob=null;acceptedGraphicSha=null;}
  $('graphic').src='data:image/png;base64,'+saved.png_base64;$('empty').hidden=true;$('preview').hidden=false;$('review-headline').textContent=saved.headline;
  $('stage').textContent='Saved graphic · current edits kept';$('accept').disabled=true;
 }
 return true;
}
function pendingOperation(value){return (value?.packet||value)?.operation_id;}
function storedPending(){try{return JSON.parse(localStorage.getItem(key+':pending')||'null');}catch{throw Error('Saved request needs review. Your draft is kept.');}}
function ownsPending(value){return !!pendingOperation(value)&&pendingOperation(storedPending())===pendingOperation(value)&&pendingOperation(pending)===pendingOperation(value);}
function retirePending(value,state){
 if(!ownsPending(value))return false;
 const archive=JSON.parse(localStorage.getItem(key+':request-history')||'[]');
 archive.push({operation_id:pendingOperation(value),action:value.action,state,observed_at:new Date().toISOString()});
 localStorage.setItem(key+':request-history',JSON.stringify(archive));
 localStorage.removeItem(key+':pending');pending=null;return true;
}
let pageActive=true,activeRequest=null;
window.addEventListener?.('pagehide',()=>{pageActive=false;activeRequest?.abort();});
async function reconcileRequest(value){
 if(!ownsPending(value))return null;
 const retained=value.packet?value:{action:value.action,packet:value};
 const out=await readNative('outcome',{operation_id:retained.packet.operation_id,action:retained.action,values:retained.packet.values});
 if(out.operation_id!==retained.packet.operation_id||out.action!==retained.action)throw Error('Saved outcome identity is unconfirmed. Nothing was resent.');
 return out;
}
async function request(action,values,extra={}){
 await flushEditor();
 if(['preview','accept'].includes(action))values={...values,editor_revision:editorRevision};
 const existing=storedPending();if(pending||existing){pending=pending||existing;throw Error('Check the existing request before creating another. Your draft remains editable.');}
 const packet={operation_id:operationId(),values,...extra};const retained={action,packet};pending=retained;
 try{localStorage.setItem(key+':pending',JSON.stringify(retained));}catch{pending=null;throw Error('Could not keep this request safely. Try a smaller reference image.');}
 // A fresh session stops suppressing retained history only after the owner explicitly starts new work.
 if(action==='preview')localStorage.removeItem(key+':fresh-start');
 const tools={preview:'preview',accept:'accept','selection-save':'selection_save','publication-review':'publication_review',publication:'publish'};
 const payload={tool:'content.simple.'+tools[action],operation_id:packet.operation_id,binding_id:nativeBinding,values:action==='publication'?{selection:values,...extra}:values};
 const controller=new AbortController();activeRequest=controller;const timer=setTimeout(()=>controller.abort(),action==='preview'?300000:30000);
 try{
  const response=await fetch(nativeBase+'/tool',{signal:controller.signal,method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify(payload)});
  const result=await response.json();
  if(!pageActive||(window.frameElement&&!window.frameElement.isConnected))throw Error('Content was closed. Its original request is retained for checking.');
  if(!ownsPending(retained))throw Error('A newer request is present. Its state and your draft were kept.');
  if(result.binding_id&&result.binding_id!==nativeBinding)throw Error('The workspace changed. Reopen Content.');
  if(!response.ok)throw Error(result.error||'Could not complete this step.');
  retirePending(retained,'complete');return result;
 }catch(error){
  // Only an exact read-only terminal receipt can retire a failed creation intent.
  if(pageActive&&ownsPending(retained))try{const out=await reconcileRequest(retained);if(out?.state==='failed')retirePending(retained,'failed');}catch{}
  throw error;
 }finally{clearTimeout(timer);if(activeRequest===controller)activeRequest=null;}
}

async function guard(action){if(busy)return;busy=true;$('generate').textContent='Working…';document.querySelectorAll('button').forEach(b=>b.disabled=true);try{await action();}catch(error){status(error.message);}finally{busy=false;$('generate').textContent='Generate preview';document.querySelectorAll('button,input,textarea,select').forEach(b=>b.disabled=false);$('check-result').hidden=!pending;$('generate').disabled=!!pending;$('revise').disabled=!!pending;$('save-copy').disabled=!!pending||!preview;$('accept').disabled=!!pending||!preview||accepted||$('stage').textContent==='Changes need a fresh preview';syncPublishing();syncCreation();}}
async function generate(imageRevision=true){
 const brief=fields();if(imageRevision&&$('style-mode').value==='reference'&&!reference)throw Error('Choose your PNG reference first.');if(!brief.style)throw Error('Describe the graphical style.');
 const base=preview||savedPreview;const comment=brief.comment;retain();status(imageRevision?'Creating your preview…':'Saving copy with your exact image…');
 const newPost=imageRevision&&base&&brief.copy===base.copy&&brief.headline!==base.headline;
 const result=await request('preview',{brief:newPost?{...brief,copy:brief.context}:brief,base:base?{id:base.id,version:base.version}:null,selection:target(),image_revision:imageRevision});
 editorPackage={id:result.id,version:result.version,preview_hash:result.preview_hash};editorFresh=false;
 if(JSON.stringify(fields())!==JSON.stringify(brief)){const kept=$('copy').value,copyEdited=kept!==brief.copy;savedPreview=result;showPreview(result);if(copyEdited)$('copy').value=kept;$('restore-preview').hidden=true;$('stage').textContent='Changes need a fresh preview';$('accept').disabled=true;retain();status('Your new image is shown. Text was edited while it was being made, so generate again or Save copy before accepting.');return;}
 if(comment)comments.push(comment);showPreview(result);$('comment').value='';retain();status('Your image and draft copy are ready. Review and Accept. Revise image creates new pixels; Save copy keeps this image.');
}
function clearBlocked(){
 if(pending)return true;
 try{if(localStorage.getItem(key+':pending'))return true;}catch{return true;}
 let storedHistory={};
 try{storedHistory=JSON.parse(localStorage.getItem(key+':publications:v2')||'{}');if(!storedHistory||typeof storedHistory!=='object'||Array.isArray(storedHistory))return true;}catch{return true;}
 const scope=draftRecordId||preview?.id||savedPreview?.id;
 const active=[publicationAttempt,currentPublication()];
 const relevant=job=>job&&!terminalPublication(job)&&(!job.record_id||job.record_id===scope);
 return active.some(relevant)||!!scope&&[...Object.values(publicationHistory),...Object.values(storedHistory)].some(job=>job?.record_id===scope&&!terminalPublication(job));
}
async function clearDraft(){
 if(!writesEnabled||!loaded||busy||initializationBusy||clearBlocked()){
  status('Check the existing request or publication result before clearing. Nothing was erased or resent.');return;
 }
 await flushEditor();editorFresh=true;
 preview=null;savedPreview=null;draftRecordId=null;accepted=false;acceptedJob=null;acceptedGraphicSha=null;reference='';comments=[];historicalPreview=null;$('history-detail').hidden=true;
 for(const id of ['headline','context','mood','style-description','copy','comment'])$(id).value='';
 $('style-mode').value='bones';$('reference-file').value='';$('reference-thumb').hidden=true;
 $('comments').replaceChildren();$('graphic').removeAttribute('src');$('empty').hidden=false;$('preview').hidden=true;
 for(const id of ['restore-preview','accepted','download','publication'])$(id).hidden=true;
 $('publication-consent').checked=false;$('stage').textContent='Ready when you are';$('accept').disabled=true;
 styleFields();retain();await flushEditor();syncPublishing();syncCreation();
 status('Editor cleared. Saved images, accepted packages and publication results remain in history. Enter a new idea when ready.');
}
$('clear-draft').onclick=()=>void clearDraft().catch(error=>status(error.message));
$('brief-form').addEventListener('submit',event=>{event.preventDefault();void guard(()=>generate(true));});
$('revise').onclick=()=>void guard(()=>generate(true));
$('save-copy').onclick=()=>void guard(()=>generate(false));
$('accept').onclick=()=>void guard(async()=>{if(!preview)throw Error('Generate and review a preview first.');
 if($('copy').value!==preview.copy){   // 2026-12-16 (Rick): Accept takes the post copy as written, with this exact image
  status('Saving your post copy with this image…');await generate(false);
  if($('stage').textContent==='Changes need a fresh preview'||$('copy').value!==preview.copy)throw Error('Your text changed while it was being saved. Press Accept again.');
 }
 status('Saving your accepted preview…');const result=await request('accept',{id:preview.id,version:preview.version,preview_hash:preview.preview_hash,confirmed:true,selection:target()});accepted=true;acceptedJob=result.job_id;acceptedGraphicSha=result.graphic_sha256||result.daily_bones_export?.sha256||null;$('publication').hidden=false;syncPublishing();$('stage').textContent='Accepted';$('accepted').textContent='Image and post saved locally.';$('accepted').hidden=false;$('download').href=nativeBase+'/artifact?job_id='+encodeURIComponent(result.job_id);$('download').download='accepted-content.png';$('download').hidden=false;status('Your accepted image and copy are saved here. Nothing was published.');});
for(const id of ['headline','context','mood','style-description'])$(id).addEventListener('input',dirty);
$('copy').addEventListener('input',copyEdited);   // 2026-12-16 (Rick): editing post copy never blocks Accept
$('comment').addEventListener('input',()=>retain());
$('style-mode').addEventListener('change',()=>{styleFields();dirty();});
$('reference-file').addEventListener('change',()=>void guard(async()=>{const file=$('reference-file').files[0];if(!file)return;if(file.type!=='image/png'||file.size>4*1024*1024)throw Error('Choose a PNG up to 4 MB.');reference=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});$('reference-thumb').src='data:image/png;base64,'+reference;$('reference-thumb').hidden=false;dirty();status('Reference selected. Generate a preview when ready.');}));
async function readNative(name,values={}){const response=await fetch(nativeBase+'/tool',{signal:['seed','capabilities','outcome','history','publication_connection_status'].includes(name)?globalThis.AbortSignal?.timeout?.(20000):name==='publication_connection'?globalThis.AbortSignal?.timeout?.(45000):undefined,method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({tool:'content.simple.'+name,operation_id:operationId(),binding_id:nativeBinding,values})});const value=await response.json();if(window.frameElement&&!window.frameElement.isConnected)throw Error('Content was closed. Reopen it to continue.');if(!response.ok)throw Error(value.error||'Content is unavailable.');if(value.binding_id&&value.binding_id!==nativeBinding)throw Error('The workspace changed. Reopen Content.');return value;}
async function restoreCompletedPending(seed,preserveInput=false,acceptedReference=null){
 const retained=acceptedReference||(pending?.packet?pending:{action:pending?.action,packet:pending});
 if(!retained.packet?.operation_id||!['accept','preview'].includes(retained.action))return false;
 const value=acceptedReference?await readNative('outcome',{operation_id:retained.packet.operation_id,action:retained.action,values:retained.packet.values}):await reconcileRequest(retained);
 if(!value)return false;
 if(value.state==='failed'){if(!retirePending(retained,'failed'))return false;$('check-result').hidden=true;savedPreview=seed.saved_preview||savedPreview;$('restore-preview').hidden=!savedPreview;syncCreation();status('The earlier creation failed and is kept in history. Your draft is editable; nothing was resent.');return true;}
 if(value.state!=='complete')return false; // Read only: never regenerate or recover a mutation on startup.
 if(acceptedReference&&(!seed.saved_preview||value.result.id!==seed.saved_preview.id||value.result.version!==seed.saved_preview.version))return false;
 const current=pending?.packet?pending:{packet:pending};
 if(!acceptedReference&&current.packet?.operation_id!==retained.packet.operation_id)return false;
 const result=value.result;if(!acceptedReference&&!retirePending(retained,'complete'))return false;$('check-result').hidden=true;
 if(retained.action==='accept'){
  const saved=seed.saved_preview;
  const matches=!preserveInput&&saved&&saved.id===result.id&&saved.version===result.version&&$('headline').value===saved.headline&&$('copy').value===saved.copy&&$('context').value===seed.context&&$('mood').value===seed.mood&&selectedStyle()===seed.style;
  if(matches){showPreview(saved);accepted=true;acceptedJob=result.job_id;acceptedGraphicSha=result.graphic_sha256||result.daily_bones_export?.sha256||null;$('stage').textContent='Accepted';$('accepted').textContent='Image and post saved locally.';$('accepted').hidden=false;$('publication').hidden=false;}
  else{accepted=false;savedPreview=saved||savedPreview;if(saved){preview=saved;$('graphic').src='data:image/png;base64,'+saved.png_base64;$('empty').hidden=true;$('preview').hidden=false;$('review-headline').textContent=saved.headline;}$('restore-preview').hidden=!savedPreview;$('stage').textContent='Changes need a fresh preview';}
  $('download').href=nativeBase+'/artifact?job_id='+encodeURIComponent(result.job_id);$('download').hidden=false;
  status(matches?'Your accepted image and copy are saved. Nothing was regenerated.':'Your previous save completed. Your current edits are kept; review them before accepting.');
 }else{
  const brief=retained.packet.values?.brief;
  if(!preserveInput&&brief&&JSON.stringify(fields())===JSON.stringify(brief)){showPreview(result);status('Your saved preview is restored. Nothing was regenerated.');}
  else{savedPreview=result;$('restore-preview').hidden=false;status('Your saved preview is available. Your current edits are kept.');}
 }
 syncCreation();syncPublishing();return true;
}
async function start(){
 const seed=await readNative('seed');
 // 2026-12-16 (the daily pre-check caught it): text typed while the page was still loading is Rick's, typed now. The
 // shared draft loads underneath, his typing goes back over it and is saved: nothing to review, so no conflict lock.
 const typed={};
 if(typedBeforeLoad){for(const id of ['headline','context','mood','copy','comment','style-description'])if($(id).value)typed[id]=$(id).value;typedBeforeLoad=false;}
 applySharedSeed(seed);
 for(const [id,value] of Object.entries(typed))$(id).value=value;
 if(Object.keys(typed).length){if(pending)await restoreCompletedPending(seed,true);status('Your shared draft is restored with what you typed while it loaded.');capacityNote(seed);syncCreation();retain();return;}
 if(pending)await restoreCompletedPending(seed,true);
 status(accepted?'Your accepted image and copy are saved. Publication still needs your separate approval.':editorFresh?'Shared editor is ready for a new idea.':'Your shared draft is restored.');capacityNote(seed);
}



function dedicatedReadinessText(selected,readyText){return selected?.browser_start_pending?'Publishing service available. Your exact Publish approval will prepare the publishing page and verify the account and destination.':readyText;}
function syncPublishing(){
 publicationAttempt=currentPublication();
 const readonlyMode=publicationCapabilities?.dedicated_readonly===true;
 if($('publication-approval'))$('publication-approval').hidden=!!publicationAttempt&&!publicationAttempt.needs_new_authority&&!retryable(publicationAttempt);
 $('publish-button').hidden=!!publicationAttempt&&!retryable(publicationAttempt);
 const selected=publicationCapabilities?.destinations?.find(row=>row.id===$('destination').value);
 const accounts=(selected?.accounts||[]).filter(account=>account.verified===true||account.inspected===true),priorAccount=$('account').value;
 $('account').replaceChildren(...(accounts.length?accounts:[{id:'',label:'No verified publishing account'}]).map(account=>{const option=document.createElement('option');option.value=account.id;option.textContent=account.label;return option;}));
 if(accounts.some(account=>account.id===priorAccount))$('account').value=priorAccount;
 $('destination').disabled=busy||!writesEnabled||!!publicationAttempt&&!readonlyMode;$('account').disabled=!accounts.length||busy||!writesEnabled||!!publicationAttempt&&!readonlyMode;$('category').disabled=busy||!writesEnabled||!!publicationAttempt&&!readonlyMode;
 const dedicated=publicationCapabilities?.dedicated_publication===true;const guided=publicationCapabilities?.owner_guided===true&&$('destination').value==='ai-workshop-bones';
 if($('schedule-choice'))$('schedule-choice').hidden=dedicated||guided;
 if($('publication-timing'))$('publication-timing').hidden=dedicated||guided;
 const destinationNote=$('destination-status');if(destinationNote)destinationNote.textContent=guided?'Approve this post, then verify your Skool account.':dedicated&&selected?.available?dedicatedReadinessText(selected,'Ready for your approval.'):selected?.reason||'Publishing availability is being checked.';
 $('publish-button').disabled=!$('publication-consent').checked||!writesEnabled||!!pending||busy||!accepted||!(selected?.available||guided)||!accounts.some(a=>a.verified===true||(guided||dedicated)&&a.inspected===true)||(!!publicationAttempt&&!retryable(publicationAttempt));
 $('schedule').disabled=guided||dedicated||busy||!writesEnabled;if(dedicated&&$('schedule').checked)$('publish-button').disabled=true;if(guided||dedicated){$('schedule').checked=false;$('post-now').checked=true;}
 $('publish-status').textContent=guided?'Approve this post, then sign in on Skool.':dedicated&&selected?.available?dedicatedReadinessText(selected,'Ready to publish this saved package.'):selected?.reason||(!selected?'Publishing availability could not be checked.':'Review the account and timing before publishing.');
 $('schedule-fields').hidden=!$('schedule').checked;
 if(!selected?.available)$('post-link').hidden=true;syncOwnerPublication();if(readonlyMode){$('publish-button').disabled=true;$('schedule').disabled=true;$('owner-publish-flow').hidden=true;$('publish-status').textContent=(selected?.reason||'Upload and posting are disabled.')+(publicationAttempt?.message?' Earlier attempt: '+publicationAttempt.message:'');}syncConnection();syncCreation();
}
function currentConnection(){const identity=acceptedPublicationIdentity(),job=identity?connectionHistory[identity]:null;return job&&publicationIdentity(job)===identity&&(!job.selection||['destination','account_id','group_url','category_id'].every(k=>job.selection[k]===target()[k]))&&(!acceptedGraphicSha||!job.graphic_sha256||acceptedGraphicSha===job.graphic_sha256)?job:null;}
function keepConnection(){localStorage.setItem(key+':connections:v1',JSON.stringify(connectionHistory));}
function syncConnection(){const button=$('connection-check'),note=$('connection-status');if(!button||!note)return;const mode=publicationCapabilities?.dedicated_readonly===true||publicationCapabilities?.dedicated_publication===true;button.hidden=!mode;note.hidden=!mode;button.disabled=!mode||!writesEnabled||busy||!!pending||!acceptedPublicationIdentity()||publicationCapabilities?.connection?.qualification_ready===false;const job=currentConnection(),again=$('connection-new');if(again){again.hidden=!mode||!job;again.disabled=button.disabled;}button.textContent=job?'Check connection result':'Check publishing connection';note.textContent=publicationCapabilities?.connection?.browser_start_pending===true?'The dedicated browser has not started. Exact Publish consent starts it and checks its account and destination.':publicationCapabilities?.connection?.qualification_ready===false?'The draft-preserving observer update is pending. Your existing login is kept.':job?.message||'This only checks the signed-in account, group and category. No upload or post.';}
function showConnection(job,identity,connectionId){if(publicationIdentity(job)!==identity||job.connection_id!==connectionId)throw Error('Connection result belongs to another accepted package.');const retained=connectionHistory[identity];if(!retained||retained.connection_id!==connectionId)throw Error('A newer connection check is retained.');if(acceptedPublicationIdentity()===identity&&acceptedGraphicSha&&job.graphic_sha256!==acceptedGraphicSha)throw Error('Connection result does not match the accepted graphic.');connectionHistory[identity]=job;keepConnection();syncConnection();}
async function restoreConnection(){const identity=acceptedPublicationIdentity(),job=currentConnection();if(!identity||!job?.connection_id)return;try{showConnection(await readNative('publication_connection_status',{connection_id:job.connection_id}),identity,job.connection_id);}catch(error){const note=$('connection-status');if(note)note.textContent=error.message;}}
async function checkConnection(fresh=false){if(publicationCapabilities?.dedicated_readonly!==true&&publicationCapabilities?.dedicated_publication!==true)throw Error('Dedicated connection checks are unavailable.');const identity=acceptedPublicationIdentity();if(!identity||pending)throw Error('Accept this exact package before checking its connection.');const old=currentConnection();if(old?.connection_id&&!fresh){showConnection(await readNative('publication_connection_status',{connection_id:old.connection_id}),identity,old.connection_id);return;}const selection={job_id:acceptedJob,...target(),timing:'now',when:null,timezone:'America/Chicago'};const review=await readNative('publication_review',selection);if(acceptedPublicationIdentity()!==identity||!['destination','account_id','group_url','category_id'].every(k=>selection[k]===target()[k]))throw Error('The accepted package or destination changed; no connection check was started.');const connectionId=operationId();connectionHistory[identity]={connection_id:connectionId,record_id:preview.id,record_version:preview.version,accepted_job_id:acceptedJob,graphic_sha256:acceptedGraphicSha,selection,state:'checking',message:'Checking the dedicated connection. No upload or post.'};keepConnection();syncConnection();try{const response=await fetch(nativeBase+'/tool',{signal:globalThis.AbortSignal?.timeout?.(45000),method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({tool:'content.simple.publication_connection',operation_id:connectionId,binding_id:nativeBinding,values:{selection,review_hash:review.review_hash}})});const value=await response.json();if(!response.ok)throw Error(value.error||'Connection check could not be confirmed.');if(value.binding_id&&value.binding_id!==nativeBinding)throw Error('The workspace changed.');showConnection(value,identity,connectionId);}catch(error){if(connectionHistory[identity]?.connection_id===connectionId){connectionHistory[identity]={...connectionHistory[identity],state:'unknown',message:'Connection result is unavailable. Check its saved result; nothing was posted.'};keepConnection();}throw error;}}
$('connection-check').onclick=()=>void guard(()=>checkConnection());$('connection-new').onclick=()=>void guard(()=>checkConnection(true));
for(const id of ['destination','post-now','schedule'])$(id).addEventListener('change',()=>{$('publication-consent').checked=false;syncPublishing();});
$('publication-consent').addEventListener('change',syncPublishing);
function keepPublication(){try{const identity=publicationIdentity(publicationAttempt);if(identity)publicationHistory[identity]=publicationAttempt;localStorage.setItem(key+':publications:v2',JSON.stringify(publicationHistory));}catch{throw Error('Could not keep this publication request safely. Nothing else was started.');}}
function syncOwnerPublication(){
 const job=currentPublication(),flow=$('dedicated-publish-flow');if(flow)flow.hidden=!job?.dedicated_execution||retryable(job);
 if(job?.state==='owner_reported'){
  $('owner-publish-flow').hidden=true;if(flow)flow.hidden=true;
  $('publish-status').textContent=job.message||'You reported publishing this exact item manually. Automatic publishing is stopped for this item.';
  $('destination-status').textContent=$('publish-status').textContent;
  $('post-link').hidden=true;return;
 }
 if(job?.dedicated_execution){
  $('owner-publish-flow').hidden=true;
  $('publish-status').textContent=job.message+
   (job.failure_phase?' Stopped at '+job.failure_phase.replaceAll('_',' ')+'.':'')+
   (job.failure_reason?' '+job.failure_reason:'')+
   (job.next_action?' '+job.next_action:'');
  const check=$('dedicated-publish-check');if(check){check.hidden=!(job.can_resume||job.needs_new_authority||job.can_reconcile);check.disabled=busy||!!pending||!!job.needs_new_authority&&(!$('publication-consent').checked||!accepted);check.textContent=job.needs_new_authority?'Renew approval and continue saved draft':job.can_resume?'Continue saved draft':'Check published result';}
  const link=$('post-link');link.hidden=true;
  if(job.state==='published'&&job.external_verified===true&&job.post_url){const url=new URL(job.post_url);if(url.origin==='https://www.skool.com'&&url.pathname.startsWith('/aiworkshop/')){link.href=url.href;link.hidden=false;}}
  return;
 }
 if(publicationCapabilities?.dedicated_readonly===true||publicationCapabilities?.dedicated_publication===true){$('owner-publish-flow').hidden=true;return;}
$('owner-publish-flow').hidden=!job||terminalPublication(job);$('post-link').hidden=true;
 if(!job)return;
 $('publish-status').textContent=job.message||'Checking this publication request…';
 $('owner-publish-finish').hidden=job.state!=='awaiting_owner_login';$('owner-publish-finish').disabled=busy||!accepted||!!pending;
 $('owner-publish-resume').hidden=true;$('owner-publish-resume').disabled=busy||!accepted||!!pending;
 $('owner-publish-cancel').hidden=!['awaiting_owner_login','expired'].includes(job.state);$('owner-publish-cancel').disabled=busy;
 $('owner-publish-check').hidden=terminalPublication(job);$('owner-publish-check').disabled=busy;
 $('owner-skool-link').hidden=job.state!=='awaiting_owner_login';
 if(job.state==='published'&&job.post_url){const url=new URL(job.post_url);if(url.origin==='https://www.skool.com'&&url.pathname.startsWith('/aiworkshop/')){$('post-link').href=url.href;$('post-link').hidden=false;}}
}
async function publicationCall(name,values,operation=operationId()){
 const response=await fetch(nativeBase+'/tool',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({tool:'content.simple.publication_'+name,operation_id:operation,binding_id:nativeBinding,values})});
 const value=await response.json();if(window.frameElement&&!window.frameElement.isConnected)throw Error('Content was closed. Check the saved publication result before continuing.');if(value.binding_id&&value.binding_id!==nativeBinding)throw Error('The workspace changed. Reopen Content.');if(!response.ok)throw Error(value.error||'Could not confirm this publication step. Check its result before another attempt.');return value;
}
function showPublication(job){
 const expected=acceptedPublicationIdentity();
 const retained=currentPublication();
 if(job.dedicated_execution&&retained?.dedicated_execution&&publicationIdentity(job)===publicationIdentity(retained)&&job.attempt_id!==retained.attempt_id){
  if(job.preflight_recovery_of!==retained.attempt_id||job.release_attempt_id!==retained.attempt_id||retained.preflight_recovery_of||(retained.package_sha256&&job.package_sha256!==retained.package_sha256))throw Error('Publication result is not the recorded continuation of this exact release. Nothing else was started.');
 }
 if(expected===publicationIdentity(job)&&acceptedGraphicSha&&job.graphic_sha256&&job.graphic_sha256!==acceptedGraphicSha)throw Error('The returned publication graphic does not match the accepted export. Nothing else was started.');
 if(job.needs_new_authority&&!retained?.needs_new_authority)$('publication-consent').checked=false;
 publicationAttempt=job;keepPublication();
 // A status read never changes the accepted item or artifact.
 if(publicationIdentity(job)!==expected){publicationAttempt=null;syncPublishing();return;}
 syncPublishing();
}
$('publish-button').onclick=()=>void guard(async()=>{if(publicationCapabilities?.dedicated_readonly===true)throw Error('Upload and posting are disabled; use the read-only connection check.');if(publicationCapabilities?.dedicated_publication===true){
 if(!accepted||!acceptedJob||pending)throw Error('Accept this exact package before publication.');
 if(currentPublication()&&!retryable(currentPublication())){syncOwnerPublication();return;}
 if($('schedule').checked||!$('post-now').checked)throw Error('Scheduling is unavailable. Choose Post now explicitly.');
 if(!$('publication-consent').checked)throw Error('Approve this exact package and dedicated browser use before publishing.');
 const identity=acceptedPublicationIdentity(),selection={job_id:acceptedJob,...target(),timing:'now',when:null,timezone:'America/Chicago'};
 const review=await readNative('publication_review',selection);
 if(acceptedPublicationIdentity()!==identity||!['destination','account_id','group_url','category_id'].every(k=>selection[k]===target()[k]))throw Error('The approved package or destination changed.');
 const attempt=operationId();publicationAttempt={attempt_id:attempt,record_id:preview.id,record_version:preview.version,accepted_job_id:acceptedJob,graphic_sha256:acceptedGraphicSha,dedicated_execution:true,state:'unknown',message:'Sending this exact approved package once. Check the retained result; never retry blindly.'};keepPublication();syncPublishing();
 showPublication(await publicationCall('begin',{selection,review_hash:review.review_hash,confirmed:true,execution_protocol:1,browser_consent:true},attempt));return;
 }

 if(!accepted||!acceptedJob||pending)throw Error('Accept the exact image and copy before publishing.');
 if(currentPublication()){syncOwnerPublication();return;}
 if(publicationCapabilities?.owner_guided!==true)throw Error('The owner sign-in publishing flow is unavailable.');
 const selection={job_id:acceptedJob,...target(),timing:'now',when:null,timezone:'America/Chicago'};
 const review=await readNative('publication_review',selection);const attempt=operationId();
 publicationAttempt={attempt_id:attempt,record_id:preview.id,record_version:preview.version,accepted_job_id:acceptedJob,state:'opening',message:'Preparing your approved post for personal sign-in.'};keepPublication();syncOwnerPublication();
 const result=await publicationCall('begin',{selection,review_hash:review.review_hash,confirmed:true},attempt);showPublication(result);
});
$('dedicated-publish-check').onclick=()=>void guard(async()=>{
 const job=currentPublication();if(!job?.dedicated_execution)return;
 let result=await publicationCall('status',{attempt_id:job.attempt_id});
 if(result.needs_new_authority===true&&job.needs_new_authority!==true){showPublication(result);status('Approval expired. Review this saved package and check fresh publication consent before renewing.');return;}
 if(result.can_resume===true||result.needs_new_authority===true){
  if(!accepted||pending||!$('publication-consent').checked)throw Error('Review this saved package and check publication consent before continuing.');
  const identity=acceptedPublicationIdentity(),selection={job_id:acceptedJob,...target(),timing:'now',when:null,timezone:'America/Chicago'};
  const review=await readNative('publication_review',selection);
  if(acceptedPublicationIdentity()!==identity||result.package_sha256!==job.package_sha256||currentPublication()?.attempt_id!==job.attempt_id||!['destination','account_id','group_url','category_id'].every(k=>selection[k]===target()[k])||!$('publication-consent').checked)throw Error('Approved package changed; preserved.');
  result=await publicationCall('begin',{selection,review_hash:review.review_hash,confirmed:true,execution_protocol:1,browser_consent:true},job.attempt_id);
 }else if(result.can_reconcile===true)result=await publicationCall('reconcile',{attempt_id:job.attempt_id});
 showPublication(result);
});
$('owner-publish-finish').onclick=()=>void guard(async()=>{if(publicationCapabilities?.dedicated_readonly===true)throw Error('Upload and posting are disabled; use the read-only connection check.');
 if(!currentPublication()||currentPublication().state!=='awaiting_owner_login'||pending)throw Error('Review this accepted package and sign in personally before continuing.');
 const id=publicationAttempt.attempt_id;publicationAttempt={...publicationAttempt,state:'submitting',message:'Checking your signed-in account, then publishing this approved post. Do not start another attempt.'};keepPublication();syncOwnerPublication();
 showPublication(await publicationCall('finish',{attempt_id:id,personal_login_confirmed:true,confirmed:true},id));
});
$('owner-publish-resume').onclick=()=>void guard(async()=>{throw Error('A previous submission cannot be replayed. Check its existing result.');});
$('owner-publish-cancel').onclick=()=>void guard(async()=>{if(!publicationAttempt)return;const job=await publicationCall('cancel',{attempt_id:publicationAttempt.attempt_id});status(job.message);publicationAttempt=null;keepPublication();$('owner-publish-flow').hidden=true;syncPublishing();});
$('owner-publish-check').onclick=()=>void guard(async()=>{if(publicationCapabilities?.dedicated_readonly===true)throw Error('Upload and posting are disabled; use the read-only connection check.');if(!currentPublication()||terminalPublication(currentPublication()))return;let job=await publicationCall('status',{attempt_id:publicationAttempt.attempt_id});if(job.state==='unknown')job=await publicationCall('reconcile',{attempt_id:job.attempt_id});showPublication(job);});
async function restorePublication(){await restoreConnection();publicationAttempt=currentPublication();if(publicationCapabilities?.dedicated_readonly===true){syncPublishing();return;}if(!publicationAttempt)return;if(publicationAttempt.state==='owner_reported'){syncPublishing();return;}try{const job=await publicationCall('status',{attempt_id:publicationAttempt.attempt_id});if(job.queue_archived===true){publicationAttempt=job;keepPublication();publicationAttempt=null;$('owner-publish-flow').hidden=true;syncPublishing();status('Previous attempt is archived. Your accepted preview is kept; no post was retried.');return;}showPublication(job);}catch(error){$('publish-status').textContent=error.message;syncOwnerPublication();}}

async function loadCapabilities(){const value=await readNative('capabilities');publicationCapabilities=value.publication;realImages=value.workflow_version===2&&value.generation?.available===true;if(realImages){$('scope-note').textContent=value.publication?.dedicated_publication?'Image creation is ready. Review and accept your package; approve publication separately.':value.publication?.dedicated_readonly?'Image creation is ready. Generate and review your preview; publishing is checked separately.':value.publication?.owner_guided?'Review your image and copy before accepting. Publishing continues with your personal Skool sign-in.':'Review your image and copy before accepting. AI Workshop posting is not connected yet.';$('image-mode-note').textContent='1536 × 1024';}else{$('scope-note').textContent=value.workflow_version!==2?'Content is updating. Reopen it shortly.':(value.generation?.reason||'Image creation is unavailable. Your draft is kept.');}if(!writesEnabled)$('scope-note').textContent='Content is read-only. Your saved ideas are kept.';syncPublishing();syncCreation();capFailed=!realImages;}
async function initialize(){
 if(initializationBusy||busy)return;
 initializationBusy=true;$('retry-loading').disabled=true;
 const reads=[];
 if(seedFailed)reads.push(start().then(()=>{seedFailed=false;}).catch(error=>{seedFailed=true;seedErrorMessage=error.message;status(error.message);}));
 if(capFailed)reads.push(loadCapabilities().catch(()=>{capFailed=true;realImages=false;$('scope-note').textContent='Image creation could not be checked. Your draft is kept.';$('publish-status').textContent='Publishing availability could not be checked.';syncCreation();syncPublishing();}));
 try{await Promise.allSettled(reads);}finally{
  initializationBusy=false;$('retry-loading').disabled=false;$('retry-loading').hidden=!seedFailed&&!capFailed;
  if(seedFailed||capFailed)status(seedFailed?(seedErrorMessage||'Your saved idea could not be loaded. Your text is kept; retry loading.'):'Image creation is unavailable or could not be checked. Your text is kept; retry loading.');
  if(pending){$('check-result').hidden=false;status('Could not confirm the previous save. Your draft is kept; check its result.');}
  syncCreation();
 }
}
$('retry-loading').onclick=initialize;
void initialize().then(restorePublication);


$('check-result').onclick=()=>void guard(async()=>{
 const seed=await readNative('seed');offerRetainedGraphic(seed);const done=await restoreCompletedPending(seed,true);
 if(!done)status('The original request is still running or its outcome is unknown. Your draft is kept; nothing was resent.');
});

for(const id of ['destination','account','category'])$(id).addEventListener('change',()=>{retain();if(preview&&writesEnabled)void guard(async()=>{await readNative('selection_save',{id:preview.id,version:preview.version,selection:target()});status('Destination saved with this preview. Nothing was posted.');});});

function historyBase(){return preview||savedPreview;}
$('history-load').onclick=()=>void guard(async()=>{
 const current=historyBase();if(!current)throw Error('Load the current saved preview first.');
 const result=await readNative('history',{id:current.id});
 $('history-select').replaceChildren(...result.previews.map(row=>{const option=document.createElement('option');option.value=row.operation_id;option.textContent='Version '+row.version+' · '+row.headline+' · '+row.preview_hash.slice(0,12);return option;}));
 historicalPreview=null;$('history-detail').hidden=true;$('history-restore').disabled=true;
 status('Choose a saved version, then Review selected. Nothing was changed.');
});
$('history-select').onchange=()=>{historicalPreview=null;$('history-detail').hidden=true;$('history-restore').disabled=true;};
$('history-review').onclick=()=>void guard(async()=>{
 const current=historyBase(),operation=$('history-select').value;
 if(!current||!operation)throw Error('Choose a retained preview first.');
 const result=await readNative('history',{id:current.id,operation_id:operation});
 historicalPreview=result.preview;$('history-image').src='data:image/png;base64,'+historicalPreview.png_base64;
 $('history-copy').textContent=historicalPreview.copy;
 $('history-hashes').textContent='Saved version '+historicalPreview.version+' · image SHA256 '+historicalPreview.graphic_sha256+' · rendered PNG SHA256 '+historicalPreview.preview_png_sha256;
 $('history-detail').hidden=false;$('history-restore').disabled=!!pending;
 status('Historical preview only. Restore explicitly to create a new review version; Accept and publication remain separate.');
});
$('history-restore').onclick=()=>void guard(async()=>{
 const current=historyBase(),selected=historicalPreview;
 if(!current||!selected||selected.id!==current.id||selected.operation_id!==$('history-select').value)throw Error('Review the selected historical preview first.');
 const result=await request('preview',{brief:fields(),base:{id:current.id,version:current.version},selection:target(),image_revision:false,restore_operation:selected.operation_id});
 editorPackage={id:result.id,version:result.version,preview_hash:result.preview_hash};editorFresh=false;
 const brief=result.restored_brief;$('headline').value=result.headline;$('context').value=brief.context;$('mood').value=brief.mood;
 $('style-mode').value=brief.style==='Bones workshop'?'bones':brief.reference_png?'reference':'new';$('style-description').value=brief.style;
 reference=brief.reference_png||'';$('comment').value='';styleFields();showPreview(result);savedPreview=result;historicalPreview=null;
 $('history-detail').hidden=true;retain();status(result.notice);
});
$('restore-preview').onclick=()=>{if(savedPreview){const copy=$('copy').value;showPreview(savedPreview);$('copy').value=copy;dirty();$('restore-preview').hidden=true;status('Saved image shown. Your changes need a fresh preview before accepting.');}};

let reconcilingOnReturn=false;
async function reconcileOnReturn(){
 if(!loaded||initializationBusy||reconcilingOnReturn)return;
 reconcilingOnReturn=true;
 try{await refreshShared();if(!busy)await loadCapabilities();}catch(error){status(error.message);}finally{reconcilingOnReturn=false;}
}
window.addEventListener?.('pageshow',()=>void reconcileOnReturn());
document.addEventListener?.('visibilitychange',()=>{if(document.visibilityState==='visible')void reconcileOnReturn();});

window.addEventListener?.('message',event=>{if(event.source===window.parent&&event.origin===window.location.origin&&event.data?.type==='biggy.content.resume.v1')void reconcileOnReturn();});


// Read-only availability refresh. Never reload the document, change acceptance,
// issue browser consent, reconcile an attempt, or dispatch publication.
let publishingAvailabilityRefreshing=false;
async function refreshPublishingAvailability(){
 if(!loaded||busy||initializationBusy||publishingAvailabilityRefreshing||document.visibilityState!=='visible')return;
 if(window.frameElement&&!window.frameElement.getClientRects().length)return;
 publishingAvailabilityRefreshing=true;
 try{await loadCapabilities();}
 catch(error){
  if(publicationCapabilities){publicationCapabilities={...publicationCapabilities,destinations:(publicationCapabilities.destinations||[]).map(row=>({...row,available:false,reason:'Publishing availability could not be confirmed. Your saved package is kept.'}))};syncPublishing();}
 }
 finally{publishingAvailabilityRefreshing=false;}
}
window.setInterval?.(()=>void refreshPublishingAvailability(),15000);

window.addEventListener('beforeunload',event=>{if(editorDirty||editorSave){event.preventDefault();event.returnValue='';}});
let sharedTimer=null;function armSharedPolling(){if(sharedTimer!==null)clearInterval(sharedTimer);sharedTimer=setInterval(()=>void refreshShared().catch(error=>status(error.message)),2000);}armSharedPolling();
window.addEventListener('pagehide',()=>{clearInterval(sharedTimer);sharedTimer=null;clearTimeout(editorTimer);});
window.addEventListener('pageshow',()=>{pageActive=true;armSharedPolling();if(editorDirty&&!editorSave&&!editorConflict)retain();});
