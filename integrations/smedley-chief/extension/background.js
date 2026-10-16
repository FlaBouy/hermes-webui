// Render privately at reviewed activation using the EXISTING pairing key, never a new identity.
const KEY="__CHIEF_PRIVATE_PAIRING_KEY__",BASE='http://127.0.0.1:5017',ROOM='212320ea54408196a7cdc61cb03f148a';
const SOURCE_SHA256='f4e6d3c416143c6c990baca2e2e6958f44a83d75f5d7bca97802570253296336',PROFILE_SHA256='8d2f3db7b78917dfa579396265d931aece30d695413e5787c387f1c0d6cfafac',PAGE_PATH='/dots/home';
const PROTOCOL='chief.single-flight-public.v5';
async function boundedJSON(response){
 const reader=response.body.getReader();let size=0;const chunks=[];
 for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>262144){await reader.cancel();throw Error('response bound');}chunks.push(value);}
 const bytes=new Uint8Array(size);let offset=0;for(const value of chunks){bytes.set(value,offset);offset+=value.length;}return JSON.parse(new TextDecoder().decode(bytes));
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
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
