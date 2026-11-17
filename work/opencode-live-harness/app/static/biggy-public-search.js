/* Explicit public-query review. Never receives email selection or chat history. */
export function publicSearch(ui,adopted=null){
 const {doc,make,content,status,heading,notice,call,button,password,current,back}=ui;
 let preview=null;
 heading.textContent='Reviewed public search';notice.textContent='Only the exact query shown below may leave for DuckDuckGo. Email, conversation history and attachments are not included. Masking can miss details; review the full query.';
 function compose(){
  preview=null;content.replaceChildren();status.textContent='Enter a public question. Preparation and masking run locally; nothing is sent yet.';
  const label=make('label','Public search query'),query=make('textarea');query.maxLength=512;query.rows=4;query.setAttribute('aria-label','Public search query');label.append(query);let id=null,original=null;
  content.append(label,button('Prepare query locally',async ticket=>{const value=query.value;if(original!==value){id=crypto.randomUUID().replaceAll('-','');original=value;}status.textContent='Preparing locally…';const result=await call('search/prepare',{id,query:value});if(!current(ticket))return;preview=result;render();}),button('Back to local email review',back));
 }
 function render(){
  content.replaceChildren();const exact=make('div',preview.query);exact.className='local-gate-public-query';exact.setAttribute('aria-label','Exact query to send');
  const destination=make('p',`Destination: DuckDuckGo · POST ${preview.destination}`);content.append(destination,make('h3','Exact query to send'),exact,make('p',`${preview.stats.redactions} redacted section${preview.stats.redactions===1?'':'s'}. No email or conversation context is attached.`));
  if(preview.state==='STAGED'){
   status.textContent='Review this exact query and destination. Approval alone does not send it.';
   const ack=make('input'),label=make('label',' I reviewed the full query and approve sending only this text to DuckDuckGo.');ack.type='checkbox';label.className='local-gate-ack';label.prepend(ack);const pw=password('Confirm existing Biggy password for this search');
   content.append(label,pw.wrap,button('Approve this query',async ticket=>{if(!ack.checked)throw Error('Review and acknowledge the exact public query first.');const value=pw.field.value;pw.field.value='';const result=await call('search/approve',{id:preview.id,preview_hash:preview.preview_hash,password:value,reviewed:true});if(!current(ticket))return;preview=result;render();}));
  }else if(preview.state==='APPROVED'){
   status.textContent=`Approved until ${new Date(preview.expires*1000).toLocaleTimeString()}. Nothing sent yet.`;
   content.append(button('Send exact query to DuckDuckGo',async ticket=>{
    status.textContent='Sending the approved query once…';
    try{const result=await call('search/send',{id:preview.id,preview_hash:preview.preview_hash});if(!current(ticket))return;preview=result;render();}
    catch(error){if(!current(ticket))return;content.replaceChildren(destination,exact,make('p','The request may have reached DuckDuckGo. Check this attempt; do not send another copy while its outcome is uncertain.'),button('Check retained attempt',async next=>{const result=await call('search/preview?id='+encodeURIComponent(preview.id));if(!current(next))return;preview=result;render();}),button('Back to local email review',back));throw error;}
   }));
  }else if(preview.state==='SENT'){
   const result=preview.result||{};const labels={ok:'DuckDuckGo returned results.',empty:'DuckDuckGo returned no results.',challenge:'DuckDuckGo requested a challenge. No bypass or fallback was attempted.',provider_unavailable:'DuckDuckGo refused or could not serve this attempt. No fallback was attempted.',unrecognized_response:'DuckDuckGo returned an unsupported response. No fallback was attempted.'};
   status.textContent=labels[result.status]||'Attempt completed. Results unavailable.';
   content.append(make('p','External search results are untrusted. They are shown as text only; no result pages, images or external model were opened.'));
   const list=make('ol');for(const item of result.results||[]){const row=make('li');row.append(make('h4',item.title),make('p',item.snippet),make('p',item.url));list.append(row);}content.append(list);
  }else{status.textContent='This attempt is consumed or unconfirmed. It cannot be sent again.';}
  content.append(button('New public query',compose),button('Back to local email review',back));
 }
 if(adopted){preview=adopted;render();}else compose();
}
