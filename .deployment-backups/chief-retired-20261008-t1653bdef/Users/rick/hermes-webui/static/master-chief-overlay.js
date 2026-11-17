/* Existing Chief Call: local STT -> n8n Chief branch -> retained Chief reply -> pedal TTS.
   No typed-draft mutation. One reserved turn POST; uncertain outcomes stop this session. */
(function(root){'use strict';
function create(options){
 const clock=options.clock||root,fetcher=options.fetch||root.fetch.bind(root),media=options.media||root.navigator.mediaDevices;
 let epoch=0,active=false,stream=null,recorder=null,context=null,analyser=null,timer=0,abort=null,call=null;
 const state=message=>options.status(message),uuid=()=>root.crypto.randomUUID();
 const headers=()=>({'X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''});
 async function api(path,method='GET',body){const r=await fetcher('/api/chief/call'+path,{method,credentials:'same-origin',headers:{...headers(),...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{}),signal:abort?.signal});const data=await r.json();if(!r.ok||data.error)throw Error(data.error||'Chief Call unavailable');return data;}
 function captureStop(){clock.clearInterval(timer);timer=0;if(recorder&&recorder.state!=='inactive'){recorder.onstop=null;recorder.stop();}recorder=null;stream?.getTracks().forEach(t=>t.stop());stream=null;context?.close();context=null;analyser=null;}
 async function end(){const previous=call;active=false;++epoch;abort?.abort();captureStop();call=null;state('Call ended');if(previous){try{const response=await fetcher('/api/chief/call/end',{method:'POST',credentials:'same-origin',headers:{...headers(),'Content-Type':'application/json'},body:JSON.stringify({call_id:previous})});if(!response.ok)throw Error('End refused');}catch(_){state('Call ended locally; speech cancellation could not be confirmed');}}}
 function valid(e){return active&&e===epoch;}
 async function listen(e){
  if(!valid(e))return;state('Requesting microphone');
  const acquired=await media.getUserMedia({audio:true});if(!valid(e)){acquired.getTracks().forEach(t=>t.stop());return;}stream=acquired;
  context=new (options.AudioContext||root.AudioContext||root.webkitAudioContext)();analyser=context.createAnalyser();analyser.fftSize=1024;context.createMediaStreamSource(stream).connect(analyser);
  const supported=['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].find(t=>root.MediaRecorder.isTypeSupported(t));
  recorder=new root.MediaRecorder(stream,supported?{mimeType:supported}:undefined);const chunks=[];let speaking=false,lastVoice=0;const started=Date.now(),buffer=new Float32Array(analyser.fftSize);
  recorder.ondataavailable=event=>{if(event.data.size)chunks.push(event.data);};
  recorder.onstop=()=>{if(!speaking){captureStop();if(valid(e))listen(e).catch(error=>fail(e,error));return;}utterance(e,new Blob(chunks,{type:recorder?.mimeType||supported||'audio/webm'})).catch(error=>fail(e,error));};
  recorder.start(250);state('Listening');
  timer=clock.setInterval(()=>{if(!valid(e))return;analyser.getFloatTimeDomainData(buffer);const rms=Math.sqrt(buffer.reduce((a,v)=>a+v*v,0)/buffer.length);if(rms>0.025){speaking=true;lastVoice=Date.now();}if((speaking&&Date.now()-lastVoice>1000)||Date.now()-started>60000){clock.clearInterval(timer);timer=0;recorder.stop();}},100);
 }
 async function utterance(e,blob){
  if(!valid(e))return;captureStop();if(blob.size<200){return listen(e);}state('Transcribing');abort=new AbortController();
  const data=new FormData();data.append('file',blob,'chief-call.'+(blob.type.includes('mp4')?'m4a':blob.type.includes('ogg')?'ogg':'webm'));data.append('local_only','true');
  const response=await fetcher('/api/transcribe',{method:'POST',credentials:'same-origin',headers:headers(),body:data,signal:abort.signal});const result=await response.json();if(!valid(e))return;if(!response.ok||result.error)throw Error(result.error||'Transcription unavailable');const text=String(result.transcript||'').trim();if(!text)return listen(e);
  const turn=uuid();state('Waiting for Chief');const receipt=await api('/turn','POST',{call_id:call,turn_id:turn,text});if(!valid(e))return;
  if(receipt.call_id!==call||receipt.turn_id!==turn||receipt.target!==options.target())throw Error('Chief Call receipt mismatch');
  // Poll only. Never repeat POST even if network response was lost.
  const deadline=Date.now()+90000;let job=receipt;
  while(valid(e)&&Date.now()<deadline){
   if(['failed','ambiguous','uncertain','cancelled'].includes(job.state))throw Error('Chief Call delivery '+job.state+'; no retry');
   if(job.state==='completed'){options.refresh?.();state(job.speech_state==='speaking'?'Speaking':'Chief reply received');if(job.speech_state==='failed')throw Error('Chief voice playback failed');if(['done','cancelled'].includes(job.speech_state))return listen(e);}
   await new Promise(resolve=>clock.setTimeout(resolve,250));if(!valid(e))return;job=await api('/turn?call_id='+encodeURIComponent(call)+'&turn_id='+encodeURIComponent(turn));
  }
  if(valid(e))throw Error('Chief Call timed out; delivery preserved, not retried');
 }
 function fail(e,error){if(!valid(e))return;captureStop();active=false;++epoch;const previous=call;call=null;state(error.name==='NotAllowedError'?'Microphone permission refused':error.message);if(previous)fetcher('/api/chief/call/end',{method:'POST',credentials:'same-origin',headers:{...headers(),'Content-Type':'application/json'},body:JSON.stringify({call_id:previous})}).then(response=>{if(!response.ok)state('Call stopped locally; cancellation not confirmed');}).catch(()=>state('Call stopped locally; cancellation not confirmed'));}
 async function start(){if(active)return;const e=++epoch;active=true;call=uuid();abort=new AbortController();try{await api('/start','POST',{call_id:call});if(valid(e))await listen(e);}catch(error){fail(e,error);}}
 return {start,end,destroy:end,isActive:()=>active};
}
root.__chiefCall={create};if(typeof module!=='undefined')module.exports={create};
})(typeof window!=='undefined'?window:globalThis);


(function(root){
  'use strict';
  const BUILD='chief-core-gui-session-20261007-v1';
  const CONVERSATION='rick-chief',DRAFT_KEY='workspace-chief-draft:v1:'+CONVERSATION;
  const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
  function connection(raw){
    if(!raw||raw.conversation_id!==CONVERSATION||!UUID.test(raw.execution_target_id||'')||!Array.isArray(raw.retained_target_ids)||!raw.retained_target_ids.includes(raw.execution_target_id)||!raw.retained_target_ids.every(id=>UUID.test(id)))throw Error('Chief identity metadata is invalid; no connection established.');
    if(!((raw.transport==='owner_outbox'&&raw.send_available===false&&raw.dispatcher_verified===false&&raw.state==='disconnected')||(raw.transport==='codex_app_server_stdio'&&raw.send_available===true&&raw.dispatcher_verified===true&&raw.state==='connected')))throw Error('Chief transport mode is unsupported; sending remains unavailable.');
    return Object.freeze({...raw,retained_target_ids:Object.freeze([...raw.retained_target_ids])});
  }
  function railStatus(identity, checkedAt, now=Date.now()){
    let reason;
    try{connection(identity);const l=identity.worker_lease,age=now-Date.parse(checkedAt||'');if(l?.state==='reported_active'&&['owner_reported_presence_only','authenticated_product_report'].includes(l.verification)&&Number.isFinite(age)&&age>=0&&age<l.remaining_ms)return {state:'worker-reported-active',className:['coordinator_busy','awaiting_reply'].includes(l.phase)?'is-busy':'is-online',color:['coordinator_busy','awaiting_reply'].includes(l.phase)?'busy':'online',label:(l.verification==='authenticated_product_report'?'CHIEF: connected · ':'CHIEF: dispatcher active · ')+(l.phase==='coordinator_busy'?'coordinator busy; request remains queued':l.phase==='awaiting_reply'?'awaiting genuine reply':'waiting for input')+'. Presence expires after five seconds without renewal; completion time is not guaranteed.'};reason=l?.error?'Chief transport stopped after a delivery failure. Requests are retained; recovery is required.':'Chief transport is stopped or has not renewed its connection. Queued messages are not delivered.';}
    catch(_){reason='GUI sending has no verified connection identity.';}
    return {state:'unavailable',className:'is-offline',color:'offline',label:`CHIEF: unavailable. ${reason} Retained history can still be opened. Checked: ${checkedAt||'not yet observed'}. This does not indicate Chief availability in another chat.`};
  }
  const RAIL_CONTROLS=Object.freeze([
    {key:'HOME',selector:'[data-machine="HOME"]',scope:'local-control',action:'Start a fresh conversation and clear dialogs/session context. Reset is not tested by this indicator.'},
    {key:'SYNC',selector:'#argusSpeechSyncToggle',scope:'local-control',action:'Open speech timing tuner. Speech and acoustic output are unverified.'},
    {key:'FILTER',selector:'.biggy-cockpit-filter',scope:'local-control',action:'Open RAG directory filter. Retrieval quality is unverified.'},
    {key:'RAG',selector:'#biggyCockpitRag',scope:'health-report',action:'Open RAG overview. Dot reflects last ingest endpoint health report, not corpus freshness or retrieval quality.'},
    {key:'SENTINEL',selector:'#biggyCockpitSentinel',scope:'health-report',action:'Open Sentinel. Dot reflects last Sentinel endpoint health report, not sensors or external providers.'},
    {key:'WORKSPACE',selector:'#biggyCockpitWorkspace',scope:'local-control',action:'Open Workspace. Local entry availability does not verify its integrations.'},
    {key:'PTT',selector:'#biggyPtt',scope:'device-report',action:'Status only; no click action or recording. Last pedal/phase telemetry does not verify transcription or microphone readiness.'},
    {key:'VISION',selector:'#biggyVision',scope:'local-control',action:'Open Vision menu. Camera, analysis and computer control are unverified.'},
    {key:'ROOM',selector:'#biggyAudioRoute',scope:'device-report',action:'Cycle Room/Headset/Mute on click. Last route telemetry does not verify physical or acoustic output.'},
    {key:'AUDIO',selector:'#biggyMedia',scope:'local-control',action:'Open receiver controls. Local panel availability does not verify playback or device readiness.'},
    {key:'SMEDLEY',selector:'[data-machine="SMEDLEY"]',scope:'fleet-report',action:'Open Smedley GUI.'},
    {key:'TD',selector:'[data-machine="THUNDERDOME"]',scope:'fleet-report',action:'Open ThunderDome desktop entry.'},
    {key:'HAL',selector:'[data-machine="HAL9000"]',scope:'fleet-report',action:'Open HAL desktop entry.'},
    {key:'PROMETHEUS',selector:'[data-machine="PROMETHEUS"]',scope:'fleet-report',action:'Open Prometheus desktop entry.'},
    {key:'PLATO',selector:'[data-machine="PLATO"]',scope:'fleet-report',action:'Open NAS login. Browser/NAS access is unverified; listener reachability is not successful login.'}
  ]);
  const RAIL_FRESH_MS=Object.freeze({'health-report':45000,'device-report':10000,'fleet-report':45000});
  function qualifyRailControl(spec,button,now=Date.now()){
    const checkedAt=new Date(now).toISOString();
    const result=(available,reason,observedAt,expiresAt=0)=>({state:available?'available':'unavailable',color:available?'online':'offline',checkedAt:observedAt,expiresAt,label:`${spec.key}: ${available?'available':'unavailable'}. ${reason} Checked: ${observedAt||'not yet observed'}. ${spec.action}`});
    if(button.disabled)return result(false,'This control is disabled.',checkedAt);
    if(spec.scope==='local-control'){
      const entry=spec.key==='WORKSPACE'?button.ownerDocument.getElementById('biggyPlannerOpenWorkspace'):null;
      const ready=button.isConnected&&button.dataset.railLocalReady==='true'&&(spec.key!=='WORKSPACE'||(entry&&!entry.disabled));
      return result(!!ready,ready?'The existing local action is installed and enabled. This checks the button function, not its downstream service or device.':'The existing local action is not installed or its required entry is unavailable.',checkedAt);
    }
    let report;
    try{report=JSON.parse(button.dataset.railEvidence||'null');}catch(_){return result(false,'Existing status evidence is malformed.','');}
    if(!report||typeof report.available!=='boolean'||!Number.isFinite(report.checkedAt)||report.checkedAt<=0||typeof report.reason!=='string'||!report.reason.trim())return result(false,'No usable observation from the existing status source.','');
    const stamp=new Date(report.checkedAt).toISOString(),age=now-report.checkedAt,limit=RAIL_FRESH_MS[spec.scope];
    if(age<0)return result(false,'Status observation is dated in the future.',stamp);
    if(age>=limit)return result(false,'The last status observation expired; a fresh successful function check is required.',stamp);
    return result(report.available,report.reason,stamp,report.checkedAt+limit);
  }
  function qualifyRail(doc,originalTitles,now=Date.now()){
    let nextExpiry=Infinity;
    for(const spec of RAIL_CONTROLS){
      const b=doc.querySelector(spec.selector);if(!b)continue;
      const old=originalTitles.get(b),title=b.getAttribute('title')||'';
      const base=old&&title===old.applied?old.base:title;
      const q=qualifyRailControl(spec,b,now);
      // Keep a local check's time stable until its observed readiness changes.
      // Rewriting title with a new clock on every DOM callback would loop.
      if(spec.scope==='local-control'&&old&&old.state===q.state){q.label=q.label.replace(q.checkedAt,old.checkedAt);q.checkedAt=old.checkedAt;}
      if(q.expiresAt>now)nextExpiry=Math.min(nextExpiry,q.expiresAt);
      let dot=b.querySelector('.biggy-fleet-state');
      if(!dot){dot=doc.createElement('span');dot.className='biggy-fleet-state';dot.setAttribute('aria-hidden','true');b.prepend(dot);}
      b.dataset.railScope=spec.scope;b.dataset.railState=q.state;b.dataset.railColor=q.color;b.dataset.railControl=spec.key;
      const qualified=q.label+(base?' Existing control detail: '+base:'');
      if(title!==qualified)b.setAttribute('title',qualified);
      if(b.getAttribute('aria-label')!==qualified)b.setAttribute('aria-label',qualified);
      if(spec.key==='PTT')b.setAttribute('aria-description','Status only. This control does not start recording or navigate.');
      originalTitles.set(b,{base,applied:qualified,state:q.state,checkedAt:q.checkedAt});
    }
    return nextExpiry;
  }
  function retained(payload,scope='chief_general',identity){
    if(!identity)throw Error('Chief identity must be verified before reading history.');
    if(payload?.conversation_id!==identity.conversation_id||payload?.execution_target_id!==identity.execution_target_id)throw Error('Chief target changed during refresh; reconnect explicitly.');
    if(!payload||payload.task_id!==scope||!Array.isArray(payload.turns))throw Error('Retained Chief response has the wrong scope.');
    const messages=[];let excluded=0;const seen=new Map();
    for(const t of payload.turns){
      if(!identity.retained_target_ids.includes(t.target_chief_id)){excluded++;continue;}
      if(!/^cobx_[a-f0-9]{16,64}$/.test(t.request_id||''))throw Error('Retained request identity is missing.');
      const signature=JSON.stringify([t.target_chief_id,t.payload_hash,t.question,t.state,t.assistant_reply_status,t.assistant_reply_text]);
      if(seen.has(t.request_id)){if(seen.get(t.request_id)!==signature)throw Error('Conflicting retained request identity; history not replaced.');continue;}
      seen.set(t.request_id,signature);const historic=t.target_chief_id!==identity.execution_target_id;
      const suffix=historic?' · prior Chief task':'';
      if(typeof t.question==='string'&&t.question)messages.push({id:t.request_id+':question',speaker:'Rick',text:t.question,stamp:t.queued_at||'',status:(t.state==='queued'?'Queued · delivery not confirmed':`Recorded request · ${t.state||'unknown'}`)+suffix});
      if(t.assistant_reply_status==='recorded'&&typeof t.assistant_reply_text==='string'&&t.assistant_reply_text){
        if(t.state!=='acknowledged'||!t.payload_hash||!t.acknowledged_at)throw Error('Retained reply has no matching acknowledgment; history not replaced.');
        messages.push({id:t.request_id+':reply',speaker:'Master Chief',text:t.assistant_reply_text,stamp:t.acknowledged_at,status:'Retained reply · coordinator-recorded'+suffix});
      }
    }
    const current=payload.turns.filter(t=>t.target_chief_id===identity.execution_target_id);return {messages,excluded,omitted:Number(payload.omitted_older)||0,identity,requests:current,lastRequest:current.at(-1)||null};
  }
  function draftStore(storage){return {
    load(){try{const text=storage.getItem(DRAFT_KEY);return {text:typeof text==='string'?text:'',ok:true};}catch(_){return {text:'',ok:false};}},
    save(text){try{if(text)storage.setItem(DRAFT_KEY,text);else storage.removeItem(DRAFT_KEY);return true;}catch(_){return false;}}
  };}
  function retirePending(state,identity,storage,pendingKey){
    const pending=state.lastSubmission;if(!pending||pending.target===identity.execution_target_id)return false;
    if(!UUID.test(pending.target||''))throw Error('Pending destination invalid; preserve and reconcile before Send.');
    const raw=JSON.stringify(pending),suffix=pending.request?.request_id||pending.target;
    let key=pendingKey+':retired:'+suffix;const existing=storage?.getItem(key);
    if(existing&&existing!==raw)key+=':'+Date.now();
    if(!storage)throw Error('Retired pending receipt cannot be preserved; draft retained.');
    storage.setItem(key,raw);state.retiredSubmission=pending;state.lastSubmission=null;state.uncertain=false;return true;
  }
  function requestStatus(row){
    if(!row)return 'Local draft · not sent';
    if(row.assistant_reply_status==='recorded'&&typeof row.assistant_reply_text==='string'&&row.assistant_reply_text.trim())return `Reply received · ${row.request_id}`;
    if(row.state==='acknowledged')return `Acknowledged ${row.request_id} · awaiting Chief reply.`;
    if(row.state==='submitting'||row.state==='ambiguous')return `Delivery pending ${row.request_id} · do not resend; reconcile if interrupted.`;
    if(row.state==='delivered')return `Delivered ${row.request_id} · awaiting acknowledgment and reply.`;
    return `Queued ${row.request_id} · ${row.state||'unknown'}. Not yet delivered.`;
  }
  function conversationText(messages){return messages.map(m=>`${m.speaker}\n${m.text}`).join('\n\n');}
  function createState(){return {open:false,draft:'',messages:[],unread:0,following:true,busy:false,epoch:0,loaded:false,identity:null};}
  function applyMessages(state,messages){const known=new Set(state.messages.map(m=>m.id));const fresh=messages.filter(m=>!known.has(m.id)).length;state.messages=messages;if(state.open&&state.following)state.unread=0;else state.unread+=fresh;return fresh;}
  function readAdapter(fetcher){return async scope=>{
    if(!/^(chief_general|[A-Za-z0-9_-]{1,80})$/.test(scope))throw Error('Invalid retained scope.');
    const get=async path=>{const r=await fetcher(path,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(8000)});if(!r.ok)throw Error(`Chief records unavailable (HTTP ${r.status}).`);return r.json();};
    const identity=connection(await get('/biggy-workspace/api/v1/chief-outbox/connection'));
    return retained(await get('/biggy-workspace/api/v1/chief-outbox?task_id='+encodeURIComponent(scope)),scope,identity);
  };}
  function enqueueAdapter(fetcher){return async(question,identity,parentRequestId=null)=>{
    const text=String(question||'').trim();if(!text)throw Error('Enter a message for Chief.');
    const previous=connection(identity);
    const check=await fetcher('/biggy-workspace/api/v1/chief-outbox/connection',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!check.ok)throw Error(`Chief identity check failed (HTTP ${check.status}). Draft retained.`);
    const current=connection(await check.json());if(current.execution_target_id!==previous.execution_target_id||current.conversation_id!==previous.conversation_id)throw Error('Chief target changed. Refresh history before sending; draft retained.');
    if(!root.__chiefGuiSessionLease)throw Error('GUI session unavailable. Reconnect; draft retained.');
    await root.__chiefGuiSessionLease.ready;
    const body={turn_id:root.crypto.randomUUID(),generation:root.__chiefGuiSessionLease.generation,question:text};if(parentRequestId)body.parent_request_id=parentRequestId;
    const response=await fetcher('/api/chief/text/send',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
    if(!response.ok)throw Error(`Chief queue rejected the request (HTTP ${response.status}). Draft retained.`);
    const result=await response.json(),request=result.request;
    if(!request||!/^cobx_[a-f0-9]{16,64}$/.test(request.request_id||'')||request.task_id!=='chief_general'||request.target_chief_id!==current.execution_target_id||request.payload?.question!==text||!/^[a-f0-9]{64}$/.test(request.payload_hash||'')||!['queued','claimed','submitting','delivered','acknowledged'].includes(request.state))throw Error('Unverified queue receipt. Delivery unknown; draft retained. Do not resend blindly.');
    return request;
  };}
  function coordinatorAdapter(fetcher,options={}){
    const base='/biggy-workspace/api/v1/chief-outbox';let busy=false;
    const checkCurrent=()=>{if(options.isCurrent&&!options.isCurrent())throw Error('Coordinator selection changed. Refresh state; never resend blindly.');};
    const frozen=r=>({request_id:r.request_id,payload_hash:r.payload_hash,target_chief_id:r.target_chief_id,task_id:r.task_id,question:r.payload?.question??r.question,parent_request_id:r.parent_request_id||null});
    function validate(r,identity,expected){
      if(!r||!/^cobx_[a-f0-9]{16,64}$/.test(r.request_id||'')||!/^[a-f0-9]{64}$/.test(r.payload_hash||'')||r.task_id!=='chief_general'||r.target_chief_id!==identity.execution_target_id||typeof r.payload?.question!=='string'||!r.payload.question.trim())throw Error('Immutable Chief request invalid or target changed.');
      if(expected){const a=frozen(r),b=frozen(expected);for(const k of Object.keys(a))if(a[k]!==b[k])throw Error('Immutable Chief request changed.');}return r;
    }
    async function json(path,body){checkCurrent();const opts={credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(8000)};if(body){opts.method='POST';opts.headers={'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''};opts.body=JSON.stringify(body);}const response=await fetcher(path,opts);if(!response.ok)throw Error(`Coordinator action failed (HTTP ${response.status}). Refresh state; do not resend native prompt.`);const data=await response.json();checkCurrent();return data;}
    async function fresh(expected){if(!expected||!/^cobx_[a-f0-9]{16,64}$/.test(expected.request_id||''))throw Error('Select a verified immutable request first.');const identity=connection(await json(base+'/connection'));const data=await json(base+'/'+encodeURIComponent(expected.request_id));return {identity,request:validate(data.request,identity,expected)};}
    function holder(relay){if(!UUID.test(relay||''))throw Error('Use the genuine native coordinator thread UUID.');}
    async function exclusive(fn){if(busy)throw Error('Coordinator action already in progress.');busy=true;try{return await fn();}finally{busy=false;}}
    async function post(r,identity,verb,body){const result=await json(base+'/'+encodeURIComponent(r.request_id)+'/'+verb,body);return validate(result.request,identity,r);}
    return {
      prepare:(expected,relay)=>exclusive(async()=>{holder(relay);let {identity,request:r}=await fresh(expected);if(r.claim_holder&&r.claim_holder!==relay)throw Error('Request belongs to another coordinator.');if(r.state==='submitting'||r.state==='ambiguous'||r.state==='delivered'||r.state==='acknowledged')return {request:r,sendAllowed:false};if(r.state==='queued'){r=await post(r,identity,'claim',{relay_id:relay});if(r.state!=='claimed'||r.claim_holder!==relay)throw Error('Claim receipt unverified; do not send.');}if(r.state!=='claimed'||r.claim_holder!==relay)throw Error('Request cannot be prepared.');r=await post(r,identity,'submitting',{relay_id:relay});if(r.state!=='submitting'||r.claim_holder!==relay)throw Error('Submitting receipt unverified; do not send.');return {request:r,sendAllowed:true};}),
      record:(expected,relay,evidence)=>exclusive(async()=>{
        holder(relay);const fields=['request_id','payload_hash','target_chief_id'];for(const k of fields)if(evidence?.[k]!==expected?.[k])throw Error('Native receipt immutable correlation mismatch.');if(evidence.relay_id!==relay||!UUID.test(evidence.native_turn_id||'')||typeof evidence.response_id!=='string'||!evidence.response_id.trim()||evidence.response_id.length>200||typeof evidence.receipt_evidence!=='string'||!evidence.receipt_evidence.trim()||evidence.receipt_evidence.length>8000||typeof evidence.assistant_text!=='string'||!evidence.assistant_text.trim()||evidence.assistant_text.length>4000||/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(evidence.assistant_text))throw Error('Genuine native turn, response, correlation evidence and literal reply required.');
        let {identity,request:r}=await fresh(expected);if(r.claim_holder!==relay)throw Error('Native receipt holder mismatch.');if(r.state==='ambiguous'&&evidence.native_readback_authorized!==true)throw Error('Ambiguous delivery requires authorized native readback.');if(!['submitting','ambiguous','delivered','acknowledged'].includes(r.state))throw Error('Request is not awaiting a native receipt.');
        const body={relay_id:relay,native_turn_id:evidence.native_turn_id,payload_hash:r.payload_hash,target_chief_id:r.target_chief_id,response_id:evidence.response_id,receipt_evidence:evidence.receipt_evidence,assistant_text:evidence.assistant_text,native_readback_authorized:evidence.native_readback_authorized===true};
        if(r.native_turn_id&&r.native_turn_id!==body.native_turn_id)throw Error('Recorded native turn mismatch.');if(r.response_id&&r.response_id!==body.response_id)throw Error('Recorded native response mismatch.');
        if(r.state==='submitting'||r.state==='ambiguous'){r=await post(r,identity,'delivered',body);if(r.state!=='delivered'||r.native_turn_id!==body.native_turn_id||r.claim_holder!==relay)throw Error('Delivery receipt unverified.');}
        if(r.state==='delivered'){r=await post(r,identity,'acknowledged',body);if(r.state!=='acknowledged'||r.native_turn_id!==body.native_turn_id||r.response_id!==body.response_id||r.claim_holder!==relay)throw Error('Acknowledgment receipt unverified.');}
        if(r.assistant_reply_status==='recorded'){if(r.assistant_reply_text!==body.assistant_text)throw Error('Recorded reply conflict.');return r;}
        r=await post(r,identity,'reply',body);if(r.state!=='acknowledged'||r.assistant_reply_status!=='recorded'||r.assistant_reply_text!==body.assistant_text||r.native_turn_id!==body.native_turn_id||r.response_id!==body.response_id||r.claim_holder!==relay)throw Error('Chief reply receipt unverified.');return r;
      })
    };
  }
  function workerAdapter(fetcher){
    const base='/biggy-workspace/api/v1/chief-outbox';let cursor='';
    async function request(path,body){const opts={credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(8000)};if(body){opts.method='POST';opts.headers={'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''};opts.body=JSON.stringify(body);}const r=await fetcher(path,opts);if(!r.ok)throw Error(`Worker action HTTP ${r.status}; stop and reconcile, never resend.`);return r.json();}
    return {
      async next(identity,relay){connection(identity);if(!UUID.test(relay||''))throw Error('Genuine worker chat UUID required.');const checked_at=new Date().toISOString(),lease=connection(await request(base+'/bridge/lease',{relay_id:relay,target_chief_id:identity.execution_target_id,action:'renew'}));const event=await request(base+'/events?wait_ms=1000&relay_id='+encodeURIComponent(relay)+'&cursor='+encodeURIComponent(cursor));if(event.execution_target_id!==identity.execution_target_id||event.truncated||!Array.isArray(event.requests)||!Array.isArray(event.unresolved))throw Error('Worker event target or recovery inventory unverified; stop.');cursor=event.cursor;return {identity:lease,checked_at,event,observed_at:new Date().toISOString(),selected:event.unresolved[0]||event.requests[0]||null};},
      async release(identity,relay){cursor='';return connection(await request(base+'/bridge/lease',{relay_id:relay,target_chief_id:identity.execution_target_id,action:'release'}));}
    };
  }
  function historyEventAdapter(fetcher){return async(cursor,identity)=>{
    connection(identity);const r=await fetcher('/biggy-workspace/api/v1/chief-outbox/events?wait_ms=1000&cursor='+encodeURIComponent(cursor||''),{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(2500)});
    if(!r.ok)throw Error(`Chief event stream HTTP ${r.status}; automatic history refresh stopped.`);
    const event=await r.json();if(event.execution_target_id!==identity.execution_target_id||typeof event.cursor!=='string'||event.cursor.length>100)throw Error('Chief event identity changed; automatic history refresh stopped.');return event;
  };}
  function chiefTrace(monitor){
    let active=null;
    const report=(api,method,...args)=>{try{return api[method]?.(...args);}catch(_){return undefined;}};
    function match(requests,messages){
      if(!active?.request)return null;
      const row=requests.find(r=>r.request_id===active.request.request_id);
      if(!row||row.payload_hash!==active.request.payload_hash||row.target_chief_id!==active.target)return null;
      if(['failed','ambiguous'].includes(row.state)){report(active.api,'fail',active.token,'delivery '+row.state+'; no completed round trip');active=null;return null;}
      if(row.state!=='acknowledged'||row.assistant_reply_status!=='recorded'||typeof row.assistant_reply_text!=='string'||!row.assistant_reply_text.trim())return null;
      return messages.some(m=>m.id===row.request_id+':reply'&&m.text===row.assistant_reply_text)?row:null;
    }
    return {
      start(target,baseline=[]){let api;try{api=monitor()?.chief;}catch(_){}const token=api?report(api,'start',target):null;active=token?{api,token,target,baseline:new Set(baseline.map(r=>r.request_id)),request:null}:null;},
      queued(request){if(!active)return;if(request.target_chief_id!==active.target||active.baseline.has(request.request_id)){report(active.api,'fail',active.token,'existing or changed request; not a new timed submission');active=null;return;}active.request={request_id:request.request_id,payload_hash:request.payload_hash,target_chief_id:request.target_chief_id};report(active.api,'queued',active.token,request);},
      received(requests,messages){const row=match(requests,messages);if(row)report(active.api,'received',active.token,row);},
      rendered(requests,messages,visible){if(!visible)return;const row=match(requests,messages);if(row){report(active.api,'rendered',active.token,row);active=null;}},
      fail(reason){if(active){report(active.api,'fail',active.token,reason);active=null;}},
    };
  }
  function connectionWatch(fetcher,observe,clock=root){
    let stopped=false,timer=0,request=null,target=null;
    async function tick(){
      if(stopped||request)return;
      const controller=new AbortController();request=controller;
      const deadline=clock.setTimeout(()=>controller.abort(),2500);
      try{
        const r=await fetcher('/biggy-workspace/api/v1/chief-outbox/connection',{credentials:'same-origin',cache:'no-store',signal:controller.signal});
        if(!r.ok)throw Error('Chief connection check failed.');
        const identity=connection(await r.json());
        if(target&&identity.execution_target_id!==target)throw Error('Chief target changed.');
        target=identity.execution_target_id;
        if(!stopped)observe(identity,new Date().toISOString());
      }catch(error){if(!stopped)observe(null,'');}
      finally{clock.clearTimeout(deadline);request=null;if(!stopped)timer=clock.setTimeout(tick,2000);}
    }
    tick();return {stop(){stopped=true;clock.clearTimeout(timer);if(request)request.abort();}};
  }
  function guiSessionLease(fetcher=root.fetch.bind(root),clock=root){
    const generation=root.crypto.randomUUID();let closed=false,timer=null;
    async function post(op){const r=await fetcher('/api/chief/product/gui-session',{method:'POST',credentials:'same-origin',keepalive:op==='close',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify({op,generation})});const data=await r.json();if(!r.ok||data.error)throw Error(data.error||'GUI session unavailable');return data;}
    const ready=post('launch').then(()=>{if(!closed)timer=clock.setInterval(()=>post('renew').catch(()=>{closed=true;clock.clearInterval(timer);}),20000);});
    async function close(){if(closed)return;closed=true;if(timer)clock.clearInterval(timer);await ready;return post('close');}
    const onHide=()=>{close().catch(()=>{});};root.addEventListener?.('pagehide',onHide,{once:true});
    return {generation,ready,close};
  }
  function mount(options={}){
    const doc=options.document||root.document;if(!doc)return null;
    if(doc.getElementById('masterChiefOverlay'))return doc.getElementById('masterChiefOverlay').chiefController;
    if(!options.document&&!root.__chiefGuiSessionLease){root.__chiefGuiSessionLease=guiSessionLease();root.__chiefGuiSessionLease.ready.catch(()=>{});}
    const trace=chiefTrace(()=>root.__biggyRoundTrip);
    const state=createState(),scope='chief_general',read=options.read||readAdapter(root.fetch.bind(root));
    const enqueue=options.enqueue||enqueueAdapter(root.fetch.bind(root));const historyEvent=options.historyEvent||historyEventAdapter(root.fetch.bind(root));let historyWatching=false,historyToken=0;state.submitting=false;state.uncertain=false;state.lastSubmission=null;state.lastRequest=null;
    let storage;try{storage=options.storage||root.localStorage;}catch(_){storage=null;}const drafts=draftStore(storage),saved=drafts.load();state.draft=saved.text;const pendingKey=DRAFT_KEY+':pending';try{const pending=JSON.parse(storage?.getItem(pendingKey)||'null');if(pending?.question&&UUID.test(pending.target||'')){state.lastSubmission=pending;state.uncertain=true;}}catch(_){state.uncertain=true;}
    const make=(tag,attrs={},text)=>{const el=doc.createElement(tag);for(const [k,v]of Object.entries(attrs))el.setAttribute(k,v);if(text!==undefined)el.textContent=text;return el;};
    const panel=make('section',{id:'masterChiefOverlay','data-build':BUILD,role:'dialog','aria-modal':'false','aria-labelledby':'masterChiefTitle',hidden:''});
    const header=make('header',{class:'chief-overlay-header'}),canvas=make('canvas',{width:'192',height:'208','aria-label':'Bones animation',role:'img'}),name=make('div');
    name.append(make('h2',{id:'masterChiefTitle'},'Master Chief'),make('p',{class:'chief-overlay-state'},'GUI disconnected'));
    const hide=make('button',{type:'button','aria-label':'Hide Chief overlay'},'Hide');header.append(canvas,name,hide);
    const unavailable=(label,reason)=>make('button',{type:'button',disabled:'',title:reason,'aria-label':label+' unavailable: '+reason},label);
    const actions=make('div',{class:'chief-overlay-actions'}),slack=make('button',{id:'masterChiefArgusSlack',type:'button',title:'Open the observed Argus #all-argus channel. Sign-in may be required; Chief messaging is unverified.'},'Open Argus Slack');
    slack.onclick=()=>{try{root.open('https://app.slack.com/client/T0C2MTBTV4L/C0C2MTC3JE8','_blank','noopener,noreferrer');notice.textContent='Argus Slack launch requested in another tab. Sign-in and Chief messaging remain unverified.';}catch(_){notice.textContent='Argus Slack could not be opened. Your Chief draft is retained.';}};
    const callButton=make('button',{id:'masterChiefCall',type:'button'},'Call'),endCall=make('button',{id:'masterChiefEndCall',type:'button',disabled:''},'End'),callStatus=make('p',{role:'status','aria-live':'polite'},'Call off');
    const callSession=root.__chiefCall.create({target:()=>state.identity?.execution_target_id,refresh:()=>refreshHistory(),status:message=>{callStatus.textContent=message;endCall.disabled=!callSession.isActive();callButton.disabled=callSession.isActive();}});
    callButton.onclick=()=>callSession.start();endCall.onclick=()=>callSession.end();
    actions.append(callButton,endCall,slack,callStatus);
    const notice=make('p',{class:'chief-overlay-notice',role:'status'},'Foreground dispatcher queue. Queued is not delivered; availability expires when the dispatcher stops.'),log=make('div',{class:'chief-overlay-log',role:'log',tabindex:'0','aria-label':'Retained Chief dialogue','aria-live':'off'});
    const controls=make('details',{class:'chief-overlay-details'}),controlsSummary=make('summary',{},'Connection & actions');controls.append(controlsSummary);
    const identityDetails=make('details'),identitySummary=make('summary',{},'Connection details'),identityText=make('p',{},'Chief identity not verified yet.');identityDetails.append(identitySummary,identityText);
    const receiptDetails=make('details'),receiptSummary=make('summary',{},'Request receipt'),receiptText=make('pre',{'aria-label':'Immutable Chief queue receipt'},'No new queue receipt.');receiptDetails.append(receiptSummary,receiptText);
    let coordinatorBusy=false,selectedRequest=null;
    const coordinatorDetails=make('details'),coordinatorSummary=make('summary',{},'Coordinator actions'),relayInput=make('input',{id:'chiefCoordinatorRelay',placeholder:'Actual native coordinator thread UUID','aria-label':'Native coordinator thread UUID'}),nativeReceipt=make('textarea',{id:'chiefNativeReceipt',rows:'5',placeholder:'Genuine native receipt JSON','aria-label':'Genuine correlated native receipt JSON'}),immutablePane=make('pre',{'aria-label':'Verified native send request'}),prepareButton=make('button',{type:'button'},'Prepare native send'),recordButton=make('button',{type:'button'},'Record native reply'),coordinatorStatus=make('p',{role:'status'},'Authorized foreground coordinator only. No automatic native sending.');
    const eventPane=make('pre',{id:'chiefWorkerEvent','aria-label':'Authenticated native worker event'},'No event observed.'),eventButton=make('button',{id:'chiefWorkerNext',type:'button'},'Renew presence & wait for event'),releaseButton=make('button',{id:'chiefWorkerRelease',type:'button'},'Release worker presence');
    const worker=workerAdapter(options.coordinatorFetch||root.fetch.bind(root));let workerBusy=false,leaseExpiryTimer=0;
    async function workerAction(release=false){
      if(workerBusy||coordinatorBusy||!state.identity)return;workerBusy=true;eventButton.disabled=releaseButton.disabled=true;
      const epoch=state.epoch,relay=relayInput.value.trim();
      try{const result=release?{identity:await worker.release(state.identity,relay)}:await worker.next(state.identity,relay);if(destroyed||epoch!==state.epoch)return;state.identity=result.identity;state.identityCheckedAt=result.checked_at||new Date().toISOString();if(result.event){eventPane.textContent=JSON.stringify(result,null,2);selectedRequest=result.selected;immutablePane.textContent=JSON.stringify(selectedRequest,null,2);coordinatorStatus.textContent=selectedRequest?'Oldest unresolved or queued request selected. Reconcile before native send.':'No new current-target request. No native send.';}else eventPane.textContent='Worker released. No automatic pickup.';updateRail();root.clearTimeout(leaseExpiryTimer);leaseExpiryTimer=root.setTimeout(updateRail,Math.max(0,(result.identity.worker_lease?.remaining_ms||0)-(Date.now()-Date.parse(state.identityCheckedAt))));}
      catch(error){selectedRequest=null;eventPane.textContent=error.message;state.identityCheckedAt='';updateRail();}
      finally{workerBusy=false;if(!destroyed)eventButton.disabled=releaseButton.disabled=false;}
    }
    eventButton.onclick=()=>workerAction();releaseButton.onclick=()=>workerAction(true);
    coordinatorDetails.append(coordinatorSummary,relayInput,eventButton,releaseButton,eventPane,immutablePane,nativeReceipt,prepareButton,recordButton,coordinatorStatus);
    function latestRequest(){const candidates=[state.lastSubmission?.request,state.lastRequest].filter(Boolean);const r=candidates.sort((a,b)=>Date.parse(b.queued_at||0)-Date.parse(a.queued_at||0))[0];if(!r)throw Error('Refresh history and select an existing request first.');return {...r,task_id:scope,payload:r.payload||{question:r.question}};}
    async function coordinatorAction(kind){
      if(coordinatorBusy||state.busy||state.submitting)return;
      coordinatorBusy=true;prepareButton.disabled=recordButton.disabled=relayInput.disabled=nativeReceipt.disabled=refresh.disabled=true;updateSend();
      const epoch=state.epoch,relay=relayInput.value.trim();
      const adapter=coordinatorAdapter(options.coordinatorFetch||root.fetch.bind(root),{isCurrent:()=>!destroyed&&state.open&&state.epoch===epoch&&relayInput.value.trim()===relay});
      try{
        if(kind==='prepare'){
          const expected=selectedRequest||latestRequest();const result=await adapter.prepare(expected,relay);selectedRequest=result.request;immutablePane.textContent=JSON.stringify(result.request,null,2);coordinatorStatus.textContent=result.sendAllowed?'Submitting confirmed. Send this exact question once through genuine native Chief tools; then read the actual turn and final response.':'Already in delivery or uncertain. Do not send again; verify actual native evidence.';
        }else{
          if(!selectedRequest)throw Error('Prepare and verify the immutable request first.');
          const result=await adapter.record(selectedRequest,relay,JSON.parse(nativeReceipt.value));immutablePane.textContent=JSON.stringify(result,null,2);selectedRequest=null;coordinatorStatus.textContent='Genuine correlated reply recorded. Refreshing retained history.';
          await refreshHistory();
        }
      }catch(error){coordinatorStatus.textContent=(error.message||'Coordinator outcome unknown.')+' No native resend. Refresh and reconcile the existing request.';}
      finally{coordinatorBusy=false;if(!destroyed){prepareButton.disabled=recordButton.disabled=relayInput.disabled=nativeReceipt.disabled=refresh.disabled=false;updateSend();}}
    }
    prepareButton.onclick=()=>coordinatorAction('prepare');recordButton.onclick=()=>coordinatorAction('record');
    const tools=make('div',{class:'chief-overlay-tools'}),refresh=make('button',{type:'button','aria-label':'Refresh retained Chief history'},'Refresh history'),follow=make('button',{type:'button'},'Following latest');const reconnect=make('button',{type:'button'},'Reconnect Chief');tools.append(refresh,follow,reconnect);
    reconnect.onclick=async()=>{reconnect.disabled=true;try{try{await root.__chiefGuiSessionLease?.close();}catch(_){/* expired old lease cannot prevent a fresh GUI generation */}root.__chiefGuiSessionLease=guiSessionLease(options.fetch||root.fetch.bind(root));await root.__chiefGuiSessionLease.ready;why.textContent='GUI session renewed; awaiting hosted activation. Retained history and draft preserved.';await refreshHistory();}catch(error){why.textContent=error.message;}finally{reconnect.disabled=false;}};
    const form=make('form',{class:'chief-overlay-compose'}),label=make('label',{for:'masterChiefDraft'},'Message Chief'),draft=make('textarea',{id:'masterChiefDraft',rows:'1','aria-describedby':'masterChiefDraftStatus',placeholder:'Message this Chief conversation…'}),send=make('button',{type:'submit',disabled:''},'Send');
    const why=make('p',{id:'masterChiefDraftStatus',class:'chief-overlay-notice',role:'status'},'Local draft · not sent'),capabilities=make('p',{class:'chief-overlay-notice'},'Messages enter this Chief conversation’s queue. After opening or restarting Biggy, resume Assess coordinator takeover once to activate Chief delivery. Reconnect renews this GUI session. Uncertain deliveries are retained without resending. Attachments and note/task sending remain unavailable. No notes or tasks are changed.');
    draft.value=state.draft;if(!saved.ok)why.textContent='Browser draft storage unavailable; keep a copy before closing or reloading.';
    const composeRow=make('div',{class:'chief-overlay-compose-row'});composeRow.append(draft,send);form.append(label,composeRow,why);controls.append(notice,identityDetails,receiptDetails,coordinatorDetails,tools,actions,capabilities);panel.append(header,controls,log,form);doc.body.append(panel);
    const button=make('button',{type:'button',id:'masterChiefRailButton',class:'biggy-fleet-machine is-offline','aria-controls':panel.id,'aria-expanded':'false'}),dot=make('span',{class:'biggy-fleet-state','aria-hidden':'true'});button.append(dot,make('span',{},'CHIEF'));
    function updateRail(){const status=railStatus(state.identity,state.identityCheckedAt);header.querySelector('.chief-overlay-state').textContent=status.state==='worker-reported-active'?(state.identity.worker_lease.phase==='coordinator_busy'?'Dispatcher active · coordinator busy':state.identity.worker_lease.phase==='awaiting_reply'?'Dispatcher active · awaiting reply':(state.identity.worker_lease.verification==='authenticated_product_report'?'Chief connected · ready':'Dispatcher active · waiting')):'Dispatcher unavailable';root.clearTimeout(leaseExpiryTimer);const remaining=(state.identity?.worker_lease?.remaining_ms||0)-(Date.now()-Date.parse(state.identityCheckedAt||''));if(Number.isFinite(remaining)&&remaining>0)leaseExpiryTimer=root.setTimeout(updateRail,remaining+1);button.dataset.railControl='CHIEF';button.dataset.railColor=status.color;button.dataset.railState=status.state;button.classList.remove('is-online','is-offline','is-busy');button.classList.add(status.className);button.setAttribute('data-transport-state',status.state);button.setAttribute('title',status.label);button.setAttribute('aria-label','Open Master Chief. '+status.label);}
    function updateSend(){send.disabled=!state.identity||!draft.value.trim()||state.submitting||state.uncertain||coordinatorBusy;send.title=state.uncertain?'Queue outcome unknown; refresh and verify before another submission.':state.submitting?'Submitting one request…':'Queue one message for the Chief conversation. Queued is not delivered.';}
    function fitDraft(){draft.style.height='auto';draft.style.height=Math.min(112,Math.max(44,draft.scrollHeight||44))+'px';}
    updateRail();
    let sprite=null,frame=0,timer=0,pet=null,destroyed=false,renderSerial=0;
    const media=root.matchMedia?root.matchMedia('(prefers-reduced-motion: reduce)'):{matches:true,addEventListener(){},removeEventListener(){}};
    function stop(){root.clearTimeout(timer);timer=0;}
    function draw(){if(!sprite||!pet)return;const ctx=canvas.getContext('2d');ctx.clearRect(0,0,192,208);ctx.drawImage(sprite,frame*pet.frameWidth,0,pet.frameWidth,pet.frameHeight,0,0,192,208);}
    function animate(){stop();draw();if(!sprite||!state.open||doc.hidden||media.matches)return;timer=root.setTimeout(()=>{frame=(frame+1)%pet.idleFrames;animate();},pet.frameDurations[frame]);}
    async function bones(){
      try{
        const r=await root.fetch('/api/biggy/pets',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(8000)});if(!r.ok)throw Error('Bones catalog unavailable');const data=await r.json();
        pet=(data.pets||[]).find(p=>p.id==='bones');
        if(!pet||pet.columns!==8||pet.rows!==11||pet.frameWidth!==192||pet.frameHeight!==208||pet.idleFrames!==7||!Array.isArray(pet.frameDurations)||pet.frameDurations.length!==7||!pet.frameDurations.every(ms=>Number.isFinite(ms)&&ms>=40&&ms<=10000)||!/^\/api\/biggy\/pets\/bones\/sprite\?v=[a-f0-9]+$/.test(pet.spriteUrl))throw Error('Bones manifest unavailable');
        const image=new root.Image();image.src=pet.spriteUrl;await image.decode();if(destroyed)return;
        if(image.naturalWidth!==1536||image.naturalHeight!==2288)throw Error('Bones grid mismatch');sprite=image;animate();
      }catch(_){canvas.setAttribute('aria-label','Bones animation unavailable');}
    }
    const originalRailTitles=new WeakMap();
    function positionPanel(){const rail=doc.getElementById('biggyTopRailGroup');if(root.innerWidth<=800&&rail){const top=Math.max(70,Math.ceil(rail.getBoundingClientRect().bottom)+8);panel.style.top=top+'px';}else panel.style.removeProperty('top');}
    let railExpiryTimer=0;function attach(){if(destroyed)return;if(railExpiryTimer)root.clearTimeout(railExpiryTimer);const expiry=qualifyRail(doc,originalRailTitles);if(Number.isFinite(expiry))railExpiryTimer=root.setTimeout(attach,Math.max(1,expiry-Date.now()));const rail=doc.getElementById('biggyFleetStrip');if(rail&&!rail.contains(button))rail.append(button);positionPanel();}
    function show(){state.open=true;panel.hidden=false;button.setAttribute('aria-expanded','true');animate();if(!state.loaded)refreshHistory().then(startHistoryWatch);else {render();startHistoryWatch();}fitDraft();draft.focus();}
    function close(){callSession.end();historyToken++;state.draft=draft.value;state.open=false;panel.hidden=true;button.setAttribute('aria-expanded','false');stop();if(button.isConnected)button.focus();}
    function render(){
      const renderedEpoch=++renderSerial,pos=log.scrollTop;log.replaceChildren();
      if(!state.messages.length)log.append(make('p',{},'No current-Chief retained messages loaded.'));
      for(const m of state.messages){const article=make('article'),heading=make('header');heading.append(make('strong',{},m.speaker));const text=make('p',{class:'chief-overlay-message'},m.text);article.append(heading,text,make('small',{},m.status));log.append(article);}
      if(state.following&&state.open){log.scrollTop=log.scrollHeight;state.unread=0;}else log.scrollTop=pos;
      if(state.open){const requests=state.retainedRequests||[],messages=state.messages.slice();root.requestAnimationFrame(()=>root.requestAnimationFrame(()=>{if(!destroyed&&state.open&&!doc.hidden&&renderSerial===renderedEpoch)trace.rendered(requests,messages,true);}));}
      follow.textContent=state.following?'Following latest':`Follow latest${state.unread?' ('+state.unread+' unread)':''}`;
    }
    async function startHistoryWatch(){
      if(historyWatching||destroyed||!state.open||!state.identity)return;
      historyWatching=true;const token=historyToken,target=state.identity.execution_target_id;let cursor='',pending=false;
      try{while(!destroyed&&state.open&&token===historyToken){
        const event=await historyEvent(cursor,state.identity);if(destroyed||!state.open||token!==historyToken)break;
        if(event.execution_target_id!==target)throw Error('Chief target changed; reconnect before automatic refresh.');
        if(event.worker_lease){state.identity=connection({...state.identity,worker_lease:event.worker_lease});state.identityCheckedAt=new Date().toISOString();updateRail();}if(!cursor||event.cursor!==cursor)pending=true;cursor=event.cursor;
        if(pending&&!state.busy&&!state.submitting&&!coordinatorBusy){await refreshHistory();pending=false;}
      }}catch(error){if(!destroyed&&state.open)notice.textContent=error.message||'Automatic history refresh stopped; retained queue preserved.';}
      finally{historyWatching=false;if(!destroyed&&state.open&&token!==historyToken)root.setTimeout(startHistoryWatch,0);}
    }
    async function refreshHistory(){
      if(state.busy||state.submitting)return;state.busy=true;refresh.disabled=true;const epoch=++state.epoch;notice.textContent='Loading retained history…';
      try{const result=await read(scope);if(destroyed||epoch!==state.epoch)return;const identity=connection(result.identity);applyMessages(state,result.messages);state.identity=identity;const retired=retirePending(state,identity,storage,pendingKey);if(retired)why.textContent='Retired pending receipt preserved. Your draft is unchanged; new Send uses this coordinator.';state.lastRequest=result.lastRequest||null;state.retainedRequests=result.requests||[];trace.received(state.retainedRequests,state.messages);if(state.lastSubmission&&state.lastRequest?.question===state.lastSubmission.question&&(!state.lastSubmission.request?.request_id||state.lastSubmission.request.request_id===state.lastRequest.request_id)&&state.lastRequest.target_chief_id===state.lastSubmission.target&&(state.lastRequest.parent_request_id||null)===state.lastSubmission.parent){state.uncertain=false;state.lastSubmission.request=state.lastRequest;why.textContent=requestStatus(state.lastRequest);receiptText.textContent=JSON.stringify({request_id:state.lastRequest.request_id,payload_hash:state.lastRequest.payload_hash,target_chief_id:state.lastRequest.target_chief_id,task_id:scope,state:state.lastRequest.state},null,2);try{storage?.removeItem(pendingKey);}catch(_){}}state.identityCheckedAt=new Date().toISOString();state.loaded=true;updateRail();identityText.textContent=`Conversation: ${result.identity.conversation_id}. Configured execution task: ${result.identity.execution_target_id}. Retained receipts include genuine native final IDs. The Biggy-owned bridge dispatches automatically; its live status is shown above.`;render();notice.textContent=`Retained records · dispatcher presence shown above; automatic product delivery status shown above.${result.excluded?' Unknown Chief target records excluded.':''}${result.omitted?' Older history omitted by server.':''}`;}
      catch(e){if(!destroyed&&epoch===state.epoch){header.querySelector('.chief-overlay-state').textContent='GUI disconnected · history unavailable';notice.textContent=e.message||'Retained history unavailable.';}}
      finally{if(epoch===state.epoch){state.busy=false;refresh.disabled=false;updateSend();}}
    }
    button.onclick=()=>state.open?close():show();hide.onclick=close;refresh.onclick=refreshHistory;
    draft.oninput=()=>{state.draft=draft.value;fitDraft();if(!drafts.save(state.draft))why.textContent='Draft storage failed; keep a copy before reloading. Your draft remains in this page.';else why.textContent='Local draft · not sent';updateSend();};
    form.onsubmit=async e=>{
      e.preventDefault();if(coordinatorBusy||state.submitting||state.uncertain||!state.identity)return;
      const question=draft.value.trim();if(!question)return;
      if(state.lastSubmission?.question===question&&state.lastSubmission.request&&state.lastSubmission.request.assistant_reply_status!=='recorded'){
        why.textContent=`Already queued as ${state.lastSubmission.request.request_id}. Delivery/reply not yet confirmed; no duplicate submitted.`;return;
      }
      const epoch=state.epoch,target=state.identity.execution_target_id,snapshot=draft.value;
      trace.start(target,state.retainedRequests||[]);
      state.submitting=true;refresh.disabled=true;updateSend();why.textContent='Submitting one request to this Chief queue…';
      state.lastSubmission={question,parent:state.lastRequest?.request_id||null,request:null,target};
      try{
        // Persist the immutable in-flight context before POST; reload must not resend silently.
        storage.setItem(pendingKey,JSON.stringify(state.lastSubmission));
        const request=await enqueue(question,state.identity,state.lastSubmission.parent);
        if(destroyed)return;
        if(epoch!==state.epoch||target!==state.identity.execution_target_id){trace.fail('Chief changed while submitting; outcome unknown');state.uncertain=true;why.textContent='Chief changed while submitting. Outcome unknown; draft retained. Refresh and verify.';return;}
        state.lastSubmission.request=request;trace.queued(request);receiptText.textContent=JSON.stringify({request_id:request.request_id,payload_hash:request.payload_hash,target_chief_id:request.target_chief_id,task_id:request.task_id,state:request.state},null,2);try{storage.setItem(pendingKey,JSON.stringify(state.lastSubmission));}catch(_){/* original pending freeze remains */}why.textContent=`Queued ${request.request_id} · ${request.state}. Acknowledgment is not a Chief reply.`;
        // Retain the submitted draft until a genuine receipt is visible; newer edits survive too.
        if(draft.value===snapshot)drafts.save(snapshot);
        notice.textContent='Queued for the active dispatcher. Actual delivery and genuine replies refresh automatically while this panel is open.';
      }catch(error){if(!destroyed){trace.fail(error.message||'Submission outcome unknown');state.uncertain=true;why.textContent=(error.message||'Submission outcome unknown.')+' Draft retained. Refresh history and verify before retrying.';}}
      finally{if(!destroyed){state.submitting=false;refresh.disabled=false;updateSend();}}
    };
    panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();}});
    log.addEventListener('scroll',()=>{state.following=log.scrollHeight-log.scrollTop-log.clientHeight<35;if(state.following)state.unread=0;follow.textContent=state.following?'Following latest':`Follow latest${state.unread?' ('+state.unread+' unread)':''}`;});
    follow.onclick=()=>{state.following=true;state.unread=0;render();};
    const resize=()=>{positionPanel();fitDraft();};root.addEventListener('resize',resize);
    const visibility=()=>{if(doc.hidden&&callSession.isActive())callSession.end();animate();if(state.open&&!doc.hidden)render();};doc.addEventListener('visibilitychange',visibility);media.addEventListener('change',visibility);
    const observer=new root.MutationObserver(attach);observer.observe(doc.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class','disabled','title','data-rail-evidence','data-rail-local-ready']});attach();bones();
    const railWatch=connectionWatch(options.fetch||root.fetch.bind(root),(identity,checkedAt)=>{if(destroyed)return;if(identity&&(!state.identity||identity.execution_target_id===state.identity.execution_target_id)){state.identity=identity;state.identityCheckedAt=checkedAt;}else state.identityCheckedAt='';updateRail();updateSend();});
    const controller={show,close,state,refresh:refreshHistory,destroy(){callSession.destroy();destroyed=true;trace.fail('page closed before measured reply');railWatch.stop();historyToken++;state.epoch++;stop();root.clearTimeout(leaseExpiryTimer);if(railExpiryTimer)root.clearTimeout(railExpiryTimer);observer.disconnect();root.removeEventListener('resize',resize);doc.removeEventListener('visibilitychange',visibility);media.removeEventListener('change',visibility);button.remove();panel.remove();}};
    panel.chiefController=controller;return controller;
  }
  const api={guiSessionLease,RAIL_CONTROLS,qualifyRailControl,qualifyRail,RAIL_FRESH_MS,BUILD,CONVERSATION,DRAFT_KEY,connection,railStatus,draftStore,retained,conversationText,createState,applyMessages,readAdapter,enqueueAdapter,coordinatorAdapter,workerAdapter,historyEventAdapter,requestStatus,retirePending,chiefTrace,connectionWatch,mount};
  if(typeof module!=='undefined')module.exports=api;else{root.MasterChiefOverlay=api;const start=()=>{if(!root.__chiefOverlayPreviewManual)mount();};if(root.document.readyState==='loading')root.document.addEventListener('DOMContentLoaded',start,{once:true});else start();}
})(typeof window==='undefined'?globalThis:window);
