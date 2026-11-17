/* Read-only contained Settings utility. No model mutations or external navigation. */
(()=>{'use strict';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
let button=null,panel=null,trigger=null,timer=0,request=null,queued=false,generation=0;
const names=[['ram_total_bytes','Physical RAM'],['ram_used_bytes','RAM used'],['ram_available_bytes','RAM available'],['compressed_physical_bytes','Compressed physical'],['swap_used_bytes','Swap used'],['swap_total_bytes','Swap total'],['cpu_percent','CPU utilization'],['memory_pressure','macOS memory pressure']];
const rows=new Map();let status=null;
function pause(){clearTimeout(timer);timer=0;generation++;request?.abort();request=null;}
function close({focus=true}={}){pause();panel?.remove();panel=null;document.dispatchEvent(new Event('biggy-monitor-pane-change'));rows.clear();if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
function clearValues(){for(const row of rows.values())row.textContent='Unavailable';}
async function sample(){
 if(!panel||document.hidden||request)return;
 const ownPanel=panel,epoch=generation,controller=new AbortController();request=controller;
 const deadline=setTimeout(()=>controller.abort(),2500);
 try{
  const response=await fetch('/api/biggy/smedley/resources',{credentials:'same-origin',cache:'no-store',signal:controller.signal});
  if(!response.ok)throw Error('unavailable');const data=await response.json();
  if(panel!==ownPanel||epoch!==generation||document.hidden)return;
  const age=Date.now()-Number(data.sampled_at_ms);
  if(data.host!=='Smedley'||!data.available||!Number.isFinite(age)||age>6000||age< -2000)throw Error('stale');
  for(const [key] of names){const value=data.metrics?.[key];let text='Unavailable';
   if(key==='memory_pressure'){if(['normal','warning','critical'].includes(value))text=value;}
   else if(typeof value==='number'&&Number.isFinite(value)&&value>=0)text=key==='cpu_percent'?value.toFixed(1)+'%':(value/1073741824).toFixed(2)+' GiB';
   rows.get(key).textContent=text;
  }
  status.textContent='Smedley · sampled '+new Date(data.sampled_at_ms).toLocaleTimeString()+' · live, refresh ~2 seconds';
 }catch(error){if(panel===ownPanel&&epoch===generation){clearValues();status.textContent='Smedley readings unavailable · retrying';}}
 finally{clearTimeout(deadline);if(request===controller)request=null;if(panel===ownPanel&&epoch===generation&&!document.hidden)timer=setTimeout(sample,2000);}
}
function open(){if(panel){panel.querySelector('button').focus();return;}trigger=button;generation++;
 panel=document.createElement('section');panel.id='biggySmedleyResources';panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','false');panel.setAttribute('aria-labelledby','biggySmedleyResourcesTitle');
 const bar=document.createElement('div');bar.className='biggy-planner-workspace-bar';const title=document.createElement('b');title.id='biggySmedleyResourcesTitle';title.textContent='SMEDLEY RESOURCES';
 const back=document.createElement('button');back.type='button';back.className='biggy-planner-close-workspace';back.textContent='Close · Back to Biggy';back.addEventListener('click',()=>close());bar.append(title,back);
 status=document.createElement('p');status.className='resource-status';status.setAttribute('role','status');status.textContent='Reading Smedley…';
 const list=document.createElement('dl');for(const [key,label] of names){const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent='Unavailable';rows.set(key,dd);list.append(dt,dd);}
 const note=document.createElement('p');note.className='resource-note';note.textContent='GiB = 2³⁰ bytes. Used = physical RAM − available (free + inactive). Cached pages can be reclaimed. Compressed physical memory is included in used, not added to it. Pressure is the native macOS category. CPU needs two samples.';
 panel.append(bar,status,list,note);panel.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}});document.body.append(panel);document.dispatchEvent(new Event('biggy-monitor-pane-change'));back.focus({preventScroll:true});sample();
}
const style=document.createElement('style');style.textContent=`#biggySmedleyResources{position:fixed;top:90px;right:22px;width:min(460px,calc(100vw - 28px));max-height:calc(100dvh - 110px);overflow:auto;z-index:200000;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;color:#d7e4ec;box-shadow:0 15px 80px rgba(0,0,0,.55);font:12px ui-monospace,SFMono-Regular,Menlo,monospace}#biggySmedleyResources .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);font-size:11px}#biggySmedleyResources button{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 10px;cursor:pointer;font:11px inherit}#biggySmedleyResources button:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}#biggySmedleyResources dl{display:grid;grid-template-columns:1fr auto;gap:12px 14px;margin:16px}#biggySmedleyResources dt,#biggySmedleyResources dd{margin:0}#biggySmedleyResources dd{text-align:right;color:#c3f1ff}#biggySmedleyResources p{margin:12px 16px;color:#9db6c2;line-height:1.5;font-size:11px}@media(max-width:500px){#biggySmedleyResources{right:14px;top:76px;max-height:calc(100dvh - 92px)}}`;document.head.append(style);
function mount(){const profile=typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 if(profile!=='biggy'||!row){if(button&&!button.hidden)button.hidden=true;if(panel)close({focus:false});return;}
 if(!button){button=document.createElement('button');button.type='button';button.id='biggySettingsSmedleyResources';button.className='biggy-settings-session-control';button.textContent='Smedley Resources';button.addEventListener('click',open);}
 if(button.hidden)button.hidden=false;if(button.parentElement!==row)row.append(button);
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
document.addEventListener('visibilitychange',()=>{pause();if(panel){clearValues();status.textContent=document.hidden?'Paused while hidden':'Reading Smedley…';if(!document.hidden)sample();}});
window.addEventListener('pagehide',()=>{observer.disconnect();close({focus:false});});window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();});mount();
})();
