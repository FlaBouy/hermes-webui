/* One explicit NEW original-directory read. No ordinary cursor mutation or replay. */
(function(global){'use strict';
const clone=v=>JSON.parse(JSON.stringify(v)),same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const SHA=/^[a-f0-9]{64}$/,UUID=/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
function create({sessionId,api,storage,locks,isBusy,core=global.BiggyOriginalArmoryCore}){
 const sid=sessionId();let disposed=false,generation=0,inflight=false,selected=null,verified=null;
 const current=()=>!disposed&&!!sid&&sessionId()===sid;
 const requireCurrent=()=>{if(!current())throw Error('Conversation changed. Nothing was resent.');};
 const prefix='biggy-original-directory-recovery:'+sid+':';
 function records(){
  requireCurrent();const result=new Map();
  for(let i=0;i<storage.length;i++){
   const key=storage.key(i);if(!key||key.startsWith('biggy-original-directory-recovery:'))continue;
   if(!(key.startsWith('biggy-workspace-discussion')||key.startsWith('biggy-workspace-unanswered:')))continue;
   let row;try{row=JSON.parse(storage.getItem(key));}catch(_){continue;}
   if(row?.session_id===sid&&UUID.test(row.request_id||'')&&row.question===core.question&&core.isSnapshot(row.snapshot))
    result.set(row.request_id,clone(row));
  }return [...result.values()];
 }
 function rawOld(){
  const value={};for(let i=0;i<storage.length;i++){const k=storage.key(i);
   if(k&&!k.startsWith('biggy-original-directory-recovery:')&&(k.startsWith('biggy-workspace-discussion')||k.startsWith('biggy-workspace-unanswered:')))
    value[k]=storage.getItem(k);
  }return value;
 }
 async function review(oldId){
  requireCurrent();if(inflight)throw Error('A recovery action is already in flight.');
  const row=records().find(r=>r.request_id===oldId);if(!row)throw Error('Choose the exact retained original directory record.');
  const g=++generation,before=rawOld();inflight=true;
  try{
  const result=await api('/api/biggy/workspace-discussion/receipt?session_id='+encodeURIComponent(sid)+'&request_id='+encodeURIComponent(oldId)+'&directory_recovery_review=1',{retries:0});
  requireCurrent();if(g!==generation||!same(rawOld(),before))throw Error('Retained request changed during review.');
  if(result?.schema!=='biggy.original-directory-recovery-review.v1'||result.session_id!==sid||result.old_request_id!==oldId
   ||!SHA.test(result.old_record_revision||'')||!SHA.test(result.repair_identity||'')||result.server_session_verified!==true
   ||result.question!==core.question||!core.isSnapshot(result.snapshot))throw Error('No matching server-verified directory recovery review.');
  const localReview={...result,local_review_generation:g};
  selected={review:clone(localReview),raw:before,generation:g};return clone(localReview);
  }finally{inflight=false;}
 }
 async function inspect(cursor,g=generation,before=rawOld()){
  requireCurrent();const result=await api('/api/biggy/workspace-discussion/receipt?session_id='+encodeURIComponent(sid)+'&request_id='+encodeURIComponent(cursor.record.request_id),{retries:0});
  requireCurrent();if(g!==generation||!same(rawOld(),before))throw Error('Recovery review changed.');
  const accepted=await core.validateRetainedFinal(cursor.record,result);requireCurrent();
  if(g!==generation||!same(rawOld(),before))throw Error('Recovery review changed.');
  if(accepted){verified=clone(accepted.source_packet.rows[0].directory);return {verified:true,receipt:accepted,generation:g};}
  return {verified:false,request_id:cursor.record.request_id,generation:g,message:'The new request remains retained without verified directory evidence. Nothing was resent.'};
 }
 async function start(reviewValue,ownerConfirmed){
  requireCurrent();if(ownerConfirmed!==true)throw Error('Explicit confirmation is required for ONE NEW read.');
  if(inflight||isBusy())throw Error('Biggy or recovery is already busy.');
  if(!selected||!same(selected.review,reviewValue)||selected.generation!==generation||!same(rawOld(),selected.raw))throw Error('Review is stale.');
  if(reviewValue.new_request_allowed!==true)throw Error('Server recovery review does not allow a new request.');
  if(!locks||typeof locks.request!=='function')throw Error('Safe cross-tab reservation is unavailable. Nothing was sent.');
  const localKey=prefix+reviewValue.repair_identity,g=generation;inflight=true;
  try{return await locks.request(localKey,{ifAvailable:true},async lock=>{
   requireCurrent();if(!lock||g!==generation||!same(rawOld(),selected.raw))throw Error('Recovery reservation is busy or stale.');
   if(storage.getItem(localKey)!==null)throw Error('This repair already has a retained recovery attempt. Nothing was resent.');
   const prior=records();
   // A different ordinary pending request is never displaced, even if its backend has settled.
   const pending=global.BiggyWorkspaceDiscussionStorage?.getPending(storage,sid);
   if(pending&&pending.request_id!==reviewValue.old_request_id)throw Error('Another ordinary request is pending.');
   if(!prior.some(r=>r.request_id===reviewValue.old_request_id))throw Error('The old retained record is unavailable.');
   const rid=global.crypto.randomUUID(),confirmation=global.crypto.randomUUID();
   if(!UUID.test(rid)||!UUID.test(confirmation)||rid===reviewValue.old_request_id)throw Error('New request identity is invalid.');
   const cursor={schema:'biggy.original-directory-recovery-cursor.v1',state:'consumed_before_POST',
    old_request_id:reviewValue.old_request_id,repair_identity:reviewValue.repair_identity,
    record:{session_id:sid,request_id:rid,question:core.question,snapshot:core.snapshot()},confirmation_id:confirmation};
   const raw=JSON.stringify(cursor);storage.setItem(localKey,raw);if(storage.getItem(localKey)!==raw)throw Error('Recovery cursor was not retained.');
   requireCurrent();if(g!==generation||!same(rawOld(),selected.raw))throw Error('Conversation or old request changed before POST; recovery remains consumed.');
   const auth={schema:'biggy.original-directory-recovery-authorization.v1',old_request_id:reviewValue.old_request_id,
    new_request_id:rid,repair_identity:reviewValue.repair_identity,old_record_revision:reviewValue.old_record_revision,
    confirmation_id:confirmation,owner_input:'explicit_one_new_directory_read'};
   try{await api('/api/chat/start',{method:'POST',retries:0,body:JSON.stringify({session_id:sid,request_id:rid,message:core.question,
      workspace_discussion:core.snapshot(),original_directory_recovery:auth})});}
   catch(error){if(error?.status!==409)throw Error('The NEW request outcome is unknown; its recovery cursor is consumed. Nothing will be resent.');}
   requireCurrent();if(g!==generation||!same(rawOld(),selected.raw))throw Error('Scope or old request changed; recovery remains retained.');
   return await inspect(cursor,g,selected.raw);
  });}finally{inflight=false;}
 }
 async function reviewNew(){
  requireCurrent();if(inflight)throw Error('Recovery is in flight.');
  if(!selected)throw Error('Review the old record first.');
  const raw=storage.getItem(prefix+selected.review.repair_identity);let cursor;try{cursor=JSON.parse(raw);}catch(_){}
  if(cursor?.schema!=='biggy.original-directory-recovery-cursor.v1'||cursor.repair_identity!==selected.review.repair_identity
   ||cursor.record?.session_id!==sid||!UUID.test(cursor.record?.request_id||'')||cursor.record.question!==core.question||!core.isSnapshot(cursor.record.snapshot))
    throw Error('No exact retained new recovery request exists.');
  inflight=true;try{return await inspect(cursor);}finally{inflight=false;}
 }
 return {records,review,start,reviewNew,directory:()=>current()&&verified?clone(verified):null,
  dispose(){disposed=true;generation++;},mount(root,onVerified){
   const doc=root.ownerDocument,box=doc.createElement('section'),label=doc.createElement('p'),select=doc.createElement('select'),
    reviewButton=doc.createElement('button'),newButton=doc.createElement('button'),resultButton=doc.createElement('button'),detail=doc.createElement('pre');
   label.textContent='Retained original directory request · review before authorizing one NEW read';
   select.setAttribute('aria-label','Retained original directory request');
   for(const row of records()){const option=doc.createElement('option');option.value=row.request_id;option.textContent=row.request_id;select.append(option);}
   reviewButton.textContent='Review retained request';newButton.textContent='Authorize ONE NEW directory read';resultButton.textContent='Review new request result';
   for(const b of [reviewButton,newButton,resultButton])b.type='button';newButton.disabled=true;
   const showResult=result=>{requireCurrent();if(result.generation!==generation)throw Error('Recovery review changed.');detail.textContent=result.verified?'Verified original directory received; connection state remains unqualified.':result.message;if(result.verified)onVerified();};
   reviewButton.onclick=async()=>{try{const r=await review(select.value);detail.textContent='Old request: '+r.old_request_id+'\nNative: '+r.native_state+'; source: '+r.source_state+'\n'+r.question+'\nInstalled runtime repair: '+r.repair_identity+'\n'+r.reason;newButton.disabled=!r.new_request_allowed;}catch(e){detail.textContent=e.message;newButton.disabled=true;}};
   select.onchange=()=>{generation++;selected=null;newButton.disabled=true;};
   newButton.onclick=async event=>{if(event.isTrusted!==true)return;try{const r=selected?.review;if(!r)return;
    if(!global.confirm('Preserve old request '+r.old_request_id+' and authorize ONE NEW read?\n'+r.question+'\nRepair '+r.repair_identity))return;
    newButton.disabled=true;showResult(await start(r,true));}catch(e){detail.textContent=e.message;}};
   resultButton.onclick=async()=>{try{showResult(await reviewNew());}catch(e){detail.textContent=e.message;}};
   box.append(label,select,reviewButton,newButton,resultButton,detail);root.append(box);return box;
  }};
}
global.BiggyOriginalDirectoryRecovery=Object.freeze({create});
})(typeof window==='undefined'?globalThis:window);
