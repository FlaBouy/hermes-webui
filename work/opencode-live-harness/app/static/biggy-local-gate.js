import {publicSearch} from '/static/biggy-public-search.js?v=gate-local-routing-1';
/* Owner-only local email inspection. There is deliberately no export action. */
let active=null;
export function openLocalGate(doc,selection){
 if(active)active.close();
 const make=(tag,text)=>{const node=doc.createElement(tag);if(text)node.textContent=text;return node;};
 const dialog=make('dialog'),heading=make('h2','Local email inspection'),notice=make('p','Email review stays local and does not change your mailbox. Public search requires a separate exact-query approval.'),status=make('p'),content=make('div'),toolbar=make('div');
 dialog.className='biggy-local-gate';dialog.setAttribute('aria-label','Local email inspection');status.setAttribute('role','status');
 let style=doc.getElementById('biggy-local-gate-style');if(!style){style=make('link');style.id='biggy-local-gate-style';style.rel='stylesheet';doc.head.append(style);}style.href='/static/biggy-local-gate.css?v=gate-local-routing-1';
 const close=make('button','Close');close.type='button';toolbar.append(close);dialog.append(heading,notice,status,content,toolbar);doc.body.append(dialog);
 let csrf='',busy=false,sequence=0,request=null,disposed=false,preview=null,publicEnabled=false,publicMode=false;
 const opener=doc.activeElement;
 async function call(action,body){
  const controller=new AbortController();request=controller;const timeout=setTimeout(()=>controller.abort(),150000);
  const options={credentials:'same-origin',cache:'no-store',signal:controller.signal};
  if(body!==undefined){options.method='POST';options.headers={'Content-Type':'application/json','X-Biggy-Gate-CSRF':csrf,'X-Hermes-CSRF-Token':window.__HERMES_CONFIG__?.csrfToken||''};options.body=JSON.stringify(body);if(Object.hasOwn(body,'password'))body.password=null;}
  try{const response=await fetch('/api/biggy/security-gate/'+action,options);const packet=await response.json();if(!response.ok)throw Error(packet.error||(publicMode?'Search outcome unavailable. Check the retained attempt.':'Local review is unavailable. Nothing was exported.'));return packet;}
  finally{clearTimeout(timeout);if(request===controller)request=null;}
 }
 function button(label,fn){const node=make('button',label);node.type='button';node.addEventListener('click',()=>void run(fn));return node;}
 async function run(fn){if(busy||disposed)return;busy=true;const ticket=++sequence;for(const b of content.querySelectorAll('button'))b.disabled=true;
  try{await fn(ticket);}catch(error){if(!disposed&&ticket===sequence)status.textContent=(publicMode&&(error.name==='AbortError'||error.name==='TypeError'))?'Search response unavailable. Check the retained attempt before trying again.':error.name==='AbortError'?'The local inspection did not finish in this window. Nothing was exported.':error.name==='TypeError'?'The local review service is unavailable. Nothing was exported.':error.message;}
  finally{busy=false;if(!disposed)for(const b of content.querySelectorAll('button'))b.disabled=false;}
 }
 function password(label){const wrap=make('label',label),field=make('input');field.type='password';field.autocomplete='off';field.maxLength=1024;wrap.append(field);return {wrap,field};}
 function login(){
  content.replaceChildren();status.textContent='Confirm the existing Biggy password to open a private, 15-minute local review session.';const pw=password('Existing Biggy password');
  const submit=button('Sign in to local review',async ticket=>{const value=pw.field.value;pw.field.value='';const result=await call('session',{password:value});if(disposed||ticket!==sequence)return;csrf=result.csrf;ready();});content.append(pw.wrap,submit);
 }
 function ready(){
  publicMode=false;dialog.setAttribute('aria-label','Local email inspection');heading.textContent='Local email inspection';notice.textContent='Email review stays local and does not change your mailbox. Public search requires a separate exact-query approval.';
  content.replaceChildren();
  if(selection?.thread){status.textContent='Ready to inspect the selected email thread locally. HTML is inspected as inert text. Attachments and unsupported content are held locally.';
   content.append(button('Inspect selected email locally',async ticket=>{status.textContent='Inspecting locally… No data is being sent to an external model.';const result=await call('prepare',selection);if(disposed||ticket!==sequence)return;preview=result;showPreview();}));
  }else status.textContent='Signed in. Choose an email through Workspace → Email tools, or prepare a separate public search.';
  if(publicEnabled)content.append(button('Public web search',()=>{publicMode=true;dialog.setAttribute('aria-label','Reviewed public search');publicSearch({doc,make,content,status,heading,notice,call,button,password,current:ticket=>!disposed&&ticket===sequence,back:ready});}));
  if(publicEnabled)content.append(button('Pending research',showPending));
  content.append(button('Gate activity',showAudit));
  content.append(button('Sign out of local review',async()=>{await call('logout',{});csrf='';preview=null;publicMode=false;login();}));
 }
 async function showPending(ticket){
  status.textContent='Checking local research proposals…';const data=await call('search/pending');if(disposed||ticket!==sequence)return;
  content.replaceChildren();heading.textContent='Pending research';notice.textContent='These questions were proposed by local Core. No proposal is permission to send. Review the exact query and destination before approving.';
  if(!data.proposals?.length)content.append(make('p','No current research proposals.'));
  for(const proposal of data.proposals||[]){const row=make('article');row.append(make('p',proposal.query),button('Review this proposed query',async next=>{const result=await call('search/adopt',{id:crypto.randomUUID().replaceAll('-',''),proposal_id:proposal.id});if(disposed||next!==sequence)return;publicMode=true;publicSearch({doc,make,content,status,heading,notice,call,button,password,current:t=>!disposed&&t===sequence,back:ready},result);}));content.append(row);}
  content.append(button('Back',ready));status.textContent='Proposals remain local until a separate approval and Send.';
 }
 async function showAudit(ticket){
  status.textContent='Checking signed gate receipts…';const data=await call('audit');if(disposed||ticket!==sequence)return;
  heading.textContent='Gate activity';notice.textContent='Local inference and external search are listed separately. An approval is not a send receipt.';content.replaceChildren();
  content.append(make('h3','External public searches'));
  if(!data.public_search?.length)content.append(make('p','No public search attempts are recorded.'));
  for(const row of data.public_search||[]){const item=make('article');item.append(make('h4',row.query),make('p',`${new Date(row.created*1000).toLocaleString()} · ${row.state} · ${row.destination}`));if(row.result_status)item.append(make('p',`Provider result: ${row.result_status}`));content.append(item);}
  content.append(make('h3','Private local processing'));
  if(!data.local_routes?.length)content.append(make('p','No local routing receipts are recorded.'));
  const labels={local_started:'Local model requested',local_completed:'Local answer completed',local_failed:'Local answer unavailable — external transmission held'};
  for(const row of data.local_routes||[])content.append(make('p',`${new Date(row.at*1000).toLocaleString()} · ${labels[row.kind]||'Local receipt'}${row.result_kind?' · '+row.result_kind.replaceAll('_',' '):''}`));
  content.append(button('Back',ready));status.textContent='Signed receipts checked. No private conversation text is stored in the local routing audit.';
 }
 function readableReview(){
  const view=preview.presentation;
  if(view?.schema!=='biggy.local-mail-review.v1'||!Array.isArray(view.messages)||!view.messages.length)throw Error('Refresh the inspection to create a readable email view.');
  const panel=make('section');panel.className='local-gate-readable';
  panel.append(make('p',`${view.messages.length} email${view.messages.length===1?'':'s'} · ${view.redactions} redacted section${view.redactions===1?'':'s'} · Nothing sent`));
  function masked(node,text){for(const part of String(text||'').split(/(\[PRIVATE_\d+\])/g)){if(/^\[PRIVATE_\d+\]$/.test(part)){const mark=make('mark','[Redacted]');mark.className='local-gate-redaction';node.append(mark);}else node.append(doc.createTextNode(part));}return node;}
  for(const [i,message] of view.messages.entries()){
   const article=make('article'),headers=message.headers||{},heading=make('h3');masked(heading,headers.subject||`Email ${i+1}`);article.append(heading);
   const metadata=make('dl');metadata.className='local-gate-mail-headers';for(const [key,label] of [['from','From'],['to','To'],['date','Date']]){if(headers[key])metadata.append(make('dt',label),masked(make('dd'),headers[key]));}article.append(metadata);
   const body=make('div');body.className='local-gate-mail-body';body.setAttribute('aria-label','Readable email body');masked(body,message.body||'(No visible message text. See technical details.)');article.append(body);
   if(message.links?.length){const links=make('details'),title=make('summary',`Links in this email (${message.links.length})`),list=make('ul');for(const link of message.links)list.append(masked(make('li'),link));links.append(title,make('p','Shown as text only. No links, images or remote content were opened.'),list);article.append(links);}
   panel.append(article);
  }
  const details=make('details'),summary=make('summary','What the gate checked');details.className='local-gate-technical';details.append(summary);
  const report=view.inspection;
  if(!report){details.append(make('p','Reinspect this email to show the structured inspection details. Nothing has been exported.'));}
  else{
   const facts=make('dl');facts.className='local-gate-inspection-facts';
   const rows=[['Messages checked',report.message_count],['MIME parts checked',report.part_count],['Inspection text',`${Number(report.canonical_bytes).toLocaleString()} bytes`],['Redacted sections',report.redacted_sections],['Remote images and links','Not opened'],['Outbound permission','None — local review only']];
   const stats=report.processing||{};if(stats.device)rows.push(['Processor',stats.device==='mps'?'Apple GPU':'CPU']);if(Number.isFinite(stats.seconds))rows.push(['Model processing',`${stats.seconds} seconds`]);if(typeof stats.warm_reused==='boolean')rows.push(['Model state',stats.warm_reused?'Already loaded':'Loaded for this inspection']);
   for(const [label,value] of rows)facts.append(make('dt',label),make('dd',String(value)));details.append(facts);
   const categories={private_person:'Names',private_email:'Email addresses',private_phone:'Phone numbers',private_address:'Addresses and private routing',account_number:'Account numbers',private_date:'Dates',private_url:'Private links',secret:'Secrets',other_pii:'Other private information'};
   if(report.categories?.length){details.append(make('h4','Detected categories'));const list=make('ul');for(const item of report.categories)list.append(make('li',`${categories[item.label]||'Other private information'}: ${item.spans} detected span${item.spans===1?'':'s'}`));details.append(list,make('p','Overlapping detections may form one redacted section. Review the email for details the detector may have missed.'));}
   for(const message of report.messages||[]){const group=make('details');group.append(make('summary',`Message ${message.number} — headers and content structure`));for(const part of message.parts||[]){group.append(make('h4',`Part ${part.part} · ${part.mime}`));const fields=make('dl');fields.className='local-gate-inspection-headers';for(const header of part.headers||[])fields.append(masked(make('dt'),header.name),masked(make('dd'),header.value));if(part.headers?.length)group.append(fields);else group.append(make('p','No additional headers.'));}details.append(group);}
  }
  panel.append(details);return panel;
 }
 function showPreview(){
  content.replaceChildren();status.textContent='Read the email below. Highlighted sections were redacted. Masking can miss details; nothing has been exported.';
  const reader=readableReview();if(preview.state==='reviewed_locally'){content.append(reader,make('p','Previously reviewed locally. External export remains disabled.'));return;}const ack=make('input'),label=make('label',' I reviewed this local email preview.');ack.type='checkbox';label.className='local-gate-ack';label.prepend(ack);const pw=password('Confirm existing Biggy password for this review');
  const review=button('Mark reviewed locally',async ticket=>{if(!ack.checked)throw Error('Review and acknowledge the email preview first.');const value=pw.field.value;pw.field.value='';await call('review',{id:preview.id,preview_hash:preview.preview_hash,password:value,reviewed:ack.checked});if(disposed||ticket!==sequence)return;content.replaceChildren(reader,make('p','Reviewed locally. No external destination or send permission was created.'));status.textContent='Local review recorded. External export remains disabled.';});
  content.append(reader,label,pw.wrap,review);
 }
 function dispose(){if(disposed)return;disposed=true;sequence++;request?.abort();for(const input of dialog.querySelectorAll('input[type=password]'))input.value='';content.replaceChildren();preview=null;csrf='';dialog.remove();if(active?.dialog===dialog)active=null;if(opener?.isConnected)opener.focus({preventScroll:true});}
 close.addEventListener('click',()=>dialog.close());dialog.addEventListener('close',dispose,{once:true});dialog.addEventListener('cancel',()=>request?.abort());active={dialog,close:()=>{dialog.close();dispose();}};dialog.showModal();
 void run(async ticket=>{const result=await call('access');if(disposed||ticket!==sequence)return;csrf=result.csrf||'';publicEnabled=result.public_search==='duckduckgo';result.signed_in?ready():login();});
 return active;
}
