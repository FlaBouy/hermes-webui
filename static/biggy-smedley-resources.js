/* Smedley Resources (Settings). Read-only; no model or service changes.
   Rebuilt 2026-11-20 for Rick ("more useful to the end user"): a plain verdict first, a memory map that shows the
   locked (model/GPU) memory a per-process list cannot see, the models loaded on this Mac with when each was last
   used, the biggest users, and what can be done. The raw counters stay under Technical detail. */
(()=>{'use strict';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
let button=null,panel=null,trigger=null,timer=0,request=null,queued=false,generation=0;
let status=null,verdictEl=null,mapEl=null,factsEl=null,adviceEl=null,modelsEl=null,usersEl=null,techEl=null;
const expandedFamilies=new Map();let techOpen=false;
const GIB=1073741824;
const gb=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0?(v/GIB).toFixed(1)+' GB':'—';
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
function amount(v){if(typeof v!=='number'||!Number.isFinite(v)||v<0)return '—';if(v>=GIB)return (v/GIB).toFixed(2)+' GB';if(v>=1048576)return (v/1048576).toFixed(1)+' MB';if(v>=1024)return (v/1024).toFixed(0)+' KB';return v+' bytes';}
function ago(ms){if(typeof ms!=='number')return 'not since it was loaded';const s=Math.max(0,(Date.now()-ms)/1000);if(s<90)return 'just now';if(s<5400)return Math.round(s/60)+' min ago';if(s<172800)return Math.round(s/3600)+' h ago';return Math.round(s/86400)+' days ago';}
function pause(){clearTimeout(timer);timer=0;generation++;request?.abort();request=null;}
function close({focus=true}={}){pause();panel?.remove();panel=null;document.dispatchEvent(new Event('biggy-monitor-pane-change'));if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
function section(title){const s=el('section','resource-section');s.append(el('h2',null,title));const body=el('div');s.append(body);return [s,body];}

function renderVerdict(o){verdictEl.dataset.level=o?.verdict?.level||'unknown';verdictEl.textContent=o?.verdict?.text||'Reading Smedley…';}
function renderMap(o,m){
 mapEl.replaceChildren();const L=o?.layout;if(!L){mapEl.append(el('p','resource-muted','Memory map unavailable.'));return;}
 const parts=[['locked','Locked: models + macOS core',L.locked_bytes,'Cannot be compressed or swapped. Loaded model weights and context sit here.'],
  ['apps','Apps and services',L.apps_bytes,'Everything else that is running.'],
  ['compressed','Compressed',L.compressed_bytes,'Squeezed by macOS to make room. Costs CPU to bring back.'],
  ['free','Free or reclaimable',L.available_bytes,'Ready to use.']];
 const bar=el('div','resource-bar');bar.setAttribute('role','img');
 bar.setAttribute('aria-label',parts.map(p=>p[1]+' '+gb(p[2])).join(', ')+' of '+gb(L.total_bytes));
 for(const [key,,v] of parts){const seg=el('span','seg-'+key);seg.style.flexGrow=String(Math.max(0,v||0));bar.append(seg);}
 const legend=el('ul','resource-legend');
 for(const [key,label,v,hint] of parts){const li=el('li');const dot=el('i','seg-'+key);li.append(dot,el('b',null,label+' '),el('span',null,gb(v)));li.title=hint;legend.append(li);}
 mapEl.append(el('p','resource-muted','Smedley has '+gb(L.total_bytes)+' of memory, shared by the CPU and GPU.'),bar,legend);
 if(typeof o.model_bytes==='number'&&o.model_bytes>0)mapEl.append(el('p','resource-muted','Of the locked memory, about '+gb(o.model_bytes)+' is model weights alone; each model also holds its context cache there.'));
}
function renderFacts(o,m){
 factsEl.replaceChildren();
 const sw=o?.swap||{};const share=typeof sw.used_bytes==='number'&&sw.total_bytes?sw.used_bytes/sw.total_bytes:null;
 const rows=[['Swap',gb(sw.used_bytes)+' of '+gb(sw.total_bytes)+(share!==null&&share>=.85?' · nearly full':''),share!==null&&share>=.85],
  ['CPU',typeof m.cpu_percent==='number'?m.cpu_percent.toFixed(0)+'%':'—',false],
  ['macOS pressure',['normal','warning','critical'].includes(m.memory_pressure)?m.memory_pressure:'—',m.memory_pressure&&m.memory_pressure!=='normal']];
 for(const [k,v,warn] of rows){const dt=el('dt',null,k),dd=el('dd',warn?'resource-warn':null,v);factsEl.append(dt,dd);}
}
function renderAdvice(o){adviceEl.replaceChildren();const list=el('ul','resource-advice');for(const line of (o?.advice||[]).slice(0,8))list.append(el('li',null,String(line)));if(!list.children.length)list.append(el('li','resource-muted','No suggestions yet.'));adviceEl.append(list);}
function renderModels(o){
 modelsEl.replaceChildren();const models=o?.models;
 if(!Array.isArray(models)){modelsEl.append(el('p','resource-muted','LM Studio model list not read yet.'));return;}
 if(!models.length){modelsEl.append(el('p','resource-muted','No models loaded on Smedley.'));return;}
 const list=el('ul','resource-models');
 for(const mo of models){const li=el('li');const idle=typeof mo.last_used_ms!=='number'||Date.now()-mo.last_used_ms>86400000;if(idle)li.className='resource-idle';
  li.append(el('strong',null,mo.name+' · '+gb(mo.size_bytes)),el('span',null,[(mo.context?Math.round(mo.context/1000)+'k context':null),(mo.parallel?mo.parallel+' slot'+(mo.parallel===1?'':'s'):null),'last used '+ago(mo.last_used_ms)].filter(Boolean).join(' · ')));list.append(li);}
 modelsEl.append(list,el('p','resource-muted','Only models on this Mac. Models LM Studio runs on TD or Prometheus use their memory, not Smedley’s.'));
}
function instanceList(group){
 const details=el('details');details.open=expandedFamilies.get(group.name)===true;details.addEventListener('toggle',()=>expandedFamilies.set(group.name,details.open));
 details.append(el('summary',null,'Show processes ('+(group.instances?.length||0)+')'));
 const list=el('ul','resource-instances');
 for(const row of (Array.isArray(group.instances)?group.instances:[]).slice().sort((a,z)=>(z.bytes||0)-(a.bytes||0)).slice(0,40)){
  if(typeof row.label!=='string'||row.label.length>120)continue;list.append(el('li',null,row.label+' · '+amount(row.bytes)));}
 if(!list.children.length)list.append(el('li','resource-muted','No process readings'));
 details.append(list);return details;
}
function renderUsers(o,b){
 usersEl.replaceChildren();
 const groups=b&&b.available&&Array.isArray(b.groups)?b.groups.filter(g=>typeof g.bytes==='number'&&g.bytes>0).slice(0,8):[];
 if(groups.length){const list=el('ol','resource-users');
  for(const g of groups){const li=el('li');li.append(el('strong',null,g.name+' · '+gb(g.bytes)),el('span',null,g.process_count+' process'+(g.process_count===1?'':'es')));
   if(Array.isArray(g.instances)&&g.instances.length)li.append(instanceList(g));list.append(li);}
  usersEl.append(list);
 }else usersEl.append(el('p','resource-muted','App readings pending.'));
 const services=o?.services;
 if(Array.isArray(services)&&services.length){usersEl.append(el('h3',null,'macOS services'));const list=el('ul','resource-users');
  for(const s of services){const li=el('li',s.unusual?'resource-warn':null);li.append(el('strong',null,s.name+' · '+gb(s.bytes)),el('span',null,s.unusual?'far above normal for this service':'normal'));list.append(li);}
  usersEl.append(list);}
 usersEl.append(el('p','resource-muted','App sizes include memory macOS has compressed or swapped for them, so they can add up to more than is actually in use. Locked model memory is not charged to any app; see the map above.'));
}
function renderTech(data){
 const body=techEl.querySelector('div');body.replaceChildren();const m=data.metrics||{},b=data.pressure_breakdown,t=b?.totals||{};
 const dl=el('dl');for(const [k,label] of [['ram_total_bytes','Physical RAM'],['ram_used_bytes','RAM used'],['ram_available_bytes','RAM available'],['compressed_physical_bytes','Compressed'],['swap_used_bytes','Swap used'],['swap_total_bytes','Swap total']]){dl.append(el('dt',null,label),el('dd',null,amount(m[k])));}
 const sign=v=>typeof v==='number'&&Number.isFinite(v)?(v>=0?'+':'−')+amount(Math.abs(v)):'—';
 body.append(dl,el('p','resource-muted','Last ~10 s: swap in '+sign(t.swapin_delta_bytes)+', swap out '+sign(t.swapout_delta_bytes)+', compressed '+sign(t.compressed_delta_bytes)+'.'));
 if(b?.coverage)body.append(el('p','resource-muted',(b.coverage.measured_processes??'?')+' of '+(b.coverage.observed_processes??'?')+' processes measured; '+(b.coverage.unavailable_processes??'?')+' belong to macOS and are listed above by name instead.'));
 body.append(el('p','resource-muted','GB = 2³⁰ bytes. Used = total − available (free + inactive). Locked = macOS wired memory. Compressed is part of used, not extra.'));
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
  const o=data.overview||null,m=data.metrics||{};
  renderVerdict(o);renderMap(o,m);renderFacts(o,m);renderAdvice(o);renderModels(o);renderUsers(o,data.pressure_breakdown);renderTech(data);
  status.textContent='Live · '+new Date(data.sampled_at_ms).toLocaleTimeString()+' · updates every 2 s';
 }catch(error){if(panel===ownPanel&&epoch===generation){status.textContent='Smedley readings unavailable · retrying';}}
 finally{clearTimeout(deadline);if(request===controller)request=null;if(panel===ownPanel&&epoch===generation&&!document.hidden)timer=setTimeout(sample,2000);}
}
function open(){if(panel){panel.querySelector('button').focus();return;}trigger=button;generation++;
 panel=el('section');panel.id='biggySmedleyResources';panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','false');panel.setAttribute('aria-labelledby','biggySmedleyResourcesTitle');
 const bar=el('div','biggy-planner-workspace-bar');const title=el('b',null,'SMEDLEY RESOURCES');title.id='biggySmedleyResourcesTitle';
 const back=el('button','biggy-planner-close-workspace','Close · Back to Biggy');back.type='button';back.addEventListener('click',()=>close());bar.append(title,back);
 status=el('p','resource-status','Reading Smedley…');status.setAttribute('role','status');
 verdictEl=el('p','resource-verdict','Reading Smedley…');verdictEl.setAttribute('aria-live','polite');
 let s;[s,mapEl]=section('Where the memory is');const mapSection=s;
 factsEl=el('dl','resource-facts');mapSection.append(factsEl);
 let adviceSection,modelsSection,usersSection;[adviceSection,adviceEl]=section('What you can do');[modelsSection,modelsEl]=section('Models loaded on Smedley');[usersSection,usersEl]=section('Biggest users');
 techEl=el('details','resource-tech');techEl.open=techOpen;techEl.addEventListener('toggle',()=>{techOpen=techEl.open;});techEl.append(el('summary',null,'Technical detail'),el('div'));
 panel.append(bar,status,verdictEl,mapSection,adviceSection,modelsSection,usersSection,techEl);
 panel.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}});
 document.body.append(panel);document.dispatchEvent(new Event('biggy-monitor-pane-change'));back.focus({preventScroll:true});sample();
}
// Finite view adapter reuses the owner's existing launcher and Close; no configuration or model actions.
window.BiggySmedleyResourcesView=Object.freeze({open,close,shown:()=>!!panel?.isConnected});
const style=document.createElement('style');style.textContent=`#biggyMonitorColumn:has(#biggySmedleyResources){bottom:auto;height:fit-content;max-height:max(60px,calc(var(--monitor-available-height,calc(100dvh - 96px)) - 44px))}
#biggySmedleyResources{position:fixed;top:90px;right:22px;width:min(480px,calc(100vw - 28px));max-height:calc(100dvh - 110px);overflow:auto;z-index:200000;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;color:#d7e4ec;box-shadow:0 15px 80px rgba(0,0,0,.55);font:12px ui-monospace,SFMono-Regular,Menlo,monospace}
#biggySmedleyResources .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);font-size:11px}
#biggySmedleyResources button{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 10px;cursor:pointer;font:11px inherit}
#biggySmedleyResources button:focus-visible,#biggySmedleyResources summary:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}
#biggySmedleyResources .resource-status{margin:8px 16px 0;font-size:10px;color:#6f8a96}
#biggySmedleyResources .resource-verdict{margin:10px 16px 4px;padding:10px 12px;border-radius:6px;font-size:13px;line-height:1.45;border:1px solid rgba(98,219,255,.3);color:#c3f1ff}
#biggySmedleyResources .resource-verdict[data-level="ok"]{border-color:rgba(110,231,183,.55);color:#bdf5dc}
#biggySmedleyResources .resource-verdict[data-level="tight"]{border-color:rgba(228,181,92,.65);color:#f3d9a4}
#biggySmedleyResources .resource-verdict[data-level="strained"]{border-color:rgba(255,107,107,.65);color:#ffb4b4}
#biggySmedleyResources h2{font-size:12px;letter-spacing:.08em;margin:18px 16px 8px;color:#c3f1ff}
#biggySmedleyResources h3{font-size:11px;margin:14px 0 6px;color:#9db6c2}
#biggySmedleyResources .resource-section>div{margin:0 16px}
#biggySmedleyResources .resource-bar{display:flex;height:18px;border-radius:4px;overflow:hidden;border:1px solid rgba(98,219,255,.25);margin:8px 0}
#biggySmedleyResources .seg-locked{background:#7c5cff}#biggySmedleyResources .seg-apps{background:#2f9bd6}#biggySmedleyResources .seg-compressed{background:#e4b55c}#biggySmedleyResources .seg-free{background:#1f3a2e}
#biggySmedleyResources .resource-bar span{display:block;min-width:2px}
#biggySmedleyResources .resource-legend{list-style:none;padding:0;margin:6px 0;display:grid;grid-template-columns:1fr 1fr;gap:6px 12px}
#biggySmedleyResources .resource-legend li{display:flex;align-items:center;gap:6px;font-size:11px}
#biggySmedleyResources .resource-legend i{display:inline-block;width:10px;height:10px;border-radius:2px;flex:none}
#biggySmedleyResources .resource-legend b{font-weight:normal;color:#9db6c2}#biggySmedleyResources .resource-legend span{margin-left:auto;color:#d7e4ec}
#biggySmedleyResources .resource-facts{display:grid;grid-template-columns:1fr auto;gap:6px 14px;margin:10px 16px 0}
#biggySmedleyResources dt,#biggySmedleyResources dd{margin:0}#biggySmedleyResources dd{text-align:right;color:#c3f1ff}
#biggySmedleyResources .resource-warn,#biggySmedleyResources dd.resource-warn{color:#f3d9a4}
#biggySmedleyResources ul,#biggySmedleyResources ol{margin:4px 0;padding-left:18px}
#biggySmedleyResources li{padding:4px 0;line-height:1.45}
#biggySmedleyResources li>strong{display:block;font-weight:normal;color:#d7e4ec}
#biggySmedleyResources li>span{display:block;font-size:11px;color:#9db6c2}
#biggySmedleyResources .resource-advice li{color:#d7e4ec}
#biggySmedleyResources .resource-idle{border-left:2px solid #e4b55c;padding-left:8px;margin-left:-10px}
#biggySmedleyResources li.resource-warn{border-left:2px solid #e4b55c;padding-left:8px;margin-left:-10px}
#biggySmedleyResources .resource-muted,#biggySmedleyResources p{color:#8aa3ae;font-size:11px;line-height:1.5;margin:8px 0}
#biggySmedleyResources details summary{cursor:pointer;padding:4px 0;color:#9db6c2;font-size:11px}
#biggySmedleyResources .resource-instances li{font-size:11px;color:#9db6c2;padding:2px 0}
#biggySmedleyResources .resource-tech{margin:18px 16px 16px;border-top:1px solid rgba(98,219,255,.18);padding-top:8px}
#biggySmedleyResources .resource-tech dl{display:grid;grid-template-columns:1fr auto;gap:6px 14px;margin:8px 0}
@media(max-width:500px){#biggySmedleyResources{right:14px;top:76px;max-height:calc(100dvh - 92px)}}`;document.head.append(style);
function mount(){const profile=typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 if(profile!=='biggy'||!row){if(button&&!button.hidden)button.hidden=true;if(panel)close({focus:false});return;}
 if(!button){button=document.createElement('button');button.type='button';button.id='biggySettingsSmedleyResources';button.className='biggy-settings-session-control';button.textContent='Smedley Resources';button.addEventListener('click',open);}
 if(button.hidden)button.hidden=false;if(button.parentElement!==row)row.append(button);
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
document.addEventListener('visibilitychange',()=>{pause();if(panel){status.textContent=document.hidden?'Paused while hidden':'Reading Smedley…';if(!document.hidden)sample();}});
window.addEventListener('pagehide',()=>{observer.disconnect();close({focus:false});});window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();});mount();
})();
