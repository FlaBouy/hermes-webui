'use strict';
(() => {
 const prefix=window.CONTENT_API_PREFIX || '/api/biggy/shared';
 const $=id=>document.getElementById(id);
 const writesEnabled=document.querySelector('meta[name="biggy-content-writes"]')?.content!=='0';
 const readButtons=new Set(['refresh','preview','copy','content-tab','records-tab','checklegacy']);
 function applyWriteMode(){if(!writesEnabled){document.querySelectorAll('button').forEach(button=>{if(!readButtons.has(button.id))button.disabled=true;});}}
 const binding=document.querySelector('meta[name="biggy-content-binding"]')?.content||'';
 let state=null, library=null, current=null, previewed=null, approval=null, sources=[],sourceLabels={};
 const uuid=()=>crypto.randomUUID();
 let busy=false,pendingTool=null;const pendingKey=prefix+'/content-pending:'+binding;
 const draftKey=prefix+'/content-drafts:'+binding;let textDrafts={},layoutDrafts={};
 try{const value=JSON.parse(sessionStorage.getItem(draftKey)||'{}');textDrafts=value.text||{};layoutDrafts=value.layout||{};}catch{}
 function persistDrafts(){try{sessionStorage.setItem(draftKey,JSON.stringify({text:textDrafts,layout:layoutDrafts}));}catch{status('Browser draft storage is unavailable. Copy unsaved edits before closing.');}}
 function dirtyText(){return current&&Object.prototype.hasOwnProperty.call(textDrafts,current.id);}
 function draftNotice(){const draft=current&&textDrafts[current.id];$('draft-state').textContent=draft?(draft.version===current.version?'Unsaved local text draft; save before preview/approval.':'Unapplied draft from revision '+draft.version+'; saved revision is now '+current.version+'. Copy/reconcile or discard your draft.'):'Saved text loaded.';}
 const legacyPendingKey=prefix+'/content-pending';let unscopedPending=null;const legacyCoreKey='biggy.content.pending.v1:'+binding;let legacyCorePending=null;
 try{legacyCorePending=JSON.parse(sessionStorage.getItem(legacyCoreKey)||'null');}catch{}
 try{pendingTool=JSON.parse(sessionStorage.getItem(pendingKey)||'null');const old=JSON.parse(sessionStorage.getItem(legacyPendingKey)||'null');if(!pendingTool&&old){if(old.binding_id===binding){pendingTool=old;sessionStorage.setItem(pendingKey,JSON.stringify(old));}else unscopedPending=old;}}catch{}
 function retain(value){pendingTool=value;try{if(value)sessionStorage.setItem(pendingKey,JSON.stringify(value));else sessionStorage.removeItem(pendingKey);}catch{}$('retry').hidden=!value;}
 async function envelopeHash(value){function sorted(v){if(Array.isArray(v))return v.map(sorted);if(v&&typeof v==='object')return Object.fromEntries(Object.keys(v).sort().map(k=>[k,sorted(v[k])]));return v;}const raw=new TextEncoder().encode(JSON.stringify(sorted(value)));return [...new Uint8Array(await crypto.subtle.digest('SHA-256',raw))].map(x=>x.toString(16).padStart(2,'0')).join('');}
 async function request(path,body){
  const headers={'Content-Type':'application/json'};
  const csrf=document.querySelector('meta[name="csrf-token"]')?.content;
  if(csrf)headers['X-Hermes-CSRF-Token']=csrf;
  const r=await fetch(prefix+'/content/'+path,{credentials:'same-origin',headers,method:body?'POST':'GET',body:body?JSON.stringify(body):undefined});
  const result=await r.json(); if(!r.ok){const error=Error(result.error||'Request failed');error.definitive=false;if(body&&result.no_effect===true&&result.operation_id===body.operation_id&&result.binding_id===binding&&result.payload_hash){try{error.definitive=result.payload_hash===await envelopeHash(body);}catch{}}throw error;}return result;
 }
 async function tool(name,values){
  const read=['library','read','preview','job.status'].includes(name);
  if(read)return request('tool',{tool:'content.'+name,operation_id:uuid(),values,binding_id:binding});
  const same=pendingTool&&pendingTool.tool==='content.'+name&&JSON.stringify(pendingTool.values)===JSON.stringify(values);
  if(legacyCorePending)throw Error('An earlier content operation is unconfirmed. Check its retained result before another write.');
  if(unscopedPending)throw Error('An earlier unscoped save has an unresolved outcome. Its envelope was preserved; reconcile it before another write.');
  if(pendingTool&&!same)throw Error('A save outcome is unknown. Use Retry pending save before another change.');
  const envelope=same?pendingTool:{tool:'content.'+name,operation_id:uuid(),values,binding_id:binding};retain(envelope);
  try{const result=await request('tool',envelope);retain(null);return result;}catch(error){if(error.definitive)retain(null);throw error;}
 }
 function status(text){$('status').textContent=text;}
 async function guarded(action){if(busy)return;busy=true;const controls=[...document.querySelectorAll('button,input,textarea,select')];controls.forEach(c=>c.disabled=true);try{status('Working…');await action();}catch(e){status(e.message);}finally{busy=false;controls.forEach(c=>c.disabled=false);applyWriteMode();}}
 function option(select,rows){const old=select.value;select.replaceChildren(...rows.map(r=>{const o=document.createElement('option');o.value=r.id;o.textContent=r.title||r.text?.headline||r.id;return o;}));if(rows.some(r=>r.id===old))select.value=old;}
 function selectRecord(){$('post-title').textContent='Preview current saved revision';$('post-body').textContent='Select Preview saved revision to review this package.';$('preview-image').hidden=true;$('preview-image').removeAttribute('src');$('preview-label').textContent='No preview for the selected package.';$('downloads').replaceChildren();current=state.records.find(r=>r.id===$('records').value)||null;approval=null;previewed=null;if(!current){status('Select a saved Notes source and create your first content package.');return;}$('headline').value=current.text.headline;$('body').value=current.text.body;const draft=textDrafts[current.id];if(draft){$('headline').value=draft.headline;$('body').value=draft.body;}draftNotice();$('revision').textContent=`Saved revision ${current.version} · Text ${current.text.revision} · Graphic composition ${current.composition.revision} · Source ${current.source_status?.state||'unqualified'}`;}
 function sourceKey(ref){return JSON.stringify([ref.namespace,ref.account_id,ref.id]);}
 function selectedSource(){return sources.find(ref=>sourceKey(ref)===$('sources').value);}
 function selectedTemplate(){return library.objects.find(x=>x.id===$('templates').value);}
 function showLayers(){const t=selectedTemplate();const draft=t&&layoutDrafts[t.id];$('layers').value=draft?draft.layers:t?JSON.stringify(t.elements,null,2):'';if(t){$('canvaswidth').value=draft?draft.width:t.width;$('canvasheight').value=draft?draft.height:t.height;}}
 async function refresh(){state=await request('records');if(state.binding_id&&state.binding_id!==binding)throw Error('Profile binding changed; drafts and pending identities are retained.');library=await tool('library',{});let sourceProblem='';try{const sourcePacket=await request('sources');sources=sourcePacket.sources;sourceLabels=sourcePacket.labels||{};}catch(error){sources=[];sourceLabels={};sourceProblem='Notes sources unavailable; saved drafts remain readable. '+error.message;}option($('sources'),sources.map(r=>({id:sourceKey(r),title:(sourceLabels[r.id]||r.namespace+': '+r.id)+' ('+r.observed_revision+')'})));option($('brands'),library.objects.filter(x=>x.kind==='brand'));option($('records'),state.records);option($('assets'),library.objects.filter(x=>x.kind==='asset'));option($('templates'),library.objects.filter(x=>x.kind==='template'));selectRecord();showLayers();$('history').textContent=JSON.stringify({revisions:state.revisions,jobs:library.jobs},null,2);status((!writesEnabled?'Content is read-only. ':'')+(sourceProblem||'Saved records loaded.'));applyWriteMode();}
 function layer(name,type,x,y,width,height,order,value,color='#eef4f7',font_size=24){return {name,type,x,y,width,height,order,visible:true,value,color,font_size};}
 async function defaults(){
  if(!$('assets').value)throw Error('Add an approved asset or adopt the historical Bones reference first.');
  const b=await tool('brand.save',{title:'Bones midnight',background:'#14212b',foreground:'#edf3f8',accent:'#70c6bf',font:'sans'});
  for(const [title,w,h] of [['Daily Bones square',1080,1080],['Briefing landscape',1200,800]]){
   const el=[layer('accent','shape',36,32,w-72,8,0,'','#70c6bf'),layer('headline','text',40,60,w-80,110,1,'{{headline}}','#edf3f8',32),layer('graphic','image',40,190,w-80,h-390,2,$('assets').value),layer('caption','text',40,h-180,w-80,150,3,'{{body}}','#edf3f8',20)];
   await tool('template.save',{title,width:w,height:h,brand_id:b.id,elements:el});
  }await refresh();status('Reusable layouts saved.');
 }
 $('initialize').onclick=()=>guarded(async()=>{await tool('library.initialize',{confirmed:true});await refresh();status('Empty local library initialized. No content or assets were seeded.');});
 $('legacyasset').onclick=()=>guarded(async()=>{await tool('legacy.import',{confirmed:true});await refresh();status('Existing owner-approved historical Bones image adopted for reuse; its labels are not current status.');});
 $('adoptsource').onclick=()=>guarded(async()=>{if(!current)throw Error('Select a content package first.');const source_ref=selectedSource();await tool('source.adopt',{id:current.id,version:current.version,source_ref});await refresh();status('Current source revision adopted. Save and preview the graphic again before approval.');});
 let recordsMounted=false;
 $('content-tab').onclick=()=>{$('content-page').hidden=false;$('shared-records-page').hidden=true;};
 $('records-tab').onclick=()=>{$('content-page').hidden=true;$('shared-records-page').hidden=false;if(!recordsMounted){if(!window.SharedRecords){status('Shared records view is unavailable.');return;}window.SharedRecords.mount($('shared-records-root'),{base:prefix,profileName:'biggy',accountId:document.querySelector('meta[name="biggy-shared-account"]')?.content,scope:binding,csrfHeaders:{'X-Hermes-CSRF-Token':document.querySelector('meta[name="csrf-token"]')?.content||''}});recordsMounted=true;}};
 $('create').onclick=()=>guarded(async()=>{const source_ref=selectedSource();if(!source_ref)throw Error('No qualified source available.');const result=await tool('create',{source_ref,headline:(sourceLabels[source_ref.id]||'New content draft').slice(0,160),body:'Draft linked to the selected Notes source. Edit the post and prepare its graphic before review.'});await refresh();$('records').value=result.record_id;selectRecord();status('New source-linked package saved.');});
 $('savebrand').onclick=()=>guarded(async()=>{await tool('brand.save',{title:$('brandname').value,background:$('background').value,foreground:$('foreground').value,accent:$('accent').value,font:$('font').value});await refresh();status('Reusable brand style saved.');});
 for(const id of ['headline','body'])$(id).addEventListener('input',()=>{if(!current)return;const prior=textDrafts[current.id];textDrafts[current.id]={version:prior?.version||current.version,headline:$('headline').value,body:$('body').value};persistDrafts();approval=null;previewed=null;$('preview-image').hidden=true;$('post-title').textContent='Save local draft before preview';$('post-body').textContent='Unsaved text is retained separately from the saved package.';$('downloads').replaceChildren();draftNotice();});
 for(const id of ['layers','canvaswidth','canvasheight'])$(id).addEventListener('input',()=>{const t=selectedTemplate();if(t){layoutDrafts[t.id]={layers:$('layers').value,width:$('canvaswidth').value,height:$('canvasheight').value};persistDrafts();}});
 $('discard').onclick=()=>guarded(async()=>{if(pendingTool)throw Error('Reconcile the pending save before discarding a draft.');if(current){delete textDrafts[current.id];persistDrafts();selectRecord();status('Local text draft discarded; saved content retained.');}});
 $('records').addEventListener('change',selectRecord);$('templates').addEventListener('change',showLayers);
 $('refresh').onclick=()=>guarded(refresh);
 $('checklegacy').hidden=!legacyCorePending;
 $('checklegacy').onclick=()=>guarded(async()=>{if(!legacyCorePending)return;const query=new URLSearchParams({binding_id:binding,operation_id:legacyCorePending.operation,payload_hash:legacyCorePending.hash});const response=await fetch('/api/biggy/pa/content?'+query,{credentials:'same-origin'});const packet=await response.json();const receipt=packet.receipt;if(!response.ok||packet.binding_id!==binding||!receipt||receipt.operation_id!==legacyCorePending.operation||receipt.payload_hash!==legacyCorePending.hash)throw Error('Earlier outcome remains unconfirmed. No request was resent and its identity is preserved.');sessionStorage.removeItem(legacyCoreKey);legacyCorePending=null;$('checklegacy').hidden=true;await refresh();status('Earlier exact content result confirmed.');});
 $('retry').onclick=()=>guarded(async()=>{if(!pendingTool)return;const envelope=pendingTool;try{await request('tool',envelope);if(envelope.tool==='content.text.update'){delete textDrafts[envelope.values.id];persistDrafts();}retain(null);await refresh();status('Pending save reconciled using its original operation ID.');}catch(error){if(error.definitive)retain(null);throw error;}});
 retain(pendingTool);
 $('save').onclick=()=>guarded(async()=>{await tool('text.update',{id:current.id,version:textDrafts[current.id]?.version||current.version,values:{headline:$('headline').value,body:$('body').value}});delete textDrafts[current.id];persistDrafts();await refresh();status('Text revision saved. Previous approval no longer covers this post.');});
 $('copy').onclick=()=>guarded(async()=>{await navigator.clipboard.writeText($('headline').value+'\n\n'+$('body').value);status('Post copied.');});
 $('addasset').onclick=()=>guarded(async()=>{const f=$('upload').files[0];if(!f||!$('approved').checked)throw Error('Select a PNG and confirm approved local use.');if(f.size>4*1024*1024)throw Error('Maximum PNG size is 4 MB.');const a=new Uint8Array(await f.arrayBuffer());let s='';for(const n of a)s+=String.fromCharCode(n);const savedAsset=await tool('asset.add',{title:f.name,png_base64:btoa(s),approved:true,rights:'Owner confirms local-use rights in GUI'});await refresh();$('assets').value=savedAsset.id;status('Approved asset retained for reuse.');});
 $('defaults').onclick=()=>guarded(defaults);
 $('savetemplate').onclick=()=>guarded(async()=>{const t=selectedTemplate();if(!t)throw Error('Choose a template first.');const savedTemplate=await tool('template.save',{title:t.title+' revision',width:Number($('canvaswidth').value),height:Number($('canvasheight').value),brand_id:$('brands').value||t.brand_id,elements:JSON.parse($('layers').value)});delete layoutDrafts[t.id];persistDrafts();await refresh();$('templates').value=savedTemplate.id;showLayers();status('New immutable template saved. Existing compositions retain their template.');});
 $('populate').onclick=()=>guarded(async()=>{await tool('populate',{id:current.id,version:current.version,template_id:$('templates').value,fields:{graphic:$('assets').value}});await refresh();status('Graphic revision saved; review it before approving.');});
 $('preview').onclick=()=>guarded(async()=>{if(dirtyText())throw Error('Save or reconcile the local text draft before preview.');const p=await tool('preview',{id:current.id,version:current.version});$('preview-image').src='data:image/png;base64,'+p.png_base64;$('preview-image').hidden=false;$('post-title').textContent=current.text.headline;$('post-body').textContent=current.text.body;previewed=p.tuple;approval=null;$('preview-label').textContent=`Exact saved revision ${p.tuple.record_version} · Local export`;status('Combined saved revision previewed.');});
 $('approve').onclick=()=>guarded(async()=>{if(dirtyText())throw Error('Save or reconcile the local draft before approval.');if(!previewed||previewed.record_version!==current.version)throw Error('Preview the saved revision first.');approval=await tool('approve',{id:current.id,version:current.version,confirmed:true});status('Exact saved post and graphic approved for local export.');});
 async function exportFile(format){if(!approval)throw Error('Preview and approve this saved revision first.');let j=await tool('export',{id:current.id,version:current.version,approval_id:approval.approval_id,format});j=await tool('job.run',{job_id:j.id});if(j.state!=='complete')throw Error(j.error||j.state);const a=document.createElement('a');a.href=prefix+'/content/artifact?job_id='+encodeURIComponent(j.id);a.download='daily-bones-'+current.version+'.'+format;a.textContent='Download '+format.toUpperCase()+' · revision '+current.version;$('downloads').append(a);status(format.toUpperCase()+' export ready.');}
 $('png').onclick=()=>guarded(()=>exportFile('png'));$('pdf').onclick=()=>guarded(()=>exportFile('pdf'));
 guarded(refresh);
})();
