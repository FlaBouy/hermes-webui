// Biggy-owned public one-room writer. Only a retained Core-authorized claim may Send.
(() => {
  'use strict';
  const ROOM='212320ea54408196a7cdc61cb03f148a';
  const INSTALL_VERSION='chief.observer-install.20261017.1';
  const controls=globalThis.__chiefPublicControls;
  if(!controls||controls.version!=='chief.public-controls.v1'||controls.build!=='20261017.1')throw Error('Chief canonical controls unavailable');
  const permit=globalThis.__chiefAttachPermit;
  if(permit){
   delete globalThis.__chiefAttachPermit;
   const actual=controls.probe(document);
   if(Date.now()>permit.expires_at_ms||!actual.qualified||actual.draft_present||actual.active||actual.controls_present)throw Error('Chief attachment preconditions changed');
  }
  const prior=globalThis.__chiefObserverInstall;
  if(prior){
   if(!permit?.replace&&prior.version===INSTALL_VERSION&&prior.status?.().live===true)return;
   if(typeof prior.dispose!=='function'||prior.dispose()!==true)throw Error('Prior Chief observer is owned or incompatible');
  }

function sha256(value){
 const s=unescape(encodeURIComponent(value)),words=[];
 for(let i=0;i<s.length;i++)words[i>>2]=(words[i>>2]||0)|(s.charCodeAt(i)<<(24-(i%4)*8));
 words[s.length>>2]=(words[s.length>>2]||0)|(0x80<<(24-(s.length%4)*8));
 const count=((s.length+8)>>6)+1;words[count*16-1]=s.length*8;
 const K=[],H=[];let n=2;
 while(K.length<64){let prime=true;for(let d=2;d*d<=n;d++)if(n%d===0){prime=false;break;}if(prime){if(H.length<8)H.push((Math.sqrt(n)%1*4294967296)|0);K.push((Math.cbrt(n)%1*4294967296)|0);}n++;}
 const rr=(v,n)=>(v>>>n)|(v<<(32-n));
 for(let j=0;j<words.length;j+=16){const w=[];for(let i=0;i<64;i++){if(i<16)w[i]=words[j+i]||0;else{const a=w[i-15],b=w[i-2];w[i]=((rr(a,7)^rr(a,18)^(a>>>3))+w[i-16]+(rr(b,17)^rr(b,19)^(b>>>10))+w[i-7])|0;}}
 let [a,b,c,d,e,f,g,h]=H;
 for(let i=0;i<64;i++){const t=(h+(rr(e,6)^rr(e,11)^rr(e,25))+((e&f)^(~e&g))+K[i]+w[i])|0,u=((rr(a,2)^rr(a,13)^rr(a,22))+((a&b)^(a&c)^(b&c)))|0;h=g;g=f;f=e;e=(d+t)|0;d=c;c=b;b=a;a=(t+u)|0;}
 [a,b,c,d,e,f,g,h].forEach((v,i)=>H[i]=(H[i]+v)|0);
 }
 return H.map(v=>(v>>>0).toString(16).padStart(8,'0')).join('');
}
function pythonCanonical(v){
 if(v===null)return 'null';if(typeof v==='boolean')return v?'true':'false';
 if(typeof v==='string')return JSON.stringify(v);
 if(typeof v==='number'){if(!Number.isSafeInteger(v))fail('canonical_number');return String(v);}
 if(Array.isArray(v))return '['+v.map(pythonCanonical).join(', ')+']';
 if(object(v))return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+': '+pythonCanonical(v[k])).join(', ')+'}';
 fail('canonical_type');
}

function object(v){return v!==null&&typeof v==='object'&&!Array.isArray(v);}
function fail(reason){throw Error(reason);}

function freezeTree(value){if(value&&typeof value==='object'){Object.values(value).forEach(freezeTree);Object.freeze(value);}return value;}
function admittedRows(snapshot){return snapshot.rows.slice(-62).map(r=>({id:r.id,speaker:r.role==='owner'?'Rick':'Chief',text:r.text}));}
function assertClaimBinding(job,snapshot){
 const b=job.core_binding,g=job.core_grant,rows=job.retained_baseline;
 const context=job.writer_context,transport=snapshot?.transport;
 if(!context||!transport||context.protocol!=='chief.single-flight-public.v5'
   ||context.manual_revision!==snapshot.manual_revision||context.page_origin!==snapshot.page_origin||context.page_path!==snapshot.page_path
   ||context.source_sha256!==transport.source_sha256||context.tab!==String(transport.tab_id)
   ||context.browser_profile_hash!==transport.browser_profile_hash
   ||sha256(pythonCanonical(context))!==b?.observer_binding_hash
   ||b?.schema!=='chief.owner-send.admission.v2')throw Error('Current page or writer binding changed');
 if(!validSnapshot(snapshot)||snapshot.stopVisible||snapshot.rows.some(r=>r.busy==='true'||r.labels.some(x=>activeLabels.has(x)))||!b||!g||!Array.isArray(rows)||!rows.length||rows.length>62
   ||rows.some(r=>!r||Object.keys(r).sort().join(',')!=='id,speaker,text'||typeof r.id!=='string'||!r.id.startsWith(ROOM+'~')||!['Rick','Chief'].includes(r.speaker)||typeof r.text!=='string')
   ||new Set(rows.map(r=>r.id)).size!==rows.length||b.room!==ROOM||job.room!==ROOM||b.request_id!==job.request_id
   ||b.source!=='chief_gui'||b.authority!=='owner_chief'||b.action!=='chief_send_once'||b.input_hash!==sha256(job.text)
   ||sha256(pythonCanonical(rows))!==b.baseline_hash||sha256(pythonCanonical(b))!==g.binding_hash
   ||Object.keys(b).some(k=>pythonCanonical(g[k])!==pythonCanonical(b[k]))
   ||g.phase!=='disposition'||g.status!=='accepted'||g.send_authorized!==true||g.permitted!==true
   ||g.correlation_id!==job.request_id||g.max_submissions!==1
   ||pythonCanonical(admittedRows(snapshot))!==pythonCanonical(rows))throw Error('Claimed admission or baseline changed');
}

const activeLabels=new Set(['thinking','working','responding']);

function validSnapshot(s) {
  return s && s.room===ROOM && s.profile===true && s.foreignRows===0 && Array.isArray(s.rows)
    && s.rows.length>0 && s.rows.length<=4096 && new Set(s.rows.map(r=>r.id)).size===s.rows.length
    && s.rows.every(r=>typeof r.id==='string' && r.id.startsWith(ROOM+'~') && ['owner','Chief'].includes(r.role)
      && typeof r.text==='string' && [null,'true','false'].includes(r.busy) && Array.isArray(r.labels))
    && typeof s.composerEmpty==='boolean' && typeof s.stopVisible==='boolean';
}

// Candidate-only binding: admission and public writer are supplied by existing
// qualified integrations. This module creates neither a grant nor a browser job.
class SingleFlight {
  constructor({verifyAdmission,write}) {
    this.verifyAdmission=verifyAdmission;this.write=write;this.attempted=new Set();this.job=null;
  }
  receipt() {
    const j=this.job;
    return {room:ROOM,job_id:j?.id||null,request_id:j?.requestId||null,phase:j?.phase||'no_job',owner_message_id:j?.owner||null,
      generation:j?.activeAt?{reply_id:j.reply,active_at_ms:j.activeAt,finished_at_ms:j.finishedAt||null,busy:j.lastBusy}:null,
      reply_id:j?.reply||null,reason:j?.reason||null,edge:j?.edge||null,writer_evidence:j?.writerEvidence||null,
      correlation:'single_flight_browser_observation',normal_submit:false,terminal_qualified:false,
      locked:!!j,attempted_jobs:this.attempted.size};
  }
  unknown(reason) {if(this.job){this.job.phase='unknown';this.job.reason=reason;}return this.receipt();}
  async start(job,snapshot) {
    if(this.job || !job || typeof job.id!=='string' || !job.id || this.attempted.has(job.id))return {accepted:false,reason:'busy_or_duplicate'};
    if(job.room!==ROOM || typeof job.request_id!=='string' || !job.request_id || typeof job.text!=='string' || !job.text.trim() || job.text.length>8000
      || typeof this.verifyAdmission!=='function' || this.verifyAdmission(job)!==true){this.attempted.add(job.id);this.job={id:job.id,requestId:job.request_id,phase:'unknown',reason:'admission_unqualified',baseline:[]};return this.receipt();}
    this.attempted.add(job.id); // Claim delivery is consumed even when binding fails.
    const frozen=freezeTree(JSON.parse(JSON.stringify({id:job.id,request_id:job.request_id,room:job.room,text:job.text,core_binding:job.core_binding,core_grant:job.core_grant,retained_baseline:job.retained_baseline,writer_context:job.writer_context,expires_at_ms:job.core_grant?.expires_at_ms,issued_at_ms:job.core_grant?.issued_at_ms})));
    this.job={id:frozen.id,requestId:frozen.request_id,text:frozen.text,phase:'claimed',baseline:(frozen.retained_baseline||[]).map(r=>({id:r.id,role:r.speaker==='Rick'?'owner':'Chief',text:r.text})),owner:null,reply:null,busySeen:false,stopSeen:false,edge:null,claim:frozen};
    try {
      assertClaimBinding(frozen,snapshot);
      if(!snapshot.composerEmpty||snapshot.stopVisible||snapshot.rows.some(r=>r.busy==='true'||r.labels.some(x=>activeLabels.has(x))))throw Error('Draft or generation changed');
      const result=await this.write(frozen);
      this.job.writerEvidence=result?.writerEvidence||null;
      if(this.job.phase==='unknown')return this.receipt();
      if(result?.submitted!==true)return this.unknown('writer_outcome_unknown');
      this.job.phase='waiting_owner_echo';return {accepted:true,...this.receipt()};
    } catch (error) {this.job.writerEvidence=error?.writerEvidence||{stage:'unavailable',send_boundary:'unknown',error_type:'unavailable',error_sha256:null};return this.unknown('writer_outcome_unknown');}
  }
  observe(s) {
    const j=this.job;if(!j || j.phase==='unknown')return this.receipt();
    if(!validSnapshot(s))return this.unknown('room_profile_or_row_scope_changed');
    const anchor=s.rows.findIndex(r=>r.id===j.baseline.at(-1).id);
    if(anchor<0)return this.unknown('baseline_anchor_unavailable');
    const overlap=Math.min(j.baseline.length,anchor+1);
    const current=s.rows.slice(anchor-overlap+1,anchor+1),expected=j.baseline.slice(-overlap);
    if(JSON.stringify(current.map(r=>[r.id,r.role,r.text]))!==JSON.stringify(expected.map(r=>[r.id,r.role,r.text])))return this.unknown('baseline_overlap_changed');
    const tail=s.rows.slice(anchor+1);
    const owners=tail.filter(r=>r.role==='owner');
    if(!owners.length)return this.receipt();
    if(owners.length!==1||owners[0].text!==j.text)return this.unknown('owner_interference');
    if(j.owner&&j.owner!==owners[0].id)return this.unknown('owner_identity_changed');
    j.owner=owners[0].id;j.phase='owner_echo_candidate';
    // ACK and any follow-up Chief rows remain incoming dialogue. No work-final claim.
    return this.receipt();
  }
  acknowledgeDelivery(receipt) {
    const j=this.job;
    if(!j||receipt?.schema!=='chief.owner-echo-delivery.v1'||receipt.validated!==true||receipt.request_id!==j.requestId||receipt.input_hash!==sha256(j.text)||typeof receipt.owner_message_id!=='string'||!receipt.owner_message_id.startsWith(ROOM+'~')||j.owner&&receipt.owner_message_id!==j.owner)return false;
    this.job=null;return true; // Retain attempted UUID fence; only matching SERVER proof retires a flight.
  }
}

async function writeOnce(job,{document,readSnapshot,wait,canDispatch,ownInsert=fn=>fn(),afterSubmit=()=>{},now=Date.now}) {
  let stage='pre_send_validation',sendBoundary='not_invoked';
  try {
  const assertDispatch=()=>{assertClaimBinding(job,readSnapshot());if(!Number.isSafeInteger(job.expires_at_ms)||!Number.isSafeInteger(job.issued_at_ms)||now()<job.issued_at_ms-1000||now()>=job.expires_at_ms)throw Error('Core grant expired or unqualified');if(typeof canDispatch!=='function'||canDispatch(job)!==true)throw Error('Admitted flight no longer dispatchable');};
  assertDispatch();
  if(typeof readSnapshot!=='function')throw Error('Exact room reader required');
  const before=readSnapshot();
  const qualified=s=>s&&s.room==='212320ea54408196a7cdc61cb03f148a'&&s.profile===true&&s.foreignRows===0&&Array.isArray(s.rows)&&s.rows.length>0&&!s.stopVisible
    &&s.rows.every(r=>r.id.startsWith(s.room+'~')&&r.busy!=='true'&&!r.labels.some(x=>['thinking','working','responding'].includes(x)));
  if(!qualified(before)||!before.composerEmpty)throw Error('Room, draft or generation changed');
  const baseline=JSON.stringify(before.rows.map(r=>[r.id,r.role,r.text]));
  const composer=document.querySelector('[contenteditable="true"][role="textbox"][aria-label="Message"]');
  if(!composer || composer.textContent.trim())throw Error('Existing browser draft preserved');
  assertDispatch();
  composer.focus();
  assertDispatch();
  if(!ownInsert(()=>document.execCommand('insertText',false,job.text)))throw Error('Composer insert refused');
  if(composer.textContent!==job.text)throw Error('Composer readback mismatch');
  const deadline=now()+2500;let send;
  while(now()<deadline){send=document.querySelector('button[aria-label="Send"]');if(send&&!send.disabled)break;await wait(50);assertDispatch();}
  if(!send||send.disabled)throw Error('Send unavailable; draft retained');
  const after=readSnapshot();
  if(!qualified(after)||JSON.stringify(after.rows.map(r=>[r.id,r.role,r.text]))!==baseline||composer.textContent!==job.text)throw Error('Scope, messages or composer changed before Send');
  assertDispatch();
  stage='send_invocation_started';sendBoundary='possibly_invoked';
  send.click();stage='send_returned';afterSubmit();
  return{submitted:true,writerEvidence:{stage,send_boundary:sendBoundary,error_type:null,error_sha256:null}}; // Never delivery proof.
  } catch(error) {
    const safe=new Error('Writer stage failed; delivery remains unknown');
    safe.writerEvidence={stage,send_boundary:sendBoundary,error_type:['Error','TypeError','RangeError','DOMException'].includes(error?.name)?error.name:'Other',error_sha256:sha256(String(error?.message||''))};
    throw safe;
  }
}

const INSTRUMENT_ROOM='212320ea54408196a7cdc61cb03f148a';
const selector='article.message-row[data-message-id]';
const label=s=>{const m=/^(Idle|Thinking|Working|Responding|Completed|Complete|Failed|Interrupted)(?:\b|$)/i.exec(s.trim());return m?m[1].toLowerCase():null;};
function chiefProfilePresent(document) {return controls.resolve(document).qualified;}
function publicSnapshot(document,scope,controlsScope=scope) {
  const all=[...scope.querySelectorAll(selector)],rows=all.filter(r=>(r.getAttribute('data-message-id')||'').startsWith(INSTRUMENT_ROOM+'~'));
  const composer=controlsScope.querySelector('[contenteditable="true"][role="textbox"][aria-label="Message"]');
  const visible=n=>n.getClientRects().length>0&&n.getAttribute('aria-hidden')!=='true';
  return {page_origin:document.location?.origin,page_path:(document.location?.pathname||'')+(document.location?.search||'')+(document.location?.hash||''),room:INSTRUMENT_ROOM,profile:chiefProfilePresent(document),foreignRows:all.length-rows.length,
    composerEmpty:!!composer&&!composer.textContent.trim(),
    stopVisible:[...controlsScope.querySelectorAll('button[aria-label]')].some(n=>visible(n)&&/^(Stop|Stop generating|Stop response|Cancel response)$/i.test(n.getAttribute('aria-label')||'')),
    rows:rows.map(r=>({id:r.getAttribute('data-message-id'),role:r.classList.contains('self')?'owner':'Chief',text:r.querySelector('.message-text')?.textContent||'',busy:r.getAttribute('aria-busy'),labels:[...r.querySelectorAll('[role="status"],[aria-live]')].filter(visible).map(n=>label(n.textContent||'')).filter(Boolean)}))};
}


function nativeLauncherReady(document) {const value=controls.resolve(document);return value.qualified&&!!(value.start||value.launcher);}
function nativeCallEvidence(document) {
 const visible=n=>n&&n.getClientRects().length>0&&n.getAttribute('aria-hidden')!=='true';
 const regions=[...document.querySelectorAll('[role="region"][aria-label="Call controls"]')].filter(visible);
 const active=regions.length===1&&[...regions[0].querySelectorAll('button[aria-label="Hang up"]')].filter(n=>visible(n)&&!n.disabled).length===1
   &&[...regions[0].querySelectorAll('button[aria-label="Mute microphone"],button[aria-label="Unmute microphone"]')].filter(n=>visible(n)&&!n.disabled).length===1;
 const ids=[],ended=[];
 for(const row of document.querySelectorAll('[data-message-id]')){
  const id=row.getAttribute('data-message-id');
  if(typeof id!=='string'||!id.startsWith(ROOM+'~'))continue;
  if(id.length>256)return null;
  if(!ids.includes(id))ids.push(id);
  if(id.includes('~CalpicoMessage~')){
   const node=row.querySelector('span.min-w-0.flex-1');
   const container=node?.parentElement,children=container?[...container.children]:[];
   const svg=children[0],use=svg?.querySelector?.('use');
   const nativeShape=container?.matches?.('span.flex.items-center.gap-2.select-none')&&children.length===2&&children[1]===node
     &&svg?.localName==='svg'&&svg.getAttribute('aria-hidden')==='true'&&svg.classList.contains('rotate-135')
     &&(use?.getAttribute('href')||'').endsWith('#phone-light-20');
   if(nativeShape&&/^\d{1,3}:\d{2} Â· Call ended$/.test(node.textContent||'')&&!ended.includes(id))ended.push(id);
  }
 }
 if(!ids.length||ended.length>32||regions.length>1)return null;
 const timeline=ids.slice(-64);
 return {schema:'chief.native-call-evidence.v1',active,controls_present:regions.length>0,manual_start_revision:nativeManualRevision,timeline_ids:timeline,ended_ids:ended.filter(id=>timeline.includes(id)),command_idle:!nativeDispatchBusy,launch_ready:nativeLauncherReady(document)};
}

 const PROTOCOL='chief.single-flight-public.v5';
 const callAttempts=new Set();let nativeFactsObserver=null,nativeDispatchBusy=false;
 let nativeManualRevision=0;
 let manualRevision=0,transportIdentity=null,dispatchInvalidated=false,ownInput=false,observer=null,timer=null,pumping=false,claiming=false,unloaded=false;
 const queue=[];let flight,submitted=false,observationRoot=null;
 const observeOptions={subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['aria-busy','aria-label','class','data-message-id','role','aria-live','hidden','aria-hidden']};
 function dispatchScope(){
  const rows=[...document.querySelectorAll('article.message-row[data-message-id^="'+ROOM+'~"]')];
  if(!rows.length)return null;
  let scope=document.querySelector('[contenteditable="true"][role="textbox"][aria-label="Message"]');
  while(scope&&!scope.contains(rows.at(-1)))scope=scope.parentElement;
  return scope&&scope!==document.body&&scope!==document.documentElement?scope:null;
 }
 function observationScope(){
  const rows=[...document.querySelectorAll('article.message-row[data-message-id^="'+ROOM+'~"]')];
  if(!rows.length)return null;
  let scope=rows[0].closest?.('.message-list')||rows[0].parentElement;
  while(scope&&!rows.every(row=>scope.contains(row)))scope=scope.parentElement;
  if(!scope||scope===document.body||scope===document.documentElement||scope.isConnected===false)return null;
  if(scope!==observationRoot){observationRoot=scope;if(observer){observer.disconnect();observer.observe(scope,observeOptions);}}
  return scope;
 }
 function flightScope(){return observationScope();}
 function readFlight({dispatch=false}={}){const scope=dispatch?dispatchScope():flightScope();if(!scope)return null;const value=publicSnapshot(document,scope,dispatch?scope:document);value.transport=transportIdentity;value.manual_revision=manualRevision;return value;}
 async function exchange(message){
  let timeout;try{
   return await Promise.race([chrome.runtime.sendMessage({...message,observer_build:INSTALL_VERSION}),new Promise(resolve=>{timeout=setTimeout(()=>resolve({ok:false}),2500)})]);
  }catch(_){return {ok:false};}finally{clearTimeout(timeout);}
 }
 function stopWindow(){observer?.disconnect();observer=null;if(timer!==null)clearTimeout(timer);timer=null;}
 function markUnknown(reason){dispatchInvalidated=true;flight.unknown(reason);stopWindow();}
 function makePacket(){
  const value=readFlight();if(!validSnapshot(value)||value.page_origin!=='https://chatgpt.com'||!value.page_path.startsWith('/dots/'))return null;
  const scope=dispatchScope(),composer=scope?.querySelector('[contenteditable="true"][role="textbox"][aria-label="Message"]');
  const send=scope?.querySelector('button[aria-label="Send"]');
  const progress=flight.job?flight.observe(value):null;
  const packet={room:ROOM,writer_protocol:PROTOCOL,state:'UNKNOWN',state_advisory_only:true,terminal_qualified:false,
   messages:value.rows.slice(-64).map(r=>({id:r.id,speaker:r.role==='owner'?'Rick':'Chief',text:r.text})),
   writer:{protocol:PROTOCOL,manual_revision:manualRevision,page_origin:value.page_origin,page_path:value.page_path,chief_profile_present:value.profile===true,
    composer_writable:!!composer&&composer.getAttribute('aria-disabled')!=='true'&&composer.getClientRects().length>0,
    composer_empty:value.composerEmpty,send_control_present:!!send,generation_idle:!value.stopVisible&&!value.rows.some(r=>r.busy==='true'||r.labels.some(x=>activeLabels.has(x))),slot_available:!flight.job,page_visible:document.visibilityState==='visible'},
   native_call:{captured_at_ms:Date.now(),launch_ready:nativeLauncherReady(document)&&!nativeDispatchBusy,start_call_available:!!controls.resolve(document).start,evidence:nativeCallEvidence(document)}};
  if(progress){packet.job_id=progress.job_id;packet.browser_progress={job_id:progress.job_id,request_id:progress.request_id,phase:progress.phase,owner_message_id:progress.owner_message_id,reply_id:progress.reply_id,edge:progress.edge,reason:progress.reason,correlation:progress.correlation,generation:progress.generation,writer_evidence:progress.writer_evidence};}
  return packet;
 }
 function capture(){
  if(globalThis.__chiefAttachPermit&&Date.now()<=globalThis.__chiefAttachPermit.expires_at_ms)return; // Compatible retirement handshake cannot open a fresh observation flight.
  const packet=makePacket();if(!packet){if(flight.job)markUnknown('page_scope_unavailable');return;}
  if(queue.length>=128){markUnknown('observation_queue_bound');queue.length=0;const failed=makePacket();if(failed)queue.push(JSON.parse(JSON.stringify(failed)));}
  else queue.push(JSON.parse(JSON.stringify(packet))); // Exact actual DOM state now, never reconstructed after finish.
  if(packet.browser_progress?.phase==='browser_finish_candidate')stopWindow();
  void pump();
 }
 async function pump(){
  if(pumping||unloaded)return;pumping=true;
  try{while(queue.length&&!unloaded){
   const packet=queue.shift();const result=await exchange({type:'chief-observe-only',snapshot:packet});if(unloaded)return;
   if(result?.ok!==true){if(flight.job)markUnknown('observation_delivery_unknown');queue.length=0;return;}
   transportIdentity=result.identity||null;
   if(result.delivery&&flight.acknowledgeDelivery(result.delivery)){stopWindow();submitted=false;observationRoot=null;dispatchInvalidated=false;queue.length=0;}
   const native=await exchange({type:'chief-native-call-next',room:ROOM});
   if(native?.ok===true&&native.call)await dispatchNativeCall(native.call,native.identity);
   if(!flight.job&&!claiming&&!dispatchInvalidated&&queue.length===0){
    claiming=true;try{const claimed=await exchange({type:'chief-observe-next',room:ROOM});
     if(claimed?.ok!==true)return; // No flight was claimed: later passive heartbeats may reconnect, never replay a Send.
     if(claimed.job){queue.length=0;transportIdentity=claimed.identity||null;await flight.start(claimed.job,readFlight());capture();}
    }finally{claiming=false;}
   }
  }}finally{pumping=false;}
 }
 async function dispatchNativeCall(command,identity){
  const id=command?.request_id,action=command?.action,key=id+':'+action;
  if(typeof id!=='string'||!['start','hangup'].includes(action)||callAttempts.has(key)||nativeDispatchBusy)return;
  callAttempts.add(key);nativeDispatchBusy=true;let outcome='not_dispatched',clickPossible=false;
  const enabled=n=>n&&!n.disabled&&n.getAttribute('aria-disabled')!=='true'&&n.getClientRects().length>0;
  const commandValid=()=>command.schema==='chief.native-call-command.v2'&&command.target?.origin==='https://chatgpt.com'&&command.target.path==='/dots/home'&&command.target.room===ROOM&&command.native_manual_revision===nativeManualRevision&&command.observer_id===identity?.tab_id&&command.source_sha256===identity?.source_sha256&&Date.now()<command.expires_at_ms;
  const qualified=()=>{const value=readFlight();return commandValid()&&validSnapshot(value)&&value.page_origin==='https://chatgpt.com'&&value.page_path==='/dots/home'&&value.profile===true&&(action==='hangup'||value.composerEmpty&&!value.stopVisible&&!value.rows.some(r=>r.busy==='true'||r.labels.some(x=>activeLabels.has(x)))&&!flight.job);};
  try{
   if(!qualified())throw Error('Native Chief target changed');
   let target=null;
   if(action==='start'){
    let evidence=nativeCallEvidence(document);
    if(!evidence||evidence.active||evidence.controls_present)throw Error('Native Chief is not idle');
    let resolved=controls.resolve(document),buttons=resolved.start?[resolved.start]:[];
    if(buttons.length===0){
     const profile=resolved.launcher?[resolved.launcher]:[];
     if(profile.length!==1)throw Error('Qualified profile launcher missing');
     buttons=await new Promise(resolve=>{
      let timeout,done=false;
      const finish=value=>{if(done)return;done=true;watch.disconnect();clearTimeout(timeout);resolve(value);};
      const check=()=>{const found=controls.resolve(document).start;if(found)finish([found]);};
      const watch=new MutationObserver(check);watch.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['disabled','aria-label','aria-disabled']});
      timeout=setTimeout(()=>finish([]),Math.max(1,command.expires_at_ms-Date.now()));
      profile[0].click();check(); // Same-Chief public profile; mutation resolves even with background timers throttled.
     });
    }
    evidence=nativeCallEvidence(document);
    if(!qualified()||!evidence||evidence.active||evidence.controls_present||buttons.length!==1)throw Error('Start target changed during acquisition');
    target=buttons[0];
   }else{
    const evidence=nativeCallEvidence(document),regions=[...document.querySelectorAll('[role="region"][aria-label="Call controls"]')].filter(n=>n.getClientRects().length>0);
    if(!evidence?.active||regions.length!==1)throw Error('Current native call is not active');
    const buttons=[...regions[0].querySelectorAll('button[aria-label="Hang up"]')].filter(enabled);
    if(buttons.length!==1)throw Error('Native Hang up target missing');target=buttons[0];
   }
   if(!qualified()||!enabled(target)||(action==='start'&&controls.resolve(document).start!==target))throw Error('Native target changed before click');
   clickPossible=true;target.click();outcome='dispatched'; // Not evidence of connection or hangup completion.
  }catch(_){outcome=clickPossible?'uncertain':'not_dispatched';}
  try{await exchange({type:'chief-native-call-result',room:ROOM,result:{request_id:id,action,outcome}});}
  finally{nativeDispatchBusy=false;capture();} // One shared dispatch slot, no per-call observer owner.
 }
 flight=new SingleFlight({verifyAdmission:job=>job.admission==='core_verified'&&job.origin==='gui',write:async job=>{
  const scope=flightScope();if(!scope||typeof MutationObserver!=='function')throw Error('Public observer unavailable');
  observer=new MutationObserver(()=>capture());
  observer.observe(scope,observeOptions);
  timer=setTimeout(()=>{markUnknown('delivery_window_ended_unconfirmed');capture();},90000);
  return writeOnce(job,{document,readSnapshot:()=>readFlight({dispatch:true}),afterSubmit:()=>{submitted=true;},canDispatch:owned=>!dispatchInvalidated&&observer!==null&&flight.job?.id===owned.id&&flight.job?.phase==='claimed',wait:ms=>new Promise(resolve=>setTimeout(resolve,ms)),ownInsert:fn=>{ownInput=true;try{return fn();}finally{ownInput=false;}}});
 }});
 const manual=event=>{
  if(!event.isTrusted||ownInput)return;
  const scope=dispatchScope(),composer=scope?.querySelector('[contenteditable="true"][role="textbox"][aria-label="Message"]');
  const inComposer=!!composer&&(event.target===composer||composer.contains(event.target));
  const button=event.target?.closest?.('button[aria-label]');
  if(event.type==='click'&&button?.getAttribute('aria-label')==='Start call'){nativeManualRevision++;capture();return;}
  const generationControl=button&&/^(Send|Stop|Stop generating|Stop response|Cancel response)$/i.test(button.getAttribute('aria-label')||'');
  const relevant=event.type==='beforeinput'&&inComposer||event.type==='keydown'&&inComposer&&event.key==='Enter'||event.type==='click'&&generationControl;
  if(!relevant)return;manualRevision++;
  if(flight.job&&!['unknown','browser_finish_candidate'].includes(flight.job.phase))markUnknown('owner_manual_activity_during_request');capture();
 };
 for(const type of ['keydown','beforeinput','click'])document.addEventListener(type,manual,true);
 const runtimeMessage=(message,sender,reply)=>{
  if(sender?.id!==chrome.runtime.id||sender.tab)return false;
  if(message?.type==='chief-observer-health'){
   const fact=controls.probe(document);
   reply({...fact,schema:'chief.observer-health.v1',version:INSTALL_VERSION,live:!unloaded,owned:!!flight.job||nativeDispatchBusy||pumping||claiming,source_sha256:transportIdentity?.source_sha256||null});return false;
  }
  if(message?.type==='chief-native-facts-poll'){
   capture();reply({schema:'chief.native-facts-poll.v2',room:ROOM,source_sha256:transportIdentity?.source_sha256||null});return false;
  }
  if(message?.type!=='chief-recovery-probe'||typeof message.request_id!=='string')return false;
  const value=readFlight(),evidence=nativeCallEvidence(document);
  const safe=validSnapshot(value)&&value.page_origin==='https://chatgpt.com'&&value.page_path==='/dots/home'&&value.profile===true&&value.composerEmpty===true&&!value.stopVisible
   &&evidence&&!evidence.active&&!evidence.controls_present&&nativeLauncherReady(document)&&!flight.job&&!dispatchInvalidated;
  if(safe)capture();
  reply({schema:'chief.recovery-probe.v1',safe_idle:!!safe,room:ROOM,source_sha256:transportIdentity?.source_sha256||null});return false;
 };
 chrome.runtime.onMessage?.addListener(runtimeMessage);
 nativeFactsObserver=new MutationObserver(()=>capture());
 nativeFactsObserver.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['aria-label','aria-pressed','disabled','aria-hidden','data-message-id','role','class','hidden','href']});
 const heartbeat=setInterval(capture,1000);capture();
 const onPageHide=()=>{unloaded=true;nativeFactsObserver?.disconnect();clearInterval(heartbeat);if(flight.job)markUnknown('page_unloaded');queue.length=0;stopWindow();};
 window.addEventListener('pagehide',onPageHide);
 globalThis.__chiefObserverInstall=Object.freeze({version:INSTALL_VERSION,
  status:()=>{let contextValid=false;try{contextValid=typeof chrome.runtime.id==='string';}catch(_){}return {live:!unloaded&&contextValid,owned:!!flight.job||nativeDispatchBusy||pumping||claiming};},
  dispose:()=>{
   if(flight.job||nativeDispatchBusy||pumping||claiming)return false;
   unloaded=true;queue.length=0;nativeFactsObserver?.disconnect();clearInterval(heartbeat);stopWindow();
   for(const type of ['keydown','beforeinput','click'])document.removeEventListener(type,manual,true);
   chrome.runtime.onMessage?.removeListener(runtimeMessage);window.removeEventListener('pagehide',onPageHide);return true;
  }});
 if(typeof module!=='undefined')module.exports={SingleFlight,writeOnce,publicSnapshot,assertClaimBinding,sha256,pythonCanonical,flight,capture,pump,queue,readFlight,dispatchScope,observationScope,nativeCallEvidence,dispatchNativeCall};
})();
