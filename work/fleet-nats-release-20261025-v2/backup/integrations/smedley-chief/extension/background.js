// Render privately at reviewed activation using the EXISTING pairing key, never a new identity.
const KEY="__CHIEF_PRIVATE_PAIRING_KEY__",BASE='http://127.0.0.1:5017',ROOM='212320ea54408196a7cdc61cb03f148a';
const SOURCE_SHA256='4c7d2f00e2d3ded8e4380ac3ba909944f54bd55f64375097ffcc0f614b78ba81',PROFILE_SHA256='8d2f3db7b78917dfa579396265d931aece30d695413e5787c387f1c0d6cfafac',PAGE_PATH='/dots/home';
const PROTOCOL='chief.single-flight-public.v5';
async function boundedJSON(response){
 const reader=response.body.getReader();let size=0;const chunks=[];
 for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>262144){await reader.cancel();throw Error('response bound');}chunks.push(value);}
 const bytes=new Uint8Array(size);let offset=0;for(const value of chunks){bytes.set(value,offset);offset+=value.length;}return JSON.parse(new TextDecoder().decode(bytes));
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
 if(message?.observer_build!=='chief.observer-install.20261017.1')return false;
 if(!['chief-observe-only','chief-observe-next','chief-native-call-next','chief-native-call-result'].includes(message?.type))return false;
 let url;try{url=new URL(sender.url);}catch(_){reply({ok:false});return false;}
 if(PAGE_PATH.startsWith('__')||SOURCE_SHA256.startsWith('__')||PROFILE_SHA256.startsWith('__')||KEY.startsWith('__')||!sender.tab||sender.frameId!==0||sender.id!==chrome.runtime.id||url.origin!=='https://chatgpt.com'||url.pathname+url.search+url.hash!==PAGE_PATH){reply({ok:false});return false;}
 const nativeNext=message.type==='chief-native-call-next',nativeResult=message.type==='chief-native-call-result';
 const next=message.type==='chief-observe-next'||nativeNext,value=next||nativeResult?{room:message.room}:message.snapshot;
 if(value?.room!==ROOM||!next&&!nativeResult&&(value.writer_protocol!==PROTOCOL||value.writer?.page_origin!==url.origin||value.writer?.page_path!==PAGE_PATH)){reply({ok:false});return false;}
 const data=next?null:nativeResult?message.result:{...value,writer:{...value.writer,source_sha256:SOURCE_SHA256}};
 if(data&&new TextEncoder().encode(JSON.stringify(data)).length>131072){reply({ok:false});return false;}
 const controller=new AbortController(),deadline=setTimeout(()=>controller.abort(),2000);
 const identity={source_sha256:SOURCE_SHA256,tab_id:String(sender.tab.id),browser_profile_hash:PROFILE_SHA256};
 fetch(BASE+(nativeNext?'/next-call':nativeResult?'/observe-call':next?'/next':'/observe'),{method:next?'GET':'POST',signal:controller.signal,headers:{'Content-Type':'application/json','X-Chief-Key':KEY,'X-Chief-Tab':String(sender.tab.id)},...(next?{}:{body:JSON.stringify(data)})})
  .then(async response=>{if(!response.ok)return reply({ok:false});const result=await boundedJSON(response);
   // Dispatch only in the already paired native Chief tab; never take owner focus.
   reply({ok:true,identity,...nativeNext?{call:result.call||null}:next?{job:result.job||null}:{delivery:result.delivery||null,native_call_ended:result.native_call_ended||null}});})
  .catch(_=>reply({ok:false})).finally(()=>clearTimeout(deadline));return true;
});

