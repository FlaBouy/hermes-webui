/* Existing Temporal pane, with a scoped owner decision entry alongside read-only history. */
(()=>{'use strict';
const destination='/temporal/namespaces/temporal-task-controller/workflows';
const decisions='/temporal/owner-actions';
const taskPattern=/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
let button=null,queued=false,attention=null,pending=0,refreshing=false,timer=0,lastProfile='';
let panel=null,frame=null,trigger=null,loadTimer=0,frameKey=null,watchTimer=0,loadEpoch=0,navigate=null;
function closePanel({focus=true}={}){clearTimeout(loadTimer);clearTimeout(watchTimer);loadEpoch++;if(frameKey&&frame?.contentWindow)try{frame.contentWindow.removeEventListener('keydown',frameKey);}catch{}frameKey=null;panel?.remove();panel=frame=null;if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
function openPanel(path=destination,returnFocus=null){
 const prefix=decisions+'#task=';
 if(path!==destination&&path!==decisions&&!(path.startsWith(prefix)&&taskPattern.test(path.slice(prefix.length))))return false;
 if(panel){navigate(path);panel.querySelector('button').focus();return true;}trigger=returnFocus?.isConnected?returnFocus:document.activeElement;panel=document.createElement('section');panel.id='biggyTemporalWorkspace';panel.className='biggy-planner-workspace';panel.setAttribute('role','region');panel.setAttribute('aria-label','Temporal workflow and owner decisions');
 const bar=document.createElement('div');bar.className='biggy-planner-workspace-bar';const title=document.createElement('b');title.textContent='TEMPORAL';const back=document.createElement('button');back.type='button';back.id='biggyTemporalClose';back.className='biggy-planner-close-workspace';back.textContent='Close · Back to Biggy';back.addEventListener('click',()=>closePanel());
 const history=document.createElement('button');history.type='button';history.className='biggy-settings-session-control';history.textContent='Workflow history';history.addEventListener('click',()=>openPanel(destination));
 const review=document.createElement('button');review.type='button';review.className='biggy-settings-session-control';review.textContent='Owner decisions';review.addEventListener('click',()=>openPanel(decisions));
 bar.append(title,history,review,back);
 const status=document.createElement('div');status.className='biggy-temporal-status';status.setAttribute('role','status');status.textContent='Loading task-controller workflows…';frame=document.createElement('iframe');frame.title='Temporal task-controller workflow dashboard';frame.setAttribute('sandbox','allow-scripts allow-same-origin allow-forms allow-downloads allow-popups allow-popups-to-escape-sandbox allow-modals');frame.referrerPolicy='same-origin';frame.src=path;
 const ownedFrame=frame,ownedPanel=panel;
 function inspect(epoch,deadline){
  if(epoch!==loadEpoch||frame!==ownedFrame||panel!==ownedPanel)return;
  try{
   const view=frame.contentWindow,doc=view.document,url=new URL(view.location.href);
   if(url.origin!==location.origin||!url.pathname.startsWith('/temporal/'))throw Error('navigation');
   if(url.pathname===decisions&&doc.getElementById('temporalOwnerDecisions')){status.textContent='Decisions on exact proposed releases';return;}
   const text=doc.body?.innerText||'';
   const workflowList=url.pathname.replace(/\/$/,'')===destination;
   const rows=doc.querySelectorAll('tr[data-testid="workflows-summary-configurable-table-row"]');
   const visible=node=>!!node?.getClientRects().length;
   if(workflowList&&[...rows].some(visible)){status.textContent='Temporal · workflow list loaded';return;}
   if(workflowList&&/no workflows|no results|no matching workflows/i.test(text)&&doc.querySelector('h1')){status.textContent='Temporal · no workflows match the current filters. Adjust filters or use Workflow history to retry.';return;}
   if(/failed to fetch|unable to load|something went wrong|internal server error|"error"\s*:|"message"\s*:/i.test(text))throw Error('unavailable');
   if(!workflowList&&doc.querySelector('#svelte h1,#svelte main')){status.textContent='Temporal · native view loaded';return;}
   if(Date.now()>=deadline){status.textContent='Temporal did not finish loading. Use Workflow history to retry; Close returns to Biggy.';return;}
   watchTimer=setTimeout(()=>inspect(epoch,deadline),200);
  }catch{status.textContent='Temporal is unavailable. Use Workflow history to retry; Close returns to Biggy.';}
 }
 navigate=function(target){clearTimeout(loadTimer);clearTimeout(watchTimer);loadEpoch++;status.textContent=target.startsWith(decisions)?'Loading owner decisions…':'Loading task-controller workflows…';frame.src=target;loadTimer=setTimeout(()=>{if(panel===ownedPanel)status.textContent='Temporal did not finish loading. Use Workflow history to retry; Close returns to Biggy.';},20000);};
 frame.addEventListener('load',()=>{if(frame!==ownedFrame||panel!==ownedPanel)return;clearTimeout(loadTimer);clearTimeout(watchTimer);const epoch=++loadEpoch;
  try{if(frameKey)frame.contentWindow.removeEventListener('keydown',frameKey);frameKey=e=>{if(e.key==='Escape'){e.preventDefault();closePanel();}};frame.contentWindow.addEventListener('keydown',frameKey);}catch{}
  inspect(epoch,Date.now()+20000);
 });
 panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();closePanel();}});panel.append(bar,status,frame);document.body.append(panel);loadTimer=setTimeout(()=>{if(panel)status.textContent='Temporal is taking longer than expected. Close returns to Biggy.';},20000);back.focus({preventScroll:true});return true;}
