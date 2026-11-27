import {validateReleaseConfig} from './native-contract.js';
(()=>{'use strict';
const config=validateReleaseConfig(window.BIGGY_NATIVE_CONFIG);if(!config?.enabled||location.origin!==config.hostOrigin)return;
const origin=config.nativeOrigin,revision=config.sourceRevision,key='biggy.native.review.view.v1';let frame,panel,ready=false,seq=0,epoch=0,readyTimer=0,poll=0,pendingView,closing=false,latestId=null;const outstanding=new Map(),captures=new Map();
let receiver=null, browserCommand=null, leaseTimer=0, closedPage=false, nativePrompt=null;
// Rick 2026-11-23: VoiceModule (pedal, watch, Biggy Voice) asks OLYMPUS for one camera by the owner's words.
// Opens OLYMPUS when it is closed, waits for it to be ready, sends the camera command, returns the camera it chose.
const localJobs=new Map();
window.__biggyOlympusCamera=async(query,budgetMs=27000)=>{
 const words=String(query||'').trim().slice(0,200);if(!words)return{ok:false,detail:'no camera was named'};
 if(browserCommand)return{ok:false,detail:'OLYMPUS is busy with another command'};
 const until=performance.now()+Math.max(3000,Math.min(48000,budgetMs));
 if(!panel)open();
 while(!(ready&&frame)&&performance.now()<until)await new Promise(r=>setTimeout(r,200));
 if(!(ready&&frame))return{ok:false,detail:'OLYMPUS did not finish opening'};
 // The map accepts at most 22 s per command (embed.js); opening OLYMPUS above is outside that budget.
 const ttl_ms=Math.min(21500,Math.floor(until-performance.now()));if(ttl_ms<1000)return{ok:false,detail:'OLYMPUS ran out of time'};
 const id=`biggy-${epoch}-${++seq}`;   // the map accepts only biggy-<epoch>-<seq>, increasing
 return new Promise(resolve=>{const timer=setTimeout(()=>{localJobs.delete(id);resolve({ok:false,detail:'OLYMPUS did not confirm in time'});},ttl_ms+500);
  localJobs.set(id,{timer,resolve});frame.contentWindow.postMessage({type:'gev:olympus-command',id,command:{action:'camera',query:words},ttl_ms},origin);});
};
// Rick 2026-11-27: VoiceModule drives OLYMPUS's own controls (panels, layers, display, CCTV, Street Level, Context,
// visual presets, top rail). Opens OLYMPUS when closed; OLYMPUS runs its own action and answers with a short receipt.
window.__biggyOlympusControl=async(spec,budgetMs=27000)=>{
 const name=String(spec?.name||''),args=spec?.args;
 if(!/^[a-z_]{1,40}$/.test(name)||!args||typeof args!=='object'||Array.isArray(args))return{ok:false,detail:'no OLYMPUS control was named'};
 if(browserCommand)return{ok:false,detail:'OLYMPUS is busy with another command'};
 const until=performance.now()+Math.max(3000,Math.min(48000,budgetMs));
 if(!panel)open();
 while(!(ready&&frame)&&performance.now()<until)await new Promise(r=>setTimeout(r,200));
 if(!(ready&&frame))return{ok:false,detail:'OLYMPUS did not finish opening'};
 const ttl_ms=Math.min(21500,Math.floor(until-performance.now()));if(ttl_ms<1000)return{ok:false,detail:'OLYMPUS ran out of time'};
 const id=`biggy-${epoch}-${++seq}`;
 return new Promise(resolve=>{const timer=setTimeout(()=>{localJobs.delete(id);resolve({ok:false,detail:'OLYMPUS did not confirm in time'});},ttl_ms+500);
  localJobs.set(id,{timer,resolve,kind:'control'});frame.contentWindow.postMessage({type:'gev:olympus-command',id,command:{action:'control',name,args},ttl_ms},origin);});
};
const usedPromptEvents=new WeakSet();
let knowledgePreparation=null,openedWithoutSession=false,knowledgeLayoutObserver=null;
function layoutKnowledge(){
 if(!panel)return;
 const box=document.getElementById('composerBox')||document.getElementById('msg');
 const rect=box?.getBoundingClientRect();
 const bottom=rect&&rect.height>0?Math.max(8,Math.min(window.innerHeight-170,window.innerHeight-rect.top+8)):148;
 panel.style.bottom=bottom+'px';
 document.body.style.setProperty('--biggy-olympus-dialog-bottom',(bottom+8)+'px');
 document.body.style.setProperty('--biggy-olympus-dialog-top',Math.max(82,(panel.firstElementChild?.getBoundingClientRect().bottom||104)+8)+'px');
}
function beginKnowledgePreparation(){
 if((typeof S!=='undefined'&&S.session?.session_id)||!openedWithoutSession||!panel||!frame||receiver||browserCommand||nativePrompt||closing||pendingView||outstanding.size||knowledgePreparation||document.hidden)return null;
 const token={};knowledgePreparation={token,panel,frame,epoch,at:performance.now(),sid:''};
 // Retire blank-page captures; no view/command identity is transferred.
 for(const c of captures.values()){clearTimeout(c.timer);c.resolve(false);}captures.clear();
 return token;
}
function bindKnowledgePreparation(token,sid){
 const k=knowledgePreparation;
 if(!k||k.token!==token||(typeof S!=='undefined'&&S.session?.session_id)||!openedWithoutSession||panel!==k.panel||frame!==k.frame||epoch!==k.epoch||receiver||browserCommand||nativePrompt||closing||pendingView||outstanding.size||document.hidden||performance.now()-k.at>30000||typeof sid!=='string'||!sid)return false;
 k.sid=sid;return true;
}
function endKnowledgePreparation(token){if(knowledgePreparation?.token===token)knowledgePreparation=null;}
const knowledgeStyle=document.createElement('style');knowledgeStyle.id='biggy-olympus-knowledge-layout';knowledgeStyle.textContent='body.biggy-olympus-knowledge-active #biggyLiveDialog.is-workspace-discussion{position:fixed;z-index:200001;top:var(--biggy-olympus-dialog-top,112px);bottom:var(--biggy-olympus-dialog-bottom,156px)}'+/* Rick 2026-11-27: while OLYMPUS is open, its own Chat holds the lower-left corner in place of Biggy's dialog. */'body.biggy-olympus-knowledge-active #biggyLiveDialog,body.biggy-olympus-knowledge-active #biggyDialoguePane{display:none!important}';document.head.append(knowledgeStyle);
window.addEventListener('resize',layoutKnowledge);

const status=()=>document.getElementById('biggyNativeStatus');
function valid(r){return r?.version===1&&r.revision===revision&&typeof r.params==='string'&&r.params.length<=12000&&Number.isFinite(r.capturedAt)&&r.capturedAt<=Date.now()+60000;}
function persist(r){if(valid(r))try{localStorage.setItem(key,JSON.stringify(r));window.__biggySavedView=r;return true;}catch{if(status())status().textContent='View capture succeeded; browser storage unavailable';}return false;}
function capture(){if(!ready||!frame)return Promise.resolve(false);const id=`capture-${epoch}-${++seq}`;return new Promise(resolve=>{const timer=setTimeout(()=>{captures.delete(id);resolve(false);},1200);captures.set(id,{timer,resolve});frame.contentWindow.postMessage({type:'gev:snapshot-request',id},origin);});}
function dispose(){knowledgePreparation=null;openedWithoutSession=false;knowledgeLayoutObserver?.disconnect();knowledgeLayoutObserver=null;document.body.classList.remove('biggy-olympus-knowledge-active');document.body.style.removeProperty('--biggy-olympus-dialog-bottom');document.body.style.removeProperty('--biggy-olympus-dialog-top');finishCommand(false);epoch++;clearTimeout(readyTimer);clearInterval(poll);for(const t of outstanding.values())clearTimeout(t.timer);outstanding.clear();for(const c of captures.values()){clearTimeout(c.timer);c.resolve(false);}captures.clear();frame?.remove();panel?.remove();frame=panel=null;ready=false;closing=false;pendingView=null;latestId=null;document.getElementById('biggyNativeEntry')?.setAttribute('aria-expanded','false');}
async function close(allowed=()=>true){if(closing)return;closing=true;const closedEpoch=epoch;if(status())status().textContent='Saving view…';const saved=await capture();if(epoch!==closedEpoch)return false;if(typeof allowed==='function'&&!allowed()){closing=false;if(status())status().textContent='Native controls ready';return false;}window.__biggyCloseCapture=saved;dispose();const b=document.getElementById('biggyNativeEntry');if(b)b.title=saved?'Saved native view':'Capture unavailable; last saved view retained';return !panel;}
function open(view){dispose();openedWithoutSession=!(typeof S!=='undefined'&&S.session?.session_id);pendingView=view;panel=document.createElement('section');panel.id='biggyNativePanel';panel.style.cssText='position:fixed;inset:76px 8px 8px;z-index:200000;background:#080e17;border:1px solid #5c8391;display:flex;flex-direction:column';
const bar=document.createElement('div');bar.style.cssText='display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:6px 8px;background:#111b25;color:#d6e8ee;font:12px sans-serif';const label=document.createElement('b');label.textContent='OLYMPUS';const info=document.createElement('span');info.id='biggyNativeStatus';info.textContent='Loading native controls…';info.style.cssText='flex:1;min-width:100px;overflow-wrap:anywhere';const exit=document.createElement('button');exit.id='biggyNativeClose';exit.type='button';exit.className='biggy-fleet-machine';exit.setAttribute('aria-label','Close OLYMPUS map');exit.textContent='Close map';exit.onclick=close;bar.append(label,info,exit);frame=document.createElement('iframe');frame.title='OLYMPUS full native map controls';frame.style.cssText='flex:1;width:100%;border:0;min-height:0';frame.allow='fullscreen';frame.src=origin+config.mountPath+'?embed=1&controls=full';panel.append(bar,frame);document.body.append(panel);document.body.classList.add('biggy-olympus-knowledge-active');layoutKnowledge();if(typeof ResizeObserver==='function'){knowledgeLayoutObserver=new ResizeObserver(layoutKnowledge);const box=document.getElementById('composerBox')||document.getElementById('msg');if(box)knowledgeLayoutObserver.observe(box);}document.getElementById('biggyNativeEntry')?.setAttribute('aria-expanded','true');const opened=epoch;readyTimer=setTimeout(()=>{if(epoch===opened&&!ready)info.textContent='Native startup timed out — close and retry';},45000);}
function send(payload,restore=false){if(!ready||!frame)return null;for(const c of captures.values()){clearTimeout(c.timer);c.resolve(false);}captures.clear();const id=`biggy-${epoch}-${++seq}`;status().textContent=restore?'Restoring saved view…':'Applying view…';latestId=id;outstanding.set(id,{restore,timer:setTimeout(()=>{if(outstanding.delete(id)&&id===latestId&&status())status().textContent='View request timed out';},30000)});frame.contentWindow.postMessage({type:'gev:view',id,...payload},origin);return id;}
function handoff(view){pendingView=null;if(!ready){pendingView=view;return null;}return send({view});}
window.addEventListener('message',e=>{if(e.origin!==origin||e.source!==frame?.contentWindow)return;const d=e.data;if(d?.type==='gev:snapshot'&&captures.has(d.id)){const c=captures.get(d.id);captures.delete(d.id);clearTimeout(c.timer);if(d.ok&&valid(d.record)){c.resolve(persist(d.record));}else c.resolve(false);return;}
if(d?.type==='gev:olympus-result'&&localJobs.has(d.id)&&localJobs.get(d.id).kind==='control'){const j=localJobs.get(d.id);localJobs.delete(d.id);clearTimeout(j.timer);const c=d.control&&typeof d.control==='object'?d.control:{ok:false,error:'OLYMPUS did not run that'};j.resolve({ok:d.ok===true&&c.ok===true,detail:JSON.stringify(c).slice(0,1500)});return;}
if(d?.type==='gev:olympus-result'&&localJobs.has(d.id)){const j=localJobs.get(d.id);localJobs.delete(d.id);clearTimeout(j.timer);j.resolve({ok:d.ok===true,detail:d.ok===true?String(d.camera||'').slice(0,160):'OLYMPUS found no camera matching that'});return;}
if(d?.type==='gev:olympus-result'&&browserCommand?.frameId===d.id){
  finishCommand(d.ok===true,d.view);return;
}
if(d?.type==='gev:ready'&&!ready){clearInterval(poll);clearTimeout(readyTimer);ready=true;status().textContent='Native controls ready';void dispatchCommand();if(pendingView){const v=pendingView;pendingView=null;handoff(v);}poll=setInterval(()=>{if(!closing&&!knowledgePreparation&&!document.hidden&&outstanding.size===0&&captures.size===0)capture();},1000);}
if(d?.type==='gev:view-applied'&&outstanding.has(d.id)){const item=outstanding.get(d.id);clearTimeout(item.timer);outstanding.delete(d.id);if(d.id!==latestId)return;window.__biggyLastReply=d;status().textContent=d.warning|| (d.ok?(item.restore?'Saved view restored':'View applied'):(d.error||'View/target unavailable; camera fallback shown'));if(d.ok)capture();}});
// Fresh openings use native Home; retained captures never restore automatically.
window.addEventListener('biggy:session-adopted',e=>{
 const k=knowledgePreparation;
 const retainBlank=k&&!!k.sid&&e.detail?.fresh===true&&e.detail?.sessionId===k.sid&&activeSession()===k.sid
  &&typeof S!=='undefined'&&S.session?.read_only===false&&!S.session?.readonly&&!S.session?.is_read_only&&Array.isArray(S.session?.messages)&&S.session.messages.length===0
  &&openedWithoutSession&&panel===k.panel&&frame===k.frame&&epoch===k.epoch&&!receiver&&!browserCommand&&!nativePrompt
  &&!closing&&!pendingView&&outstanding.size===0&&!document.hidden&&performance.now()-k.at<=30000;
 resetReceiver();
 if(retainBlank){knowledgePreparation=null;openedWithoutSession=false;layoutKnowledge();return;}
 dispose();if(e.detail?.fresh)window.__biggyPresentCleanHomeAtBoot?.({lockHistoricalHydration:false,preserveCompletionTranscript:false});
});
const activeSession=()=>typeof S!=='undefined'&&S.session?.profile==='biggy' ? S.session.session_id : '';
function receiverPost(owner,verb,fields={},keepalive=false){
  return fetch('/api/biggy/olympus/browser',{method:'POST',credentials:'same-origin',cache:'no-store',keepalive,
    headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.__HERMES_CONFIG__?.csrfToken||''},
    body:JSON.stringify({session_id:owner.sid,generation:owner.generation,client_id:owner.clientId,verb,...fields}),
    signal:keepalive?undefined:AbortSignal.timeout(2800),
  }).then(response=>response.ok ? response.json() : null);
}
function isCurrent(owner){
  return owner===receiver && owner.sid===activeSession() && !document.hidden && !closedPage;
}
function finishCommand(ok,view){
  const job=browserCommand;
  if(!job)return;
  browserCommand=null;
  clearTimeout(job.timer);
  if(!ok&&job.frameId&&job.frameEpoch===epoch&&frame)frame.contentWindow.postMessage({type:'gev:olympus-cancel',id:job.frameId},origin);
  if(!isCurrent(job.owner))return;
  const e=job.command.evidence;
  if(status()){
    if(!ok)status().textContent='OLYMPUS command unavailable';
    else if(job.command.action==='display_route'&&e){
      status().textContent=`Mapbox · ${(e.distance_m/1609.344).toFixed(1)} mi · ${Math.round(e.duration_min)} min`;
    }else if(job.command.action==='clear_route')status().textContent='Route cleared';
  }
  void receiverPost(job.owner,'ack',{command_id:job.id,ok,...(ok&&view?{view}:{})}).catch(()=>{});

}
async function dispatchCommand(){
  const job=browserCommand;
  if(!job||!isCurrent(job.owner)||job.frameId)return;
  const action=job.command.action;
  if(!job.permitted){
    if(job.starting)return;
    job.starting=true;
    const before=performance.now();
    const permit=await receiverPost(job.owner,'confirm',{command_id:job.id}).catch(()=>null);
    if(browserCommand!==job||!isCurrent(job.owner))return;
    job.expires=Math.min(job.expires,before+(permit?.ttl_ms||0));
    if(!permit?.ok||job.expires<=performance.now()){finishCommand(false);return;}
    job.permitted=true;
    if(action==='home'||(!panel&&['open','display_route','location','camera'].includes(action))){
      // The normal open path disposes any old command or view; retain only
      // this exact browser job for the replacement iframe's ready reply.
      browserCommand=null;open();browserCommand=job;
    }
  }
  if(action==='close'){
    if(!panel){finishCommand(true);return;}
    if(job.closing)return;
    job.closing=true;
    browserCommand=null;
    void close(()=>isCurrent(job.owner)&&performance.now()<job.expires).then(ok=>{
      clearTimeout(job.timer);
      if(isCurrent(job.owner))void receiverPost(job.owner,'ack',{command_id:job.id,ok:ok===true}).catch(()=>{});
    });
    return;
  }
  if(!panel){finishCommand(false);return;}
  if(!ready||!frame)return;
  if(action==='open'||action==='home'){finishCommand(true);return;}
  job.frameId=`biggy-${epoch}-${++seq}`;job.frameEpoch=epoch;
  const ttl_ms=Math.floor(job.expires-performance.now());
  if(ttl_ms<=0){finishCommand(false);return;}
  frame.contentWindow.postMessage({type:'gev:olympus-command',id:job.frameId,command:job.command,ttl_ms},origin);
}
function receiveCommand(owner,data){
  if(browserCommand||!isCurrent(owner)||!data?.command||!Number.isFinite(data.ttl_ms)||data.ttl_ms<=0)return;
  const job={owner,id:data.command_id,command:data.command,expires:performance.now()+data.ttl_ms};
  browserCommand=job;
  job.timer=setTimeout(()=>{if(browserCommand===job)finishCommand(false);},data.ttl_ms);
  void dispatchCommand();
}
function resetReceiver(){
  const previous=receiver;
  receiver=null;
  finishCommand(false);
  if(previous)void receiverPost(previous,'revoke',{},true).catch(()=>{});
}
async function pollReceiver(){
  try{
    const sid=activeSession();
    if(closedPage||document.hidden||!sid){if(receiver)resetReceiver();return;}
    const clientId=window.__biggyOlympusPttClient?.()||'';
    if(!receiver||receiver.sid!==sid||receiver.clientId!==clientId){
      resetReceiver();
      receiver={sid,generation:crypto.randomUUID(),clientId};
    }
    const owner=receiver;
    const result=await receiverPost(owner,'poll');
    if(isCurrent(owner)&&result?.active&&result.command_id)receiveCommand(owner,result);
    else if(isCurrent(owner)&&browserCommand&&result?.pending_id!==browserCommand.id)finishCommand(false);
  }catch{/* Lease expiry drops the pending result. No retry of a claimed command. */}
  finally{if(!closedPage)leaseTimer=setTimeout(pollReceiver,850);}
}
window.addEventListener('biggy:clean-home',()=>{resetReceiver();dispose();});
window.addEventListener('biggy:cancel-olympus',resetReceiver);
document.addEventListener('visibilitychange',()=>{if(document.hidden)resetReceiver();});
window.addEventListener('pagehide',()=>{closedPage=true;clearTimeout(leaseTimer);resetReceiver();});
window.addEventListener('pageshow',event=>{if(event.persisted&&closedPage){closedPage=false;void pollReceiver();}});
void pollReceiver();
window.__biggyOlympusRequestGeneration=()=>receiver&&isCurrent(receiver)?receiver.generation:'';
async function revealTravel(stillCurrent){
  if(!panel)return true;
  if(browserCommand||closing||!stillCurrent())return false;
  const closed=await close(stillCurrent);
  if(closed)resetReceiver();
  return closed===true;
}
async function submitChat(caller,event,text){
  const owner=receiver, source=frame, opened=epoch;
  if(!source||nativePrompt||caller!==source.contentWindow||typeof sendOlympusChat!=='function'
    ||event?.isTrusted!==true||typeof text!=='string'||!text||text.length>4000||text.startsWith('/'))return 'not_sent';
  const doc=source.contentDocument;
  const current=()=>{
    if(!owner||!isCurrent(owner)||!ready||closing||frame!==source||epoch!==opened
      ||!doc||source.contentDocument!==doc||doc.defaultView!==caller||doc.hidden)return false;
    const chat=doc.getElementById('gev-chat-panel');
    if(!chat||chat.hidden||chat.dataset.minimized==='true')return false;
    try{return caller.location.href.split('#',1)[0]===source.src;}catch{return false;}
  };
  try{
    const target=event.target;
    if(!current()||target?.ownerDocument!==doc||!caller.navigator.userActivation?.isActive
      ||doc.getElementById('gev-chat-input')?.value.trim()!==text||usedPromptEvents.has(event))return 'not_sent';
    const sendClick=event instanceof caller.MouseEvent&&event.type==='click'&&target.closest?.('#gev-chat-send');
    const sendKey=event instanceof caller.KeyboardEvent&&event.type==='keydown'&&target.id==='gev-chat-input'
      &&event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&!event.repeat;
    if(!sendClick&&!sendKey)return 'not_sent';
  }catch{return 'not_sent';}
  usedPromptEvents.add(event);
  const job={state:'not_sent'};
  nativePrompt=job;
  try{
    await sendOlympusChat({text,current,dispatched:()=>{job.state='unconfirmed';},accepted:()=>{job.state='sent';}});
  }catch{/* Once dispatched, keep the outcome uncertain. Never retry here. */}
  finally{if(nativePrompt===job)nativePrompt=null;}
  return job.state;
}
window.biggyNativeInstrument={open,close,handoff,capture,revealTravel,submitChat,beginKnowledgePreparation,bindKnowledgePreparation,endKnowledgePreparation,
  inspect:()=>Object.freeze({panel,frame,ready,epoch,busy:closing||!!browserCommand})};
function install(){if(document.getElementById('biggyNativeEntry'))return;const anchor=document.getElementById('biggyCockpitRag')||document.querySelector('.biggy-top-rail-group');if(!anchor)return;const btn=document.createElement('button');btn.id='biggyNativeEntry';btn.className='biggy-fleet-machine';btn.textContent='OLYMPUS';btn.setAttribute('aria-expanded','false');btn.onclick=()=>{resetReceiver();return panel?close():open();};anchor.after(btn);}
document.addEventListener('DOMContentLoaded',install);const observer=new MutationObserver(()=>{install();if(document.getElementById('biggyNativeEntry'))observer.disconnect();});observer.observe(document.documentElement,{childList:true,subtree:true});install();})();