// Independent, meaningful fixed-target tab preflight; no call/text/focus operation.
const CONTROL_PROTOCOL='chief.background-control.v1',CONTROL_BOOT=crypto.randomUUID();
let controlTimer=null,controlRunning=false,controlStopped=false,controlFailures=0;
async function controlHTTP(path,body){
 const controller=new AbortController(),deadline=setTimeout(()=>controller.abort(),2000);
 try{
  const response=await fetch(BASE+path,{method:body?'POST':'GET',signal:controller.signal,credentials:'omit',cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Chief-Key':KEY,'X-Chief-Extension':chrome.runtime.id,'X-Chief-Control':CONTROL_PROTOCOL,'X-Chief-Profile':PROFILE_SHA256,'X-Chief-Source':SOURCE_SHA256,'X-Chief-Boot':CONTROL_BOOT},...(body?{body:JSON.stringify(body)}:{})});
  if(!response.ok)throw Error('Control unavailable');return await boundedJSON(response);
 }finally{clearTimeout(deadline);}
}
const exactChiefTab=tab=>{try{const u=new URL(tab.url);return u.origin==='https://chatgpt.com'&&u.pathname+u.search+u.hash===PAGE_PATH;}catch(_){return false;}};
async function controlProbe(tab,id){
 let timer;try{
  const reply=await Promise.race([chrome.tabs.sendMessage(tab.id,{type:'chief-recovery-probe',request_id:id}),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('Probe unavailable')),2000)})]);
  return reply?.schema==='chief.recovery-probe.v1'&&reply.safe_idle===true&&reply.room===ROOM&&reply.source_sha256===SOURCE_SHA256;
 }catch(_){return false;}finally{clearTimeout(timer);}
}
async function executeControl(command,tabs){
 if(!command||command.schema!=='chief.control-command.v1'||!['reconnect','reload_extension'].includes(command.action)||typeof command.request_id!=='string'||command.phase!=='claimed'||Date.now()>command.expires_at_ms)return;
 let effectPossible=false;
 try{
  const exact=tabs.filter(exactChiefTab);
  if(tabs.length!==exact.length||exact.length>1){await controlHTTP('/control/result',{request_id:command.request_id,outcome:'blocked'});return;}
  if(exact.length&&!(await controlProbe(exact[0],command.request_id))){await controlHTTP('/control/result',{request_id:command.request_id,outcome:'blocked'});return;}
  if(command.action==='reconnect'){
   if(!exact.length){effectPossible=true;await chrome.tabs.create({url:'https://chatgpt.com'+PAGE_PATH,active:false});}
   await controlHTTP('/control/result',{request_id:command.request_id,outcome:exact.length?'reconnect_probed':'created_inactive'});return;
  }
  // Fence remains CLAIMED until a different worker boot with current source ACKs it.
  await controlHTTP('/control/result',{request_id:command.request_id,outcome:'reload_requested'});
  effectPossible=true;chrome.runtime.reload();
 }catch(_){
  try{await controlHTTP('/control/result',{request_id:command.request_id,outcome:effectPossible?'uncertain':'blocked'});}catch(_){}
 }
}
// Connection repair has no native action capability and never reloads the page.
async function connectHTTP(path,body){return controlHTTP('/connect/'+path,body);}
async function connectResult(command,outcome){return connectHTTP('result',{request_id:command.request_id,outcome});}
async function documentProbe(tab,documentId){
 const values=await chrome.scripting.executeScript({target:documentId?{tabId:tab.id,documentIds:[documentId]}:{tabId:tab.id,frameIds:[0]},world:'ISOLATED',func:()=>{
  const controls=globalThis.__chiefPublicControls,install=globalThis.__chiefObserverInstall;
  const fact=controls?.probe(document)||{qualified:false,reason:'controls_unavailable'};
  return {...fact,install:install?{version:install.version,...install.status()}:null};
 }});
 if(values.length!==1||values[0].frameId!==0||typeof values[0].documentId!=='string')throw Error('Document identity unavailable');
 return {documentId:values[0].documentId,value:values[0].result};
}
async function executeConnect(command,tabs){
 if(command?.schema!=='chief.connect-command.v1'||typeof command.request_id!=='string'||Date.now()>command.expires_at_ms)return;
 const exact=tabs.filter(exactChiefTab);
 if(tabs.length!==exact.length||exact.length>1){await connectResult(command,'target_ambiguous');return;}
 if(!exact.length){
  if(command.allow_create!==true)return;
  const claim=await connectHTTP('claim-create',{request_id:command.request_id});
  if(claim.allowed!==true)return;
  try{await chrome.tabs.create({url:'https://chatgpt.com'+PAGE_PATH,active:false});await connectResult(command,'created_inactive');}
  catch(_){await connectResult(command,'attach_unavailable');}return;
 }
 const tab=exact[0];
 try{
  // This packaged helper only resolves public DOM; it never observes text or acts.
  const loaded=await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[0]},world:'ISOLATED',files:['native-controls.js']});
  if(loaded.length!==1||loaded[0].frameId!==0||typeof loaded[0].documentId!=='string')throw Error('Document unavailable');
  const checked=await documentProbe(tab,loaded[0].documentId),fact=checked.value;
  if(!fact?.qualified){
   // An inactive tab may still be hydrating. Observe until this generation expires.
   if(tab.status==='loading'||fact?.reason==='room_identity_unavailable'||fact?.reason==='profile_identity_unavailable'||fact?.reason==='profile_controls_unavailable')return;
   await connectResult(command,'target_unqualified');return;
  }
  let health=null;
  try{health=await chrome.tabs.sendMessage(tab.id,{type:'chief-observer-health'},{documentId:checked.documentId});}catch(_){}
  if(health?.schema==='chief.observer-health.v1'&&health.version==='chief.observer-install.20261017.1'&&health.live===true&&health.source_sha256===SOURCE_SHA256&&health.room===ROOM&&health.qualified===true){
   // Content scripts auto-attach on a newly opened page. A live observer is
   // not proof of continuity with the held call's previous observer.
   let previousAbsent=command.previous_observer_id===null||command.previous_observer_id===String(tab.id);
   if(!previousAbsent){try{await chrome.tabs.get(Number(command.previous_observer_id));}catch(_){previousAbsent=true;}}
   if(!previousAbsent){await connectResult(command,'target_ambiguous');return;}
   const bound=await connectHTTP('bind-observer',{request_id:command.request_id,tab_id:String(tab.id),document_id:checked.documentId,previous_observer_id:command.previous_observer_id,previous_absent:previousAbsent});
   if(bound.allowed!==true)return;
   await chrome.tabs.sendMessage(tab.id,{type:'chief-native-facts-poll'},{documentId:checked.documentId});
   await connectResult(command,'observer_probed');return;
  }
  if(fact.active||fact.controls_present){await connectResult(command,'observer_owned');return;}
  if(fact.install?.owned===true)return; // A live owner/bounded observation must finish; no forced disposal.
  if(fact.draft_present){await connectResult(command,'target_unqualified');return;}
  // Same generation must still own server admission before an observer is replaced.
  const current=await connectHTTP('poll');
  if(current.connect?.request_id!==command.request_id)return;
  const armed=await chrome.scripting.executeScript({target:{tabId:tab.id,documentIds:[checked.documentId]},world:'ISOLATED',func:expires=>{
   const fact=globalThis.__chiefPublicControls?.probe(document),prior=globalThis.__chiefObserverInstall;
   if(!fact?.qualified||fact.active||fact.controls_present||fact.draft_present||prior?.status?.().owned)return false;
   globalThis.__chiefAttachPermit={expires_at_ms:expires,replace:true};return true;
  },args:[Math.min(command.expires_at_ms,Date.now()+2000)]});
  if(armed.length!==1||armed[0].result!==true){await connectResult(command,'document_changed');return;}
  let previousAbsent=command.previous_observer_id===null||command.previous_observer_id===String(tab.id);
  if(!previousAbsent){try{await chrome.tabs.get(Number(command.previous_observer_id));}catch(_){previousAbsent=true;}}
  if(!previousAbsent){await connectResult(command,'target_ambiguous');return;}
  const bound=await connectHTTP('bind-observer',{request_id:command.request_id,tab_id:String(tab.id),document_id:checked.documentId,previous_observer_id:command.previous_observer_id,previous_absent:previousAbsent});
  if(bound.allowed!==true)return;
  // Entry itself repeats actual DOM safety checks synchronously before dispose/install.
  await chrome.scripting.executeScript({target:{tabId:tab.id,documentIds:[checked.documentId]},world:'ISOLATED',files:['observer-only.js']});
  await connectResult(command,'observer_attached');
 }catch(_){await connectResult(command,'attach_unavailable');}
}
const CONNECT_ALARM='chief-connect-heartbeat-v1';
function installConnectAlarm(){chrome.alarms.create(CONNECT_ALARM,{periodInMinutes:1});}
chrome.alarms.onAlarm.addListener(alarm=>{if(alarm.name===CONNECT_ALARM)restartControl();});
chrome.runtime.onStartup?.addListener(installConnectAlarm);
chrome.runtime.onInstalled?.addListener(installConnectAlarm);
installConnectAlarm();

