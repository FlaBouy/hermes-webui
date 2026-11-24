/* Optional Biggy extension. Existing cockpit controls retain their own handlers. */
(() => {
 'use strict';
 import('/static/sentinel-glass-viewer.js?v=20261110-owner-nav-1').catch(()=>{});
 import('/static/sentinel-camera-viewer.js?v=20261123.sol16.1').catch(()=>{});
 if(window.__sentinelHost)return;window.__sentinelHost=true;
 let button,panel,frame,healthTimer=0;
 const HEALTH_PATH='/sentinel/health';

 function setAvailability(available,observedAt=Date.now()){
  if(!button)return;
  let previous;try{previous=JSON.parse(button.dataset.railEvidence||'null');}catch(_){previous=null;}
  if(previous&&Number.isFinite(previous.checkedAt)&&observedAt<previous.checkedAt)return;
  button.dataset.railEvidence=JSON.stringify({available:!!available,checkedAt:observedAt,reason:available?'Existing Sentinel service and release responded; the Sentinel exploration window is available. External imagery/provider freshness is separate.':'Existing Sentinel health request failed.'});
  button.classList.toggle('is-online',!!available);
  button.classList.toggle('is-offline',!available);
  // Availability must never set selection chrome (ok / border / text).
  button.classList.remove('ok','down','muted','active','biggy-cockpit-action');
 }

 async function refreshAvailability(){
  if(!button||document.hidden)return;
  const observedAt=Date.now();
  try{
   const response=await fetch(HEALTH_PATH,{credentials:'same-origin',cache:'no-store'});
   const payload=response.ok?await response.json():null;
   const available=response.ok&&payload&&typeof payload==='object'&&((payload.service==='sentinel-exploration'&&typeof payload.release==='string'&&payload.release.trim())||payload.ok===true||payload.api_alive===true||/^(ok|healthy|ready|online)$/i.test(String(payload.status||'')))&&payload.ok!==false&&payload.api_alive!==false&&!/^(down|error|offline)$/i.test(String(payload.status||''));
   setAvailability(!!available,observedAt);
  }catch(_err){
   setAvailability(false,observedAt);
  }
 }

 function close(restore=true,editorReleased=false){
  if(panel&&!editorReleased&&document.body.classList.contains('argus-property-editing')){frame?.contentWindow?.postMessage({type:'argus-sentinel:request-close'},location.origin);return;}
  document.body.classList.remove('argus-sentinel-active','argus-property-editing');
  if(!panel)return;
  frame?.contentWindow?.postMessage({type:'argus-sentinel:dispose'},location.origin);
  panel.remove();panel=null;frame=null;
  button?.setAttribute('aria-expanded','false');
  if(restore)button?.focus();
 }

 function position(){
  if(!panel)return;
  const rail=document.querySelector('.biggy-top-rail-group');
  panel.style.top=`${Math.max(76,(rail?.getBoundingClientRect().bottom||64)+12)}px`;
 }

 function open(){
  if(panel){close();return;}
  panel=document.createElement('section');
  panel.id='argusSentinelPanel';
  panel.setAttribute('aria-label','SENTINEL workspace');
  const bar=document.createElement('div');bar.className='sentinel-host-bar';
  const title=document.createElement('b');title.textContent='SENTINEL';
  const exit=document.createElement('button');exit.type='button';exit.textContent='Close SENTINEL';exit.onclick=()=>close();
  bar.append(title,exit);
  frame=document.createElement('iframe');frame.title='SENTINEL geospatial workspace';frame.src='/sentinel/?embedded=1';
  panel.append(bar,frame);document.body.append(panel);
  document.body.classList.add('argus-sentinel-active');
  button.setAttribute('aria-expanded','true');
  position();exit.focus();
 }

 function install(){
  const rag=document.getElementById('biggyCockpitRag');
  if(!rag||document.getElementById('biggyCockpitSentinel'))return;
  button=document.createElement('button');
  button.id='biggyCockpitSentinel';
  button.type='button';
  button.className='biggy-fleet-machine is-offline';
  button.innerHTML='<span class="biggy-fleet-state" aria-hidden="true"></span><span>SENTINEL</span>';
  button.setAttribute('aria-expanded','false');
  button.setAttribute('aria-controls','argusSentinelPanel');
  button.onclick=open;
  rag.after(button);
  refreshAvailability().catch(()=>{});
  if(healthTimer)window.clearInterval(healthTimer);
  healthTimer=window.setInterval(()=>{refreshAvailability().catch(()=>{});},15000);
 }

 // WORKSPACE rail control: delegates to the PA Planner "Open Workspace" entry so the
 // host keeps sole ownership of the embedded Workspace URL, session and single instance.
 let workspaceButton,workspaceWasOpen=false,workspaceFromRail=false;
 function workspaceOpen(){
  const surface=document.getElementById('biggyPlannerWorkspace');
  return !!surface&&surface.getAttribute('data-surface-kind')!=='whiteboard';
 }
 function syncWorkspace(){
  if(!workspaceButton)return;
  const open=workspaceOpen();
  workspaceButton.setAttribute('aria-expanded',String(open));
  workspaceButton.disabled=!document.getElementById('biggyPlannerOpenWorkspace');
  if(workspaceWasOpen&&!open&&workspaceFromRail){
   workspaceFromRail=false;
   if(!document.activeElement||document.activeElement===document.body)workspaceButton.focus();
  }
  workspaceButton.dataset.railLocalReady=String(!!document.getElementById('biggyPlannerOpenWorkspace'));
  workspaceWasOpen=open;
 }
 function openWorkspace(event){
  event.preventDefault();
  const entry=document.getElementById('biggyPlannerOpenWorkspace');
  if(!entry)return;
  entry.click();
  workspaceFromRail=workspaceOpen();
  if(!workspaceFromRail)workspaceButton.focus();
  syncWorkspace();
 }
 function installWorkspace(){
  const sentinel=document.getElementById('biggyCockpitSentinel');
  const ptt=document.getElementById('biggyPtt');
  if(!sentinel&&!ptt)return;
  if(!workspaceButton||!workspaceButton.isConnected){
   workspaceButton=document.getElementById('biggyCockpitWorkspace')||document.createElement('button');
   if(!workspaceButton.id){
    workspaceButton.id='biggyCockpitWorkspace';
    workspaceButton.type='button';
    workspaceButton.className='biggy-fleet-machine is-online';
    workspaceButton.title='Open Biggy Workspace';
    workspaceButton.setAttribute('data-testid','biggy-cockpit-workspace');
    workspaceButton.setAttribute('aria-controls','biggyPlannerWorkspace');
    workspaceButton.innerHTML='<span class="biggy-fleet-state" aria-hidden="true"></span><span>WORKSPACE</span>';
    workspaceButton.onclick=openWorkspace;
   }
  }
  if(sentinel){if(sentinel.nextElementSibling!==workspaceButton)sentinel.after(workspaceButton);}
  else if(ptt.previousElementSibling!==workspaceButton)ptt.before(workspaceButton);
  syncWorkspace();
 }

 const observer=new MutationObserver(()=>{install();installWorkspace();});
 observer.observe(document.body,{childList:true,subtree:true});
 install();installWorkspace();
 window.addEventListener('resize',position);
 window.addEventListener('message',event=>{
  if(event.origin!==location.origin||event.source!==frame?.contentWindow)return;
  if(event.data?.type==='argus-sentinel:property-edit')document.body.classList.toggle('argus-property-editing',event.data.active===true);
  if(event.data?.type==='argus-sentinel:close')close(true,true);
 });
 document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&panel){event.preventDefault();if(document.body.classList.contains('argus-property-editing'))frame?.contentWindow?.postMessage({type:'argus-sentinel:request-close'},location.origin);else close();}
 });
 document.addEventListener('click',event=>{
  if(panel&&event.target.closest('.biggy-top-rail-group button')&&!event.target.closest('#biggyCockpitSentinel,#biggyPtt,#biggyAudioRoute'))close(false);
 },true);
 window.addEventListener('pagehide',()=>{observer.disconnect();if(healthTimer)window.clearInterval(healthTimer);close(false);},{once:true});
})();
