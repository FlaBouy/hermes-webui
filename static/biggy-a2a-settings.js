/* A2A agent network pane (Biggy A2A build, step 7; Rick 2026-11-19).
   Opens from the Settings session controls. Shows every node and what it allows, this machine's
   toggles, the seat inboxes on this machine and the node's recent calls. Data comes only from
   /api/biggy-a2a/ on the Biggy server; the page never calls a node itself.
   exec and headless are shown but cannot be changed here. */
(()=>{'use strict';
const api='/api/biggy-a2a/';
const schema='biggy.a2a.settings.v1';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
const labels={ask:'Ask the model',status:'Status report',seats:'Seat inboxes',exec:'Run commands',headless:'Headless seats'};
let button=null,panel=null,body=null,status=null,trigger=null,queued=false,loading=false,data=null;
/* A node with Status report switched off still answers: it is up, it just gives no details. */
function statusOff(node){return !!node.status_off||(!node.up&&/switched off/.test(node.error||''));}
function isUp(node){return !!node.up||statusOff(node);}
function profile(){return typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');}
function el(tag,cls,text){const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;}
function closePanel({focus=true}={}){panel?.remove();panel=body=status=null;if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
function say(text){if(status)status.textContent=text;}
async function load(fresh){
 if(loading||!panel)return;loading=true;say('Reading the nodes…');
 try{
  const response=await fetch(api+'overview'+(fresh?'?fresh=1':''),{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
  let next=null;try{next=await response.json();}catch{throw Error('the Biggy server gave no answer; it may be restarting');}
  if(next?.schema!==schema)throw Error('the Biggy server gave no A2A answer');
  if(!response.ok||!next.ok)throw Error(next.error||'unavailable');
  data=next;render();
  const up=data.nodes.filter(isUp).length;
  say(up+' of '+data.nodes.length+' nodes up · read '+data.generated);
 }catch(error){say('A2A is unavailable: '+(error?.name==='TimeoutError'?'no answer in 20 seconds':error?.message||'no answer')+'. Refresh to retry.');}
 finally{loading=false;}
}
async function flip(name,value,control){
 control.disabled=true;say('Changing '+labels[name]+'…');
 try{
  const response=await fetch(api+'toggle',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,value}),signal:AbortSignal.timeout(15000)});
  let result=null;try{result=await response.json();}catch{throw Error('the Biggy server gave no answer; it may be restarting. Refresh to see how the toggle stands');}
  if(!response.ok||!result?.ok)throw Error(result?.error||'not changed');
  say(labels[name]+' is now '+(value?'on':'off')+' on this machine.');
  loading=false;await load(true);
 }catch(error){say('Not changed: '+(error?.message||'no answer'));control.disabled=false;}
}
function section(title,note){const box=el('section','biggy-a2a-section');const head=el('h3','',title);box.append(head);if(note)box.append(el('p','biggy-a2a-note',note));return box;}
function toggleRow(node){
 const row=el('div','biggy-a2a-toggles');
 const live=node.this&&data.toggles?data.toggles:node.toggles||{};
 for(const name of Object.keys(labels)){
  if(!(name in live))continue;
  const on=!!live[name],locked=data.locked.includes(name);
  if(node.this&&data.toggles&&!locked){
   const control=el('button','biggy-a2a-toggle'+(on?' is-on':''),labels[name]+' · '+(on?'on':'off'));
   control.type='button';control.setAttribute('aria-pressed',String(on));control.title='Turn '+labels[name]+' '+(on?'off':'on')+' on this machine';
   control.addEventListener('click',()=>void flip(name,!on,control));row.append(control);
  }else{
   const chip=el('span','biggy-a2a-toggle is-fixed'+(on?' is-on':''),labels[name]+' · '+(on?'on':'off')+(locked?' · locked':''));
   chip.title=locked?'Stays off until Rick says':'Can only be changed on that machine';row.append(chip);
  }
 }
 return row;
}
function render(){
 if(!body||!data)return;body.replaceChildren();
 const nodes=section('NODES','Toggles on this machine can be changed here. Other machines are changed at that machine. Run commands and Headless seats are locked off.');
 const grid=el('div','biggy-a2a-grid');
 for(const node of data.nodes){
  const off=statusOff(node),up=isUp(node);
  const card=el('article','biggy-a2a-card'+(up?'':' is-down'));
  const head=el('div','biggy-a2a-card-head');const dot=el('span','biggy-a2a-dot');dot.setAttribute('aria-hidden','true');
  head.append(dot,el('b','',node.name.toUpperCase()),el('span','biggy-a2a-state',up?'up':'down'));
  if(node.this)head.append(el('span','biggy-a2a-here','this machine'));
  card.append(head);
  if(off){
   card.append(el('div','biggy-a2a-line','Status report is switched off, so this node gives no details.'+(node.this?' Turn it back on below.':' It is turned back on at that machine.')));
   if(node.this&&data.toggles)card.append(toggleRow(node));
  }else if(node.up){
   card.append(el('div','biggy-a2a-line',[node.host,node.platform].filter(Boolean).join(' · ')));
   const disk=typeof node.disk_free_gb==='number'&&typeof node.disk_total_gb==='number'?'Disk '+Math.round(node.disk_free_gb)+' of '+Math.round(node.disk_total_gb)+' GB free':'';
   card.append(el('div','biggy-a2a-line',[disk,'LM Studio '+(node.lm_reachable?'reachable':'not reachable')].filter(Boolean).join(' · ')));
   card.append(toggleRow(node));
  }else card.append(el('div','biggy-a2a-line',node.error||'No status report.'));
  card.append(el('div','biggy-a2a-url',node.url));
  grid.append(card);
 }
 nodes.append(grid);
 const inbox=section('SEAT INBOXES ON THIS MACHINE','Tasks waiting for the Claude or GPT session here. A session answers them when it is active.');
 for(const seat of data.inboxes){
  const box=el('div','biggy-a2a-seat');box.append(el('b','',seat.seat.toUpperCase()+' · '+(seat.error?'unavailable':seat.waiting.length+' waiting')));
  if(seat.error)box.append(el('div','biggy-a2a-line',seat.error));
  for(const item of seat.waiting){const line=el('div','biggy-a2a-task');line.append(el('span','biggy-a2a-from','from '+item.from),el('span','',item.text));line.title='Task '+item.task_id;box.append(line);}
  inbox.append(box);
 }
 const calls=section('RECENT CALLS TO THIS NODE','Newest first. Each refresh of this pane adds one status read per node.');
 if(!data.calls.length)calls.append(el('div','biggy-a2a-line','No calls recorded.'));
 else{
  const table=el('table','biggy-a2a-calls');const head=el('tr');for(const name of ['Time','Caller','Skill','Result','Secs','Note'])head.append(el('th','',name));table.append(head);
  for(const call of data.calls){const row=el('tr');for(const value of [call.ts.replace('T',' ').slice(0,19),call.peer,call.skill,call.result,typeof call.secs==='number'?call.secs.toFixed(1):'',call.note])row.append(el('td','',value));table.append(row);}
  calls.append(table);
 }
 body.append(nodes,inbox,calls);
}
function openPanel(returnFocus=null){
 if(panel){panel.querySelector('#biggyA2AClose').focus();return true;}
 trigger=returnFocus?.isConnected?returnFocus:document.activeElement;
 panel=el('section','biggy-planner-workspace');panel.id='biggyA2AWorkspace';panel.setAttribute('role','region');panel.setAttribute('aria-label','A2A agent network');
 const bar=el('div','biggy-planner-workspace-bar');
 const refresh=el('button','biggy-settings-session-control','Refresh');refresh.type='button';refresh.addEventListener('click',()=>void load(true));
 const back=el('button','biggy-planner-close-workspace','Close · Back to Biggy');back.type='button';back.id='biggyA2AClose';back.addEventListener('click',()=>closePanel());
 bar.append(el('b','','A2A AGENT NETWORK'),refresh,back);
 status=el('div','biggy-a2a-status');status.setAttribute('role','status');
 body=el('div','biggy-a2a-body');
 panel.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();closePanel();}});
 panel.append(bar,status,body);document.body.append(panel);back.focus({preventScroll:true});
 data=null;void load(false);return true;
}
const style=document.createElement('style');style.textContent=`#biggyA2AWorkspace{position:fixed;inset:76px 14px 16px;z-index:200000;display:flex;flex-direction:column;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;overflow:hidden;box-shadow:0 15px 80px rgba(0,0,0,.55);color:#d7e4ec;font:12px ui-monospace,SFMono-Regular,Menlo,monospace}
@media(min-width:801px){body.biggy-brand.biggy-left-conversation-visible #biggyA2AWorkspace{left:var(--biggy-dialogue-centre-left)}}
#biggyA2AWorkspace .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);flex:none;font-size:11px;letter-spacing:.12em}
#biggyA2AWorkspace .biggy-planner-workspace-bar b{margin-right:auto}
#biggyA2AWorkspace .biggy-planner-close-workspace{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 12px;font:11px inherit;cursor:pointer;letter-spacing:.08em}
#biggyA2AWorkspace button:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}
#biggyA2AWorkspace .biggy-a2a-status{padding:5px 12px;font-size:11px;color:#9db6c2;flex:none}
#biggyA2AWorkspace .biggy-a2a-body{flex:1;min-height:0;overflow:auto;padding:4px 12px 16px}
#biggyA2AWorkspace .biggy-a2a-section{margin-top:12px}
#biggyA2AWorkspace h3{margin:0 0 4px;font:600 11px inherit;letter-spacing:.14em;color:#62dbff}
#biggyA2AWorkspace .biggy-a2a-note{margin:0 0 8px;color:#9db6c2;font-size:11px}
#biggyA2AWorkspace .biggy-a2a-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px}
#biggyA2AWorkspace .biggy-a2a-card,#biggyA2AWorkspace .biggy-a2a-seat{border:1px solid rgba(98,219,255,.22);border-radius:6px;background:#070c13;padding:9px 10px}
#biggyA2AWorkspace .biggy-a2a-seat{margin-bottom:8px}
#biggyA2AWorkspace .biggy-a2a-card.is-down{border-color:rgba(255,107,107,.5)}
#biggyA2AWorkspace .biggy-a2a-card-head{display:flex;align-items:center;gap:8px;margin-bottom:6px;letter-spacing:.08em}
#biggyA2AWorkspace .biggy-a2a-dot{width:8px;height:8px;border-radius:50%;background:#4ade80;flex:none}
#biggyA2AWorkspace .is-down .biggy-a2a-dot{background:#ff6b6b}
#biggyA2AWorkspace .biggy-a2a-state{color:#9db6c2}
#biggyA2AWorkspace .biggy-a2a-here{margin-left:auto;color:#62dbff;font-size:10px;letter-spacing:.1em;text-transform:uppercase}
#biggyA2AWorkspace .biggy-a2a-line{color:#b9cad3;margin:2px 0;overflow-wrap:anywhere}
#biggyA2AWorkspace .biggy-a2a-url{color:#6f8794;font-size:10px;margin-top:6px}
#biggyA2AWorkspace .biggy-a2a-toggles{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
#biggyA2AWorkspace .biggy-a2a-toggle{min-height:30px;display:inline-flex;align-items:center;padding:4px 9px;border-radius:5px;border:1px solid rgba(157,182,194,.35);background:#0a1118;color:#9db6c2;font:11px inherit}
#biggyA2AWorkspace button.biggy-a2a-toggle{cursor:pointer}
#biggyA2AWorkspace button.biggy-a2a-toggle:disabled{opacity:.5;cursor:default}
#biggyA2AWorkspace .biggy-a2a-toggle.is-on{border-color:rgba(74,222,128,.55);color:#bff5d0}
#biggyA2AWorkspace .biggy-a2a-toggle.is-fixed{border-style:dashed}
#biggyA2AWorkspace .biggy-a2a-task{display:flex;gap:10px;margin-top:6px;color:#d7e4ec;overflow-wrap:anywhere}
#biggyA2AWorkspace .biggy-a2a-from{color:#62dbff;flex:none}
#biggyA2AWorkspace .biggy-a2a-calls{width:100%;border-collapse:collapse;font-size:11px}
#biggyA2AWorkspace .biggy-a2a-calls th{text-align:left;color:#9db6c2;font-weight:400;padding:4px 8px 4px 0;border-bottom:1px solid rgba(98,219,255,.22)}
#biggyA2AWorkspace .biggy-a2a-calls td{padding:3px 8px 3px 0;border-bottom:1px solid rgba(98,219,255,.08);vertical-align:top;overflow-wrap:anywhere}`;
document.head.append(style);
function mount(){
 const current=profile();
 if(current!=='biggy'){if(button&&!button.hidden)button.hidden=true;if(panel)closePanel({focus:false});return;}
 const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 if(!row){return;}
 if(!button){button=el('button','biggy-settings-session-control','A2A');button.id='biggySettingsA2AOpen';button.type='button';button.title='Open the A2A agent network: nodes, toggles, inbox and recent calls';button.setAttribute('aria-label',button.title);button.addEventListener('click',()=>openPanel(button));}
 if(button.hidden)button.hidden=false;
 /* Placed once, at the end of the row, so it never contends with the controls that keep their own order. */
 if(button.parentElement!==row)row.append(button);
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},150);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
window.addEventListener('pagehide',()=>{observer.disconnect();closePanel({focus:false});});
window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();});
mount();
})();