const style=document.createElement('style');style.textContent=`#biggyTemporalWorkspace{position:fixed;inset:76px 14px 16px;z-index:200000;display:flex;flex-direction:column;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;overflow:hidden;box-shadow:0 15px 80px rgba(0,0,0,.55)}#biggyTemporalWorkspace .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);flex:none;color:#d7e4ec;font:11px ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:.12em}#biggyTemporalWorkspace .biggy-planner-close-workspace{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 12px;font:11px inherit;cursor:pointer;letter-spacing:.08em}#biggyTemporalWorkspace .biggy-planner-close-workspace:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}#biggyTemporalWorkspace iframe{flex:1;min-height:0;width:100%;border:0;background:#04050a}#biggyTemporalWorkspace .biggy-temporal-status{padding:5px 12px;font:11px ui-monospace,monospace;color:#9db6c2}`;document.head.append(style);

(window.BiggyOperationsViews ||= {}).temporal=Object.freeze({open:guard=>{if(!guard()||profile()!=='biggy')throw Error('temporal_unavailable');return openPanel();},close:guard=>{if(!guard()||profile()!=='biggy')throw Error('temporal_unavailable');closePanel();}});
function profile(){return typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');}
function renderAttention(){
 const rail=document.querySelector('#biggyTopRailGroup > .biggy-cockpit-strip');
 if(profile()!=='biggy'||!rail||!pending){attention?.remove();return;}
 if(!attention){
  attention=document.createElement('button');attention.type='button';attention.id='biggyTemporalOwnerAttention';
  attention.className='biggy-fleet-machine is-busy';
  const dot=document.createElement('span');dot.className='biggy-fleet-state';dot.setAttribute('aria-hidden','true');
  attention.append(dot,document.createElement('span'));
  attention.addEventListener('click',()=>openPanel(decisions));
 }
 const label='Temporal ('+pending+')';
 if(attention.lastElementChild.textContent!==label)attention.lastElementChild.textContent=label;
 attention.setAttribute('aria-label',pending+' Temporal owner decisions pending');
 if(attention.parentElement!==rail)rail.append(attention);
}
async function refreshAttention(){
 if(refreshing||profile()!=='biggy'||document.hidden)return;
 refreshing=true;
 try{
  const response=await fetch(decisions+'/pending',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(5500)});
  if(!response.ok)throw Error('unavailable');
  const data=await response.json();
  if(profile()!=='biggy'||data.schema!=='biggy.temporal.owner-actions.v1'||!Array.isArray(data.items)||data.items.length>20)throw Error('scope');
  pending=data.items.filter(item=>item?.state==='AWAITING_OWNER').length;
 }catch{pending=0;}finally{refreshing=false;renderAttention();}
}
function mount(){
 const current=profile();
 if(current!=='biggy')pending=0;
 if(current!==lastProfile){lastProfile=current;if(current==='biggy')void refreshAttention();}
 renderAttention();
 const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 const paperclip=document.getElementById('biggySettingsPaperclipOpen'),nats=document.getElementById('fleetNatsStatusToggle');
 if(current!=='biggy'){if(button&&!button.hidden)button.hidden=true;if(panel)closePanel({focus:false});return;}
 if(!row||paperclip?.parentElement!==row||nats?.parentElement!==row){if(button&&!button.hidden)button.hidden=true;return;}
 if(!button){button=document.createElement('button');button.id='biggySettingsTemporalOpen';button.type='button';button.className='biggy-settings-session-control';button.textContent='Temporal';button.title='Open Temporal task-controller workflows inside Biggy';button.setAttribute('aria-label',button.title);button.addEventListener('click',()=>openPanel());}
 if(button.hidden)button.hidden=false;
 if(paperclip.nextElementSibling!==button)paperclip.after(button);
 if(button.nextElementSibling!==nats)button.after(nats);
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
window.addEventListener('pagehide',()=>{observer.disconnect();clearInterval(timer);pending=0;renderAttention();closePanel({focus:false});});
window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();startRefresh();});
function startRefresh(){clearInterval(timer);timer=setInterval(()=>void refreshAttention(),20000);void refreshAttention();}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)void refreshAttention();});
document.addEventListener('biggy:temporal-owner-decision-observed',()=>void refreshAttention());
document.addEventListener('biggy:temporal-task-request',event=>{
 const {taskId,returnFocus}=event.detail||{};
 if(profile()!=='biggy'||typeof taskId!=='string'||!taskPattern.test(taskId))return;
 if(openPanel(decisions+'#task='+taskId,returnFocus))event.preventDefault();
});
mount();startRefresh();
})();
