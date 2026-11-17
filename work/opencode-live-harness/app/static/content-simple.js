'use strict';
const $=id=>document.getElementById(id);
function operationId(){if(crypto.randomUUID)return crypto.randomUUID();const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;const h=[...bytes].map(x=>x.toString(16).padStart(2,'0')).join('');return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);}
const nativeBase=document.querySelector('meta[name=content-base]')?.content||'';
const nativeBinding=document.querySelector('meta[name=content-binding]')?.content||'';
const key='content-simple:'+nativeBinding;
let savedPreview=null;
let typedBeforeLoad=false,initializationBusy=false,seedFailed=true,capFailed=true,seedErrorMessage='';
let preview=null,accepted=false,busy=false,loaded=false,reference='',comments=[];
let acceptedJob=null,publicationCapabilities=null,realImages=false;
let publicationAttempt=null;try{publicationAttempt=JSON.parse(localStorage.getItem(key+':publication')||'null');}catch{}
const writesEnabled=document.querySelector('meta[name=content-writes]')?.content!=='0';
function syncCreation(){const unavailable=!loaded||!realImages||!writesEnabled;for(const id of ['generate','revise'])$(id).disabled=!!pending||unavailable;if(!writesEnabled)$('accept').disabled=true;}
let pending=null;
try{pending=JSON.parse(localStorage.getItem(key+':pending')||'null');}catch{}
function status(message){$('status').textContent=message;$('action-status').textContent=message;}
function selectedStyle(){return $('style-mode').value==='bones'?'Bones workshop':$('style-description').value.trim();}
function fields(){return {headline:$('headline').value,context:$('context').value,style:selectedStyle(),mood:$('mood').value,copy:$('copy').value||$('context').value,comment:$('comment').value,reference_png:reference};}
function target(){return {destination:$('destination').value,account_id:$('account').value,group_url:'https://www.skool.com/aiworkshop',category_id:$('category').value};}
function retain(){if(!loaded)return;try{localStorage.setItem(key,JSON.stringify({headline:$('headline').value,context:$('context').value,mood:$('mood').value,mode:$('style-mode').value,description:$('style-description').value,copy:$('copy').value,comment:$('comment').value,comments,selection:target()}));}catch{status('Browser draft storage unavailable. Keep this tab open or copy your text.');}}
function dirty(){if(!loaded){typedBeforeLoad=true;return;}accepted=false;$('accept').disabled=true;$('accepted').hidden=true;$('download').hidden=true;$('publication').hidden=true;if(preview)$('stage').textContent='Changes need a fresh preview';retain();}
function styleFields(){const mode=$('style-mode').value;$('bones-reference').hidden=mode!=='bones';$('reference-fields').hidden=mode!=='reference';$('style-fields').hidden=mode==='bones';}
function showPreview(result){preview=result;accepted=false;$('preview-kind').textContent=result.mock?'SAMPLE IMAGE · NOT GENERATED':'Generated preview';$('copy-hint').textContent=result.mock?'Your Context starts the draft copy. Edit it before accepting.':'Edit the post copy or comment to revise the image.';$('empty').hidden=true;$('preview').hidden=false;$('graphic').src='data:image/png;base64,'+result.png_base64;$('review-headline').textContent=result.headline;$('copy').value=result.copy;$('stage').textContent=result.mock?'Review sample preview':'Review preview';$('accept').disabled=false;$('accepted').hidden=true;$('download').hidden=true;$('comments').replaceChildren(...comments.map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));}
async function request(action,values,extra={}){
 if(pending)throw Error('Could not confirm the previous save. Your draft is kept; saving is paused.');
 const packet={operation_id:operationId(),values,...extra};pending={action,packet};try{localStorage.setItem(key+':pending',JSON.stringify({action,packet}));}catch{pending=null;throw Error('Could not keep this request safely. Try a smaller reference image.');}
 const tools={preview:'preview',accept:'accept','selection-save':'selection_save','publication-review':'publication_review',publication:'publish'};
 const payload={tool:'content.simple.'+tools[action],operation_id:packet.operation_id,binding_id:nativeBinding,values:action==='publication'?{selection:values,...extra}:values};
 const response=await fetch(nativeBase+'/tool',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify(payload)});
 const result=await response.json();if(window.frameElement&&!window.frameElement.isConnected)throw Error('Content was closed. The result is retained.');if(result.binding_id&&result.binding_id!==nativeBinding)throw Error('The workspace changed. Reopen Content.');if(response.ok&&action==='accept')localStorage.setItem(key+':accepted',JSON.stringify({action,packet}));if(response.ok||result.no_external_action===true){pending=null;localStorage.removeItem(key+':pending');}if(!response.ok)throw Error(result.error||'Could not complete this step. Your draft is kept.');return result;
}
async function guard(action){if(busy)return;busy=true;$('generate').textContent='Working…';document.querySelectorAll('button,input,textarea,select').forEach(b=>b.disabled=true);try{await action();}catch(error){status(error.message);}finally{busy=false;$('generate').textContent='Generate preview';document.querySelectorAll('button,input,textarea,select').forEach(b=>b.disabled=false);$('check-result').hidden=!pending;$('generate').disabled=!!pending;$('revise').disabled=!!pending;$('accept').disabled=!!pending||!preview||accepted||$('stage').textContent==='Changes need a fresh preview';syncPublishing();syncCreation();}}
async function generate(){
 const brief=fields();if($('style-mode').value==='reference'&&!reference)throw Error('Choose your PNG reference first.');if(!brief.style)throw Error('Describe the graphical style.');
 const comment=brief.comment;status('Creating your preview…');
 const result=await request('preview',{brief,base:preview?{id:preview.id,version:preview.version}:null,selection:target()});
 if(comment)comments.push(comment);showPreview(result);$('comment').value='';retain();status('Your image and draft copy are ready. Review, comment to revise, or Accept.');
}
$('brief-form').addEventListener('submit',event=>{event.preventDefault();void guard(generate);});
$('revise').onclick=()=>void guard(generate);
$('accept').onclick=()=>void guard(async()=>{if(!preview)throw Error('Generate and review a preview first.');status('Saving your accepted preview…');const result=await request('accept',{id:preview.id,version:preview.version,preview_hash:preview.preview_hash,confirmed:true,selection:target()});accepted=true;acceptedJob=result.job_id;$('publication').hidden=false;syncPublishing();$('stage').textContent='Accepted';$('accepted').textContent=result.message;$('accepted').hidden=false;$('download').href=nativeBase+'/artifact?job_id='+encodeURIComponent(result.job_id);$('download').download='accepted-content.png';$('download').hidden=false;status('Your accepted image and copy are saved here. Nothing was published.');});
for(const id of ['headline','context','mood','style-description','copy','comment'])$(id).addEventListener('input',dirty);
$('style-mode').addEventListener('change',()=>{styleFields();dirty();});
$('reference-file').addEventListener('change',()=>void guard(async()=>{const file=$('reference-file').files[0];if(!file)return;if(file.type!=='image/png'||file.size>4*1024*1024)throw Error('Choose a PNG up to 4 MB.');reference=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});$('reference-thumb').src='data:image/png;base64,'+reference;$('reference-thumb').hidden=false;dirty();status('Reference selected. Generate a preview when ready.');}));
async function readNative(name,values={}){const response=await fetch(nativeBase+'/tool',{signal:['seed','capabilities','outcome'].includes(name)?globalThis.AbortSignal?.timeout?.(20000):undefined,method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({tool:'content.simple.'+name,operation_id:operationId(),binding_id:nativeBinding,values})});const value=await response.json();if(window.frameElement&&!window.frameElement.isConnected)throw Error('Content was closed. Reopen it to continue.');if(!response.ok)throw Error(value.error||'Content is unavailable.');if(value.binding_id&&value.binding_id!==nativeBinding)throw Error('The workspace changed. Reopen Content.');return value;}
async function restoreCompletedPending(seed,preserveInput=false,acceptedReference=null){
 const retained=acceptedReference||(pending?.packet?pending:{action:pending?.action,packet:pending});
 if(!retained.packet?.operation_id||!['accept','preview'].includes(retained.action))return false;
 const value=await readNative('outcome',{operation_id:retained.packet.operation_id,action:retained.action,values:retained.packet.values});
 if(value.state!=='complete')return false; // Read only: never regenerate or recover a mutation on startup.
 if(acceptedReference&&(!seed.saved_preview||value.result.id!==seed.saved_preview.id||value.result.version!==seed.saved_preview.version))return false;
 const current=pending?.packet?pending:{packet:pending};
 if(!acceptedReference&&current.packet?.operation_id!==retained.packet.operation_id)return false;
 const result=value.result;pending=null;localStorage.removeItem(key+':pending');$('check-result').hidden=true;
 if(retained.action==='accept'){
  localStorage.setItem(key+':accepted',JSON.stringify(retained));
  const saved=seed.saved_preview;
  const matches=!preserveInput&&saved&&saved.id===result.id&&saved.version===result.version&&$('headline').value===saved.headline&&$('copy').value===saved.copy&&$('context').value===seed.context&&$('mood').value===seed.mood&&selectedStyle()===seed.style&&!$('comment').value.trim();
  if(matches){showPreview(saved);accepted=true;acceptedJob=result.job_id;$('stage').textContent='Accepted';$('accepted').textContent=result.message;$('accepted').hidden=false;$('publication').hidden=false;}
  else{accepted=false;savedPreview=saved||savedPreview;if(saved){preview=saved;$('graphic').src='data:image/png;base64,'+saved.png_base64;$('empty').hidden=true;$('preview').hidden=false;$('review-headline').textContent=saved.headline;}$('restore-preview').hidden=!savedPreview;$('stage').textContent='Changes need a fresh preview';}
  $('download').href=nativeBase+'/artifact?job_id='+encodeURIComponent(result.job_id);$('download').hidden=false;
  status(matches?'Your accepted image and copy are saved. Nothing was regenerated.':'Your previous save completed. Your current edits are kept; review them before accepting.');
 }else{
  const brief=retained.packet.values?.brief;
  if(!preserveInput&&brief&&$('headline').value===brief.headline&&$('context').value===brief.context){showPreview(result);status('Your saved preview is restored. Nothing was regenerated.');}
  else{savedPreview=result;$('restore-preview').hidden=false;status('Your saved preview is available. Your current edits are kept.');}
 }
 syncCreation();syncPublishing();return true;
}
async function start(){if(loaded)return;const seed=await readNative('seed');if(typedBeforeLoad){loaded=true;styleFields();savedPreview=seed.saved_preview||null;if(pending)await restoreCompletedPending(seed,true);$('restore-preview').hidden=!savedPreview;$('check-result').hidden=!pending;syncCreation();status(pending?'Could not confirm the previous save. Your draft is kept; check its result.':'Your text is kept. Generate a fresh preview when ready.');return;}let draft=null;try{draft=JSON.parse(localStorage.getItem(key)||'null');}catch{}$('headline').value=draft?.headline??seed.headline;$('context').value=draft?.context??seed.context;$('mood').value=draft?.mood??seed.mood;$('style-mode').value=draft?.mode??(seed.style==='Bones workshop'?'bones':'new');$('style-description').value=draft?.description??(seed.style==='Bones workshop'?'':seed.style);$('copy').value=draft?.copy??seed.copy??'';$('comment').value=draft?.comment??'';comments=draft?.comments??[];const selected=draft?.selection??seed.selection;if(selected){$('destination').value=selected.destination;$('account').value=selected.account_id;$('category').value=selected.category_id;}styleFields();loaded=true;syncCreation();$('accept').disabled=true;savedPreview=seed.saved_preview||null;if(pending&&await restoreCompletedPending(seed,false))return;if(!pending){let priorAccepted=null;try{priorAccepted=JSON.parse(localStorage.getItem(key+':accepted')||'null');}catch{}if(priorAccepted&&await restoreCompletedPending(seed,false,priorAccepted))return;}if(savedPreview&&!pending){const same=!draft||(draft.headline===seed.headline&&draft.context===seed.context&&(draft.copy||draft.context)===seed.copy&&draft.mood===seed.mood&&!draft.comment?.trim()&&(draft.mode==='bones'?seed.style==='Bones workshop':draft.description===seed.style));if(same){showPreview(savedPreview);status(savedPreview.notice||'Your saved preview is ready to review.');return;}$('restore-preview').hidden=false;}if(pending){$('generate').disabled=true;$('revise').disabled=true;$('check-result').hidden=false;status('Could not confirm the previous save. Your draft is kept; saving is paused.');return;}status(draft?'Your draft is restored. Preview it before accepting.':'Your saved idea is ready to review.');}


