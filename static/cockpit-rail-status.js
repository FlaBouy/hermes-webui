/* Existing cockpit status controls preserved after Chief retirement. */
(function(root){'use strict';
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
    {key:'PLATO',selector:'[data-machine="PLATO"]',scope:'fleet-report',action:'Open NAS login. Browser/NAS access is unverified; listener reachability is not successful login.'},
    {key:'HEPHAESTUS',selector:'[data-machine="HEPHAESTUS"]',scope:'fleet-report',action:'Open Hephaestus (PLC software VM on PLATO) desktop entry.'}
  ]);
  const RAIL_FRESH_MS=Object.freeze({'health-report':45000,'device-report':10000,'fleet-report':45000});
  function qualifyRailControl(spec,button,now=Date.now(),tick=root.performance?.now?.()??Date.now()){
    const checkedAt=new Date(now).toISOString();
    const result=(available,reason,observedAt,expiresAt=0)=>({state:available===null?'unknown':available?'available':'unavailable',color:available===null?'unknown':available?'online':'offline',checkedAt:observedAt,expiresAt,label:`${spec.key}: ${available===null?'unknown':available?'available':'unavailable'}. ${reason} Checked: ${observedAt||'not yet observed'}. ${spec.action}`});
    if(button.disabled)return result(false,'This control is disabled.',checkedAt);
    if(spec.scope==='local-control'){
      const entry=spec.key==='WORKSPACE'?button.ownerDocument.getElementById('biggyPlannerOpenWorkspace'):null;
      const ready=button.isConnected&&button.dataset.railLocalReady==='true'&&(spec.key!=='WORKSPACE'||(entry&&!entry.disabled));
      return result(!!ready,ready?'The existing local action is installed and enabled. This checks the button function, not its downstream service or device.':'The existing local action is not installed or its required entry is unavailable.',checkedAt);
    }
    let report;
    try{report=JSON.parse(button.dataset.railEvidence||'null');}catch(_){return result(spec.scope==='fleet-report'?null:false,'Existing status evidence is malformed.','');}
    if(!report||(typeof report.available!=='boolean'&&report.available!==null)||!Number.isFinite(report.checkedAt)||report.checkedAt<=0||typeof report.reason!=='string'||!report.reason.trim())return result(spec.scope==='fleet-report'?null:false,'No usable observation from the existing status source.','');
    const stamp=new Date(report.checkedAt).toISOString(),limit=RAIL_FRESH_MS[spec.scope];
    // Fleet timestamps belong to the server. Only elapsed receipt time qualifies them.
    if(spec.scope==='fleet-report'){
      if(!Number.isFinite(report.receivedMono)||!Number.isFinite(report.ageAtReceipt)||report.ageAtReceipt<0||tick<report.receivedMono)return result(null,'Retained fleet metadata; awaiting a fresh status response.',stamp);
      const age=report.ageAtReceipt+tick-report.receivedMono;
      if(age>=limit)return result(null,'Fleet status observation expired; current availability unknown.',stamp);
      return result(report.available,report.reason,stamp,now+limit-age);
    }
    const age=now-report.checkedAt;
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

function start(){const doc=root.document,titles=new WeakMap();let timer=0;function attach(){root.clearTimeout(timer);const expiry=qualifyRail(doc,titles);if(Number.isFinite(expiry))timer=root.setTimeout(attach,Math.max(1,expiry-Date.now()));}const observer=new root.MutationObserver(attach);observer.observe(doc.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class','disabled','title','data-rail-evidence','data-rail-local-ready']});attach();root.addEventListener('pagehide',()=>{observer.disconnect();root.clearTimeout(timer);},{once:true});}
if(typeof module!=='undefined')module.exports={RAIL_CONTROLS,RAIL_FRESH_MS,qualifyRailControl,qualifyRail};else if(root.document.readyState==='loading')root.document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})(typeof window==='undefined'?globalThis:window);
