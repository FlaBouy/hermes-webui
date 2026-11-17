import {createWorkActions} from '/static/daily-work-actions.js?v=planner-work-20261024';
/* Candidate parent-side binding. Uses existing Workspace and Daily controls. */
export function createParentBinding(host,{sleep=ms=>new Promise(r=>setTimeout(r,ms)),attempts=50}={}) {
 const context=()=>host.biggyWorkspaceTaskReviewContext?.();
 const same=t=>{const c=context();return c?.profile==='biggy'&&c.session_id===t?.session_id};
 const failure=message=>({opened:false,message});
 function workspace() {
  try {
   const panel=host.document.getElementById('biggyPlannerWorkspace');
   const frames=[...(panel?.querySelectorAll('iframe')||[])].filter(f=>f.contentWindow?.location.origin===host.location.origin&&f.contentWindow.location.pathname==='/biggy-workspace/');
   if(frames.length!==1)return null;
   const frame=frames[0];return{frame,document:frame.contentDocument,win:frame.contentWindow,Event:frame.contentWindow.Event};
  }catch(_){return null;}
 }
 async function until(check,ticket){for(let n=0;n<attempts;n++){if(!same(ticket.context))return null;const value=check();if(value)return value;await sleep(40);}return null;}
 return {
  captureContext:context,
  getWorkspace:()=>workspace(),
  closeDaily(){const ws=workspace(),dialog=ws?.document.getElementById('workspace-daily-dialog');if(dialog?.open)dialog.close();},
  draftGuard(){
   const ws=workspace(),dialog=ws?.document.getElementById('workspace-daily-dialog');
   if(!ws||!dialog)return true;
   // Refuse navigation while an editor is open, including an empty edited field.
   if(dialog.querySelector('.daily-paper-goal')?.__dailyGoalHasUnsaved?.()||dialog.querySelector('.daily-paper-goal details[open]')||dialog.querySelector('.daily-office-entry:not([hidden])')||dialog.querySelector('.daily-appointment-entry:not([hidden])'))return true;
   return !!String(dialog.querySelector('.daily-paper-notes-box')?.value||'').trim();
  },
  async returnToDaily(ticket){
   if(!same(ticket.context))return failure('Return to the original Biggy conversation first.');
   let ws=workspace();
   if(!ws){
    const opener=host.document.getElementById('biggyPlannerOpenWorkspace');
    if(!opener||opener.disabled)return failure('Open Workspace from the Planner toolbar, then choose Daily.');
    opener.click(); // Existing parent-owned opener, never navigation/reload/new tab.
   }
   ws=await until(()=>{const w=workspace();return w?.document?.getElementById('workspace-daily-open')&&w.document.getElementById('workspace-daily-dialog')?w:null;},ticket);
   if(!ws)return failure('Workspace is not ready. Open Workspace → Daily; your work was not changed.');
   const date=ws.document.querySelector('input[aria-label="Daily date"]'),dialog=ws.document.getElementById('workspace-daily-dialog'),daily=ws.document.getElementById('workspace-daily-open');
   if(!date||!same(ticket.context))return failure('The original Daily Planner could not be verified.');
   date.value=ticket.day;date.dispatchEvent(new ws.Event('change',{bubbles:true}));
   if(!dialog.open)daily.click();
   if(!same(ticket.context)||!dialog.open||date.value!==ticket.day||dialog.getBoundingClientRect().width<=0)return failure('Daily Planner did not reopen visibly. Use Workspace → Daily.');
   // Any scroll restore is cosmetic. Never replay edits, task mutations or sends.
   const list=dialog.querySelector('[data-daily-ongoing-work]');if(list&&Number.isFinite(ticket.scrollTop))list.scrollTop=ticket.scrollTop;
   return {opened:true,day:ticket.day,iframe:ws.frame};
  }
 };
}

export function bindPlannerWorkActions(host,options={}) {
 const binding=createParentBinding(host,options);
 // Constructed in parent realm and retained there, not in the disposable iframe.
 return createWorkActions({parent:host,...binding});
}

// Loaded as a module in the persistent Biggy parent, never in disposable Workspace.
const host=window, binding=createParentBinding(host);
const actions=bindPlannerWorkActions(host);
async function ensureNativeNavigation(){
 if(typeof host.__biggyOpenBriefKanbanTask==='function')return;
 if(!host.__biggyBriefTaskNavigationLoading)host.__biggyBriefTaskNavigationLoading=new Promise((resolve,reject)=>{const script=host.document.createElement('script');script.src='/static/biggy-brief-task-navigation.js?v=task-navigation-v1';script.onload=resolve;script.onerror=()=>reject(Error('Task navigation unavailable.'));host.document.head.append(script);});
 await host.__biggyBriefTaskNavigationLoading;
}
let returnBar=null;
function offerReturn(native){
 returnBar?.remove();
 const target=native?host.document.getElementById('panelKanban'):binding.getWorkspace()?.document.getElementById('action-toolbar');
 if(!target)return;
 const doc=target.ownerDocument,bar=doc.createElement('div'),back=doc.createElement('button'),dismiss=doc.createElement('button'),status=doc.createElement('span');
 back.type=dismiss.type='button';back.textContent='Back to Daily Planner';dismiss.textContent='Dismiss return link';status.setAttribute('role','status');
 back.onclick=async()=>{back.disabled=true;try{const r=await actions.back();if(r.opened){bar.remove();returnBar=null;}else status.textContent=r.message;}catch(_){status.textContent='Planner could not reopen. Use Workspace → Daily.';}finally{back.disabled=false;}};
 dismiss.onclick=()=>{actions.close();bar.remove();returnBar=null;};bar.append(back,dismiss,status);target.prepend(bar);returnBar=bar;
}
host.__biggyOpenDailyWork=async(row,options,sourceWindow)=>{
 const ws=binding.getWorkspace(),context=binding.captureContext();
 if(!ws||ws.win!==sourceWindow||context?.profile!=='biggy')return{opened:false,message:'Open this task from the original Biggy Daily Planner.'};
 try{if(row?.ref?.namespace==='hermes_kanban')await ensureNativeNavigation();const result=await actions.open(row,options);if(result.opened)offerReturn(result.kind==='kanban');return result;}
 catch(_){return{opened:false,message:'Task navigation is unavailable. No task changes were made.'};}
};
