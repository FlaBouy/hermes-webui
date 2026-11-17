/* Biggy shared-pane content only. Existing module owns pane geometry/colors/fonts. */
(function(){
'use strict';
const element=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
function splitReport(raw){
 const text=String(raw||'').replace(/\r\n?/g,'\n').replace(/^# Website analysis\s*\n+/i,'');
 // The backend appends one final --- + raw-observations tail. A human report
 // may itself contain a Captured observations heading; keep that prose visible.
 const boundaries=[...text.matchAll(/^---[ \t]*\n+/gm)];let human=text,evidence='';
 for(let i=boundaries.length-1;i>=0;i--){
  const tail=text.slice(boundaries[i].index+boundaries[i][0].length);
  if(/^#{1,2} (?:Captured observations|Website analysis)\b/i.test(tail)&&/^#{1,2} Captured observations\s*$/im.test(tail)){
   human=text.slice(0,boundaries[i].index).trim();evidence=tail.trim();break;
  }
 }
 // Capture-only partial reports have no model/delimiter yet.
 if(!evidence){const match=/^#{1,2} Captured observations\s*$/im.exec(text);
  if(match&&/^https?:\/\//.test(text.trim())){human=text.slice(0,match.index).trim();evidence=text.slice(match.index).trim();}}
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
function mount(root,{api,sessionId,renderMarkdown,subscribeSessionChange,profileId=()=> 'biggy',storage=window.localStorage}={}){
 if(!root||typeof api!=='function'||typeof sessionId!=='function')throw Error('Biggy REA is not ready.');
 const renderer=renderMarkdown||(typeof renderMd==='function'?renderMd:null);
 root.classList.add('biggy-rea-reader');
 const column=element('div');column.className='biggy-rea-reader-column';
 const toolbar=element('div');toolbar.className='biggy-rea-reader-toolbar';
 const heading=element('h2','Website analysis'),newAnalysis=element('button','NEW ANALYSIS'),back=element('button','BACK TO REPORT');
 const previous=element('details'),previousTitle=element('summary','PREVIOUS ANALYSES'),historyList=element('div');
 previous.className='biggy-rea-history';previous.append(previousTitle,historyList);
 const review=element('button','REVIEW');review.type='button';review.disabled=true;
 newAnalysis.type=back.type='button';newAnalysis.disabled=true;back.hidden=true;toolbar.append(heading,review,previous,newAnalysis,back);
 const controls=element('details'),controlTitle=element('summary','New website analysis');controls.className='biggy-rea-controls';controls.open=true;
 const url=element('input');url.type='url';url.placeholder='https://example.com';url.setAttribute('aria-label','Public website URL');
 const urlLabel=element('label','Website');urlLabel.append(url);
 const question=element('textarea');question.placeholder='What would you like to understand about this website?';question.maxLength=2000;question.setAttribute('aria-label','Website analysis question');
 const questionLabel=element('label','Question');questionLabel.append(question);
 const start=element('button','ANALYZE WEBSITE'),cancel=element('button','CANCEL ANALYSIS'),status=element('p','Loading saved analysis…');
 const progress=element('ol'),reader=element('article'),image=element('img'),form=element('form'),interpret=element('button','WRITE REPORT FROM SAVED EVIDENCE');
 const activity=element('details'),activityTitle=element('summary','Activity');activity.className='biggy-rea-activity';activity.append(activityTitle,progress);activity.hidden=true;
 const screenshot=element('figure'),fullImage=element('a'),caption=element('figcaption','Captured viewport · Open full-size screenshot');
 screenshot.className='biggy-rea-screenshot';screenshot.hidden=true;fullImage.target='_blank';fullImage.rel='noopener noreferrer';fullImage.setAttribute('aria-label','Open full-size captured screenshot');fullImage.append(image);screenshot.append(fullImage,caption);
 const verdict=element('section'),verdictTitle=element('h3','VERDICT'),verdictText=element('div'),body=element('div');
 verdict.className='biggy-rea-verdict';verdictText.className=body.className='biggy-rea-markdown';verdict.append(verdictTitle,verdictText);
 const evidence=element('details'),evidenceTitle=element('summary','Evidence · Captured observations'),rawEvidence=element('pre');evidence.className='biggy-rea-evidence';evidence.append(evidenceTitle,rawEvidence);evidence.hidden=true;
 reader.className='biggy-rea-report';reader.hidden=true;reader.append(verdict,body,evidence);
 interpret.type='button';interpret.hidden=true;interpret.className='biggy-planner-close-workspace';
 image.alt='Captured website viewport';image.loading='lazy';
 start.disabled=true;url.disabled=true;question.disabled=true;
 status.className='biggy-rea-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 const buttons=element('div');buttons.className='biggy-rea-actions';cancel.type='button';cancel.disabled=true;buttons.append(start,cancel,interpret);
 form.append(urlLabel,questionLabel,buttons);controls.append(controlTitle,form);const detailsRow=element('div');detailsRow.className='biggy-rea-detail-row';detailsRow.append(controls,activity);const layout=element('div'),discussion=element('section'),reportColumn=element('div'),utilities=element('aside');
 layout.className='biggy-rea-layout';discussion.className='biggy-rea-discussion';discussion.setAttribute('role','dialog');discussion.setAttribute('aria-label','Analysis discussion with Biggy');discussion.hidden=true;
 utilities.className='biggy-rea-utilities';utilities.hidden=true;utilities.setAttribute('aria-label','Saved analysis utilities');
 const reviewHeading=element('h3','Analysis discussion · Biggy'),closeReview=element('button','CLOSE REVIEW'),reviewContext=element('p'),turns=element('div'),draft=element('textarea'),send=element('button','ASK BIGGY'),reviewStatus=element('p');
 closeReview.type=send.type='button';draft.maxLength=2000;draft.placeholder='Discuss this saved report…';draft.setAttribute('aria-label','Question about selected analysis');
 reviewStatus.setAttribute('role','status');reviewContext.className='biggy-rea-review-context';turns.className='biggy-rea-review-turns';
 discussion.append(reviewHeading,closeReview,reviewContext,turns,draft,send,reviewStatus);
 const utilityTitle=element('h3','Saved evidence'),runDetails=element('dl'),provenance=element('details'),provenanceTitle=element('summary','Report provenance'),showEvidence=element('button','VIEW CAPTURED OBSERVATIONS'),utilityPanel=element('section'),observationsPanel=element('section'),utilityEvidence=element('pre'),closeEvidence=element('button','CLOSE OBSERVATIONS');
 utilityPanel.className=observationsPanel.className='biggy-rea-utility-panel';observationsPanel.hidden=true;showEvidence.type=closeEvidence.type='button';
 showEvidence.addEventListener('click',()=>{utilityEvidence.textContent=rawEvidence.textContent;observationsPanel.hidden=false;observationsPanel.scrollIntoView({block:'nearest'});});closeEvidence.addEventListener('click',()=>{observationsPanel.hidden=true;});
 provenance.append(provenanceTitle,runDetails);utilityPanel.append(utilityTitle,showEvidence,provenance);observationsPanel.append(element('h3','Captured observations'),closeEvidence,utilityEvidence);utilities.append(utilityPanel,observationsPanel);
 reportColumn.className='biggy-rea-report-column';reportColumn.append(status,detailsRow,screenshot,reader);layout.append(discussion,reportColumn,utilities);column.append(toolbar,layout);root.replaceChildren(column);
 let disposed=false,timer=null,reviewTimer=null,job=null,busy=false,sid='',profile=profileId(),pendingId=null,savedReport=null,renderedReport='',newView=false,generation=0,reviewReadSequence=0,reviewPollAttempt=0,reviewFetch=null,activeReviewPost=null,reviewBusy=false,reviewData=null,reviewKey='',localReview=null;
 const current=()=>!disposed&&profile==='biggy'&&profileId()===profile;
 const reviewIdentity=()=>savedReport?.request_id+':'+savedReport?.report_sha256;
 const reviewCurrent=(identity)=>current()&&!newView&&identity===reviewIdentity();
 function saveLocal(){storage.setItem(reviewKey,JSON.stringify(localReview));}
 function renderReview(){
  const nearBottom=turns.scrollTop+turns.clientHeight>=turns.scrollHeight-48,oldScroll=turns.scrollTop;turns.replaceChildren();for(const turn of reviewData?.turns||[]){const row=element('div');row.className='biggy-rea-review-turn';row.append(element('b','You'),element('p',turn.question));if(turn.state==='completed'){const reply=element('div');markdownInto(reply,turn.reply,renderer);row.append(element('b','Biggy'),reply);}else row.append(element('p',turn.state==='pending'?'Biggy is responding…':'Reply unresolved · exact request retained; no resend'));turns.append(row);}
  if(localReview?.pending&&!reviewData?.turns?.some(t=>t.request_id===localReview.pending.request_id)){const row=element('div');row.className='biggy-rea-review-turn';row.append(element('b','You'),element('p',localReview.pending.question),element('p','Delivery unconfirmed · exact request retained; no resend'));turns.append(row);}
  turns.scrollTop=nearBottom?turns.scrollHeight:oldScroll;
  const pending=!!localReview?.pending||reviewData?.turns?.some(t=>t.state!=='completed');
  send.disabled=reviewBusy||pending||!reviewCurrent(reviewIdentity());draft.disabled=reviewBusy||!reviewCurrent(reviewIdentity());
 }
 function toggleReview(open){if(!open)stopReviewReads();discussion.hidden=!open;utilities.hidden=!open;layout.classList.toggle('is-review',open);review.setAttribute('aria-expanded',String(open));if(open){utilityPanel.insertBefore(screenshot,provenance);renderReview();}else reportColumn.insertBefore(screenshot,reader);}
 function reviewQuery(data){return 'session_id='+encodeURIComponent(data.session_id)+'&request_id='+encodeURIComponent(data.request_id)+'&report_sha256='+encodeURIComponent(data.report_sha256);}
 function acceptReview(data,selected){
  if(data.schema!=='biggy.rea.review.v1'||data.run_id!==selected.request_id||data.origin_session_id!==selected.session_id||data.report_sha256!==selected.report_sha256||!Array.isArray(data.turns))throw Error('Review identity changed. Nothing was retargeted or resent.');
  const retained=new Map((reviewData?.turns||[]).filter(t=>t.state==='completed').map(t=>[t.request_id,t]));
  const merged=data.turns.map(t=>t.state!=='completed'&&retained.get(t.request_id)?.question===t.question?retained.get(t.request_id):t);
  for(const t of retained.values())if(!merged.some(row=>row.request_id===t.request_id))merged.push(t);
  reviewData={...data,turns:merged};
  if(localReview?.pending&&reviewData.turns.some(t=>t.request_id===localReview.pending.request_id&&t.question===localReview.pending.question&&t.state==='completed')){localReview.pending=null;saveLocal();}
  renderReview();
 }
 function stopReviewReads(){clearTimeout(reviewTimer);reviewTimer=null;reviewReadSequence++;if(reviewFetch)reviewFetch.abort();reviewFetch=null;reviewPollAttempt=0;}
 function unresolvedReview(){return !!localReview?.pending||!!reviewData?.turns?.some(t=>t.state!=='completed');}
 function scheduleReviewRead(force=false){if(!current()||newView||discussion.hidden||(!force&&!unresolvedReview()))return;clearTimeout(reviewTimer);const delay=Math.min(15000,1200*Math.pow(2,Math.min(reviewPollAttempt++,4)));reviewTimer=setTimeout(()=>{reviewTimer=null;void loadReview(false);},delay);}
 async function loadReview(autoOpen=false){
  if(!savedReport?.report_sha256||!current()||newView)return;
  if(discussion.hidden&&!autoOpen)return;clearTimeout(reviewTimer);if(reviewFetch)reviewFetch.abort();const controller=new AbortController();reviewFetch=controller;const identity=reviewIdentity(),selected={...savedReport},token=generation,sequence=++reviewReadSequence;
  try{const data=await api('/api/biggy/rea/website/review?'+reviewQuery(selected),{...opts,method:'GET',signal:controller.signal});if(!reviewCurrent(identity)||token!==generation||sequence!==reviewReadSequence)return;
   acceptReview(data,selected);if(autoOpen&&(data.turns.length||localReview?.pending))toggleReview(true);
   reviewStatus.textContent=unresolvedReview()?'Waiting for Biggy’s retained response… Replies appear here automatically.':'Conversation saved with this analysis.';if(!unresolvedReview())reviewPollAttempt=0;scheduleReviewRead();
  }catch(error){if(reviewCurrent(identity)&&token===generation&&sequence===reviewReadSequence&&!controller.signal.aborted){reviewStatus.textContent='Response connection unavailable. Checking the retained request automatically; nothing is resent.';scheduleReviewRead(true);}}finally{if(reviewFetch===controller)reviewFetch=null;}
 }
 function bindReview(data){
  review.disabled=!data.report_sha256||!current()||busy;
  const key='biggy-rea-review-draft:'+data.session_id+':'+data.request_id+':'+data.report_sha256;
  if(key!==reviewKey){stopReviewReads();observationsPanel.hidden=true;reviewKey=key;reviewData=null;try{localReview=JSON.parse(storage.getItem(key)||'null');}catch{localReview=null;}if(!localReview||typeof localReview.draft!=='string')localReview={draft:'',pending:null};draft.value=localReview.draft;}
  let reviewSite=data.url;try{reviewSite=new URL(data.url).hostname;}catch{}reviewContext.textContent=reviewSite+' · '+new Date(data.created_at*1000).toLocaleString();
  renderReview();void loadReview(true);
 }
 draft.addEventListener('input',()=>{if(!current()||!localReview)return;localReview.draft=draft.value;try{saveLocal();}catch{send.disabled=true;reviewStatus.textContent='Draft storage is unavailable. Nothing was sent.';}});
 review.addEventListener('click',()=>{if(!review.disabled){toggleReview(discussion.hidden);if(!discussion.hidden)void loadReview(false);}});closeReview.addEventListener('click',()=>toggleReview(false));
 send.addEventListener('click',async()=>{
  if(send.disabled||reviewBusy||!current()||newView||!draft.value.trim())return;
  const identity=reviewIdentity(),selected={...savedReport},key=reviewKey,record=localReview;
  const request={request_id:crypto.randomUUID(),question:draft.value.trim()};record.pending=request;record.draft='';
  try{saveLocal();}catch{record.pending=null;record.draft=request.question;reviewStatus.textContent='Request identity could not be retained. Nothing was sent.';return;}
  stopReviewReads();const post={token:generation,key,identity};activeReviewPost=post;reviewBusy=true;draft.value='';renderReview();reviewStatus.textContent='Asking Biggy in this analysis conversation…';
  try{const data=await api('/api/biggy/rea/website/review',{...opts,method:'POST',body:JSON.stringify({session_id:selected.session_id,request_id:selected.request_id,report_sha256:selected.report_sha256,review_request_id:request.request_id,question:request.question})});
   if(!reviewCurrent(identity)||post.token!==generation||activeReviewPost!==post)return;if(data.schema!=='biggy.rea.review.v1'||data.run_id!==selected.request_id||data.origin_session_id!==selected.session_id||data.report_sha256!==selected.report_sha256)throw Error('Review response identity changed. Nothing was resent.');acceptReview(data,selected);
  }catch(error){if(reviewCurrent(identity)&&post.token===generation)reviewStatus.textContent='Delivery is unconfirmed. Checking the retained request automatically; nothing is resent.';}
  finally{if(activeReviewPost===post){activeReviewPost=null;reviewBusy=false;if(reviewCurrent(identity)&&post.token===generation&&reviewKey===key&&localReview===record){renderReview();if(!discussion.hidden&&unresolvedReview())void loadReview(false);}}}
 });
 async function loadHistory(){
  if(!current()){historyList.replaceChildren(element('p','Open REA in the Biggy profile to view saved analyses.'));return;}
  const token=generation;try{const history=await api('/api/biggy/rea/website/history',{...opts,method:'GET'});if(!current()||token!==generation)return;
   historyList.replaceChildren();for(const row of history.runs||[]){let host=row.url;try{host=new URL(row.url).hostname;}catch{}const button=element('button',host+' · '+new Date(row.created_at*1000).toLocaleString()+(row.status==='partial'?' · Partial':''));button.type='button';button.addEventListener('click',()=>selectRun(row));historyList.append(button);}if(!historyList.childNodes.length)historyList.append(element('p','No saved analyses for this authenticated owner.'));historyList.append(element('p','Saved analyses available to your current sign-in.'));
  }catch{if(current())historyList.replaceChildren(element('p','Saved analysis history is unavailable.'));}
 }
 previous.addEventListener('toggle',()=>{if(previous.open&&!disposed)void loadHistory();});
 async function selectRun(row){
  if(!current()||busy||reviewBusy)return;const token=++generation;clearTimeout(timer);stopReviewReads();previous.open=false;toggleReview(false);review.disabled=true;status.textContent='Opening saved analysis…';
  try{const data=await api('/api/biggy/rea/website/result?session_id='+encodeURIComponent(row.session_id)+'&request_id='+encodeURIComponent(row.request_id),{...opts,method:'GET'});if(!current()||token!==generation||data.session_id!==row.session_id||data.request_id!==row.request_id)return;newView=false;renderedReport='';savedReport=null;draw(data);storage.setItem('biggy-rea-selected:standalone',JSON.stringify({session_id:row.session_id,request_id:row.request_id}));}
  catch(error){if(current()&&token===generation)status.textContent=error.message||'Saved analysis could not be opened.';}
 }
 const unsubscribe=typeof subscribeSessionChange==='function'?subscribeSessionChange(()=>{if(disposed||current())return;generation++;clearTimeout(timer);stopReviewReads();start.disabled=cancel.disabled=interpret.disabled=review.disabled=newAnalysis.disabled=true;previous.open=false;draft.disabled=send.disabled=true;status.textContent='Biggy profile changed. Reopen REA in the correct profile; its analysis discussions are retained.';}):null;
 function showReport(data){
  const parts=splitReport(data.report);markdownInto(verdictText,parts.verdict,renderer);verdict.hidden=!parts.verdict;
  markdownInto(body,parts.body,renderer);body.hidden=!parts.body;rawEvidence.textContent=parts.evidence;utilityEvidence.textContent=parts.evidence;showEvidence.disabled=!parts.evidence;evidence.hidden=!parts.evidence;evidence.open=false;
  renderedReport=data.report;savedReport={...data};reader.hidden=false;bindReview(data);
 }
 newAnalysis.addEventListener('click',()=>{if(busy||reviewBusy||newAnalysis.disabled)return;if(!current()){status.textContent='Conversation changed. Reopen REA to start a new analysis.';return;}newView=true;toggleReview(false);review.disabled=true;newAnalysis.hidden=true;back.hidden=!savedReport;controls.open=true;controls.hidden=false;controlTitle.textContent='New website analysis';url.value='';question.value='';reader.hidden=true;screenshot.hidden=true;activity.hidden=true;interpret.hidden=true;status.textContent='Enter a public website and your question.';url.focus();});
 back.addEventListener('click',()=>{if(busy||!savedReport||!current())return;newView=false;draw(savedReport);});
 const running=j=>['authorizing','running','writing','cancelling'].includes(j?.status);
 const query=()=>`session_id=${encodeURIComponent(job.session_id||sid)}&request_id=${encodeURIComponent(job.request_id)}`;
 const opts={cache:'no-store',timeoutMs:12000,retries:0,timeoutToast:false,redirect401:false};
 function draw(data){if(!current())return;job=data;busy=running(data);start.disabled=busy;cancel.disabled=!busy;url.disabled=busy;question.disabled=busy;newAnalysis.disabled=busy;
  status.dataset.state=data.error?(data.status==='partial'?'partial':'error'):data.status;
  status.textContent=data.error||({idle:'Choose a public website and ask a question.',completed:'Analysis complete · Report saved',partial:'Partial report saved',cancelled:'Analysis cancelled; retained evidence may be partial.',writing:'Writing the report…',running:'Observing the website…',authorizing:'Requesting Core authorization…',interrupted:'Interrupted; this analysis was not replayed.'}[data.status]||data.status);
  interpret.hidden=!(data.status==='partial'&&data.report_available);interpret.disabled=busy;
  progress.replaceChildren();for(const event of data.events||[])progress.append(element('li',`${event.step} · ${event.state}${event.detail?' — '+event.detail:''}`));
  activity.hidden=!(data.events||[]).length;activity.open=busy;activityTitle.textContent=busy?'Activity · In progress':'Activity · '+(data.events||[]).length+' recorded steps';
  if(data.url)url.value=data.url;if(data.question)question.value=data.question;
  let host='';try{host=new URL(data.url).hostname;}catch{}heading.textContent=host?'Website analysis · '+host:'Website analysis';
  if(data.report&&data.report!==renderedReport)showReport(data);
  else if(data.report){savedReport={...data};bindReview(data);}
  if(data.report)reader.hidden=false;
  if(!data.report)review.disabled=true;
  runDetails.replaceChildren();for(const [label,value] of [['Website',data.url],['Captured',data.created_at?new Date(data.created_at*1000).toLocaleString():''],['Run',data.request_id],['Original analysis conversation',data.session_id],['Report SHA-256',data.report_sha256]])runDetails.append(element('dt',label),element('dd',value||'Unavailable'));
  controls.open=busy||!data.report_available||data.status==='partial';controlTitle.textContent=data.report_available?'Analysis details':'New website analysis';
  newAnalysis.hidden=false;back.hidden=true;
  screenshot.hidden=!data.screenshot_available;
  if(data.screenshot_available){const src='/api/biggy/rea/website/screenshot?'+query();if(fullImage.getAttribute('href')!==src){fullImage.href=src;image.src=src;}screenshot.hidden=false;}
  if(newView){review.disabled=true;reader.hidden=true;screenshot.hidden=true;activity.hidden=true;}
 }
 async function poll(){if(disposed||!job?.request_id)return;
  if(!current()){status.textContent='Conversation changed. Reopen REA to view its analyses.';start.disabled=true;cancel.disabled=true;interpret.disabled=true;interpret.hidden=true;return;}
  const token=generation,expected=job.request_id,origin=job.session_id||sid;
  try{const data=await api('/api/biggy/rea/website/'+(busy?'status':'result')+'?'+query(),{...opts,method:'GET'});if(!current()||token!==generation||data.request_id!==expected||data.session_id!==origin)return;draw(data);
   if(busy)timer=setTimeout(poll,1200);else if(data.report_available&&!data.report){const result=await api('/api/biggy/rea/website/result?'+query(),{...opts,method:'GET'});if(!current()||token!==generation||result.request_id!==expected||result.session_id!==origin)return;draw(result);}
  }catch(error){if(!current()||token!==generation)return;status.textContent='Progress unavailable. Reopen this pane to recover the same analysis; no analysis was replayed.';}
 }
 form.addEventListener('submit',async event=>{event.preventDefault();if(busy||reviewBusy||disposed)return;
  if(!current()){status.textContent='Conversation changed. Reopen REA before analysis.';return;}
  const token=++generation;clearTimeout(reviewTimer);toggleReview(false);review.disabled=true;pendingId=pendingId||crypto.randomUUID();job={request_id:pendingId};busy=true;start.disabled=true;url.disabled=true;question.disabled=true;cancel.disabled=false;status.textContent='Requesting Core authorization…';newView=false;savedReport=null;renderedReport='';reader.hidden=true;screenshot.hidden=true;rawEvidence.textContent='';image.removeAttribute('src');fullImage.removeAttribute('href');
  try{const data=await api('/api/biggy/rea/website/start',{...opts,timeoutMs:190000,method:'POST',body:JSON.stringify({request_id:pendingId,url:url.value,question:question.value})});if(!current()||token!==generation)return;pendingId=null;storage.setItem('biggy-rea-selected:standalone',JSON.stringify({session_id:data.session_id,request_id:data.request_id}));draw(data);if(job.request_id)await poll();}
  catch(error){if(!current()||token!==generation)return;status.textContent=`Analysis request failed or is uncertain: ${error.message||'request unavailable'}. Reopen to recover; it will not retry automatically.`;start.disabled=true;}
 });
 interpret.addEventListener('click',async()=>{if(disposed||busy||reviewBusy||job?.status!=='partial')return;
  if(!current()){interpret.disabled=true;interpret.hidden=true;status.textContent='Conversation changed. Reopen REA before requesting a report.';return;}
  const token=++generation,origin=job.session_id||sid;clearTimeout(reviewTimer);toggleReview(false);review.disabled=true;busy=true;interpret.disabled=true;start.disabled=true;cancel.disabled=false;status.textContent='Writing from saved evidence; no browser capture will run…';
  try{const data=await api('/api/biggy/rea/website/interpret',{...opts,method:'POST',body:JSON.stringify({session_id:origin,request_id:job.request_id,report_request_id:crypto.randomUUID()})});if(!current()||token!==generation)return;draw(data);await poll();}
  catch(error){if(!current()||token!==generation)return;status.textContent='Report request failed or is uncertain. Reopen to recover; no browser capture was run.';interpret.disabled=true;}
 });
 cancel.addEventListener('click',async()=>{if(!job||!current())return;const token=generation;cancel.disabled=true;
  try{const data=await api('/api/biggy/rea/website/cancel',{...opts,method:'POST',body:JSON.stringify({session_id:job.session_id||sid,request_id:job.request_id})});if(!current()||token!==generation)return;draw(data);await poll();}
  catch(error){if(!current()||token!==generation)return;status.textContent='Cancellation unconfirmed. The current analysis was not restarted.';}
 });
 (async()=>{
  if(profile!=='biggy'){status.textContent='Open REA in the Biggy profile. No general conversation is required.';return;}
  try{const token=generation;let selected;try{selected=JSON.parse(storage.getItem('biggy-rea-selected:standalone')||'null');}catch{}let data;
   if(selected){try{data=await api('/api/biggy/rea/website/result?session_id='+encodeURIComponent(selected.session_id)+'&request_id='+encodeURIComponent(selected.request_id),{...opts,method:'GET'});}catch{data=null;}}
   if(!data)data=await api('/api/biggy/rea/website/latest',{...opts,method:'GET'});
   if(!current()||token!==generation)return;draw(data);if(job.request_id)await poll();void loadHistory();}
  catch(error){if(!current())return;status.textContent='REA is unavailable for this Biggy sign-in. Reopen after checking the Biggy profile.';start.disabled=true;}
 })();
 return Object.freeze({dispose(){disposed=true;generation++;clearTimeout(timer);stopReviewReads();if(typeof unsubscribe==='function')unsubscribe();root.classList.remove('biggy-rea-reader');root.replaceChildren();}});
}
window.BiggyREAWebsite=Object.freeze({mount});
})();
