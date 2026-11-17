/* Structured generated goals; owner text is always displayed verbatim. */
export function renderGoalContent(box,value){
 box.replaceChildren();
 if(value.owner_edit_present){box.textContent=value.display_text||'';return;}
 const text=value.display_text||'No goal prepared for this date.';
 let list=null;
 for(const raw of text.split('\n')){
  const line=raw.trim();if(!line)continue;
  if(/^(Priorities|Blockers|Ready|Unfinished):?$/.test(line)){
   const heading=document.createElement('h3');heading.textContent=line.replace(/:$/,'');box.append(heading);list=null;
  }else if(/^[•-] /.test(line)){
   if(!list){list=document.createElement('ul');box.append(list);}
   const item=document.createElement('li');item.textContent=line.slice(2);list.append(item);
  }else{const paragraph=document.createElement('p');paragraph.textContent=line;box.append(paragraph);list=null;}
 }
}
/* Existing Daily dialog; original note, Office and Calendar handlers stay intact. */
export function mountDailyGoal({box,section,dateInput,dialog}) {
 let record=null,pending=null,dirty=false,generation=0;
 section.__dailyGoalHasUnsaved=()=>dirty||!!pending;
 box.tabIndex=0;box.setAttribute('role','region');box.setAttribute('aria-label',"Today's Goal");
 const status=document.createElement('p');status.className='daily-goal-status';status.setAttribute('role','status');
 const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Review or edit goal';details.append(summary);
 const suggestion=document.createElement('p');suggestion.className='daily-goal-suggestion';
 const input=document.createElement('textarea');input.setAttribute('aria-label',"Edit of Today's Goal");input.maxLength=8000;input.rows=4;
 const save=document.createElement('button');save.type='button';save.textContent='Save goal';
 const check=document.createElement('button');check.type='button';check.textContent='Check saved result';check.hidden=true;
 const refresh=document.createElement('button');refresh.type='button';refresh.textContent='Refresh saved goal';
 details.append(suggestion,input,save,check,refresh);section.append(status,details);
 const key='biggy.daily.goal.pending.v1';
 function retain(){sessionStorage.setItem(key,JSON.stringify(pending));}
 function render(value){
  if(value?.schema!=='biggy.daily.goal.v1'||value.profile!=='biggy'||value.date!==dateInput.value)throw Error('Refresh the goal before saving.');
  record=value;renderGoalContent(box,value);
  suggestion.textContent=value.owner_edit_present&&value.generated?'Smedley suggestion: '+value.generated.text:'';
  if(!dirty)input.value=value.display_text;
  const prepared=value.generated;
  const observed=prepared?.observed_at;
  const stamp=observed&&Number.isFinite(Date.parse(observed))?new Date(observed).toLocaleString():null;
  const gaps=prepared?.coverage?.gaps;
  status.textContent=value.owner_edit_present?'Your saved goal is shown.'
    :prepared?'Goal prepared for '+value.date+(stamp?' from sources observed '+stamp:'; source time unavailable')
      +(Array.isArray(gaps)&&gaps.length?' · coverage partial.':'.')
    :'No goal prepared yet.';
  save.disabled=!!pending;check.hidden=!pending;
 }
 async function response(url,options){const result=await fetch(url,{credentials:'same-origin',...options});const value=await result.json();if(!result.ok){const error=Error(result.status===409?'The saved goal changed. Refresh before saving.':result.status===403?'You do not have access to save this goal.':'Goal unavailable. Please try again.');error.noEffect=result.status===409&&value.effect_started===false;throw error;}return value;}
 async function load(){
  if(dirty||pending){status.textContent='Unsaved text or an unresolved save is retained. Check or save it before changing dates.';return;}
  const ticket=++generation;record=null;save.disabled=true;
  try{const value=await response('/api/biggy/pa/daily-goal?'+new URLSearchParams({date:dateInput.value}));if(ticket===generation)render(value);}catch(error){if(ticket===generation)status.textContent=error.message;}
 }
 input.addEventListener('input',()=>{dirty=true;});
 input.addEventListener('keydown',event=>{if(event.key!=='Escape')event.stopPropagation();});
 async function accept(receipt){
  if(!pending||receipt?.schema!=='biggy.daily.goal.receipt.v1'||receipt.state!=='saved'||receipt.operation_id!==pending.request.operation_id||receipt.payload_hash!==pending.hash||receipt.binding_id!==pending.request.binding_id)throw Error('Save not confirmed. Check saved result.');
  pending=null;retain();dirty=false;render(receipt.record);
 }
 save.addEventListener('click',async()=>{
  if(!record||pending)return;
  if(record.date!==dateInput.value){status.textContent='Return to the original date or refresh the saved goal before saving.';return;}
  const request={operation_id:crypto.randomUUID(),binding_id:record.binding_id,store_identity:record.store_identity,date:record.date,revision:record.revision,owner_revision:record.owner_revision,action:'owner_edit',text:input.value};
  const canonical=value=>JSON.stringify(Object.fromEntries(Object.entries(value).sort(([a],[b])=>a.localeCompare(b))));
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(canonical(request))))).map(b=>b.toString(16).padStart(2,'0')).join('');
  pending={request,hash};try{retain();}catch{pending=null;status.textContent='Your draft could not be saved. Nothing was submitted.';return;}
  save.disabled=true;check.hidden=false;
  try{await accept(await response('/api/biggy/pa/daily-goal',{method:'POST',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify(request)}));}
  catch(error){if(error.noEffect){pending=null;retain();record=null;check.hidden=true;status.textContent=error.message+' Your draft is retained. Use Refresh saved goal before saving again.';}else status.textContent=error.message+' Your draft is kept; use Check saved result.';}
 });
 refresh.addEventListener('click',async()=>{if(pending){status.textContent='Check the unresolved save first.';return;}try{render(await response('/api/biggy/pa/daily-goal?'+new URLSearchParams({date:dateInput.value})));}catch(error){status.textContent=error.message;}});
 check.addEventListener('click',async()=>{if(!pending)return;try{const receipt=await response('/api/biggy/pa/daily-goal?'+new URLSearchParams({operation_id:pending.request.operation_id,payload_hash:pending.hash}));if(receipt.state==='not_found'){status.textContent='Save not confirmed. Your draft is kept.';return;}await accept(receipt);}catch(error){status.textContent=error.message;}});
 try{pending=JSON.parse(sessionStorage.getItem(key)||'null');if(pending){input.value=pending.request.text;dirty=true;save.disabled=true;check.hidden=false;status.textContent='A prior save needs checking. Your original text is retained.';}}catch{save.disabled=true;status.textContent='Your draft could not be kept. Saving is unavailable.';return;}
 dateInput.addEventListener('change',load);dialog.addEventListener('close',()=>{generation++;});
 new MutationObserver(()=>{if(dialog.open)void load();}).observe(dialog,{attributes:true,attributeFilter:['open']});
 if(dialog.open)void load();
}
