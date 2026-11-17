(function(){
"use strict";
  // Navigation is owned by this parent realm; closing Brief destroys its iframe.
  window.biggyBriefTaskNavigationContext = function () {
    if(typeof S==='undefined'||S.activeProfile!=='biggy')return null;
    return {profile:'biggy'};
  };
  window.__biggyOpenBriefKanbanTask = async function (payload) {
    const fail=message=>{if(typeof showToast==='function')showToast(message,'error');return {opened:false,message};};
    if(!window.biggyBriefTaskNavigationContext()||!payload||payload.profile!=='biggy'||payload.namespace!=='hermes_kanban'
      ||!['default','fleet-coordination'].includes(payload.board)||!/^t_[a-z0-9]+$/.test(payload.record_id||'')
      ||typeof payload.account_id!=='string'||!payload.account_id.startsWith(payload.board+':')
      ||typeof payload.title!=='string'||payload.title.length>240)return fail('This task identity could not be verified. Refresh Tasks.');
    if(typeof switchPanel!=='function'||typeof switchKanbanBoard!=='function'||typeof loadKanbanTask!=='function')return fail('Kanban is unavailable in this view.');
    try {
      const value=await api('/api/kanban/tasks/'+encodeURIComponent(payload.record_id)+'?board='+encodeURIComponent(payload.board));
      if(value.task?.id!==payload.record_id||value.task?.title!==payload.title||!window.biggyBriefTaskNavigationContext())return fail('The original task changed. Refresh Tasks before opening it.');
      let close=document.getElementById('biggyPlannerCloseWorkspace');
      if(close?.getAttribute('aria-label')==='Close Brief')close.click();
      close=document.getElementById('biggyPlannerCloseWorkspace');
      if(close?.getAttribute('aria-label')==='Close Workspace')close.click();
      document.getElementById('biggyTravelMapDialog')?.__biggySetCollapsed?.(true);
      await switchPanel('kanban');
      if(!window.biggyBriefTaskNavigationContext())return fail('The active profile changed. Reopen the task in its original profile.');
      await switchKanbanBoard(payload.board);
      await loadKanbanTask(payload.record_id);
      const preview=document.getElementById('kanbanTaskPreview');
      const title=preview?.querySelector('.kanban-task-preview-title')?.textContent;
      if(title!==payload.title||!preview.getBoundingClientRect().width||!document.getElementById('panelKanban')?.classList.contains('active'))return fail('Kanban did not show this task. Open Kanban from the main toolbar and try again.');
      return {opened:true,record_id:payload.record_id,board:payload.board};
    }catch(_){return fail('This task could not be opened in Kanban. No task changes were made.');}
  };


})();
