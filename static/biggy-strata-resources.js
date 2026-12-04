/* TD and Prometheus Resources (Settings) + the Strata route chip under the orb. Rick 2026-12-04.
   Read-only. Each pane shows that machine's Strata monitor feed (/metrics, through the Biggy model gateway,
   which holds the keys) in the same layout and CSS as Smedley Resources. The chip under the orb shows which
   Strata serves Biggy's heavy calls: TD STRATA (green), P STRATA (green, gateway fell back to Prometheus),
   or STRATA DOWN (red). No model, service or configuration changes. */
(()=>{'use strict';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
const HOSTS={td:{name:'TD',title:'TD RESOURCES',button:'TD Resources'},prometheus:{name:'Prometheus',title:'PROMETHEUS RESOURCES',button:'Prometheus Resources'}};
const buttons={},panes={};let queued=false;
const GIB=1073741824;
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
const num=v=>typeof v==='number'&&Number.isFinite(v);
const gb=v=>num(v)&&v>=0?(v/GIB).toFixed(1)+' GB':'—';
const gbMiB=v=>num(v)&&v>=0?(v/1024).toFixed(1)+' GB':'—';
const pct=(a,b)=>num(a)&&num(b)&&b>0?Math.round(100*a/b)+'%':'—';
const fix=(v,d=1)=>num(v)?v.toFixed(d):'—';
function ago(sec){if(!num(sec))return '—';const s=Math.max(0,Date.now()/1000-sec);if(s<90)return Math.round(s)+' s ago';if(s<5400)return Math.round(s/60)+' min ago';if(s<172800)return Math.round(s/3600)+' h ago';return Math.round(s/86400)+' days ago';}
function section(title){const s=el('section','resource-section');s.append(el('h2',null,title));const body=el('div');s.append(body);return [s,body];}
function facts(rows){const dl=el('dl','resource-facts');for(const [k,v,warn] of rows)dl.append(el('dt',null,k),el('dd',warn?'resource-warn':null,v));return dl;}

function verdict(d,host){
 if(!d||!d.available){const why=d&&d.error?(/\(([^)]+)\)/.exec(d.error)||[])[1]:'';
  return ['strained',HOSTS[host].name+' Strata is not answering'+(why?' ('+why+')':'')+'.'+(host==='prometheus'?' It listens on Prometheus only until it is opened to the LAN.':'')];}
 const live=d.metrics.live||{},hw=d.metrics.hardware||{};
 const run=live.running||0,wait=(live.waiting||0)+(live.queued||0),par=live.parallel||0;
 const memShare=num(hw.gpu_mem_used)&&num(hw.gpu_mem_total)&&hw.gpu_mem_total>0?hw.gpu_mem_used/hw.gpu_mem_total:null;
 let level='ok',text;
 if(run===0&&wait===0)text=HOSTS[host].name+' Strata is up and idle · '+par+' of '+par+' slots free.';
 else text=HOSTS[host].name+' Strata is working · '+run+' of '+par+' slots busy'+(wait?' · '+wait+' waiting':'')+(num(live.tok_s)?' · '+fix(live.tok_s)+' tok/s':'')+'.';
 if(wait>0){level='tight';}
 // Strata fills the GPU on purpose (expert cache), so a full card is normal and not flagged.
 if(memShare!==null)text+=' GPU memory '+pct(hw.gpu_mem_used,hw.gpu_mem_total)+' in use.';
 return [level,text];
}

function render(p,d){
 const [level,text]=verdict(d,p.host);p.verdictEl.dataset.level=level;p.verdictEl.textContent=text;
 for(const k of ['gpu','model','slots','recent','totals'])p[k].replaceChildren();
 p.tech.querySelector('div').replaceChildren();
 const up=!!(d&&d.available);for(const s of p.sections)s.hidden=!up;p.tech.hidden=!up;
 if(!up)return;
 const m=d.metrics,hw=m.hardware||{},hs=m.hardware_static||{},eng=m.engine||{},live=m.live||{},tot=m.totals||{},cc=m.conversation_cache||{};
 // GPU memory map
 const used=hw.gpu_mem_used,total=hw.gpu_mem_total,free=num(used)&&num(total)?Math.max(0,total-used):null;
 const bar=el('div','resource-bar');bar.setAttribute('role','img');bar.setAttribute('aria-label','GPU memory used '+gb(used)+', free '+gb(free)+' of '+gb(total));
 for(const [cls,v] of [['seg-locked',used],['seg-free',free]]){const s=el('span',cls);s.style.flexGrow=String(Math.max(0,v||0));bar.append(s);}
 const legend=el('ul','resource-legend');
 for(const [cls,label,v] of [['seg-locked','Used',used],['seg-free','Free',free]]){const li=el('li');li.append(el('i',cls),el('b',null,label+' '),el('span',null,gb(v)));legend.append(li);}
 p.gpu.append(el('p','resource-muted',(hs.gpu_name||'GPU')+' · '+gb(total)+' of video memory.'),bar,legend,
  el('p','resource-muted','Of that, Strata’s expert cache holds '+gbMiB(eng.expert_cache_mib)+' and its conversation cache budget is '+gbMiB(cc.budget_mib||eng.conversation_cache_mib)+' (RAM).'));
 const ramShare=num(hw.ram_used)&&num(hw.ram_total)&&hw.ram_total?hw.ram_used/hw.ram_total:null;
 p.gpu.append(facts([
  ['GPU load',num(hw.gpu_util)?hw.gpu_util+'%':'—',false],
  ['GPU temperature',num(hw.gpu_temp)?hw.gpu_temp+' °C':'—',num(hw.gpu_temp)&&hw.gpu_temp>=83],
  ['GPU power',num(hw.gpu_power)?fix(hw.gpu_power,0)+' of '+fix(hw.gpu_power_limit,0)+' W':'—',false],
  ['PCIe link',num(hw.gpu_pcie_gen)?'Gen '+hw.gpu_pcie_gen+' x'+hw.gpu_pcie_width+' (max Gen '+hw.gpu_pcie_gen_max+' x'+hw.gpu_pcie_width_max+')':'—',false],
  ['CPU',num(hw.cpu)?fix(hw.cpu,0)+'% · '+(hs.cpu_name||''):'—',false],
  ['RAM',gb(hw.ram_used)+' of '+gb(hw.ram_total),ramShare!==null&&ramShare>=.9]]));
 // Model
 p.model.append(facts([
  ['Model',eng.model||'—',false],['Context',num(eng.max_context)?Math.round(eng.max_context/1024)+'k':'—',false],
  ['Requests at once',num(live.parallel)?String(live.parallel):'—',false],['KV cache',eng.kv||'—',false],
  ['Drafting',eng.drafting||'—',false],['Strata',eng.version||eng.engine||'—',false]]));
 // Slots / live
 const live2=[['State',live.state||'—',false],['Running',num(live.running)?String(live.running):'—',false],['Waiting',String((live.waiting||0)+(live.queued||0)),(live.waiting||0)+(live.queued||0)>0]];
 if(live.phase)live2.push(['Phase',String(live.phase),false]);
 if(num(live.tok_s))live2.push(['Speed',fix(live.tok_s)+' tok/s',false]);
 p.slots.append(facts(live2));
 const sl=el('ul','resource-models');
 for(const s of (Array.isArray(live.slots)?live.slots:[])){const li=el('li',s.state==='idle'?null:'resource-warn');li.append(el('strong',null,'Slot '+s.slot+' · '+s.state),el('span',null,(s.held_tokens||0).toLocaleString()+' tokens held'));sl.append(li);}
 if(sl.children.length)p.slots.append(sl);
 // Recent requests
 const reqs=(Array.isArray(m.requests)?m.requests:[]).slice().sort((a,b)=>(b.time||0)-(a.time||0)).slice(0,6);
 if(reqs.length){const ol=el('ul','resource-models');
  for(const r of reqs){const li=el('li');const rate=num(r.decode_tok_s)?' · '+fix(r.decode_tok_s)+' tok/s':'';
   li.append(el('strong',null,ago(r.time)+' · '+fix(r.duration_s)+' s · '+(r.finish||'—')),el('span',null,(r.prompt_tokens||0).toLocaleString()+' prompt ('+pct(r.reused,r.prompt_tokens)+' reused) · '+(r.output_tokens||0).toLocaleString()+' out'+rate));ol.append(li);}
  p.recent.append(ol);}else p.recent.append(el('p','resource-muted','No requests since Strata started.'));
 // Totals
 p.totals.append(facts([
  ['Since',num(tot.since)?new Date(tot.since*1000).toLocaleString():'—',false],
  ['Requests',num(tot.requests)?tot.requests.toLocaleString():'—',false],
  ['Output tokens',num(tot.output_tokens)?tot.output_tokens.toLocaleString():'—',false],
  ['Prompt reused from cache',pct(tot.reused,tot.prompt_tokens),false],
  ['Draft tokens accepted',pct(tot.drafts_accepted,tot.drafts_offered),false]]));
 // Technical detail
 const body=p.tech.querySelector('div');const dl=el('dl');
 for(const k of ['arena_mib','expert_slots','experts','kv_resident','vram_free_mib','spec','mtp_max','lookup','prefill_cap','batch_slots','pool_workers','pcie_frac'])if(eng[k]!==undefined)dl.append(el('dt',null,k),el('dd',null,String(eng[k])));
 body.append(dl,el('p','resource-muted','Source: Strata /metrics on '+HOSTS[p.host].name+' via the Biggy model gateway (127.0.0.1:8097). GB = 2³⁰ bytes.'));
}

async function sample(p){
 if(!p.panel||document.hidden||p.request)return;
 const ownPanel=p.panel,epoch=p.generation,controller=new AbortController();p.request=controller;
 const deadline=setTimeout(()=>controller.abort(),7000);
 try{
  const r=await fetch('/api/biggy/strata/monitor?host='+p.host,{credentials:'same-origin',cache:'no-store',signal:controller.signal});
  const d=await r.json();
  if(p.panel!==ownPanel||epoch!==p.generation||document.hidden)return;
  render(p,d);
  p.status.textContent=(d.available?'Live · ':'Not answering · ')+new Date(d.sampled_at_ms||Date.now()).toLocaleTimeString()+' · updates every 2 s';
 }catch(e){if(p.panel===ownPanel&&epoch===p.generation){p.status.textContent=HOSTS[p.host].name+' readings unavailable · retrying';}}
 finally{clearTimeout(deadline);if(p.request===controller)p.request=null;if(p.panel===ownPanel&&epoch===p.generation&&!document.hidden)p.timer=setTimeout(()=>sample(p),2000);}
}
function pause(p){clearTimeout(p.timer);p.timer=0;p.generation++;p.request?.abort();p.request=null;}
function close(host,{focus=true}={}){const p=panes[host];if(!p)return;pause(p);p.panel?.remove();delete panes[host];document.dispatchEvent(new Event('biggy-monitor-pane-change'));if(focus&&buttons[host]?.isConnected)buttons[host].focus({preventScroll:true});}
function closeOthers(host){for(const h of Object.keys(panes))if(h!==host)close(h,{focus:false});try{if(window.BiggySmedleyResourcesView?.shown())window.BiggySmedleyResourcesView.close({focus:false});}catch(_){}}
function open(host){
 if(panes[host]){panes[host].panel.querySelector('button').focus();return;}
 closeOthers(host);
 const p={host,generation:1,timer:0,request:null};panes[host]=p;
 const panel=el('section','biggy-strata-resources');panel.id='biggyStrataResources-'+host;panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','false');panel.setAttribute('aria-labelledby',panel.id+'-title');
 const bar=el('div','biggy-planner-workspace-bar');const title=el('b',null,HOSTS[host].title);title.id=panel.id+'-title';
 const back=el('button','biggy-planner-close-workspace','Close · Back to Biggy');back.type='button';back.addEventListener('click',()=>close(host));bar.append(title,back);
 p.status=el('p','resource-status','Reading '+HOSTS[host].name+'…');p.status.setAttribute('role','status');
 p.verdictEl=el('p','resource-verdict','Reading '+HOSTS[host].name+' Strata…');p.verdictEl.setAttribute('aria-live','polite');
 let s1,s2,s3,s4,s5;[s1,p.gpu]=section('Where the GPU memory is');[s2,p.slots]=section('Requests now');[s3,p.model]=section('Model on Strata');[s4,p.recent]=section('Recent requests');[s5,p.totals]=section('Since Strata started');
 p.sections=[s1,s2,s3,s4,s5];
 p.tech=el('details','resource-tech');p.tech.append(el('summary',null,'Technical detail'),el('div'));
 panel.append(bar,p.status,p.verdictEl,s1,s2,s3,s4,s5,p.tech);
 panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close(host);}});
 p.panel=panel;document.body.append(panel);document.dispatchEvent(new Event('biggy-monitor-pane-change'));back.focus({preventScroll:true});sample(p);
}
// Smedley Resources opening closes these panes, so no pane is ever left partly covered.
document.addEventListener('biggy-monitor-pane-change',()=>{try{if(window.BiggySmedleyResourcesView?.shown())for(const h of Object.keys(panes))close(h,{focus:false});}catch(_){}});
window.BiggyStrataResourcesView=Object.freeze({open,close,shown:host=>!!panes[host]?.panel?.isConnected});

