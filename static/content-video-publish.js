'use strict';
(()=>{
 const $=id=>document.getElementById(id),root=$('video-publication');if(!root)return;
 const meta=name=>document.querySelector('meta[name='+name+']').content;
 const binding=meta('content-binding'),base=meta('content-base'),writable=meta('content-writes')!=='0',key='content-video-publication:'+binding;
 let state=null,cap=null,attempt=null,pending=false,epoch=0,timer=null;
 const selection=()=>{const v=state?.upload,a=v?.approvals?.at(-1);return v&&a?{upload_id:v.id,approval_id:a.approval_id}:null;};
 const stable=v=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,stable(v[k])])):v;
 const equal=(a,b)=>JSON.stringify(stable(a))===JSON.stringify(stable(b));
 const active=()=>state?.approved_current&&!state?.uncertain&&!state?.busy;
 const matches=()=>attempt&&equal(attempt.selection,selection())&&attempt.package_sha256===cap?.package_sha256;
 const busyStates=['prepared','checking','checked','submit_intent','submitting'];
 function retain(){localStorage.setItem(key,JSON.stringify(attempt));}
 function note(text){$('video-publication-status').textContent=text;}
 function sync(){
  root.hidden=!state?.upload?.approvals?.length&&!attempt;
  $('video-publication-new').hidden=!attempt||!active()||equal(attempt.selection,selection())||busyStates.includes(attempt.state);$('video-publication-new').disabled=pending;
  const valid=writable&&active()&&!pending,match=matches();
  $('video-publish-capability').textContent=cap?.available?'Dedicated video path qualified for this exact accepted package.':cap?.reason||'Accept the exact video, text and selected destination to check its publishing capability.';
  $('video-prepare-provider').disabled=!valid||!cap?.can_prepare||!!attempt;
  $('video-publish-once').disabled=!valid||!cap?.can_post||!$('video-public-confirm').checked||!!attempt&&(!match||attempt.state!=='video_preview_ready');
  $('video-publication-check').hidden=!attempt?.attempt_id;$('video-publication-check').disabled=pending;
  $('video-publication-reconcile').hidden=attempt?.state!=='unknown';$('video-publication-reconcile').disabled=!valid||!match;
  $('video-publication-stop').hidden=!attempt?.attempt_id||attempt.submission_fenced||!busyStates.includes(attempt.state);$('video-publication-stop').disabled=pending;
  $('video-manual-report').hidden=!active();$('video-manual-report').disabled=pending;
  const link=$('video-publication-link');link.hidden=true;
  if(attempt?.state==='published'&&attempt.external_verified&&typeof attempt.post_url==='string'){try{const u=new URL(attempt.post_url);if(u.origin==='https://www.skool.com'&&u.pathname.startsWith('/aiworkshop/')){link.href=u.href;link.hidden=false;}}catch{}}
  $('video-public-confirm').disabled=!valid||!cap?.can_post;
 }
 async function api(tool,values,operation){
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),35000);
  try{const r=await fetch(base+'/tool',{method:'POST',credentials:'same-origin',signal:controller.signal,headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':meta('csrf-token')},body:JSON.stringify({tool:'content.video.'+tool,binding_id:binding,operation_id:operation||crypto.randomUUID(),values})});const v=await r.json();if(!r.ok)throw Error(v.error||'Video action refused.');return v;}finally{clearTimeout(timeout);}
 }
 function render(v){attempt=v;retain();const exact=equal(v.selection,selection());note((exact?'':'Earlier accepted package · ')+v.state+(v.state==='published'?(v.automation_submission_verified?' · provider result and automated submission verified.':' · provider result observed; automated submission is not independently verified.') :v.state==='video_preview_ready'?' · exact video draft prepared; no Post.':v.state==='owner_reported'?' · owner-reported manual publication; no automated success or duplicate retry.':v.retained_phase==='dispatch_intent'?' · delivery fenced; awaiting actor receipt. No resend.':v.state==='unknown'?' · outcome uncertain; observe the existing result before any later decision. No retry.':'. No automatic replay.'));sync();schedule();}
 function schedule(){clearTimeout(timer);if(attempt?.attempt_id&&(busyStates.includes(attempt.state)||attempt.retained_phase==='dispatch_intent'))timer=setTimeout(()=>check(false),2000);}
 async function check(explicit=true){if(pending||!attempt?.attempt_id)return;pending=true;sync();try{render(await api('publication_status',{attempt_id:attempt.attempt_id}));}catch(error){note(error.message+' Existing job retained; no resend.');}finally{pending=false;sync();if(explicit)schedule();}}
 async function capabilities(){const token=++epoch,s=selection();cap=null;sync();if(!active()||!s)return;try{const v=await api('publication_capabilities',{selection:s});if(token===epoch&&equal(s,selection()))cap=v;}catch(error){if(token===epoch)cap={available:false,reason:error.message};}sync();}
 window.addEventListener('content-video-state',e=>{const before=JSON.stringify([selection(),state?.approved_current,state?.uncertain,state?.busy]);state=e.detail;const after=JSON.stringify([selection(),state?.approved_current,state?.uncertain,state?.busy]);if(before!==after){$('video-public-confirm').checked=false;capabilities();}sync();});
 async function begin(preview){
  if(pending||!active()||!cap?.available||attempt||(!preview&&!$('video-public-confirm').checked))return;
  const s=selection(),digest=cap.package_sha256,id=crypto.randomUUID();
  // Durable browser-side identity precedes dispatch; reload and repeated clicks cannot send it again.
  attempt={attempt_id:id,selection:s,package_sha256:digest,state:'delivery_pending'};
  try{retain();}catch(error){attempt=null;note('Could not retain publication identity; nothing dispatched.');return;}
  pending=true;sync();try{render(await api(preview?'publish_preview':'publish',{selection:s,package_sha256:digest,confirmed:true,execution_protocol:1},id));}catch(error){note(error.message+' Check this existing job. No automatic retry or replacement operation.');}finally{pending=false;sync();schedule();}
 }
 $('video-publication-new').onclick=()=>{if($('video-publication-new').hidden||pending)return;try{localStorage.setItem(key+':previous:'+attempt.attempt_id,JSON.stringify(attempt));attempt=null;retain();$('video-public-confirm').checked=false;note('New exact accepted package selected. Nothing dispatched.');sync();}catch{note('Could not retain earlier attempt; no new dispatch allowed.');}};
 $('video-prepare-provider').onclick=()=>begin(true);
 $('video-publish-once').onclick=async()=>{
  if($('video-publish-once').disabled)return;if(!attempt)return begin(false);
  pending=true;sync();try{render(await api('publish_prepared',{attempt_id:attempt.attempt_id,package_sha256:attempt.package_sha256,confirmed:true}));}catch(error){note(error.message+' Existing prepared draft retained; no replay.');}finally{pending=false;$('video-public-confirm').checked=false;sync();schedule();}
 };
 $('video-public-confirm').onchange=sync;$('video-publication-check').onclick=()=>check();
 $('video-publication-reconcile').onclick=async()=>{if($('video-publication-reconcile').disabled)return;pending=true;sync();try{render(await api('publication_reconcile',{attempt_id:attempt.attempt_id}));}catch(error){note(error.message+' No submission repeated.');}finally{pending=false;sync();}};
 $('video-publication-stop').onclick=async()=>{if(pending)return;pending=true;sync();try{render(await api('publication_stop',{attempt_id:attempt.attempt_id}));}catch(error){note(error.message+' Submission may already be fenced; check its result.');}finally{pending=false;sync();}};
 $('video-manual-report').onclick=async()=>{if(!active()||pending||!window.confirm('Confirm you manually published this exact video, text and selected destination. This blocks automated duplication; it does not verify a provider receipt.'))return;pending=true;sync();try{const v=await api('manual_report',{selection:selection(),confirmed:true});attempt={...v,attempt_id:null};retain();cap=null;note('Owner-reported manual publication retained. No automated success or duplicate replay.');}catch(error){note(error.message+' Check the retained result before another action.');}finally{pending=false;sync();}};
 try{attempt=JSON.parse(localStorage.getItem(key)||'null');if(attempt)note('Existing video publication identity retained. Check its saved result; nothing resumes automatically.');}catch{note('Retained publication details could not be read. No dispatch allowed.');attempt={state:'unreadable_identity'};}
 sync();
})();