function syncPublishing(){
 const selected=publicationCapabilities?.destinations?.find(row=>row.id===$('destination').value);
 const accounts=(selected?.accounts||[]).filter(account=>account.verified===true||account.inspected===true),priorAccount=$('account').value;
 $('account').replaceChildren(...(accounts.length?accounts:[{id:'',label:'No verified publishing account'}]).map(account=>{const option=document.createElement('option');option.value=account.id;option.textContent=account.label;return option;}));
 if(accounts.some(account=>account.id===priorAccount))$('account').value=priorAccount;
 $('destination').disabled=busy||!writesEnabled||!!publicationAttempt;$('account').disabled=!accounts.length||busy||!writesEnabled||!!publicationAttempt;$('category').disabled=busy||!writesEnabled||!!publicationAttempt;
 const guided=publicationCapabilities?.owner_guided===true&&$('destination').value==='ai-workshop-bones';
 const destinationNote=$('destination-status');if(destinationNote)destinationNote.textContent=guided?'Approve each exact package, then verify the current Skool account before posting.':selected?.reason||'Publishing availability is being checked.';
 $('publish-button').disabled=!writesEnabled||!!pending||busy||!accepted||!(selected?.available||guided)||!accounts.some(a=>a.verified===true||guided&&a.inspected===true)||!!publicationAttempt;
 $('schedule').disabled=guided||busy||!writesEnabled;if(guided){$('schedule').checked=false;$('post-now').checked=true;}
 $('publish-status').textContent=guided?'Publishing requires your approval and you signing in personally on Skool.':selected?.reason||(!selected?'Publishing availability could not be checked.':'Review the account and timing before publishing.');
 $('schedule-fields').hidden=!$('schedule').checked;
 if(!selected?.available)$('post-link').hidden=true;syncOwnerPublication();
}
for(const id of ['destination','post-now','schedule'])$(id).addEventListener('change',syncPublishing);
function keepPublication(){try{if(publicationAttempt)localStorage.setItem(key+':publication',JSON.stringify(publicationAttempt));else localStorage.removeItem(key+':publication');}catch{throw Error('Could not keep this publication request safely. Nothing else was started.');}}
function syncOwnerPublication(){
 const job=publicationAttempt;$('owner-publish-flow').hidden=!job;
 if(!job)return;
 $('publish-status').textContent=job.message||'Checking this publication request…';
 $('owner-publish-finish').hidden=job.state!=='awaiting_owner_login';$('owner-publish-finish').disabled=busy||!accepted||!!pending;
 $('owner-publish-resume').hidden=!job.can_resume;$('owner-publish-resume').disabled=busy||!accepted||!!pending;
 $('owner-publish-cancel').hidden=!['awaiting_owner_login','expired'].includes(job.state);$('owner-publish-cancel').disabled=busy;
 $('owner-publish-check').hidden=['published','cancelled','expired'].includes(job.state);$('owner-publish-check').disabled=busy;
 $('owner-skool-link').hidden=job.state!=='awaiting_owner_login';
 if(job.state==='published'&&job.post_url){const url=new URL(job.post_url);if(url.origin==='https://www.skool.com'&&url.pathname.startsWith('/aiworkshop/')){$('post-link').href=url.href;$('post-link').hidden=false;}}
}
async function publicationCall(name,values,operation=operationId()){
 const response=await fetch(nativeBase+'/tool',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({tool:'content.simple.publication_'+name,operation_id:operation,binding_id:nativeBinding,values})});
 const value=await response.json();if(window.frameElement&&!window.frameElement.isConnected)throw Error('Content was closed. Check the saved publication result before continuing.');if(value.binding_id&&value.binding_id!==nativeBinding)throw Error('The workspace changed. Reopen Content.');if(!response.ok)throw Error(value.error||'Could not confirm this publication step. Check its result before another attempt.');return value;
}
function showPublication(job){
 publicationAttempt=job;
 const same=preview&&job.record_id===preview.id&&job.record_version===preview.version&&$('headline').value===preview.headline&&$('copy').value===preview.copy&&$('stage').textContent!=='Changes need a fresh preview';
 if(same&&job.accepted_job_id&&!pending){accepted=true;acceptedJob=job.accepted_job_id;$('publication').hidden=false;$('stage').textContent='Accepted';$('accept').disabled=true;}
 keepPublication();syncPublishing();
}
$('publish-button').onclick=()=>void guard(async()=>{
 if(!accepted||!acceptedJob||pending)throw Error('Accept the exact image and copy before publishing.');
 if(publicationAttempt){syncOwnerPublication();return;}
 if(publicationCapabilities?.owner_guided!==true)throw Error('The owner sign-in publishing flow is unavailable.');
 const selection={job_id:acceptedJob,...target(),timing:'now',when:null,timezone:'America/Chicago'};
 const review=await readNative('publication_review',selection);const attempt=operationId();
 publicationAttempt={attempt_id:attempt,state:'opening',message:'Preparing your approved post for personal sign-in.'};keepPublication();syncOwnerPublication();
 const result=await publicationCall('begin',{selection,review_hash:review.review_hash,confirmed:true},attempt);showPublication(result);
});
$('owner-publish-finish').onclick=()=>void guard(async()=>{
 if(!publicationAttempt||publicationAttempt.state!=='awaiting_owner_login'||!accepted||pending)throw Error('Review this accepted package and sign in personally before continuing.');
 const id=publicationAttempt.attempt_id;publicationAttempt={...publicationAttempt,state:'submitting',message:'Checking your signed-in account, then publishing this approved post. Do not start another attempt.'};keepPublication();syncOwnerPublication();
 showPublication(await publicationCall('finish',{attempt_id:id,personal_login_confirmed:true,confirmed:true},id));
});
$('owner-publish-resume').onclick=()=>void guard(async()=>{if(!publicationAttempt?.can_resume||!accepted||pending)throw Error('Check the existing result and review the accepted post first.');showPublication(await publicationCall('resume',{attempt_id:publicationAttempt.attempt_id,confirmed:true,personal_login_confirmed:true}));});
$('owner-publish-cancel').onclick=()=>void guard(async()=>{if(!publicationAttempt)return;const job=await publicationCall('cancel',{attempt_id:publicationAttempt.attempt_id});status(job.message);publicationAttempt=null;keepPublication();$('owner-publish-flow').hidden=true;syncPublishing();});
$('owner-publish-check').onclick=()=>void guard(async()=>{if(!publicationAttempt)return;let job=await publicationCall('status',{attempt_id:publicationAttempt.attempt_id});if(job.state==='unknown')job=await publicationCall('reconcile',{attempt_id:job.attempt_id});showPublication(job);});
async function restorePublication(){if(!publicationAttempt)return;try{const job=await publicationCall('status',{attempt_id:publicationAttempt.attempt_id});if(job.queue_archived===true){publicationAttempt=null;keepPublication();$('owner-publish-flow').hidden=true;syncPublishing();status('Previous attempt is archived. Your accepted preview is kept; no post was retried.');return;}showPublication(job);}catch(error){$('publish-status').textContent=error.message;syncOwnerPublication();}}