const S_='.biggy-strata-resources';
const style=document.createElement('style');style.textContent=`#biggyMonitorColumn:has(${S_}){bottom:auto;height:fit-content;max-height:max(60px,calc(var(--monitor-available-height,calc(100dvh - 96px)) - 44px))}
${S_}{position:fixed;top:90px;right:22px;width:min(480px,calc(100vw - 28px));max-height:calc(100dvh - 110px);overflow:auto;z-index:200000;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;color:#d7e4ec;box-shadow:0 15px 80px rgba(0,0,0,.55);font:12px ui-monospace,SFMono-Regular,Menlo,monospace}
${S_} .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);font-size:11px}
${S_} button{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 10px;cursor:pointer;font:11px inherit}
${S_} button:focus-visible,${S_} summary:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}
${S_} .resource-status{margin:8px 16px 0;font-size:10px;color:#6f8a96}
${S_} .resource-verdict{margin:10px 16px 4px;padding:10px 12px;border-radius:6px;font-size:13px;line-height:1.45;border:1px solid rgba(98,219,255,.3);color:#c3f1ff}
${S_} .resource-verdict[data-level="ok"]{border-color:rgba(110,231,183,.55);color:#bdf5dc}
${S_} .resource-verdict[data-level="tight"]{border-color:rgba(228,181,92,.65);color:#f3d9a4}
${S_} .resource-verdict[data-level="strained"]{border-color:rgba(255,107,107,.65);color:#ffb4b4}
${S_} h2{font-size:12px;letter-spacing:.08em;margin:18px 16px 8px;color:#c3f1ff}
${S_} .resource-section>div{margin:0 16px}
${S_} .resource-bar{display:flex;height:18px;border-radius:4px;overflow:hidden;border:1px solid rgba(98,219,255,.25);margin:8px 0}
${S_} .seg-locked{background:#7c5cff}${S_} .seg-free{background:#1f3a2e}
${S_} .resource-bar span{display:block;min-width:2px}
${S_} .resource-legend{list-style:none;padding:0;margin:6px 0;display:grid;grid-template-columns:1fr 1fr;gap:6px 12px}
${S_} .resource-legend li{display:flex;align-items:center;gap:6px;font-size:11px}
${S_} .resource-legend i{display:inline-block;width:10px;height:10px;border-radius:2px;flex:none}
${S_} .resource-legend b{font-weight:normal;color:#9db6c2}${S_} .resource-legend span{margin-left:auto;color:#d7e4ec}
${S_} .resource-facts{display:grid;grid-template-columns:1fr auto;gap:6px 14px;margin:10px 0 0}
${S_} dt,${S_} dd{margin:0}${S_} dd{text-align:right;color:#c3f1ff}
${S_} .resource-warn,${S_} dd.resource-warn{color:#f3d9a4}
${S_} ul,${S_} ol{margin:4px 0;padding-left:18px}
${S_} li{padding:4px 0;line-height:1.45}
${S_} li>strong{display:block;font-weight:normal;color:#d7e4ec}
${S_} li>span{display:block;font-size:11px;color:#9db6c2}
${S_} li.resource-warn{border-left:2px solid #e4b55c;padding-left:8px;margin-left:-10px}
${S_} .resource-muted,${S_} p{color:#8aa3ae;font-size:11px;line-height:1.5;margin:8px 0}
${S_} details summary{cursor:pointer;padding:4px 0;color:#9db6c2;font-size:11px}
${S_} .resource-tech{margin:18px 16px 16px;border-top:1px solid rgba(98,219,255,.18);padding-top:8px}
${S_} .resource-tech dl{display:grid;grid-template-columns:1fr auto;gap:6px 14px;margin:8px 0}
@media(max-width:500px){${S_}{right:14px;top:76px;max-height:calc(100dvh - 92px)}}`;document.head.append(style);

