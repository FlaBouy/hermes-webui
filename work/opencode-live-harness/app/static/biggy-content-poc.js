// First-party content authority; local artifact bytes and MOCK receipts only.
export function mountContent(root,{binding,csrf,profile,fetcher=fetch,storage=sessionStorage}={}){
 const destinationNames={'local-export':'Local HTML export','mock-blog':'MOCK blog','mock-social':'MOCK social'};
 const base='/api/biggy/pa/content',key='biggy.content.pending.v1:'+binding;
 const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
 const status=el('p','Loading synthetic content…'),recovery=el('div'),controls=el('div'),body=el('div');status.className='content-status';controls.className='actions';root.append(status,recovery,controls,body);
 let data=null,row=null,source=null,busy=false,pending=null,drafts={},draftRevisions={},destination='local-export',generation=0;
 const canonical=v=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
 const hash=async v=>[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(canonical(v))))].map(x=>x.toString(16).padStart(2,'0')).join('');
 const lock=()=>{body.inert=controls.inert=busy||!!pending;};
 const tell=message=>status.textContent=message;
 const button=(name,fn)=>{const n=el('button',name);n.type='button';n.onclick=async()=>{try{await fn();}catch(error){tell(error.message);}};return n;};
 const query=values=>new URLSearchParams({binding_id:binding,...values});
 async function api(values=null,suffix='',queries={}){
  const response=await fetcher(base+suffix+(values?'':'?'+query(queries)),values?{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':csrf},body:JSON.stringify(values)}:{credentials:'same-origin'});
  const out=await response.json();if(!response.ok){const e=Error(out.error||'Content unavailable');e.status=response.status;throw e;}
  if(out.binding_id!==binding)throw Error('Profile binding changed. Drafts and pending identities are retained.');return out;
 }
 function retire(){storage.removeItem(key);pending=null;renderRecovery();}
 function validateReceipt(receipt){
  const id=v=>typeof v==='string'&&/^[a-f0-9]{32}$/.test(v),bad=()=>{throw Error('Save receipt did not match. The result remains unconfirmed.');};
  if(!receipt||receipt.schema!=='biggy.content.receipt.v1'||receipt.operation_id!==pending.operation||receipt.payload_hash!==pending.hash||!id(receipt.record_id)||!Number.isSafeInteger(receipt.record_version)||receipt.record_version<1)bad();
  for(const k of ['approval_id','job_id'])if(receipt[k]!==null&&!id(receipt[k]))bad();
  if(receipt.approval_id!==null&&receipt.job_id!==null)bad();
  const action=pending.body?.action;
  if(action==='approve'&&!id(receipt.approval_id)||['export','mock_publish','retry_job','resume_job'].includes(action)&&!id(receipt.job_id))bad();
  if(['seed','update_text','update_graphic','update_composition','adopt_source'].includes(action)&&(receipt.approval_id!==null||receipt.job_id!==null))bad();
 }
 function renderRecovery(){recovery.replaceChildren();if(pending){const check=button('Check retained result',checkPending),retry=button('Retry exact operation',retryPending);check.disabled=busy;retry.disabled=busy||!pending.body;recovery.append(el('p',busy?'Saving…':'Unconfirmed content operation. New edits are paused; no automatic retry.'),check,retry);}lock();}
 async function checkPending(){if(!pending||busy)return;busy=true;renderRecovery();try{const out=await api(null,'',{operation_id:pending.operation,payload_hash:pending.hash});if(!out.receipt){tell('No retained result found. This does not authorize a new operation.');return;}validateReceipt(out.receipt);const effect=pending.effect;if(effect){delete drafts[effect];delete draftRevisions[effect];}retire();await refresh(false);tell('Saved result confirmed.');}finally{busy=false;renderRecovery();}}
 async function retryPending(){if(!pending?.body)throw Error('Exact operation body is unavailable after reload. Check the retained result; no new operation was sent.');if(busy)return;busy=true;renderRecovery();try{storage.setItem(key,JSON.stringify({operation:pending.operation,hash:pending.hash}));await submitPending();}finally{busy=false;renderRecovery();}}
 async function submitPending(){
  const out=await api(pending.body);validateReceipt(out);const effect=pending.effect;if(effect){delete drafts[effect];delete draftRevisions[effect];}retire();try{await refresh(false);tell(out.job_id?(data.jobs.find(j=>j.id===out.job_id)?.result.label||'Job result retained.'):'Saved.');}catch{tell('Content operation confirmed. Refresh is unavailable; reload saved content before another action.');}
 }
 async function act(action,values={},effect=null){
  if(busy||pending)return;busy=true;tell('Saving…');renderRecovery();try{
   const value={operation_id:crypto.randomUUID(),binding_id:binding,action,...values},payloadHash=await hash(value);
   pending={operation:value.operation_id,hash:payloadHash,body:structuredClone(value),effect};
   storage.setItem(key,JSON.stringify({operation:pending.operation,hash:pending.hash}));renderRecovery();await submitPending();
  }catch(error){if(pending&&(error.status===400||error.status===409)){retire();}throw error;}finally{busy=false;renderRecovery();}
 }
 async function refresh(discard=false){
  if(discard&&Object.keys(drafts).length&&!confirm('Discard unsaved content edits and reload the saved revision?'))return;
  const ticket=++generation;const out=await api();if(ticket!==generation)return;if(discard){drafts={};draftRevisions={};}data=out;row=out.records[0]||null;
  try{const result=await api(null,'/source');if(ticket!==generation)return;source=result.source;}catch{source=null;}
  render();
 }
 function ref(){return row?{id:row.id,version:row.version}:{};}
 function tuple(){return row&&{record_id:row.id,record_version:row.version,text_revision:row.text.revision,graphic_revision:row.graphic.revision,composition_revision:row.composition.revision,asset_id:row.graphic.asset_id,asset_sha256:row.graphic.asset_sha256,destination,source_refs_sha256:null};}
 function exactApproval(){return data?.approvals.find(a=>{const t=tuple();return a.tuple.record_id===t.record_id&&a.tuple.record_version===t.record_version&&a.tuple.destination===destination;});}
 function values(part){return drafts[part]||Object.fromEntries(Object.entries(row[part]).filter(([k])=>!['revision','asset_id','asset_sha256'].includes(k)));}
 function render(){
  controls.replaceChildren(button('Reload saved content',async()=>{if(busy||pending)return;busy=true;lock();try{await refresh(true);}finally{busy=false;lock();}}));body.replaceChildren();
  if(!row){const info=el('p','Create a clearly synthetic draft using the approved historical graphic and the qualified verification Note.');body.append(info);
   if(source){body.append(el('p','Selected source: '+source.reference.id+' · '+source.reference.observed_revision),button('Create synthetic sample with this source revision',()=>act('seed',{source_ref:source.reference})));}else body.append(el('p','Verification source unavailable. No sample was created.'));lock();return;}
  const grid=el('div'),editor=el('div'),preview=el('section');grid.className='content-grid';editor.className='content-editor';preview.className='preview';grid.append(editor,preview);body.append(grid);
  function section(part,title,fields){const fs=el('fieldset'),legend=el('legend',title+' · revision '+row[part].revision);fs.append(legend);const model=values(part),inputs={};
   for(const [name,caption,type,options] of fields){const label=el('label',caption),input=el(type==='textarea'?'textarea':type==='select'?'select':'input');if(type!=='textarea'&&type!=='select')input.type=type;if(options)for(const v of options){const o=el('option',v);o.value=v;input.append(o);}input.value=model[name];if(name==='headline')input.maxLength=160;if(name==='body')input.maxLength=10000;if(type==='number'){input.min=name==='zoom'?50:16;input.max=name==='zoom'?150:36;input.step=1;}input.oninput=()=>{if(draftRevisions[part]===undefined)draftRevisions[part]=row[part].revision;drafts[part]=Object.fromEntries(Object.entries(inputs).map(([k,n])=>[k,n.type==='number'?Number(n.value):n.value]));paint();};inputs[name]=input;label.append(input);fs.append(label);}
   const conflict=draftRevisions[part]!==undefined&&draftRevisions[part]!==row[part].revision;
   const save=button('Save '+title.toLowerCase(),()=>{if(draftRevisions[part]!==undefined&&draftRevisions[part]!==row[part].revision)throw Error(title+' changed on another screen. Copy this draft, then reload saved content before merging.');return act('update_'+part,{...ref(),values:Object.fromEntries(Object.entries(inputs).map(([k,n])=>[k,n.type==='number'?Number(n.value):n.value]))},part);});
   save.disabled=conflict;if(conflict){const warning=el('p',title+' changed on another screen. This draft is retained. Copy it before reloading the saved version to merge.');warning.className='warning';fs.append(warning);}fs.append(save);editor.append(fs);
  }
  section('text','Text',[['headline','Headline','text'],['body','Draft copy','textarea']]);section('graphic','Graphic',[['fit','Image fit','select',['contain','cover']],['zoom','Zoom (%)','number'],['align','Position','select',['top','center','bottom']],['background','Background','color']]);section('composition','Composition',[['layout','Layout','select',['stacked','side-by-side']],['font_size','Copy font (px)','number'],['text_color','Copy color','color']]);
  const sourceBox=el('fieldset');sourceBox.append(el('legend','Source provenance'),el('p','Retained '+row.source_refs[0].reference.observed_revision+' · current '+(source?.reference.observed_revision||'unavailable')),el('p','Historical native PA evidence remains version:2; it is not a current-version claim.'));
  const changed=source&&canonical(source.reference)!==canonical(row.source_refs[0].reference);if(changed)sourceBox.append(button('Adopt current source revision',()=>act('adopt_source',{...ref(),source_ref:source.reference})));editor.append(sourceBox);
  const output=el('fieldset'),dest=el('select');for(const v of ['local-export','mock-blog','mock-social']){const o=el('option',destinationNames[v]);o.value=v;dest.append(o);}dest.value=destination;dest.onchange=()=>{destination=dest.value;paint();};const approve=button('Approve exact saved preview',async()=>{if(!confirm('Approve this exact saved text, graphic, composition, source revision and destination?'))return;await act('approve',{...ref(),destination,confirmed:true});});const exportButton=button('Create local HTML artifact',()=>act('export',{...ref(),destination,approval_id:exactApproval().id}));const destinationLabel=el('label','Destination');destinationLabel.append(dest);output.append(el('legend','Review and local result'),el('p','Destination changes require a separate exact approval. Nothing posts externally.'),destinationLabel,approve,exportButton);editor.append(output);
  const heading=el('p'),frame=el('div'),figure=el('figure'),image=el('img'),article=el('article'),headline=el('h2'),copy=el('p');frame.className='preview-frame';image.alt='Approved historical Daily Bones reference; labels are not current status';image.src=base+'/asset?'+query({id:row.graphic.asset_id});figure.append(image);article.append(headline,copy);frame.append(figure,article);preview.append(heading,el('p','SYNTHETIC · Historical graphic reference · No external publication'),frame);const revisionSummary=el('p'),revisionDetails=el('details'),tupleView=el('pre');revisionSummary.className='detail';revisionDetails.append(el('summary','Revision & source details'),tupleView);preview.append(revisionSummary,revisionDetails);
  const jobs=el('details'),summary=el('summary','Durable jobs and immutable revisions');jobs.append(summary,el('p',data.revisions.length+' immutable content revisions retained.'));
  const jobButtons=[];
  for(const job of data.jobs){const item=el('div'),details=el('pre',JSON.stringify(job,null,2));item.className='job';item.append(el('strong',job.result.label),details);
   if(job.kind==='export'&&job.state==='complete'){const a=el('a','Download exact local HTML artifact');a.href=base+'/artifact?'+query({job_id:job.id,record_id:job.tuple.record_id,version:String(job.tuple.record_version)});a.download='synthetic-content-'+job.id+'.html';item.append(a,el('p','Backend result is ready; actual download is unverified.'));if(job.tuple.destination!=='local-export'&&job.tuple.record_version===row.version)item.append(button('MOCK publish success',()=>act('mock_publish',{...ref(),destination:job.tuple.destination,approval_id:job.approval_id,artifact_job_id:job.id,simulate_failure:false})),button('MOCK simulate failure',()=>act('mock_publish',{...ref(),destination:job.tuple.destination,approval_id:job.approval_id,artifact_job_id:job.id,simulate_failure:true})));}
   if(job.state==='failed'&&job.kind==='mock_publish')item.append(button('Create explicit linked MOCK retry',()=>act('retry_job',{job_id:job.id,job_version:job.version})));
   if(job.state==='intent')item.append(button('Reconcile this retained job',()=>act('resume_job',{job_id:job.id,job_version:job.version})));jobs.append(item);
   for(const b of item.querySelectorAll('button'))jobButtons.push(b);
  }preview.append(jobs);
  function paint(){const text=values('text'),graphic=values('graphic'),composition=values('composition'),dirty=!!Object.keys(drafts).length;heading.textContent='Content version '+row.version+(dirty?' · UNSAVED PREVIEW — save before approval':' · Saved preview');frame.style.gridTemplateColumns=composition.layout==='side-by-side'?'1fr 1fr':'1fr';figure.style.background=graphic.background;image.style.objectFit=graphic.fit;image.style.objectPosition=graphic.align;image.style.transform='scale('+graphic.zoom/100+')';article.style.color=composition.text_color;article.style.fontSize=composition.font_size+'px';headline.textContent=text.headline;copy.textContent=text.body;for(const b of jobButtons)b.disabled=dirty||!source||changed;approve.disabled=dirty||!source||changed;exportButton.disabled=dirty||!source||changed||!exactApproval();revisionSummary.textContent='Saved v'+row.version+' · Text '+row.text.revision+' · Graphic '+row.graphic.revision+' · Layout '+row.composition.revision+' · '+(dirty?'Unsaved edits; save before approval':!source?'Source unavailable; actions paused':changed?'Source revision changed; adopt before approval':exactApproval()?'Approved for '+destinationNames[destination]:'Awaiting approval for '+destinationNames[destination]);tupleView.textContent=JSON.stringify({asset_sha256:row.graphic.asset_sha256,source_refs:row.source_refs,approval_tuple:exactApproval()?.tuple||null,record_version:row.version,text_revision:row.text.revision,graphic_revision:row.graphic.revision,composition_revision:row.composition.revision,destination,source:row.source_refs[0].reference,approval:exactApproval()?.id||'No matching approval'},null,2);}
  paint();lock();
 }
 try{const value=storage.getItem(key);if(value){if(value.length>256)throw Error();const parsed=JSON.parse(value);if(Object.keys(parsed).sort().join(',')!=='hash,operation'||!/^[a-f0-9-]{36}$/.test(parsed.operation)||!/^[a-f0-9]{64}$/.test(parsed.hash))throw Error();pending=parsed;}}catch{pending={operation:'invalid',hash:'invalid'};tell('Pending identity could not be qualified. New edits are paused.');}
 renderRecovery();void refresh(false).then(()=>{if(pending)return checkPending();tell('Synthetic content loaded for '+profile+'.');}).catch(error=>tell(error.message));
 window.addEventListener('beforeunload',event=>{if(pending||Object.keys(drafts).length){event.preventDefault();event.returnValue='';}});
 return {refresh:()=>refresh(false),hasDraft:()=>!!Object.keys(drafts).length,hasPending:()=>!!pending};
}
function bindReturn(link,host=window){if(!link)return;const close=event=>{if(host.parent===host)return;event.preventDefault();event.stopPropagation?.();host.parent.postMessage({type:'biggy.content.close.v1'},host.location.origin);};link.addEventListener('click',close);host.addEventListener?.('keydown',event=>{if(event.key==='Escape')close(event);});}
if(typeof document!=='undefined')bindReturn(document.querySelector('[data-content-return]'));
const root=typeof document!=='undefined'&&document.getElementById('content-root');if(root){const meta=name=>document.querySelector('meta[name="'+name+'"]')?.content||'';const binding=meta('biggy-content-binding');if(!/^profile:[a-f0-9]{24}$/.test(binding))root.textContent='Open the authenticated content view from Biggy.';else mountContent(root,{binding,csrf:meta('biggy-content-csrf'),profile:meta('biggy-content-profile')});}