async function pollControl(){
 if(controlRunning||controlStopped)return;controlRunning=true;
 try{
  // This real extension API query both discovers fixed-target candidates and resets
  // the supported Chrome110+ idle timer. Stopped/disabled workers cannot self-heal.
  const tabs=await chrome.tabs.query({url:'https://chatgpt.com/dots/*'});
  const exact=tabs.filter(exactChiefTab);
  if(exact.length===1&&tabs.length===1){
   let timer;try{await Promise.race([chrome.tabs.sendMessage(exact[0].id,{type:'chief-native-facts-poll'}),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('Native facts unavailable')),1500)})]);}catch(_){}finally{clearTimeout(timer);}
  }
  const connect=await connectHTTP('poll');
  if(connect.connect)await executeConnect(connect.connect,tabs);
  const value=await controlHTTP('/control/poll');controlFailures=0;
  if(value.command)await executeControl(value.command,tabs);
 }catch(_){controlFailures=Math.min(controlFailures+1,2);}
 finally{controlRunning=false;if(!controlStopped)controlTimer=setTimeout(()=>{controlTimer=null;void pollControl();},Math.min(10000,1000*Math.pow(2,controlFailures)));}
}
function restartControl(){if(!controlRunning&&!controlTimer&&!controlStopped)void pollControl();}
chrome.runtime.onStartup?.addListener(restartControl);
chrome.runtime.onInstalled?.addListener(restartControl);
chrome.tabs.onCreated?.addListener(restartControl);
chrome.tabs.onRemoved?.addListener(restartControl);
chrome.tabs.onUpdated?.addListener(restartControl);
restartControl();