async function loadCapabilities(){const value=await readNative('capabilities');publicationCapabilities=value.publication;realImages=value.workflow_version===2&&value.generation?.available===true;if(realImages){$('scope-note').textContent=value.publication?.owner_guided?'Review your image and copy before accepting. Publishing continues with your personal Skool sign-in.':'Review your image and copy before accepting. AI Workshop posting is not connected yet.';$('image-mode-note').textContent='1536 × 1024';}else{$('scope-note').textContent=value.workflow_version!==2?'Content is updating. Reopen it shortly.':(value.generation?.reason||'Image creation is unavailable. Your draft is kept.');}if(!writesEnabled)$('scope-note').textContent='Content is read-only. Your saved ideas are kept.';syncPublishing();syncCreation();capFailed=!realImages;}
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
 const retained=pending?.packet?pending:{action:pending?.action,packet:pending};
 if(!retained.packet?.operation_id)throw Error('The saved request needs review. Your draft is kept.');
 let value=await readNative('outcome',{operation_id:retained.packet.operation_id,action:retained.action||'preview',values:retained.packet.values});
 if(value.state==='pending'&&retained.action==='accept')value=await readNative('accept_recover',{operation_id:retained.packet.operation_id,values:retained.packet.values});
 if(value.state!=='complete'){status(value.state==='pending'?'Your preview is still being prepared.':'Could not find a saved result. Your draft is kept.');return;}
 const result=value.result;pending=null;localStorage.removeItem(key+':pending');
 if(retained.action==='accept')localStorage.setItem(key+':accepted',JSON.stringify(retained));
 if(retained.action==='accept'){accepted=true;acceptedJob=result.job_id;$('accepted').textContent=result.message;$('accepted').hidden=false;$('publication').hidden=false;$('stage').textContent='Accepted';$('download').href=nativeBase+'/artifact?job_id='+encodeURIComponent(result.job_id);$('download').hidden=false;}
 else showPreview(result);
 $('check-result').hidden=true;status('Your saved result is ready to review.');
});

for(const id of ['destination','account','category'])$(id).addEventListener('change',()=>{retain();if(preview&&writesEnabled)void guard(async()=>{await readNative('selection_save',{id:preview.id,version:preview.version,selection:target()});status('Destination saved with this preview. Nothing was posted.');});});

$('restore-preview').onclick=()=>{if(savedPreview){const copy=$('copy').value;showPreview(savedPreview);$('copy').value=copy;dirty();$('restore-preview').hidden=true;status('Saved image shown. Your changes need a fresh preview before accepting.');}};

async function reconcileOnReturn(){
 if(!loaded||busy||initializationBusy)return;
 try{if(pending){const seed=await readNative('seed');await restoreCompletedPending(seed,typedBeforeLoad);}await loadCapabilities();}catch(error){status(error.message);}
}
window.addEventListener?.('pageshow',()=>void reconcileOnReturn());
document.addEventListener?.('visibilitychange',()=>{if(document.visibilityState==='visible')void reconcileOnReturn();});