function mount(){
 const profile=typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');
 const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 const smedley=document.getElementById('biggySettingsSmedleyResources');
 for(const host of Object.keys(HOSTS)){
  if(profile!=='biggy'||!row){if(buttons[host]&&!buttons[host].hidden)buttons[host].hidden=true;if(panes[host])close(host,{focus:false});continue;}
  if(!buttons[host]){const b=document.createElement('button');b.type='button';b.id='biggySettingsResources-'+host;b.className='biggy-settings-session-control';b.textContent=HOSTS[host].button;b.addEventListener('click',()=>open(host));buttons[host]=b;}
  if(buttons[host].hidden)buttons[host].hidden=false;
 }
 if(profile==='biggy'&&row){
  // Beside Smedley Resources, in order Smedley · TD · Prometheus.
  let after=smedley&&smedley.parentElement===row?smedley:null;
  for(const host of ['td','prometheus']){const b=buttons[host];
   if(after){if(after.nextElementSibling!==b)after.after(b);}else if(b.parentElement!==row)row.append(b);
   after=b;}
 }
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();applyChip();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});

// Strata route chip under the orb: every 10 s while the page is visible.
let routeTimer=0,routeBusy=false,chip=null;
// The orb can be built (or rebuilt) after a poll; the last reading is re-applied whenever it appears.
function applyChip(){const orb=document.getElementById('j-orb');if(!orb||!chip)return;if(orb.dataset.inferTitle!==chip.title)orb.dataset.inferTitle=chip.title;
 if(orb.getAttribute('infer')!==chip.text)orb.setAttribute('infer',chip.text);if(orb.getAttribute('infer-level')!==chip.level)orb.setAttribute('infer-level',chip.level);}
