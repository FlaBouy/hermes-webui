/* Display-only gate monitor. All claims come from bounded backend telemetry. */
(() => {
  'use strict';
  if (window.__biggySecurityGateMonitor) return;
  const KEY = 'biggy:security-gate-monitor:v1';
  const ENDPOINT = '/api/biggy/security-gate/monitor';
  const LABELS = {local_answering:'Answering on the local model',local_answered:'Answered locally · no external transmission',scanning:'Inspecting content',awaiting_review:'Awaiting owner review',approved:'Approved · not sent',sending:'Sending approved preview',blocked:'Blocked · retained locally',sent:'Approved preview sent',error:'Needs attention',idle:'Ready · no work in progress',inactive:'No gate runtime connected',unavailable:'Status unavailable'};
  const BOUNDARIES={native:'GPT',core:'Core',web:'WebUI web tools',model:'WebUI model dispatch',speech:'Cloud speech text',tools:'Unapproved tool dispatch'};
  const REASONS = {none:'',private_review:'Private content requires review',local_only:'Local-only policy',unsupported_content:'Unsupported or incomplete content',source_changed:'Source changed',scan_failed:'Inspection failed',delivery_uncertain:'Delivery requires reconciliation',completed:'Completed',owner_approved:'Owner approved this preview'};
  let visible = false, timer = null, request = null, generation = 0, snapshot = null;
  const element = (tag,text) => {const el=document.createElement(tag);if(text)el.textContent=text;return el;};
  const box=element('aside');box.id='biggySecurityGateMonitor';box.hidden=true;box.setAttribute('aria-label','Security gate monitor');
  const css=element('style');css.textContent=`#biggySecurityGateMonitor{position:fixed;right:8px;top:8px;z-index:41;width:350px;max-width:calc(100vw - 16px);box-sizing:border-box;padding:12px;background:var(--surface,#101820);color:var(--text,#e8eef5);border:1px solid var(--border,#415864);border-radius:8px;font:12px/1.5 var(--font-ui,system-ui);max-height:calc(100dvh - 140px);overflow:auto;box-shadow:0 6px 22px #0005;overflow-wrap:anywhere}#biggySecurityGateMonitor[hidden]{display:none!important}#biggySecurityGateMonitor header{display:flex;align-items:center;justify-content:space-between;gap:8px}#biggySecurityGateMonitor h3{font:600 13px var(--font-ui,system-ui);margin:0}#biggySecurityGateMonitor button{min-width:40px;min-height:40px;background:transparent;color:inherit;border:1px solid var(--border,#415864);border-radius:4px;cursor:pointer}#biggySecurityGateMonitor p{margin:6px 0}#biggySecurityGateMonitor .gate-state{font-weight:650;color:var(--warning,#e0b15d)}#biggySecurityGateMonitor[data-enforcing="true"] .gate-state{color:var(--success,#86c08b)}#biggySecurityGateMonitor ol{padding-left:18px;margin:8px 0}#biggySecurityGateMonitor li{margin:6px 0}#biggySecurityGateMonitor summary{cursor:pointer;min-height:32px}#biggySecurityGateMonitor .gate-note{color:var(--muted,#a4b2be);font-size:11px}`;
  css.nonce=document.currentScript?.nonce||'';document.head.appendChild(css);
  const header=element('header'),title=element('h3','SECURITY GATE'),close=element('button','×');close.type='button';close.setAttribute('aria-label','Hide security gate monitor');const review=element('button','Review');review.type='button';review.title='Open local email review';review.addEventListener('click',()=>void import('/static/biggy-local-gate.js?v=gate-local-routing-1').then(module=>module.openLocalGate(document,null)));header.append(title,review,close);
  const state=element('p','Status unavailable'),phase=element('p'),coverage=element('p'),holds=element('p'),counts=element('p'),clock=element('p'),note=element('p','Monitor visibility does not turn protection on or off.');state.className='gate-state';note.className='gate-note';clock.className='gate-note';
  const details=element('details'),summary=element('summary','Recent decisions'),events=element('ol');details.append(summary,events);box.append(header,state,phase,coverage,holds,counts,clock,details,note);document.body.appendChild(box);
  function position(){
    if(!visible)return;
    const rail=document.getElementById('biggyTopRailGroup'),other=document.getElementById('biggyCoreMonitor');
    let top=8;
    if(rail){const r=rail.getBoundingClientRect();if(r.right>window.innerWidth-366)top=Math.max(top,r.bottom+8);}
    if(other&&!other.hidden){const r=other.getBoundingClientRect();if(r.height>0)top=Math.max(top,r.bottom+8);}
    // Keep the composer clear even when both diagnostic panels are enabled.
    if(window.innerWidth<600||top>window.innerHeight*.5){box.style.top='auto';box.style.bottom='90px';box.style.maxHeight='42dvh';}
    else{box.style.top=`${top}px`;box.style.bottom='auto';box.style.maxHeight=`${Math.max(100,window.innerHeight-top-100)}px`;}
  }
  function sync(){
    const button=document.getElementById('biggySettingsSecurityGateToggle');
    if(button){button.textContent=`Security Gate: ${visible?'On':'Off'}`;button.setAttribute('aria-pressed',String(visible));button.title=visible?'Hide the security gate monitor':'Show the security gate monitor';button.setAttribute('aria-label',button.title);}
    box.hidden=!visible;position();
  }
  function valid(data){
    return data&&data.schema==='biggy.security-gate.monitor.v1'&&data.profile==='biggy'&&['fresh','stale','inactive'].includes(data.connection)&&typeof data.enforcing==='boolean'&&['isolated','production','local-only',null].includes(data.environment)&&Array.isArray(data.coverage)&&data.coverage.every(x=>['mail-export','records-export','mail-inspection','public-search','local-conversation'].includes(x))&&Object.hasOwn(LABELS,data.phase)&&data.counts&&['scanned','blocked','approved','sent','errors'].every(k=>Number.isSafeInteger(data.counts[k])&&data.counts[k]>=0)&&(!Object.hasOwn(data,'outbound_holds')||(Array.isArray(data.outbound_holds)&&data.outbound_holds.every(x=>Object.hasOwn(BOUNDARIES,x))))&&Array.isArray(data.events)&&data.events.length<=12&&data.events.every(e=>Object.hasOwn(LABELS,e.phase)&&Object.hasOwn(REASONS,e.reason)&&(!e.boundary||Object.hasOwn(BOUNDARIES,e.boundary))&&Number.isSafeInteger(e.redactions)&&e.redactions>=0)&&Number.isFinite(data.generated_at)&&Number.isFinite(data.lease_remaining_ms)&&(!data.enforcing||(data.environment==='production'&&data.connection==='fresh'&&data.coverage.length>0&&data.lease_remaining_ms>0));
  }
  function unavailable(){snapshot=null;box.dataset.enforcing='false';state.textContent='Status unavailable · protection unverified';phase.textContent='No current gate evidence';coverage.textContent='Coverage: unverified';holds.textContent='';counts.textContent='';clock.textContent='Waiting for a current status response';events.replaceChildren();}
  function render(data){
    snapshot=data;box.dataset.enforcing=String(data.enforcing);
    state.textContent=data.connection==='stale'?'Gate status stale · protection unverified':data.connection==='inactive'?'Gate inactive · no runtime connected':data.environment==='local-only'?(data.public_search==='duckduckgo'?'Local inspection · reviewed public search available':'Local inspection · external export disabled'):data.environment==='isolated'?'Isolated test · production protection off':data.enforcing?'Gate enforcing':'Gate not enforcing';
    phase.textContent=LABELS[data.phase];coverage.textContent=`Coverage: ${data.coverage.length?data.coverage.map(s=>s==='local-conversation'?'Private local answers':s==='public-search'?'Reviewed DuckDuckGo query':s==='mail-inspection'?'Email inspection':s==='mail-export'?'Email export':'Records export').join(', '):'none verified'}`;
    holds.textContent=data.connection==='fresh'&&data.outbound_holds?.length?`Outbound held locally: ${data.outbound_holds.map(x=>BOUNDARIES[x]).join(', ')}. ${data.public_search==='duckduckgo'?'Only separately approved exact queries may reach DuckDuckGo.':'Public transmission is not enrolled.'}`:'';
    counts.textContent=`Inspected ${data.counts.scanned} · blocked ${data.counts.blocked} · approved ${data.counts.approved} · sent ${data.counts.sent}`;
    clock.textContent=`Checked ${new Date(data.generated_at*1000).toLocaleTimeString()}`;
    events.replaceChildren(...data.events.map(event=>element('li',`${LABELS[event.phase]}${event.boundary?' · '+BOUNDARIES[event.boundary]:''}${REASONS[event.reason]?' · '+REASONS[event.reason]:''}${event.redactions?' · '+event.redactions+' masked spans':''}`)));position();
  }
  async function poll(){
    if(!visible||document.hidden||request)return;
    const serial=generation,controller=new AbortController();request=controller;
    const timeout=setTimeout(()=>controller.abort(),1800);
    try{
      const response=await fetch(ENDPOINT,{credentials:'same-origin',cache:'no-store',signal:controller.signal});
      if(!response.ok||!String(response.headers.get('content-type')||'').includes('application/json'))throw Error('Unavailable');
      const text=await response.text();if(text.length>16384)throw Error('Excessive status');const data=JSON.parse(text);if(!valid(data))throw Error('Unqualified status');
      if(visible&&serial===generation)render(data);
    }catch(_){if(visible&&serial===generation)unavailable();}
    finally{clearTimeout(timeout);if(request===controller)request=null;}
  }
  function setVisible(next,{persist=true}={}){
    visible=next===true;generation++;request?.abort();request=null;clearInterval(timer);timer=null;
    if(persist){try{localStorage.setItem(KEY,visible?'1':'0');}catch(_){}}
    sync();
    if(visible){unavailable();void poll();timer=setInterval(()=>{position();void poll();},2000);}
  }
  function installControl(){
    const host=document.getElementById('biggySettingsSessionControls');if(!host||document.getElementById('biggySettingsSecurityGateToggle'))return;
    const button=element('button');button.type='button';button.id='biggySettingsSecurityGateToggle';button.className='biggy-settings-session-control';button.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();setVisible(!visible);});host.appendChild(button);sync();
  }
  close.addEventListener('click',()=>setVisible(false));window.addEventListener('resize',position);document.addEventListener('visibilitychange',()=>{if(document.hidden){request?.abort();unavailable();}else if(visible)void poll();});
  window.addEventListener('storage',event=>{if(event.key===KEY)setVisible(event.newValue==='1',{persist:false});});
  const observer=new MutationObserver(installControl);observer.observe(document.body,{childList:true,subtree:true});
  window.__biggySecurityGateMonitor={setVisible,visible:()=>visible,refresh:poll};
  installControl();let saved=false;try{saved=localStorage.getItem(KEY)==='1';}catch(_){}setVisible(saved,{persist:false});
  window.addEventListener('pageshow',event=>{if(event.persisted){observer.observe(document.body,{childList:true,subtree:true});installControl();setVisible(visible,{persist:false});}});
  window.addEventListener('pagehide',()=>{generation++;request?.abort();clearInterval(timer);observer.disconnect();});
})();
