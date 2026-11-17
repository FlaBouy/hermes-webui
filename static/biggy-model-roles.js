/* Settings > Model Roles: pick which local model handles Coordinator, Voice and Heavy work,
   set each role's reasoning, and load/unload LM Studio models. Writes /api/biggy/model-roles. */
(()=>{'use strict';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
let button=null,panel=null,trigger=null,queued=false,busy=false;
const ROLES=[['coordinator','Coordinator','Biggy chat, phone and watch'],['voice','Voice','Fast spoken replies'],['heavy','Heavy','Documents, NEC, design review']];
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=text;return n;}
function close({focus=true}={}){panel?.remove();panel=null;document.dispatchEvent(new Event('biggy-monitor-pane-change'));if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
async function call(method,body){
 const r=await fetch('/api/biggy/model-roles',{method,credentials:'same-origin',cache:'no-store',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});
 let data={};try{data=await r.json();}catch(_){}
 if(!r.ok)throw Error(data.error||data.detail||('HTTP '+r.status));return data;
}
function setStatus(text,bad){const s=panel?.querySelector('.mr-status');if(s){s.textContent=text;s.classList.toggle('mr-bad',!!bad);}}
async function act(body,label){if(busy)return;busy=true;setStatus(label+'…');
 try{await call('POST',body);await render(label+' — done');}catch(e){setStatus(label+' failed: '+e.message,true);}finally{busy=false;}}
async function render(note){
 if(!panel)return;const body=panel.querySelector('.mr-body');let data;
 try{data=await call('GET');}catch(e){setStatus('Model roles unavailable: '+e.message,true);return;}
 body.replaceChildren();const models=data.models||[];const loaded=models.filter(m=>m.state==='loaded').map(m=>m.id);
 for(const [key,label,hint] of ROLES){
  const role=data.roles[key];const row=el('div','mr-role');
  const name=el('div','mr-name');name.append(el('b',null,label),el('span',null,hint));
  const msel=el('select');msel.setAttribute('aria-label',label+' model');
  for(const id of new Set([role.model,...loaded])){const o=el('option',null,id+(loaded.includes(id)?'':' (not loaded)'));o.value=id;msel.append(o);}
  msel.value=role.model;
  const rsel=el('select');rsel.setAttribute('aria-label',label+' reasoning');
  for(const r of data.reasoning_options||['none','low','medium','high']){const o=el('option',null,'reasoning: '+r);o.value=r;rsel.append(o);}
  rsel.value=role.reasoning;
  const save=el('button',null,'Apply');save.type='button';
  save.addEventListener('click',()=>act({action:'set',role:key,model:msel.value,reasoning:rsel.value},label+' set to '+msel.value));
  row.append(name,msel,rsel,save);body.append(row);
  if(key==='heavy'&&data.heavy_note)body.append(el('p','mr-note',data.heavy_note));
 }
 body.append(el('h4',null,'LM Studio models'));
 const inUse=new Set(Object.values(data.roles).map(r=>r.model));
 for(const m of models){const row=el('div','mr-model');
  row.append(el('span',null,m.id),el('span','mr-state',m.state+(m.quant?' · '+m.quant:'')+(inUse.has(m.id)?' · in use':'')));
  const b=el('button',null,m.state==='loaded'?'Unload':'Load');b.type='button';
  if(m.state==='loaded'&&inUse.has(m.id))b.disabled=true;
  b.addEventListener('click',()=>act({action:m.state==='loaded'?'unload':'load',model:m.id},(m.state==='loaded'?'Unload ':'Load ')+m.id));
  row.append(b);body.append(row);
 }
 if(!data.lm_studio_reachable)setStatus('LM Studio not reachable',true);else setStatus(note||'Changes apply on the next turn.');
}
function open(){if(panel){panel.querySelector('button').focus();return;}trigger=button;
 panel=el('section');panel.id='biggyModelRoles';panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','false');panel.setAttribute('aria-label','Model roles');
 const bar=el('div','biggy-planner-workspace-bar');const back=el('button','biggy-planner-close-workspace','Close · Back to Biggy');back.type='button';back.addEventListener('click',()=>close());
 bar.append(el('b',null,'MODEL ROLES'),back);
 panel.append(bar,el('p','mr-status','Reading models…'),el('div','mr-body'));
 panel.querySelector('.mr-status').setAttribute('role','status');
 panel.addEventListener('keydown',ev=>{if(ev.key==='Escape'){ev.preventDefault();ev.stopPropagation();close();}});
 document.body.append(panel);document.dispatchEvent(new Event('biggy-monitor-pane-change'));back.focus({preventScroll:true});render();
}
const style=document.createElement('style');style.textContent=`#biggyModelRoles{position:fixed;top:90px;right:22px;width:min(620px,calc(100vw - 28px));max-height:calc(100dvh - 110px);overflow:auto;z-index:200000;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;color:#d7e4ec;box-shadow:0 15px 80px rgba(0,0,0,.55);font:12px ui-monospace,SFMono-Regular,Menlo,monospace}#biggyModelRoles .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);font-size:11px}#biggyModelRoles button,#biggyModelRoles select{min-height:34px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:5px 8px;font:11px inherit}#biggyModelRoles button{cursor:pointer}#biggyModelRoles button:disabled{opacity:.4;cursor:default}#biggyModelRoles .mr-body{padding:4px 14px 14px}#biggyModelRoles .mr-role{display:grid;grid-template-columns:1.1fr 1.6fr 1fr auto;gap:8px;align-items:center;margin:10px 0}#biggyModelRoles .mr-name span{display:block;color:#7f98a5;font-size:10px}#biggyModelRoles .mr-model{display:grid;grid-template-columns:1.6fr 1.4fr auto;gap:8px;align-items:center;margin:6px 0}#biggyModelRoles .mr-state{color:#7f98a5}#biggyModelRoles h4{margin:16px 0 6px;font-size:11px;color:#9db6c2}#biggyModelRoles .mr-status,#biggyModelRoles .mr-note{margin:10px 14px;color:#9db6c2;font-size:11px}#biggyModelRoles .mr-bad{color:#ff9b8f}@media(max-width:560px){#biggyModelRoles .mr-role{grid-template-columns:1fr 1fr}}`;document.head.append(style);
function mount(){const profile=typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 if(profile!=='biggy'||!row){if(button&&!button.hidden)button.hidden=true;if(panel)close({focus:false});return;}
 if(!button){button=document.createElement('button');button.type='button';button.id='biggySettingsModelRoles';button.className='biggy-settings-session-control';button.textContent='Model Roles';button.addEventListener('click',open);}
 if(button.hidden)button.hidden=false;if(button.parentElement!==row)row.append(button);
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
window.addEventListener('pagehide',()=>{observer.disconnect();close({focus:false});});window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();});mount();
})();
