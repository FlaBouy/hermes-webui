/* Isolated candidate. Parent owns this controller: Workspace may be destroyed. */
export function createWorkActions({parent,captureContext,getWorkspace,closeDaily,returnToDaily,draftGuard=()=>false}) {
 let returnTicket=null,busy=false;
 const same=(a,b)=>!!a&&!!b&&a.profile==='biggy'&&b.profile===a.profile&&b.session_id===a.session_id;
 const fail=message=>({opened:false,message});
 const valid=r=>r&&r.ref&&['hermes_kanban','worker_task','scheduled_job'].includes(r.ref.namespace)&&['namespace','account_id','id'].every(k=>typeof r.ref[k]==='string'&&r.ref[k].length>0&&r.ref[k].length<=256)&&typeof r.title==='string'&&r.title.length>0&&r.title.length<=240;
 return {
  async open(row,{day,dirty=false}={}) {
   if(busy)return fail('A task is already opening.');
   if(!valid(row)||!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(day||''))return fail('Refresh this work item before opening it.');
   if(dirty||draftGuard())return fail('Save or keep your current Planner edit before leaving it.');
   const context=captureContext();if(context?.profile!=='biggy'||!context.session_id)return fail('Reopen Daily Planner in its original Biggy conversation.');
   busy=true;
   try {
    if(row.ref.namespace==='hermes_kanban') {
     if(!['default','fleet-coordination'].includes(row.board)||!row.ref.account_id.startsWith(row.board+':')||!/^t_[a-z0-9]+$/.test(row.ref.id))return fail('Original task identity is unavailable.');
     if(typeof parent.__biggyOpenBriefKanbanTask!=='function')return fail('Kanban is unavailable. Open it from the main toolbar.');
     returnTicket={context,day};
     const result=await parent.__biggyOpenBriefKanbanTask({profile:'biggy',namespace:'hermes_kanban',account_id:row.ref.account_id,record_id:row.ref.id,board:row.board,title:row.title});
     if(!same(context,captureContext())){returnTicket=null;return fail('The Biggy conversation changed. Reopen the original task.');}
     if(result?.opened!==true){returnTicket=null;return fail(result?.message||'The original task did not open.');}
     return {opened:true,kind:'kanban',record_id:row.ref.id};
    }
    const workspace=getWorkspace(context),input=workspace?.document?.getElementById('command-input');
    if(!input)return fail('Open Workspace to review this work item.');
    if(String(input.value||'').trim())return fail('Your existing Ask Biggy draft is preserved. Keep or clear it before reviewing this item.');
    const prompt='Review task: '+row.title+'\nSource: '+JSON.stringify(row.ref)+'\nRecorded state: '+row.status+'; held: '+(row.held?'yes':'no')+'. Recommend owner disposition. Do not start held work.';
    // Existing Ask Biggy accepts bounded questions. Never trim source identity.
    if(prompt.length>400)return fail('This context exceeds the current review limit. Open its original source; no draft was changed.');
    if(!same(context,captureContext()))return fail('The Biggy conversation changed.');
    closeDaily();input.value=prompt;input.dispatchEvent(new workspace.Event('input',{bubbles:true}));
    returnTicket={context,day};
    return {opened:true,kind:'review_draft',sent:false};
   }finally{busy=false;}
  },
  async back() {
   if(!returnTicket)return fail('No Planner return is pending.');
   if(!same(returnTicket.context,captureContext()))return fail('Return to the original Biggy conversation before reopening this Planner.');
   const ticket=returnTicket;
   const result=await returnToDaily(ticket); // Existing parent Workspace opener + Daily trigger; no reload.
   if(result?.opened!==true)return fail(result?.message||'Planner could not reopen. Use Workspace → Daily.');
   returnTicket=null;return {opened:true,day:ticket.day};
  },
  close(){returnTicket=null;return {closed:true};}
 };
}
