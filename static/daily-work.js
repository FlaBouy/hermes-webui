import {mountWorkReview} from '/static/daily-work-review.js?v=planner-actions-20261025';
/* Read-only projection in existing Daily form. Source records own all actions. */
export function workGroup(row,now=Date.now()) {
 const updated=Date.parse(row.source_updated_at||''),fresh=Number.isFinite(updated)&&now-updated>=0&&now-updated<=120000;
 if(row.namespace==='scheduled_job'&&!row.held)return 'Needs attention';
 if(fresh&&['running','active','in_progress'].includes(row.source_status))return 'Current work';
 return row.needs_review?'Earlier held / unfinished':'Held / unfinished';
}
/* A saved review resolves only this exact source version; original work stays untouched. */
export function unfinishedRows(rows){return rows.filter(row=>!(row.owner_decision_current===true&&row.owner_decision?.decision==='reviewed'&&typeof row.source_version==='string'&&row.source_version.length>0&&row.source_version===row.owner_decision.source_version));}
export function workLabel(row){return typeof row.title==='string'?row.title:String(row.text||'').split(' | ')[0];}
export function workRequest(row){return{ref:row.source_reference,title:workLabel(row),board:row.board,status:row.source_status||row.status,held:row.held===true};}
export function qualifyWork(packet,day){
 if(packet?.schema!=='biggy.daily.work.v1'||packet.profile!=='biggy'||packet.date!==day||typeof packet.binding_id!=='string'||!['ready','partial','unavailable'].includes(packet.state)||!Array.isArray(packet.rows)||packet.rows.length>500)throw Error('Ongoing work is unavailable. Refresh to try again.');
 const ids=new Set();for(const row of packet.rows){if(!['hermes_kanban','worker_task','scheduled_job'].includes(row.namespace)||row.source_reference?.namespace!==row.namespace||typeof row.source_id!=='string'||ids.has(row.source_id)||!workLabel(row))throw Error('Work identity changed. Refresh to try again.');ids.add(row.source_id);}return packet;
}
async function parentActions(win){
 const host=win.parent;
 if(host===win||host.location.origin!==win.location.origin)throw Error('Open Daily Planner in Biggy Workspace to review this task.');
 if(typeof host.__biggyOpenDailyWork!=='function'){
  if(!host.__biggyDailyWorkLoading)host.__biggyDailyWorkLoading=new Promise((resolve,reject)=>{const script=host.document.createElement('script');script.type='module';script.src='/static/daily-work-parent.js?v=planner-work-20261024';script.onload=resolve;script.onerror=()=>reject(Error('Task review is unavailable. Refresh Workspace to try again.'));host.document.head.append(script);});
  await host.__biggyDailyWorkLoading;
 }
 if(typeof host.__biggyOpenDailyWork!=='function')throw Error('Task review is unavailable. Refresh Workspace to try again.');
 return host;
}
export function mountDailyWork({paper,dialog,dateInput,document:doc=paper.ownerDocument,win=doc.defaultView,fetcher=win.fetch.bind(win)}){
 const el=(tag,text)=>{const n=doc.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
 const section=el('section'),title=el('h2','UNFINISHED TASKS / REVIEWS'),status=el('p'),list=el('ul'),more=el('button','Show all'),refresh=el('button','Refresh work');section.className='daily-work';section.setAttribute('data-daily-ongoing-work','');status.setAttribute('role','status');more.type=refresh.type='button';section.append(title,status,list,more,refresh);
 section.id='daily-ongoing-work';title.tabIndex=-1;
 const jump=el('button','Unfinished work');jump.type='button';jump.disabled=true;jump.setAttribute('aria-controls',section.id);
 jump.onclick=()=>{section.scrollIntoView({block:'start'});title.focus({preventScroll:true});};
 const toolbar=dialog.querySelector('.daily-paper-toolbar');toolbar?.insertBefore(jump,toolbar.firstChild);
 paper.insertBefore(section,paper.querySelector('.daily-paper-notes'));let packet=null,expanded=false,generation=0,loadedDay=null,busy=false;
 function render(){
  list.replaceChildren();if(!packet)return;
  const rows=unfinishedRows(packet.rows).sort((a,b)=>{const order={'Needs attention':0,'Current work':1,'Held / unfinished':2,'Earlier held / unfinished':3};return (workGroup(a)==='Needs attention'?0:a.review_points?.length?1:2)-(workGroup(b)==='Needs attention'?0:b.review_points?.length?1:2)||order[workGroup(a)]-order[workGroup(b)]||workLabel(a).localeCompare(workLabel(b));});
  const shown=expanded?rows:rows.filter((r,i)=>i<5||workGroup(r)==='Needs attention'||r.review_points?.length);
  title.textContent='UNFINISHED TASKS / REVIEWS · '+rows.length+' items';jump.textContent='Unfinished work · '+rows.length;jump.disabled=false;
  more.hidden=shown.length===rows.length&&!expanded;more.textContent=expanded?'Show fewer':'Show all '+rows.length;
  for(const row of shown){const li=el('li'),label=el('strong',workLabel(row)),meta=el('small',workGroup(row)+(row.held?' · held':'')),action=el('button',row.namespace==='hermes_kanban'?'Open original task':'Review / decide'),message=el('p');action.type='button';message.setAttribute('role','status');li.setAttribute('data-work-source-key',row.source_id);li.append(label,meta);
   if(row.review_points?.length){const points=el('ul');points.className='daily-work-points';for(const point of row.review_points){const text=({'repair':'Needs work','verification':'Pending verification','unbuilt':'Not built','hold':'Held','decision':'Owner decision'}[point.stage]||'Review')+': '+point.text;points.append(el('li',text));}li.append(points);}
   if(row.owner_decision)li.append(el('small',(row.owner_decision_current?'Owner decision: ':'Earlier decision — source changed: ')+({'needs_work':'Needs more work','keep_held':'Keep held','reviewed':'Review complete'}[row.owner_decision.decision]||'Review')));
   li.append(action,message);list.append(li);
   action.onclick=async()=>{if(busy)return;if(row.namespace!=='hermes_kanban'){mountWorkReview({dialog,packet,row,trigger:action,onSaved:load});return;}busy=true;action.disabled=true;try{const day=dateInput.value,host=await parentActions(win);if(day!==dateInput.value)return;const result=await host.__biggyOpenDailyWork(workRequest(row),{day},win);if(!result?.opened)message.textContent=result?.message||'Task did not open. No changes were made.';}catch(error){message.textContent=error.message;}finally{busy=false;action.disabled=false;}};
   if(row.namespace==='hermes_kanban'){const review=el('button','Review / decide');review.type='button';review.onclick=()=>mountWorkReview({dialog,packet,row,trigger:review,onSaved:load});li.append(review);}
  }
 }
 async function load(){
  if(busy)return;const ticket=++generation,day=dateInput.value;loadedDay=day;packet=null;list.replaceChildren();jump.disabled=true;jump.textContent='Unfinished work · checking';status.textContent='Checking ongoing work…';
  try{const response=await fetcher('/api/biggy/pa/daily-goal?'+new URLSearchParams({date:day,view:'work'}),{credentials:'same-origin',cache:'no-store'});if(!response.ok)throw Error('Ongoing work unavailable. Refresh work to try again.');const value=qualifyWork(await response.json(),day);if(ticket!==generation||day!==dateInput.value)return;packet=value;status.textContent=value.state==='partial'?'Some work sources are unavailable; the list may be incomplete.':value.state==='unavailable'?'No work snapshot is available for this date.':'Held items stay paused. Earlier follow-ups are not active work.';render();}catch(error){if(ticket===generation){status.textContent=error.message;jump.textContent='Unfinished work · unavailable';jump.disabled=false;}}
 }
 more.onclick=()=>{expanded=!expanded;render();};refresh.onclick=load;dateInput.addEventListener('change',()=>{expanded=false;void load();});
 const observer=new win.MutationObserver(()=>{if(dialog.open&&(!packet||loadedDay!==dateInput.value))void load();});observer.observe(dialog,{attributes:true,attributeFilter:['open']});if(dialog.open)void load();
 return {section,refresh:load,destroy(){observer.disconnect();generation++;section.remove();jump.remove();}};
}
