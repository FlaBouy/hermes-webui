// Stop all workers (Rick 2026-11-19: "We need to fix a means I can shut down run away work").
// One press stops every running or queued Paperclip worker job. It goes straight to the VoiceModule harness's
// owner stop (/api/voicemodule/v1/stop-work), the same code Biggy's stop_work tool runs, with no planner and no Core.
// The result is shown on the button itself; no dialog.
(()=>{
'use strict';
let button=null,busy=false,queued=false,resetTimer=0;
const LABEL='Stop all workers';
const CHAIN=new Set(['biggySettingsTemporalOpen','fleetNatsStatusToggle']);
function show(text,state){
 if(!button)return;
 button.textContent=text;button.dataset.state=state||'';button.title=text;
 clearTimeout(resetTimer);
 if(state!=='busy')resetTimer=setTimeout(()=>{if(button){button.textContent=LABEL;button.dataset.state='';button.title='Stop every running or queued Paperclip worker job now';}},20000);
}
async function stopAll(){
 if(busy)return;busy=true;show('Stopping…','busy');
 try{
  const response=await fetch('/api/voicemodule/v1/stop-work',{method:'POST',credentials:'same-origin',
   headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify({job:'all'})});
  let data={};try{data=await response.json();}catch(_){}
  show(data.say||('Stop failed: HTTP '+response.status),response.ok?'done':'error');
 }catch(error){show('Stop failed: the voice service did not answer. Open Paperclip and stop the job there.','error');}
 finally{busy=false;}
}
function mount(){
 const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 const paperclip=document.getElementById('biggySettingsPaperclipOpen');
 if(!row||!paperclip||paperclip.parentElement!==row){if(button&&!button.hidden)button.hidden=true;return;}
 if(!button){
  button=document.createElement('button');button.type='button';button.id='biggySettingsPaperclipStopAll';
  button.className='biggy-settings-session-control biggy-stop-all-workers';button.textContent=LABEL;
  button.title='Stop every running or queued Paperclip worker job now';button.setAttribute('aria-label',button.title);
  button.addEventListener('click',()=>void stopAll());
 }
 if(button.hidden)button.hidden=false;
 // Sit after the Paperclip -> Temporal -> NATS chain. Temporal claims the slot right after Paperclip and puts NATS
 // after itself; claiming that same slot here made the two scripts swap places ~10x a second (Rick 2026-11-20 flicker).
 let anchor=paperclip;
 while(anchor.nextElementSibling&&CHAIN.has(anchor.nextElementSibling.id))anchor=anchor.nextElementSibling;
 if(anchor.nextElementSibling!==button)anchor.after(button);
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const style=document.createElement('style');
style.textContent=`#biggySettingsPaperclipStopAll{border-color:rgba(255,107,107,.55)!important;color:#ffb4b4!important}
#biggySettingsPaperclipStopAll[data-state="busy"]{opacity:.7}
#biggySettingsPaperclipStopAll[data-state="done"]{border-color:rgba(110,231,183,.6)!important;color:#bdf5dc!important;white-space:normal;text-align:left}
#biggySettingsPaperclipStopAll[data-state="error"]{white-space:normal;text-align:left}`;
document.head.append(style);
new MutationObserver(schedule).observe(document.documentElement,{childList:true,subtree:true});
schedule();
})();
