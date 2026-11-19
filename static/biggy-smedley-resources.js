/* Read-only contained Settings utility. No model mutations or external navigation. */
(()=>{'use strict';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
let button=null,panel=null,trigger=null,timer=0,request=null,queued=false,generation=0;
const names=[['ram_total_bytes','Physical RAM'],['ram_used_bytes','RAM used'],['ram_available_bytes','RAM available'],['compressed_physical_bytes','Compressed physical'],['swap_used_bytes','Swap used'],['swap_total_bytes','Swap total'],['cpu_percent','CPU utilization'],['memory_pressure','macOS memory pressure']];
const rows=new Map();const expandedFamilies=new Map();let status=null,breakdown=null;
function pause(){clearTimeout(timer);timer=0;generation++;request?.abort();request=null;}
function close({focus=true}={}){pause();panel?.remove();panel=null;document.dispatchEvent(new Event('biggy-monitor-pane-change'));rows.clear();if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
function clearValues(){for(const row of rows.values())row.textContent='Unavailable';if(breakdown)breakdown.replaceChildren(document.createTextNode('Contributor readings unavailable.'));}
const familyNames=new Set(['Codex','LM Studio','Web browsers','WebKit services','Python services','Node services','Hermes','Virtual machines','WindowServer','macOS services','LM Studio model runtimes','Local model runtimes','Claude','ChatGPT','Temporal','OpenCode','Finder','Spotlight','Terminal']);
const bytes=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0?(value/1073741824).toFixed(2)+' GiB':'Unavailable';
const targetedFamilies=new Set(['LM Studio model runtimes','Virtual machines','Python services']);
function amount(value){if(typeof value!=='number'||!Number.isFinite(value)||value<0)return 'Unavailable';if(value>=1073741824)return (value/1073741824).toFixed(2)+' GiB';if(value>=1048576)return (value/1048576).toFixed(2)+' MiB';if(value>=1024)return (value/1024).toFixed(2)+' KiB';return value+' bytes';}
function instanceDetails(group,b,pressure){
 const details=document.createElement('details');details.dataset.resourceFamily=group.name;details.open=expandedFamilies.get(group.name)===true;
 const summary=document.createElement('summary');summary.textContent=(group.name==='LM Studio model runtimes'?'Models and runtime processes':group.name==='Virtual machines'?'VM processes and helpers':'Python services and processes')+' · '+(group.instances?.length||0)+' rows';details.append(summary);details.addEventListener('toggle',()=>expandedFamilies.set(group.name,details.open));
 const cover=group.instance_coverage||{},note=document.createElement('p');note.textContent='Process footprint, not file size, configured VM capacity or isolated model/GPU memory. '+String(cover.unidentified??'?')+' unidentified · '+String(cover.inaccessible??'?')+' inaccessible'+(cover.truncated?' · bounded/truncated':'')+'. '+(['warning','critical'].includes(pressure)?'Positive growers first while pressure is elevated.':'Ordered by measured footprint.');details.append(note);
 const rows=Array.isArray(group.instances)?group.instances.slice(0,128):[],high=['warning','critical'].includes(pressure),elapsed=b.comparison?.elapsed_ms;
 const valid=r=>r.delta_status==='comparable'&&['comparable','partial'].includes(b.comparison?.status)&&typeof r.delta_bytes==='number'&&Number.isFinite(r.delta_bytes)&&elapsed>=500&&elapsed<=30000;
 rows.sort((a,z)=>high&&((valid(a)&&a.delta_bytes>0)||(valid(z)&&z.delta_bytes>0))?(valid(z)?Math.max(z.delta_bytes,0):0)-(valid(a)?Math.max(a.delta_bytes,0):0):(z.bytes||0)-(a.bytes||0));
 const list=document.createElement('ul');list.className='resource-instances';
 for(const row of rows){
  if(typeof row.label!=='string'||row.label.length>120||!['mapped_model_file','vm_disk_join','vm_manager_pid','local_network_files','launchd_service','known_parent','unidentified'].includes(row.identity_source))continue;
  const item=document.createElement('li'),name=document.createElement('strong'),change=document.createElement('span');item.dataset.instanceId=String(row.id||'');name.textContent=row.label+' · '+amount(row.bytes)+(row.kind==='primary_vm'?' · primary VM':row.kind==='helper'?' · helper':'');
  let text='No comparable sample';
  if(valid(row)){
   const seconds=(elapsed/1000).toFixed(1),v=row.delta_bytes;
   text=v===0?'No measured change (0 bytes) over '+seconds+'s':(v>0?'Grew +':'Decreased −')+amount(Math.abs(v))+' over '+seconds+'s';
   if(v>0){text+=row.pressure_context==='elevated_both_samples'?' · pressure elevated at both samples':' · pressure now '+(['normal','warning','critical'].includes(pressure)?pressure:'unavailable');if(row.pressure_context==='elevated_both_samples'&&b.pressure!==pressure)text+=' · current pressure '+pressure;if(high)item.className='resource-grower';}
  }else text=({first_sample:'First sample; change not yet measured',new:'New instance; no prior comparable sample',restarted:'Restarted/replaced instance; baseline reset',identity_changed:'Workload identity changed; baseline reset',gap:'Sampling gap; no comparable sample',inaccessible:'Current footprint/identity inaccessible'})[row.delta_status]||'No comparable sample';
  change.textContent=text+(row.identity_source==='unidentified'?' · identity unverified':'');item.append(name,change);list.append(item);
 }
 if(!rows.length){const item=document.createElement('li');item.textContent=group.measurement_status==='no_processes_observed'?'No processes observed for this family':'Instance readings unavailable';list.append(item);}
 details.append(list);return details;
}
function renderBreakdown(data){
 breakdown.replaceChildren();const b=data.pressure_breakdown,age=Date.now()-Number(b?.sampled_at_ms);
 const p=text=>{const node=document.createElement('p');node.textContent=text;breakdown.append(node);};
 const pressure=data.metrics?.memory_pressure;
 p(pressure==='normal'?'Pressure is normal. High occupancy alone does not call for action.':pressure==='warning'||pressure==='critical'?'Pressure is '+pressure+'. Review large or growing families and current work before deciding what to pause. No action is performed.':'Native pressure is unavailable. Rankings alone cannot establish pressure.');
 if(!b||b.schema!=='biggy.memory_pressure_breakdown.v1'||!b.available||!Number.isFinite(age)||age>30000||age< -2000||!['physical_footprint','rss'].includes(b.measurement)){p('Contributor readings pending or unavailable; no cause has been established.');return;}
 const kind=b.measurement==='physical_footprint'?'native physical footprint':'RSS (shared pages can be counted more than once)';
 p('Largest identifiable families · '+kind+' · sampled '+new Date(b.sampled_at_ms).toLocaleTimeString()+' · refresh ~10 seconds');
 const coverage=b.coverage||{};p(String(coverage.measured_processes??'?')+' measured of '+String(coverage.observed_processes??'?')+' observed processes · '+String(coverage.unavailable_processes??'?')+' unavailable'+(coverage.truncated?' · scan bounded/truncated':'')+'. Unidentified processes (not ranked): '+String(coverage.residual_processes??'?')+' · '+bytes(coverage.residual_bytes)+'.');
 const list=document.createElement('ol');list.className='resource-contributors';list.setAttribute('aria-label','Largest identifiable memory families');let count=0;
 for(const group of Array.isArray(b.groups)?b.groups.slice(0,13):[]){
  if(!familyNames.has(group.name)||(!targetedFamilies.has(group.name)&&(typeof group.bytes!=='number'||!Number.isFinite(group.bytes)||group.bytes<0))||!Number.isInteger(group.process_count)||group.process_count<0)continue;
  const item=document.createElement('li'),name=document.createElement('strong'),detail=document.createElement('span');name.textContent=group.name+' · '+bytes(group.bytes);
  let delta='No prior comparable sample';
  if(group.delta_status==='comparable'&&typeof group.delta_bytes==='number'&&Number.isFinite(group.delta_bytes)&&b.comparison?.elapsed_ms>=500&&b.comparison.elapsed_ms<=30000)delta=(group.delta_bytes>=0?'+':'−')+amount(Math.abs(group.delta_bytes))+' in '+(b.comparison.elapsed_ms/1000).toFixed(0)+'s';
  else if(group.delta_status==='membership_changed')delta='Change unavailable: process membership changed';
  else if(group.delta_status==='gap')delta='Change unavailable: sampling gap';
  detail.textContent=group.process_count+' process'+(group.process_count===1?'':'es')+' · '+delta;item.append(name,detail);if(targetedFamilies.has(group.name))item.append(instanceDetails(group,b,pressure));list.append(item);count++;
 }
 breakdown.append(list);if(!count)p('No identifiable measured families are available.');
 p('These rankings show contributors, not proof of a cause. Families do not sum to unique system RAM; shared, kernel and unmeasured pages remain. Unified memory is shared with GPU/devices; no GPU or specific model allocation is inferred.');
 const totals=b.totals||{};const delta=value=>typeof value==='number'&&Number.isFinite(value)?(value>=0?'+':'−')+bytes(Math.abs(value)):'No prior comparable sample';
 p('Recent paging: swap in '+delta(totals.swapin_delta_bytes)+'; swap out '+delta(totals.swapout_delta_bytes)+' ('+(totals.paging_status==='comparable'?'over the comparable sample window':totals.paging_status==='reset'?'counter reset':totals.paging_status==='first_sample'?'first sample':'unavailable')+').');
 p('Recent aggregate change: compressed '+delta(totals.compressed_delta_bytes)+'; swap '+delta(totals.swap_delta_bytes)+'. Swap used is occupancy, not a paging rate. Compressed is included in RAM used and must not be added again.');
}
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
  renderBreakdown(data);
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
 breakdown=document.createElement('section');breakdown.className='resource-breakdown';breakdown.setAttribute('aria-label','Memory pressure contributors');const heading=document.createElement('h2');heading.textContent='Memory pressure contributors';const wrap=document.createElement('section');wrap.append(heading,breakdown);breakdown.textContent='Contributor readings pending…';
 panel.append(bar,status,list,wrap,note);panel.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}});document.body.append(panel);document.dispatchEvent(new Event('biggy-monitor-pane-change'));back.focus({preventScroll:true});sample();
}
const style=document.createElement('style');style.textContent=`#biggyMonitorColumn:has(#biggySmedleyResources){bottom:auto;height:fit-content;max-height:max(60px,calc(var(--monitor-available-height,calc(100dvh - 96px)) - 44px))}#biggySmedleyResources{position:fixed;top:90px;right:22px;width:min(460px,calc(100vw - 28px));max-height:calc(100dvh - 110px);overflow:auto;z-index:200000;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;color:#d7e4ec;box-shadow:0 15px 80px rgba(0,0,0,.55);font:12px ui-monospace,SFMono-Regular,Menlo,monospace}#biggySmedleyResources .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);font-size:11px}#biggySmedleyResources button{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 10px;cursor:pointer;font:11px inherit}#biggySmedleyResources button:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}#biggySmedleyResources dl{display:grid;grid-template-columns:1fr auto;gap:12px 14px;margin:16px}#biggySmedleyResources dt,#biggySmedleyResources dd{margin:0}#biggySmedleyResources dd{text-align:right;color:#c3f1ff}#biggySmedleyResources h2{font-size:13px;margin:20px 16px 8px}#biggySmedleyResources .resource-contributors{padding:0 20px 0 38px;margin:12px 0}#biggySmedleyResources .resource-contributors li{padding:6px 0;line-height:1.5}#biggySmedleyResources .resource-contributors strong,#biggySmedleyResources .resource-instances{padding-left:18px;margin:8px 0}#biggySmedleyResources details{margin-top:8px}#biggySmedleyResources summary{cursor:pointer;padding:8px 0;color:#c3f1ff}#biggySmedleyResources .resource-grower{border-left:2px solid #e4b55c;padding-left:8px}#biggySmedleyResources .resource-contributors span{display:block;overflow-wrap:anywhere}#biggySmedleyResources .resource-instances{padding-left:18px;margin:8px 0}#biggySmedleyResources details{margin-top:8px}#biggySmedleyResources summary{cursor:pointer;padding:8px 0;color:#c3f1ff}#biggySmedleyResources .resource-grower{border-left:2px solid #e4b55c;padding-left:8px}#biggySmedleyResources .resource-contributors span{font-size:11px;color:#9db6c2}#biggySmedleyResources p{margin:12px 16px;color:#9db6c2;line-height:1.5;font-size:11px}#biggySmedleyResources .resource-instances{padding-left:18px;margin:8px 0}#biggySmedleyResources details{margin-top:8px}#biggySmedleyResources summary{cursor:pointer;padding:8px 0;color:#c3f1ff}#biggySmedleyResources .resource-grower{border-left:2px solid #e4b55c;padding-left:8px}@media(max-width:500px){#biggySmedleyResources{right:14px;top:76px;max-height:calc(100dvh - 92px)}}`;document.head.append(style);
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