function setChip(text,level,title){chip={text,level,title};applyChip();}
async function pollRoute(){
 clearTimeout(routeTimer);routeTimer=0;if(document.hidden||routeBusy)return;routeBusy=true;
 try{const r=await fetch('/api/biggy/strata/status',{credentials:'same-origin',cache:'no-store'});const d=await r.json();
  const a=d&&d.active&&d.active['td-heavy'];
  if(a&&a.route==='td-heavy')setChip('TD STRATA','ok','Heavy model calls go to Strata on TD.');
  else if(a&&a.route==='p-heavy')setChip('P STRATA','ok','TD Strata is down; heavy model calls fall back to Strata on Prometheus.');
  else if(d&&d.routes)setChip('STRATA DOWN','down','Neither TD nor Prometheus Strata is answering; heavy model calls will fail.');
  else setChip('STRATA ?','down','Model gateway status unavailable.');
 }catch(_){setChip('STRATA ?','down','Model gateway status unavailable.');}
 finally{routeBusy=false;if(!document.hidden)routeTimer=setTimeout(pollRoute,10000);}
}
document.addEventListener('visibilitychange',()=>{
 for(const p of Object.values(panes)){pause(p);p.status.textContent=document.hidden?'Paused while hidden':'Reading '+HOSTS[p.host].name+'…';if(!document.hidden)sample(p);}
 if(document.hidden){clearTimeout(routeTimer);routeTimer=0;}else pollRoute();});
window.addEventListener('pagehide',()=>{observer.disconnect();for(const h of Object.keys(panes))close(h,{focus:false});clearTimeout(routeTimer);});
window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();pollRoute();});
mount();pollRoute();
})();
