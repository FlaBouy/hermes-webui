/* Scoped typed knowledge in the EXISTING Sentinel/response surfaces. Voice stays unchanged. */
(function(root){'use strict';
 function create(env){
  const subjectOf=value=>value?.subject===undefined?'sentinel':value.subject;
  const titles={sentinel:'Reviewed Sentinel Property and Network lesson',olympus:'Reviewed Olympus geographic services lesson'};
  const legacyKey='biggy:typed-sentinel-requests:v1',legacyPrepareKey='biggy:typed-sentinel-preparation:v1';
  const key='biggy:typed-sentinel-requests:v2:'+env.clientId,prepareKey='biggy:typed-sentinel-preparation:v2:'+env.clientId;
  let records={},active='',inflight=new Set(),preparing=false,preparation=null;
  // Migrate only this client's retained work. Never rewrite or delete the shared legacy maps.
  const owned=value=>Object.fromEntries(Object.entries(value&&typeof value==='object'&&!Array.isArray(value)?value:{})
    .filter(([id,row])=>row&&row.body?.client_id===env.clientId&&row.body.request_id===id));
  try{
   const legacy=Object.fromEntries(Object.entries(owned(JSON.parse(env.storage.getItem(legacyKey)||'{}'))).filter(([,row])=>row.phase!=='done'));
   const current=owned(JSON.parse(env.storage.getItem(key)||'{}'));
   records={...legacy,...current};env.storage.setItem(key,JSON.stringify(records));
  }catch(_){}
  try{
   const current=JSON.parse(env.storage.getItem(prepareKey)||'null');
   if(current?.client_id===env.clientId)preparation=current;
   else{const legacy=JSON.parse(env.storage.getItem(legacyPrepareKey)||'null');if(legacy?.client_id===env.clientId){preparation=legacy;env.storage.setItem(prepareKey,JSON.stringify(legacy));}}
  }catch(_){}
  const save=()=>env.storage.setItem(key,JSON.stringify(records));
  const same=(a,b)=>a.profile==='biggy'&&b.profile==='biggy'&&a.session_id===b.session_id&&a.epoch===b.epoch&&subjectOf(a)===subjectOf(b)&&b.sentinel===true;
  const currentDraft=()=>env.draft().trim();
  function notice(record,message){
   env.notify(message);
   env.render({key:record.body.request_id,status:'Request retained',turns:[{via:'typed',heard:record.body.text,reply:message,core:false,speaker:'Biggy'}]});
  }
  async function send(text){
   if(root.BiggySynologyAction?.isActionRequest(text))return false;
   text=text.trim();let start=env.state();if(start.profile!=='biggy'||!titles[subjectOf(start)]||!start.sentinel||!text||text.startsWith('/')||start.attachments||currentDraft()!==text)return false;
   if(!start.session_id){
    if(!env.ensureSession){env.notify('Conversation preparation is unavailable. Your draft is retained.');return true;}
    if(preparing){env.notify('Your new conversation is being prepared. The draft is retained.');return true;}
    if(preparation&&preparation.client_id===env.clientId&&preparation.text===text&&subjectOf(preparation)===subjectOf(start)&&preparation.phase!=='done'){
     env.notify('The earlier conversation preparation needs reconciliation. Its draft is retained; it will not be repeated automatically.');return true;
    }
    preparing=true;
    try{
     preparation={client_id:env.clientId,request_id:env.uuid(),subject:subjectOf(start),text,phase:'pending'};env.storage.setItem(prepareKey,JSON.stringify(preparation));
     const created=await env.ensureSession(text,start);
     if(created?.state==='not_started'){preparation=null;env.storage.removeItem?.(prepareKey);env.notify('The conversation context is not ready. Your draft is retained; no request was sent.');return true;}
     if(created?.state!=='ready'||!created.session_id){preparation.phase='unknown';env.storage.setItem(prepareKey,JSON.stringify(preparation));env.notify('Conversation preparation was not confirmed in this context. Your draft is retained; nothing was sent.');return true;}
     preparation.phase='done';preparation.session_id=created.session_id;env.storage.setItem(prepareKey,JSON.stringify(preparation));start=env.state();
     if(start.session_id!==created.session_id||start.profile!=='biggy'||!start.sentinel||start.attachments||currentDraft()!==text){env.notify('Your conversation or draft changed during preparation. Nothing was sent.');return true;}
    }catch(_){if(preparation){preparation.phase='unknown';try{env.storage.setItem(prepareKey,JSON.stringify(preparation));}catch(_){}}env.notify('Conversation preparation needs reconciliation. Your draft is retained; nothing was resent.');return true;}
    finally{preparing=false;}
   }
   // A different draft/session is a genuinely new request; old uncertain rows stay intact.
   let record=Object.values(records).reverse().find(r=>r.body.session_id===start.session_id&&r.body.text===text&&subjectOf(r.body)===subjectOf(start)&&r.phase!=='done');
   if(record&&inflight.has(record.body.request_id)){env.notify('That request is still being checked. You can continue with a different message; its original draft remains saved.');return true;}
   if(record&&record.phase==='voice_reserved_unknown'){notice(record,'The earlier Voice turn may have been sent and will not be repeated. Its original draft is retained; you can continue with a different message or conversation.');return true;}
   try{
    if(!record){record={phase:'pending',body:{session_id:start.session_id,request_id:env.uuid(),client_id:env.clientId,context_epoch:start.epoch,subject:subjectOf(start),text}};records[record.body.request_id]=record;save();}
    const identity=record.body.request_id;active=identity;inflight.add(identity);
    const result=await env.native(record.body);
    if(result.request_id!==identity||result.session_id!==start.session_id||result.client_id!==record.body.client_id||result.context_epoch!==record.body.context_epoch)throw Error('Uncorrelated typed response');
    if(active!==identity||!same(start,env.state())){record.phase='unshown';save();env.notify('The earlier request is retained in its own context; no answer or command was applied here.');return true;}
    if(result.route==='not_started'&&result.no_effect===true){record.phase='done';save();notice(record,result.answer||'The local procedure is unavailable. Nothing was sent; your draft is retained.');return true;}
    if(result.route==='voice'||result.route==='owner_procedure_v2'){
     if(result.route==='owner_procedure_v2'&&(!result.local_procedure||!env.ownerProcedureSupported?.())){record.phase='voice_not_sent';save();notice(record,'Refresh this page normally to use the updated local procedure. No Voice turn was sent; your draft is retained.');return true;}
     if(currentDraft()!==text){record.phase='voice_not_sent';save();env.notify('Your draft changed. Nothing was sent to Voice; the earlier request is retained.');return true;}
     if(env.authorizeVoice&&(!await env.authorizeVoice(record.body,result)||active!==identity||!same(start,env.state()))){record.phase='voice_not_sent';save();notice(record,'The conversation authorization changed. No Voice turn was sent; your draft is retained.');return true;}
     // Persist BEFORE Voice. An ambiguous Voice response/reload can never replay it.
     record.phase='voice_reserved_unknown';save();
     const answer=result.route==='owner_procedure_v2'?await env.ownerProcedureVoice(text):await env.voice(text);
     if(!answer||!answer.turn_id){notice(record,'Voice submission is unconfirmed. The original turn will not be resent. You can continue with a different message.');return true;}
     if(answer.whole_instruction===true&&!(answer.status==='ok'&&answer.sequence_receipt?.complete===true&&Array.isArray(answer.sequence_receipt.steps)&&answer.sequence_receipt.steps.length>=2&&answer.sequence_receipt.steps.every(step=>step.confirmed===true))){record.phase=answer.sequence_receipt?'voice_reserved_unknown':'done';record.voice_turn_id=answer.turn_id;save();notice(record,answer.sequence_receipt?'The whole instruction did not finish. Confirmed earlier steps and this exact turn are retained; the original draft will not be repeated automatically.':'No complete scoped plan was executed. Your original draft is retained; nothing will be repeated automatically.');return true;}
     if(result.route==='owner_procedure_v2'&&(answer.status!=='ok'||answer.owner_procedure?.revision!==result.local_procedure.revision||answer.owner_procedure?.review_id!==result.local_procedure.review_id||!Array.isArray(answer.owner_procedure?.steps)||answer.owner_procedure.steps.length!==2||answer.owner_procedure.steps.some(step=>step.acknowledged!==true))){record.phase='voice_reserved_unknown';record.voice_turn_id=answer.turn_id;save();notice(record,'The procedure did not finish with both confirmed steps. Its turn and original draft are retained; it will not be repeated automatically.');return true;}
     record.phase='done';record.voice_turn_id=answer.turn_id;save();if(same(start,env.state())&&currentDraft()===text)env.clear();return true;
    }
    if(result.route==='native'){
     const e=result.evidence;
     if(!e||e.title!==titles[subjectOf(start)]||!e.current_material_pins||e.source_gaps?.length||typeof result.answer!=='string'||!result.answer.trim())throw Error('Missing reviewed source evidence');
     const evidence='Source: '+e.title+'. Read '+e.read_at+'. Revision '+e.lesson_revision+'.';
     if(!env.render({key:identity,status:'Reviewed '+(subjectOf(start)==='olympus'?'Olympus':'Sentinel')+' knowledge',turns:[{via:'typed',heard:text,reply:result.answer+'\n\n'+evidence,core:true,speaker:'Biggy'}]})){record.phase='unshown';save();env.notify('The existing response display is occupied. Your verified request and draft are retained; send the same question to inspect its receipt.');return true;}
     record.phase='done';save();if(currentDraft()===text)env.clear();return true;
    }
    record.phase='unknown';save();notice(record,'This request has no confirmed result. Its draft and identity are retained. You can send a different message, or send this exact question again to inspect the original receipt without repeating work.');return true;
   }catch(_){
    if(record){record.phase=record.phase==='voice_reserved_unknown'?'voice_reserved_unknown':'unknown';try{save();}catch(_){}if(active===record.body.request_id&&same(start,env.state()))notice(record,'The request needs reconciliation; its draft and identity remain saved. A different message or conversation can proceed. Nothing was resent.');}
    return true;
   }finally{if(record)inflight.delete(record.body.request_id);}
  }
  return {send,get pendingRequests(){return Object.values(records).filter(r=>r.phase!=='done');},get busy(){return inflight.size>0;}};
 }
 if(typeof module!=='undefined')module.exports={create};
 if(!root.document||root.__typedSentinelLearning)return;
 const clientKey='biggy:typed-sentinel-client:v1';let client=root.sessionStorage.getItem(clientKey);if(!client){client=crypto.randomUUID();root.sessionStorage.setItem(clientKey,client);}
 let epoch=crypto.randomUUID();for(const name of ['biggy:session-adopted','biggy:session-opened'])root.addEventListener(name,()=>{epoch=crypto.randomUUID();});
 function paneSubject(){
  const sentinel=document.body.classList.contains('argus-sentinel-active')&&!!document.getElementById('argusSentinelPanel')?.getClientRects().length;
  const native=root.biggyNativeInstrument?.inspect?.();
  const olympus=!!native?.panel?.getClientRects().length;
  // A simultaneous/ambiguous pair never widens the selected source.
  return sentinel===olympus?null:(sentinel?'sentinel':'olympus');
 }
 const state=()=>({profile:typeof S==='undefined'?'':S.activeProfile,session_id:typeof S==='undefined'?'':S.session?.session_id,epoch:paneSubject()==='olympus'?epoch+':olympus:'+root.biggyNativeInstrument.inspect().epoch:epoch,subject:paneSubject(),
   sentinel:!(typeof S!=='undefined'&&(S.session?.read_only||S.session?.readonly||S.session?.is_read_only))&&document.visibilityState==='visible'&&!!paneSubject(),
   attachments:typeof S!=='undefined'&&!!S.pendingFiles?.length});
 async function ensureSession(text,start){
  const selectionGeneration=typeof _loadSessionGeneration==='undefined'?null:_loadSessionGeneration;
  const workspace=typeof S==='undefined'?null:S._profileDefaultWorkspace;
  const initialSession=typeof S==='undefined'?null:S.session;
  const blank=()=>typeof S!=='undefined'&&S.activeProfile==='biggy'&&!S.session?.session_id
    &&S._bootReady===true&&!S.busy&&!S.activeStreamId&&!(S.messages||[]).length&&!(S.toolCalls||[]).length
    &&!(S.pendingFiles||[]).length&&!window._hasPendingSelections?.()
    &&(typeof _newSessionInFlight==='undefined'||!_newSessionInFlight)
    &&(typeof _loadingSessionId==='undefined'||!_loadingSessionId);
  const unchanged=()=>typeof S!=='undefined'&&S.activeProfile===start.profile&&S.session===initialSession&&!S.session?.session_id
    &&S._profileDefaultWorkspace===workspace&&!S._profileSwitchWorkspace
    &&(typeof _loadSessionGeneration==='undefined'?null:_loadSessionGeneration)===selectionGeneration
    &&state().epoch===start.epoch&&document.visibilityState==='visible'&&paneSubject()===start.subject
    &&!(S.pendingFiles||[]).length&&!window._hasPendingSelections?.()
    &&(document.getElementById('msg')?.value||'').trim()===text;
  const writable=created=>created&&typeof created.session_id==='string'&&created.session_id&&created.profile==='biggy'
    &&created.read_only===false&&!created.readonly&&!created.is_read_only&&Array.isArray(created.messages)&&created.messages.length===0;
  const mint=typeof newSession==='function'?newSession:root.newSession;
  if(!blank()||typeof mint!=='function'||!unchanged())return {state:'not_started'};
  let adopted='';let createdId='';
  const native=root.biggyNativeInstrument;
  const mapPreparation=start.subject==='olympus'?native?.beginKnowledgePreparation?.():null;
  if(start.subject==='olympus'&&!mapPreparation)return {state:'not_started'};
  try{
   await mint(false,{worktree:false,
    shouldAdoptNewSession:created=>{createdId=created?.session_id||'';return unchanged()&&writable(created)&&(!mapPreparation||native.bindKnowledgePreparation(mapPreparation,created.session_id));},
    onAdoptedNewSession:created=>{if(writable(created))adopted=created.session_id;}});
  }catch(error){if(!adopted)throw error;}
  finally{if(mapPreparation)native.endKnowledgePreparation(mapPreparation);}
  if(!adopted||typeof S==='undefined'||S.session?.session_id!==adopted||S.session.profile!=='biggy'||S.session.read_only||S.session.readonly||S.session.is_read_only)
   return {state:createdId?'unadopted':'not_started',session_id:createdId};
  return {state:'ready',session_id:adopted};
 }
 const adapter=create({storage:root.localStorage,clientId:client,uuid:()=>crypto.randomUUID(),state,ensureSession,draft:()=>document.getElementById('msg')?.value||'',
  clear:()=>{const box=document.getElementById('msg');box.value='';box.dispatchEvent(new Event('input',{bubbles:true}));},
  native:async body=>{const r=await fetch('/api/biggy/typed-knowledge',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify(body)});if(!r.ok)throw Error('Typed knowledge unavailable');return r.json();},
  authorizeVoice:async (body,result)=>{try{if(result.local_procedure){const r=await fetch('/api/biggy/typed-knowledge',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify(body)});if(!r.ok)return false;const checked=await r.json();return checked.route==='owner_procedure_v2'&&JSON.stringify(checked.local_procedure)===JSON.stringify(result.local_procedure);}const r=await fetch('/api/biggy/typed-knowledge/status?session_id='+encodeURIComponent(body.session_id)+'&client_id='+encodeURIComponent(client),{credentials:'same-origin',headers:{'X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''}});return r.ok&&(await r.json()).enabled===true;}catch(_){return false;}},
  voice:text=>root.__voicemodule.sendText(text),
  ownerProcedureSupported:()=>typeof root.__voicemodule?.sendApprovedOwnerProcedureText==='function',
  ownerProcedureVoice:text=>root.__voicemodule.sendApprovedOwnerProcedureText(text),
  render:view=>root.__biggyLiveDialogue?.showVoiceConversation(view,{ownerOpened:true})===true,
  notify:text=>root.showToast?.(text,7000,'info')});root.__typedSentinelLearning=adapter;
 const take=e=>{e.preventDefault();e.stopImmediatePropagation();};
 function input(e){const s=state(),box=document.getElementById('msg');if(root.BiggySynologyAction?.isActionRequest(box?.value||''))return;if(s.profile!=='biggy'||!s.sentinel||s.attachments||!box?.value.trim()||box.value.startsWith('/'))return;take(e);void adapter.send(box.value.trim());}
 document.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.target===document.getElementById('msg'))input(e);},true);
 document.addEventListener('click',e=>{if(e.target.closest?.('#btnSend'))input(e);},true);
})(typeof window==='undefined'?globalThis:window);
