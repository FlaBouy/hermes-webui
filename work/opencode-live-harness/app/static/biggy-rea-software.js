/* Biggy shared-pane content only. Existing module owns pane geometry/colors/fonts. */
(function(){
'use strict';
const element=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
function splitReport(raw){
 const text=String(raw||'').replace(/\r\n?/g,'\n').replace(/^# Software analysis\s*\n+/i,'');
 // The backend appends one final --- + raw-observations tail. A human report
 // may itself contain a Captured observations heading; keep that prose visible.
 const boundaries=[...text.matchAll(/^---[ \t]*\n+/gm)];let human=text,evidence='';
 for(let i=boundaries.length-1;i>=0;i--){
  const tail=text.slice(boundaries[i].index+boundaries[i][0].length);
  if(/^#{1,2} (?:Captured observations|Software analysis)\b/i.test(tail)&&/^#{1,2} Captured observations\s*$/im.test(tail)){
   human=text.slice(0,boundaries[i].index).trim();evidence=tail.trim();break;
  }
 }
 // Capture-only partial reports have no model/delimiter yet.
 if(!evidence){
  const captured=/^Apple Notes[ \t]*\n+#{1,2} Captured observations[ \t]*\n+```json[ \t]*\n([\s\S]*?)\n```[ \t]*\s*$/.exec(text.trim());
  if(captured){
   try{const facts=JSON.parse(captured[1]);
    if(facts?.schema==='biggy.rea.software-evidence.v1'){
     const match=/^#{1,2} Captured observations\s*$/im.exec(text);
     human=text.slice(0,match.index).trim();evidence=text.slice(match.index).trim();
    }
   }catch(_error){/* Unrecognized human prose remains in the report. */}
  }
 }
 const blocks=human.split(/\n\s*\n/);let verdict='';
 const index=blocks.findIndex(block=>block.trim()&&!/^(?:#|\||[-*] |\d+\. |```|https?:\/\/|Question:)/.test(block.trim()));
 if(index>=0)verdict=blocks.splice(index,1)[0];
 return {verdict,body:blocks.join('\n\n'),evidence};
}
function markdownInto(node,text,renderer){
 if(typeof renderer!=='function'){node.textContent=text;return;}
 try{
  // Existing app renderMd sanitizes raw HTML/attributes. Inert template keeps
  // even allowed report images from fetching before we replace them with text.
  const template=document.createElement('template');template.innerHTML=renderer(text);
  const passive=new Set(['P','BR','STRONG','EM','DEL','CODE','PRE','H1','H2','H3','H4','H5','H6','UL','OL','LI','TABLE','THEAD','TBODY','TR','TH','TD','HR','BLOCKQUOTE','A','DIV','SPAN']);
  template.content.querySelectorAll('*').forEach(item=>{
   if(item.tagName==='IMG'){item.replaceWith(document.createTextNode(item.alt?'[Image: '+item.alt+']':''));return;}
   if(['SCRIPT','STYLE','IFRAME','AUDIO','VIDEO','OBJECT','EMBED','SOURCE','PICTURE','LINK','META'].includes(item.tagName)){item.remove();return;}
   if(!passive.has(item.tagName)){item.replaceWith(...item.childNodes);return;}
   const href=item.tagName==='A'?(item.getAttribute('href')||''):'';
   [...item.attributes].forEach(attr=>item.removeAttribute(attr.name));
   if(item.tagName==='A'){
    if(!/^https?:\/\//i.test(href)){item.replaceWith(document.createTextNode(item.textContent));return;}
    item.href=href;item.target='_blank';item.rel='noopener noreferrer';
   }
  });
  node.replaceChildren(template.content.cloneNode(true));
 }catch(error){node.textContent=text;}
}
function mount(root,{api,sessionId,renderMarkdown}={}){
 if(!root||typeof api!=='function'||typeof sessionId!=='function')throw Error('Biggy REA is not ready.');
 const renderer=renderMarkdown||(typeof renderMd==='function'?renderMd:null);
 root.classList.add('biggy-rea-reader');
 const column=element('div');column.className='biggy-rea-reader-column';
 const toolbar=element('div');toolbar.className='biggy-rea-reader-toolbar';
 const heading=element('h2','Software analysis'),newAnalysis=element('button','NEW ANALYSIS'),back=element('button','BACK TO REPORT');
 newAnalysis.type=back.type='button';newAnalysis.disabled=true;back.hidden=true;toolbar.append(heading,newAnalysis,back);
 const controls=element('details'),controlTitle=element('summary','New software analysis');controls.className='biggy-rea-controls';controls.open=true;
 const url=element('select');url.className='biggy-rea-software-select';const option=element('option','Apple Notes — static installed bundle');option.value='apple_notes';url.append(option);url.value='apple_notes';url.setAttribute('aria-label','Software target');
 const urlLabel=element('label','Software');urlLabel.append(url);
 const question=element('textarea');question.placeholder='What would you like to understand about this software?';question.maxLength=2000;question.setAttribute('aria-label','Software analysis question');
 const questionLabel=element('label','Question');questionLabel.append(question);
 const start=element('button','ANALYZE SOFTWARE'),cancel=element('button','CANCEL ANALYSIS'),status=element('p','Loading saved analysis…');
 const progress=element('ol'),reader=element('article'),form=element('form'),interpret=element('button','WRITE REPORT FROM SAVED EVIDENCE');
 const activity=element('details'),activityTitle=element('summary','Activity');activity.className='biggy-rea-activity';activity.append(activityTitle,progress);activity.hidden=true;
 const screenshot=element('section');screenshot.className='biggy-rea-software-identity';screenshot.hidden=true;const badge=element('b','N'),identity=element('div');badge.setAttribute('aria-hidden','true');screenshot.append(badge,identity);
 const verdict=element('section'),verdictTitle=element('h3','VERDICT'),verdictText=element('div'),body=element('div');
 verdict.className='biggy-rea-verdict';verdictText.className=body.className='biggy-rea-markdown';verdict.append(verdictTitle,verdictText);
 const evidence=element('details'),evidenceTitle=element('summary','Evidence · Captured observations'),rawEvidence=element('pre');evidence.className='biggy-rea-evidence';evidence.append(evidenceTitle,rawEvidence);evidence.hidden=true;
 reader.className='biggy-rea-report';reader.hidden=true;reader.append(verdict,body,evidence);
 interpret.type='button';interpret.hidden=true;interpret.className='biggy-planner-close-workspace';
 start.disabled=true;url.disabled=true;question.disabled=true;
 status.className='biggy-rea-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 const buttons=element('div');buttons.className='biggy-rea-actions';cancel.type='button';cancel.disabled=true;buttons.append(start,cancel,interpret);
 form.append(urlLabel,questionLabel,buttons);controls.append(controlTitle,form);const detailsRow=element('div');detailsRow.className='biggy-rea-detail-row';detailsRow.append(controls,activity);column.append(toolbar,status,detailsRow,screenshot,reader);root.replaceChildren(column);
 let disposed=false,timer=null,job=null,busy=false,sid=sessionId(),pendingId=null,savedReport=null,renderedReport='',newView=false;
 function showReport(data){
  const parts=splitReport(data.report);markdownInto(verdictText,parts.verdict,renderer);verdict.hidden=!parts.verdict;
  markdownInto(body,parts.body,renderer);body.hidden=!parts.body;rawEvidence.textContent=parts.evidence;evidence.hidden=!parts.evidence;evidence.open=false;
  renderedReport=data.report;savedReport={...data};reader.hidden=false;
 }
 newAnalysis.addEventListener('click',()=>{if(busy||newAnalysis.disabled)return;if(sessionId()!==sid){status.textContent='Conversation changed. Reopen REA to start a new analysis.';return;}newView=true;newAnalysis.hidden=true;back.hidden=!savedReport;controls.open=true;controls.hidden=false;controlTitle.textContent='New software analysis';url.value='apple_notes';question.value='';reader.hidden=true;screenshot.hidden=true;activity.hidden=true;interpret.hidden=true;status.textContent='Enter a qualified software bundle and your question.';url.focus();});
 back.addEventListener('click',()=>{if(busy||!savedReport||sessionId()!==sid)return;newView=false;draw(savedReport);});
 const running=j=>['authorizing','running','writing','cancelling'].includes(j?.status);
 const query=()=>`session_id=${encodeURIComponent(sid)}&request_id=${encodeURIComponent(job.request_id)}`;
 const opts={timeoutMs:12000,retries:0,timeoutToast:false,redirect401:false};
 function draw(data){if(disposed)return;job=data;busy=running(data);start.disabled=busy;cancel.disabled=!busy;url.disabled=busy;question.disabled=busy;newAnalysis.disabled=busy;
  status.dataset.state=data.error?(data.status==='partial'?'partial':'error'):data.status;
  status.textContent=data.error||({idle:'Choose a qualified software bundle and ask a question.',completed:'Analysis complete · Report saved',partial:'Partial report saved',cancelled:'Analysis cancelled; retained evidence may be partial.',writing:'Writing the report…',running:'Inspecting the static software bundle…',authorizing:'Requesting Core authorization…',interrupted:'Interrupted; this analysis was not replayed.'}[data.status]||data.status);
  interpret.hidden=!(data.status==='partial'&&data.report_available);interpret.disabled=busy;
  progress.replaceChildren();for(const event of data.events||[])progress.append(element('li',`${event.step} · ${event.state}${event.detail?' — '+event.detail:''}`));
  activity.hidden=!(data.events||[]).length;activity.open=busy;activityTitle.textContent=busy?'Activity · In progress':'Activity · '+(data.events||[]).length+' recorded steps';
  if(data.target_id)url.value=data.target_id;if(data.question)question.value=data.question;
  heading.textContent=data.target_name?'Software analysis · '+data.target_name:'Software analysis';
  if(data.report&&data.report!==renderedReport)showReport(data);
  else if(data.report)savedReport={...data};
  if(data.report)reader.hidden=false;
  controls.open=busy||!data.report_available||data.status==='partial';controlTitle.textContent=data.report_available?'Analysis details':'New software analysis';
  newAnalysis.hidden=!data.report_available;back.hidden=true;
  if(data.target_name){identity.textContent=data.target_name+(data.target_version?' · '+data.target_version:'')+' · Static bundle only · App not launched';screenshot.hidden=false;}
  if(newView){reader.hidden=true;screenshot.hidden=true;activity.hidden=true;}
 }
 async function poll(){if(disposed||!job?.request_id)return;
  if(sessionId()!==sid){status.textContent='Conversation changed. Reopen REA to view its analyses.';start.disabled=true;cancel.disabled=true;interpret.disabled=true;interpret.hidden=true;return;}
  try{const data=await api('/api/biggy/rea/software/'+(busy?'status':'result')+'?'+query(),{...opts,method:'GET'});draw(data);
   if(busy)timer=setTimeout(poll,1200);else if(data.report_available&&!data.report){const result=await api('/api/biggy/rea/software/result?'+query(),{...opts,method:'GET'});draw(result);}
  }catch(error){status.textContent='Progress unavailable. Reopen this pane to recover the same analysis; no analysis was replayed.';}
 }
 form.addEventListener('submit',async event=>{event.preventDefault();if(busy||disposed)return;
  sid=sessionId();if(!sid){status.textContent='Select a Biggy conversation before analysis.';return;}
  pendingId=pendingId||crypto.randomUUID();job={request_id:pendingId};busy=true;start.disabled=true;url.disabled=true;question.disabled=true;cancel.disabled=false;status.textContent='Requesting Core authorization…';newView=false;savedReport=null;renderedReport='';reader.hidden=true;screenshot.hidden=true;rawEvidence.textContent='';
  try{const data=await api('/api/biggy/rea/software/start',{...opts,timeoutMs:190000,method:'POST',body:JSON.stringify({session_id:sid,request_id:pendingId,target_id:url.value,question:question.value})});pendingId=null;draw(data);if(job.request_id)await poll();}
  catch(error){status.textContent=`Analysis request failed or is uncertain: ${error.message||'request unavailable'}. Reopen to recover; it will not retry automatically.`;start.disabled=true;}
 });
 interpret.addEventListener('click',async()=>{if(disposed||busy||job?.status!=='partial')return;
  if(sessionId()!==sid){interpret.disabled=true;interpret.hidden=true;status.textContent='Conversation changed. Reopen REA before requesting a report.';return;}
  busy=true;interpret.disabled=true;start.disabled=true;cancel.disabled=false;status.textContent='Writing from saved evidence; no static analysis will repeat…';
  try{draw(await api('/api/biggy/rea/software/interpret',{...opts,method:'POST',body:JSON.stringify({session_id:sid,request_id:job.request_id,report_request_id:crypto.randomUUID()})}));await poll();}
  catch(error){status.textContent='Report request failed or is uncertain. Reopen to recover; no static analysis was run.';interpret.disabled=true;}
 });
 cancel.addEventListener('click',async()=>{if(!job||disposed)return;cancel.disabled=true;
  try{draw(await api('/api/biggy/rea/software/cancel',{...opts,method:'POST',body:JSON.stringify({session_id:sid,request_id:job.request_id})}));await poll();}
  catch(error){status.textContent='Cancellation unconfirmed. The current analysis was not restarted.';}
 });
 (async()=>{if(!sid){status.textContent='Select a Biggy conversation before analysis.';return;}
  try{draw(await api('/api/biggy/rea/software/latest?session_id='+encodeURIComponent(sid),{...opts,method:'GET'}));if(job.request_id)await poll();}
  catch(error){status.textContent='REA is unavailable for the current owner or conversation.';start.disabled=true;}
 })();
 return Object.freeze({dispose(){disposed=true;clearTimeout(timer);root.classList.remove('biggy-rea-reader');root.replaceChildren();}});
}
window.BiggyREASoftware=Object.freeze({mount});
})();
