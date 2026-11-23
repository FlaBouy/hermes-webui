import {mountVisual as mountMenu} from './visual-menu.js?v=06c93605ca6f5965';
import {evidenceMeta,evidenceScopes,evidenceView,evidenceColor,overviewLayout} from './evidence-views.js?v=31968a502c777e3d';
import {openPhoneScreen} from './phone-screen.js?v=phone-dock-20261112';
import {dayKey} from './model.js';
import {LINE_H, layoutFlowchart, pickLatestPlan, wrapTitleLines} from './visual-chart.js?v=whiteboard-20260911';
const el=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n;};
const field=(label,value='',tag='input')=>{const wrap=el('label',label),input=el(tag);input.value=value;wrap.append(input);return {wrap,input};};
async function api(path,body){const r=await fetch('/api/biggy/pa/'+path,body?{method:'POST',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify(body)}:{});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
function button(label,fn,status){const b=el('button',label);b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){status.textContent=e.message;}finally{b.disabled=false;}};return b;}
const sample=()=>({title:'Project delivery',start:dayKey(new Date()),assumptions:['Example only. Durations use calendar days; review resource availability.'],tasks:[{id:'scope',title:'Confirm scope',days:2,depends:[],source:''},{id:'design',title:'Prepare design',days:3,depends:['scope'],source:''},{id:'review',title:'Review and approve',days:1,depends:['design'],source:''},{id:'delivery',title:'Delivery milestone',days:0,depends:['review'],source:''}]});
function download(value,name,type='application/json'){const u=URL.createObjectURL(new Blob([typeof value==='string'?value:JSON.stringify(value,null,2)],{type}));const a=el('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}

const ACTIVE_PLAN_KEY='argus.visual-plan.active.v1';

export function visualDraftScope(target=window){
 try{
  const parent=target.parent,frame=target.frameElement;
  if(!parent||parent===target||parent.location.origin!==target.location.origin
   ||target.location.pathname!=='/static/office-planner/index.html'
   ||!frame||!frame.isConnected||frame.ownerDocument!==parent.document
   ||frame.contentWindow!==target||typeof parent.biggyWorkspaceParentSessionId!=='function')return null;
  const sid=parent.biggyWorkspaceParentSessionId();
  return typeof sid==='string'&&sid?{profile:'biggy',session_id:sid}:null;
 }catch{return null;}
}

export async function requestVisualCoreDraft(body,{scope=visualDraftScope,generation,current,request}={}){
 const before=scope();
 if(!current()||!before||before.session_id!==body.session_id||generation()!==body.editor_generation)
  throw Error('The selected conversation or editable plan changed; draft not submitted.');
 const data=await request('visual-plans',body);
 const after=scope();
 if(!current()||!after||after.session_id!==body.session_id||generation()!==body.editor_generation
  ||data.profile!=='biggy'||data.session_id!==body.session_id||data.request_id!==body.request_id
  ||data.editor_generation!==body.editor_generation)
  throw Error('The selected conversation or editable plan changed; result was not applied.');
 return data;
}

export {layoutFlowchart, pickLatestPlan, wrapTitleLines};

function chart(plan,kind,availableWidth=1100){
 const ns='http://www.w3.org/2000/svg';
 const svg=document.createElementNS(ns,'svg');
 const add=(tag,attrs,text)=>{const n=document.createElementNS(ns,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!=null)n.textContent=text;svg.append(n);return n;};
 svg.setAttribute('role','img');
 svg.setAttribute('aria-label',`${kind} for ${plan.title}`);
 svg.classList.add('visual-plan-chart');

 if(kind==='Gantt'){
  const height=plan.tasks.length*66+45;
  svg.setAttribute('viewBox',`0 0 850 ${height}`);
  svg.style.width='100%';svg.style.minWidth='0';svg.style.height='auto';
  const width=480/Math.max(plan.duration,1);
  const positions=new Map(plan.tasks.map((r,i)=>[r.id,{x:300+r.start_day*width,y:i*66+34}]));
  for(const r of plan.tasks){
   const p=positions.get(r.id);
   add('text',{x:8,y:p.y+4,fill:'#e1f0f3','font-size':13},`${r.id} · ${r.title}`);
   if(r.days===0)add('path',{d:`M ${p.x} ${p.y-7} l 7 7 l -7 7 l -7 -7 Z`,fill:'#efc472'});
   else add('rect',{x:p.x,y:p.y-10,width:Math.max(3,r.days*width),height:20,rx:4,fill:'#55a99d'});
   add('text',{x:300,y:p.y+27,fill:'#a9c2cb','font-size':11},`${r.start_date} → ${r.finish_date} · ${r.days?r.days+' days':'milestone'}`);
  }
  return svg;
 }

 const friendly={...plan,tasks:plan.tasks.map(t=>({...t,title:evidenceMeta(t)?t.title.replace(/^(?:REFERENCE · )?(?:COMPLETE(?: \(source tests\))?|PENDING(?: \(partial\)| \(unreleased\))?|BLOCKED|ACTIVE) · /,''):t.title}))};
 const laid=layoutFlowchart(friendly);
 if(plan.evidence_scope==='overview')Object.assign(laid,overviewLayout(friendly,availableWidth,wrapTitleLines));
 const {positions,width,height}=laid;
 svg.setAttribute('viewBox',`0 0 ${width} ${height}`);
 svg.setAttribute('preserveAspectRatio','xMidYMin meet');
 svg.style.width=width+'px';svg.style.height=height+'px';svg.style.maxWidth='none';svg.style.minWidth='0';svg.style.display='block';

 if(plan.evidence_scope==='overview'){
  for(const edge of plan.hierarchy_edges){const a=positions.get(edge[0]),b=positions.get(edge[1]);if(!a||!b)continue;const x1=a.x+a.w/2,y1=a.y+a.h,x2=b.x+b.w/2,y2=b.y;const mid=(y1+y2)/2;const path=edge[0]==='__scope_root'?`M ${x1} ${y1} V ${y1+18} H 10 V ${y2-14} H ${x2} V ${y2}`:`M ${x1} ${y1} V ${mid} H ${x2} V ${y2}`;add('path',{d:path,fill:'none',stroke:'#7c9ba9','stroke-width':1.6,'stroke-dasharray':'5 4','data-hierarchy-edge':edge.join(':')});}
 }
 for(const r of plan.tasks){
  for(const dep of plan.evidence_scope==='overview'?[]:r.depends){
   const a=positions.get(dep),b=positions.get(r.id);if(!a||!b)continue;
   const x1=a.x+a.w,y1=a.y+a.h/2,x2=b.x,y2=b.y+b.h/2;
   const mid=x1+(x2-x1)/2;
   add('path',{d:`M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`,fill:'none',stroke:'#789aa8','stroke-width':1.8});
   add('polygon',{points:`${x2},${y2} ${x2-8},${y2-5} ${x2-8},${y2+5}`,fill:'#92dfd5'});
  }
 }
 for(const r of plan.tasks){
  const p=positions.get(r.id);if(!p)continue;
  const rounded=kind==='Flowchart'?14:4;
  add('rect',{x:p.x,y:p.y,width:p.w,height:p.h,rx:rounded,fill:evidenceColor(r),stroke:'#8bd6cd','stroke-width':1.5});
  const meta=evidenceMeta(r);const label=meta?.state==='accepted'||meta?.state==='accepted_source_tests'?'✓ Complete':meta?.state==='active'?'▶ Active':meta?.state?.startsWith('blocked')||['pending_review','pending_selection','pending_capability'].includes(meta?.state)?'! Blocked':'○ Pending';
  add('text',{x:p.x+10,y:p.y+16,fill:'#e9f3f8','font-size':11,'pointer-events':'none'},meta?.kind==='scope_group'&&meta.state==='active'?'▶ Active child':meta?label:r.id);
  const hit=add('rect',{x:p.x,y:p.y,width:p.w,height:p.h,fill:'transparent',tabindex:0,role:'button','aria-label':r.title,'data-task-id':r.id,'data-node-state':meta?.state||'pending'});hit.style.cursor='pointer';hit.onclick=()=>svg.dispatchEvent(new CustomEvent('planner-node-select',{detail:r,bubbles:true}));hit.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();hit.onclick();}};
  p.lines.forEach((line,i)=>add('text',{x:p.x+10,y:p.y+34+i*LINE_H,fill:'#e1f0f3','font-size':13,'pointer-events':'none'},line));
 }
 return svg;
}

function rememberActive(plan,saved){
 try{
  localStorage.setItem(ACTIVE_PLAN_KEY,JSON.stringify({
   savedAt:Date.now(),
   savedId:saved?.id||plan?.id||null,
   version:saved?.version||plan?.version||null,
   plan,
  }));
 }catch{/* ignore quota / private mode */}
}

function readActive(){
 try{
  const raw=localStorage.getItem(ACTIVE_PLAN_KEY);if(!raw)return null;
  const data=JSON.parse(raw);return data?.plan&&Array.isArray(data.plan.tasks)?data:null;
 }catch{return null;}
}

const visualRequestApi=api;

export function mountVisual({edit,reviewId='',getTasks=()=>[],workspace=false}={}){
 if(!workspace)return mountMenu({edit,reviewId,getTasks,workspace:false});
 const root=document.getElementById('visual-workspace');if(!root)return;
 if(typeof root._visualDispose==='function')root._visualDispose();
 let disposed=false;
 const isCurrent=()=>!disposed&&root._visualDispose===dispose&&board.parentNode===root&&board.isConnected;
 function dispose(){if(disposed)return;disposed=true;root.removeEventListener('input',markEditorChanged);root.removeEventListener('change',markEditorChanged);window.removeEventListener('resize',onResize);if(root._visualDispose===dispose)delete root._visualDispose;}
 root._visualDispose=dispose;
 async function api(path,body){if(!isCurrent())throw Error('Visual plan view closed; request not sent.');const data=await visualRequestApi(path,body);if(!isCurrent())throw Error('Visual plan view closed; result not applied.');return data;}
 const status=el('p');status.setAttribute('role','status');
 const prompt=field('Describe a plan or request a revision','','textarea');
 const title=field('Plan title'),start=field('Start date'),assumptions=field('Assumptions · one per line','','textarea');
 start.input.type='date';prompt.input.rows=3;prompt.input.maxLength=6000;
 const actions=el('div'),rows=el('div'),output=el('div'),choices=el('div'),history=el('select'),view=el('select');
 const board=el('div');board.className='visual-board';board.setAttribute('data-testid','visual-board');
 const boardStage=el('div');boardStage.className='visual-board-stage';
 const toolbar=el('div');toolbar.className='visual-board-toolbar';
 const position=el('p');position.className='board-current-position';const legend=el('div');legend.className='board-status-legend';legend.setAttribute('aria-label','Task status legend');for(const [state,text]of [['complete','✓ Complete'],['active','▶ Active'],['blocked','! Blocked'],['pending','○ Pending']]){const item=el('span',text);item.className='legend-'+state;legend.append(item);}
 const inspect=el('details'),inspectSummary=el('summary','Select a node for evidence and next action'),inspectBody=el('div');inspect.className='board-node-details';inspectBody.setAttribute('role','region');inspectBody.setAttribute('aria-label','Selected card details');inspectBody.tabIndex=-1;inspect.append(inspectSummary,inspectBody);
 function selectNode(selected){
  const t=plan.tasks.find(t=>t.id===selected.id)||evidenceView(plan,scope.value).tasks.find(t=>t.id===selected.id);if(!t)return;const m=evidenceMeta(t)||{};const children=plan.tasks.filter(x=>evidenceMeta(x)?.parent===t.id||(m.members||[]).includes(x.id));const accepted=children.filter(x=>['accepted','accepted_source_tests'].includes(evidenceMeta(x)?.state));const active=children.filter(x=>evidenceMeta(x)?.state==='active');
  const state=m.kind==='scope_group'?(m.state==='active'?'Active child present · this group is not fully accepted':'Pending · group acceptance remains open'):m.state==='accepted'?'Complete · named live/accepted child scope':m.state==='accepted_source_tests'?'Complete · isolated source tests only':m.state==='local_candidate'?'Pending · source ready, unreleased':m.state==='active'?(m.kind==='architecture_reference'?'In service within stated scope':'Active · existing source work executing'):m.state?.startsWith('blocked')||['pending_review','pending_selection','pending_capability'].includes(m.state)?'Blocked · specific gate below':'Pending · broader acceptance remains open';
  const delivered=m.state==='accepted'||m.state==='accepted_source_tests'?m.reason:accepted.length?'Accepted child scopes: '+accepted.map(x=>x.title.replace(/^COMPLETE(?: \(source tests\))? · /,'')).join('; ')+'. Other observed scope: '+m.reason:m.state==='local_candidate'?'Local tested repair only. '+m.reason:'Observed baseline / bounded work: '+m.reason;
  inspectBody.dataset.planId=plan.id||'';inspectBody.dataset.planVersion=String(plan.version||saved?.version||'draft');
  inspectSummary.textContent=t.title.replace(/^(?:COMPLETE(?: \(source tests\))?|PENDING(?: \(partial\)| \(unreleased\))?|BLOCKED|ACTIVE) · /,'');
  inspectBody.replaceChildren(el('h3',inspectSummary.textContent),el('p','Purpose: '+(m.purpose||m.reason||t.title)),el('p','State: '+state),el('p','Delivered: '+(m.completed||delivered)),el('p','Remaining: '+(m.remaining||m.next||'Review this step')),el('p','Problem / blocker: '+(['accepted','accepted_source_tests'].includes(m.state)?'No blocker within this accepted child scope; parent family may remain open.':(m.problem||m.reason))),el('p','Corrective action: '+(m.next||'Review this step')),el('p','Responsible owner: '+(m.owner||'Existing scope owner; see linked receipt')),el('p','Last verified: '+(m.verified||'Dated linked evidence; no fresh live claim')),el('p','Board: '+plan.title+' · '+(plan.id||'draft')),el('p','Board revision: '+(plan.version||saved?.version||'draft')+' · '+(plan.saved_at||'unsaved draft')));
  if(active.length)inspectBody.append(el('p','Current execution in this subflow: '+active.map(x=>x.title).join('; ')));
  const related=el('div');related.append(el('h4','Prerequisites / accepted child repairs'));
  for(const id of [...new Set([...t.depends,...children.map(x=>x.id)])]){const node=plan.tasks.find(x=>x.id===id);if(!node)continue;related.append(button(node.title,()=>{const option=evidenceScopes(plan).find(s=>(s.members||[]).includes(node.id));const group=option?.id||evidenceMeta(node)?.group;scope.value=[...scope.options].some(o=>o.value===group)?group:'all';render(plan);selectNode(node);},status));}
  if(!t.depends.length&&!children.length)related.append(el('p','No prerequisite or child nodes recorded.'));
  inspectBody.append(related,el('h4','Evidence'));
  for(const ref of m.evidence||[]){const text=el('p',ref);text.className='node-evidence-reference';inspectBody.append(text);}
  const revisions=el('details');revisions.append(el('summary','Revision history for this card'));
  for(const option of history.options){if(!option.value)continue;const p=JSON.parse(option.value);if(p.id!==saved?.id)continue;const old=p.tasks.find(x=>x.id===t.id);if(!old)continue;const prior=evidenceMeta(old);revisions.append(button(`Revision ${p.version} · ${prior?.state||'recorded'} · ${p.saved_at||'date unavailable'}`,()=>{saved=p;show(p);selectNode(old);},status));}
  inspectBody.append(revisions,el('small','Stable reference: '+t.id));inspect.open=true;inspectBody.focus({preventScroll:true});if(workspace)requestAnimationFrame(fitBoard);
 }
 output.addEventListener('planner-node-select',e=>selectNode(e.detail));
 const scope=el('select');scope.setAttribute('aria-label','Board subflow');scope.onchange=()=>{if(plan)render(plan);};
 output.className='visual-board-output';
 let plan=null,saved=null,busy=false,scale=1,editOpen=!workspace,editorGeneration=0,pendingDraft=null;
 function markEditorChanged(){editorGeneration++;}
 root.addEventListener('input',markEditorChanged);
 root.addEventListener('change',markEditorChanged);
 function clearSelection(){const focused=inspect.contains(document.activeElement);inspect.open=false;inspectBody.replaceChildren();delete inspectBody.dataset.planId;delete inspectBody.dataset.planVersion;inspectSummary.textContent='Select a node for evidence and next action';inspect.scrollTop=0;inspectBody.scrollTop=0;if(focused)history.focus({preventScroll:true});}

 const kinds=workspace?['Flowchart','Dependencies']:['Flowchart','Dependencies','Gantt'];
 for(const k of kinds)view.append(new Option(k,k));
 view.value='Flowchart';

 const read=()=>{if(!plan)throw Error('Create or load a plan first');return {...plan,title:title.input.value,start:start.input.value,assumptions:assumptions.input.value.split('\n').filter(Boolean),review_project_id:reviewId,tasks:[...rows.children].map(row=>({id:row.querySelector('[name=id]').value,title:row.querySelector('[name=title]').value,days:Number(row.querySelector('[name=days]').value),depends:row.querySelector('[name=depends]').value.split(',').map(s=>s.trim()).filter(Boolean),source:row.querySelector('[name=source]').value}))};};

 function applyScale(){
  const svg=output.querySelector('svg');if(!svg)return;
  const [, , w,h]=(svg.getAttribute('viewBox')||'0 0 720 280').split(/\s+/).map(Number);
  svg.style.transform='none';svg.style.width=(w*scale)+'px';svg.style.height=(h*scale)+'px';output.style.width=(w*scale)+'px';output.style.height=(h*scale)+'px';
 }

 function fitBoard(){
  let svg=output.querySelector('svg');if(!svg)return;
  const readableOverview=scope.value==='overview'&&evidenceScopes(plan||{tasks:[]}).length;
  const targetWidth=Math.max(620,boardStage.clientWidth-24);
  if(readableOverview&&Math.abs(Number(svg.getAttribute('viewBox').split(/\s+/)[2])-targetWidth)>1){output.replaceChildren(chart(evidenceView(plan,'overview'),view.value,targetWidth));svg=output.querySelector('svg');}
  const vb=(svg.getAttribute('viewBox')||'0 0 720 280').split(/\s+/).map(Number);
  const [, , vw, vh]=vb;
  const top=boardStage.getBoundingClientRect().top;const gap=parseFloat(getComputedStyle(board).rowGap)||0;const footer=[inspect,status].reduce((h,n)=>{const css=getComputedStyle(n);return h+n.getBoundingClientRect().height+(parseFloat(css.marginTop)||0)+(parseFloat(css.marginBottom)||0)+gap;},0);const bottom=Math.min(document.documentElement.clientHeight,root.getBoundingClientRect().bottom,board.getBoundingClientRect().bottom);const available=Math.max(80,bottom-top-footer-8);boardStage.style.height=available+'px';boardStage.style.flex='0 0 '+available+'px';
  const rect=boardStage.getBoundingClientRect();
  if(!vw||!vh||!rect.width||!rect.height){scale=1;applyScale();return;}
  const overview=readableOverview;
  scale=overview?Math.max(12/13,Math.min(1,(boardStage.clientWidth-24)/vw)):Math.max(0.01,Math.min(1,(boardStage.clientWidth-24)/vw,(boardStage.clientHeight-24)/vh));boardStage.scrollTop=0;boardStage.scrollLeft=0;
  applyScale();
  status.textContent=overview?`Readable overview · ${Math.round(scale*100)}%`+((vh*scale>boardStage.clientHeight-24||vw*scale>boardStage.clientWidth-24)?' · Scroll to remaining branches':' · Full scope visible'):`Fit · ${Math.round(scale*100)}%`;
 }

 function render(p){
  const scopes=evidenceScopes(p),prior=scope.value;scope.replaceChildren(...scopes.map(s=>new Option(s.title,s.id)));scope.hidden=!scopes.length;scope.value=scopes.some(s=>s.id===prior)?prior:'overview';
  const shown=evidenceView(p,scope.value);position.textContent=`${p.title} · revision ${p.version||saved?.version||'draft'} · ${scope.options[scope.selectedIndex]?.text||view.value} · ${scope.value==='overview'?p.tasks.length+' stored nodes':shown.tasks.length+'/'+p.tasks.length+' nodes'} · Current: ${p.tasks.every(t=>evidenceMeta(t)?.kind==='architecture_reference')?'Architecture reference; node evidence states scope and remaining limits':(p.tasks.filter(t=>evidenceMeta(t)?.state==='active').map(t=>t.title.replace(/^ACTIVE · /,'')).join(', ')||'remaining acceptance / capability gates')}`;output.replaceChildren(chart(shown,view.value,Math.max(620,boardStage.clientWidth-24)));position.textContent+=' · Dashed links show scope; Dependencies shows recorded prerequisites.';
  applyScale();
  choices.replaceChildren(el('p',`Validate → review assumptions → save revision → review individual planner tasks. ${p.duration} calendar days. No resource or holiday leveling.`));
  if(scopes.length){
   choices.replaceChildren(el('p',`${p.title} · revision ${p.version||saved?.version||'draft'} · ${shown.tasks.length}/${p.tasks.length} nodes · green COMPLETE; red BLOCKED; blue PENDING. CURRENT: remaining acceptance and capability gates.`));
   for(const task of shown.tasks){const m=evidenceMeta(task);if(!m)continue;const detail=el('details');detail.append(el('summary',task.title),el('p','Reason: '+m.reason),el('p','Next: '+m.next),el('p','Evidence: '+(m.evidence||[]).join(' | ')));choices.append(detail);}
  }else for(const task of p.tasks)choices.append(button('Review task: '+task.title,()=>edit({title:task.title,due:task.finish_date,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,estimate:30,project:p.title,review_project_id:reviewId,status:'open',priority:'normal',recurrence:'none',source:task.source||`Visual plan ${saved?.id||'unsaved draft'} / ${task.id}`,notes:`Proposed interval ${task.start_date} to ${task.finish_date}. Dependencies: ${task.depends.join(', ')||'none'}. Effort estimate needs review.`}),status));
  if(workspace)requestAnimationFrame(fitBoard);
 }

 function show(p,{persist=false}={}){
  if(!isCurrent())return;
  editorGeneration++;
  if(!plan||p.id!==plan.id||Number(p.version||0)!==Number(plan.version||0)||p.saved_at!==plan.saved_at)clearSelection();
  plan=p;title.input.value=p.title;start.input.value=p.start;assumptions.input.value=(p.assumptions||[]).join('\n');
  rows.replaceChildren();
  for(const task of p.tasks){
   const row=el('details');row.append(el('summary',task.id+' · '+task.title));
   for(const [name,label]of [['id','Step ID'],['title','Step'],['days','Calendar days · 0 = milestone'],['depends','Depends on · comma-separated IDs'],['source','Source / reference']]){
    const f=field(label,Array.isArray(task[name])?task[name].join(', '):task[name]??'');
    f.input.name=name;if(name==='days'){f.input.type='number';f.input.min=0;f.input.max=365;}
    row.append(f.wrap);
   }
   row.append(button('Remove step',()=>{row.remove();editorGeneration++;output.replaceChildren();},status));
   rows.append(row);
  }
  if(persist)rememberActive(p,saved);
  for(const option of history.options){if(!option.value)continue;const candidate=JSON.parse(option.value);if(candidate.id===saved?.id&&candidate.version===saved?.version){history.value=option.value;break;}}
  render(p);
 }

 const checked=async({persist=true}={})=>{const d=await api('visual-plans',{action:'validate',plan:read()});show(d.plan,{persist});return d.plan;};

 function syncHistory(plans){
  history.replaceChildren(new Option('Choose revision',''));
  for(const p of plans.filter(p=>!reviewId||p.review_project_id===reviewId)){
   history.append(new Option(`${p.title} · revision ${p.version}`,JSON.stringify(p)));
   if(saved?.id===p.id&&saved?.version===p.version)history.value=JSON.stringify(p);
  }
 }

 async function loadRevisions({current=isCurrent}={}){
  // An in-flight list refresh must not replace fields while returning from Edit plan.
  const preserveEditingDraft=editOpen;
  const data=await api('visual-plans');
  if(!current())return [];
  const fresh=data.plans||[];if(!preserveEditingDraft&&!editOpen&&saved&&evidenceScopes(plan||{tasks:[]}).length){const latest=fresh.filter(p=>p.id===saved.id).sort((a,b)=>b.version-a.version)[0];if(latest&&latest.version>saved.version){saved=latest;show(latest);}}syncHistory(fresh);
  status.textContent='Saved revisions loaded.';
  return data.plans||[];
 }

 const formBlock=el('div');formBlock.className='visual-form-block';
 function setEditorOpen(open,{restoreFocus=false}={}){
  editOpen=!!open;formBlock.hidden=!editOpen;
  editorToggle.textContent=editOpen?'Hide editor':'Edit plan';
  editorToggle.setAttribute('aria-expanded',String(editOpen));
  // Keep fields, selected revision, node and diagram in place. This is not Save or discard.
  if(restoreFocus)editorToggle.focus({preventScroll:true});
 }
 const editorToggle=button(workspace?'Edit plan':'Hide editor',()=>{
  setEditorOpen(!editOpen);
 },status);
 editorToggle.setAttribute('aria-expanded',String(editOpen));
 formBlock.addEventListener('keydown',event=>{
  if(event.key!=='Escape'||!editOpen)return;
  event.preventDefault();event.stopPropagation();
  setEditorOpen(false,{restoreFocus:true});
 });

 toolbar.append(
  el('label','Plan'),history,
  button('Load revisions',loadRevisions,status),
  ...(workspace?[]:[button('View',()=>{
   if(plan){/* Existing view only; preserve the shared editor draft. */}
   else if(history.value){
    try{const p=JSON.parse(history.value);saved=p;show(p);}
    catch(e){status.textContent=e.message;return;}
   }else{status.textContent='Load or select a revision first.';return;}
   try{window.parent.postMessage({type:'argus-open-visual-whiteboard'},location.origin);}
   catch(e){status.textContent=e.message||'Could not open Visual Planner.';}
  },status)]),
  el('label','Diagram type'),view,el('label','Subflow'),scope,
  button('Fit',()=>{fitBoard();},status),
  button('Zoom +',()=>{scale=Math.min(2,scale+0.1);applyScale();},status),
  button('Zoom −',()=>{scale=Math.max(0.4,scale-0.1);applyScale();},status),
  button('Export SVG',async()=>{
   if(!plan)throw Error('Load a plan first');
   if(editOpen)await checked();
   else render(plan);
   download(new XMLSerializer().serializeToString(output.querySelector('svg')),'plan-diagram.svg','image/svg+xml');
  },status),
  editorToggle,
 );

 boardStage.append(output);
 board.append(legend,position,toolbar,boardStage,inspect,status);

 actions.append(
  button('Use current planner tasks',async()=>{
   const tasks=getTasks().filter(t=>!['done','archived'].includes(t.status));
   if(!tasks.length)throw Error('No open tasks in the current planner scope.');
   if(tasks.length>60)throw Error('This scope has more than 60 tasks. Choose a smaller project.');
   saved=null;show((await api('visual-plans',{action:'validate',plan:{title:'Plan from current tasks',start:dayKey(new Date()),review_project_id:reviewId,assumptions:['Imported task references only. One calendar day per step is a placeholder; set durations and dependencies before use. Existing due dates are not changed.'],tasks:tasks.map((t,i)=>({id:'task'+(i+1),title:t.title,days:1,depends:[],source:'Planner task '+t.id}))}})).plan,{persist:true});
  },status),
  button('Example plan',async()=>{saved=null;show((await api('visual-plans',{action:'validate',plan:{...sample(),review_project_id:reviewId}})).plan,{persist:true});status.textContent='Example draft. Nothing saved.';},status),
  button('Ask Biggy to draft',async()=>{
   if(busy)return;
   const owner=visualDraftScope();if(!owner)throw Error('Select the current Biggy conversation before drafting.');
   const intent={action:'draft',prompt:prompt.input.value,plan:plan?read():null,review_project_id:reviewId,
    ...owner,editor_generation:editorGeneration};
   const signature=JSON.stringify(intent);
   if(!pendingDraft||pendingDraft.signature!==signature)pendingDraft={signature,body:{...intent,
    request_id:'visual-'+crypto.randomUUID(),draft_date:dayKey(new Date())}};
   busy=true;status.textContent='Biggy is drafting…';
   try{
    const d=await requestVisualCoreDraft(pendingDraft.body,{scope:visualDraftScope,generation:()=>editorGeneration,current:isCurrent,request:api});
    show(d.plan,{persist:true});pendingDraft=null;status.textContent='AI draft ready. Review steps, dates and assumptions.';
   }finally{busy=false;}
  },status),
  button('Add step',()=>{const p=read();let id='step'+(p.tasks.length+1);while(p.tasks.some(t=>t.id===id))id+='x';p.tasks.push({id,title:'New step',days:1,depends:[],source:''});show(p,{persist:true});output.replaceChildren();},status),
  button('Validate / redraw',checked,status),
  button('Save revision',async()=>{const d=await api('visual-plans',{action:'save',plan:read(),id:saved?.id,version:saved?.version||0});saved=d.plan;const revisions=[...history.options].filter(o=>o.value).map(o=>JSON.parse(o.value)).filter(p=>p.id!==saved.id||Number(p.version)!==Number(saved.version));syncHistory([...revisions,saved]);show(d.plan,{persist:true});status.textContent='Saved revision '+saved.version;},status),
  button('Export plan',async()=>download(await checked(),'visual-plan.json'),status),
  button('Export diagram SVG',async()=>{await checked();download(new XMLSerializer().serializeToString(output.querySelector('svg')),'plan-diagram.svg','image/svg+xml');},status),
  button('Export workflow handoff',async()=>{const p=await checked();download({schema:'argus-workflow-handoff-v1',authority:'Unreviewed context',stage:'validated draft',next:'Review assumptions and task drafts before committing to schedule',checks:p.checks,plan:p},'planning-handoff.json');},status),
  dictation(prompt.input,status),
 );

 history.onchange=()=>{if(history.value){saved=JSON.parse(history.value);show(saved);status.textContent='Loaded revision '+saved.version;}};
 view.onchange=async()=>{try{if(view.value==='Dependencies'&&evidenceScopes(plan||{tasks:[]}).length)scope.value='all';if(editOpen&&plan)await checked({persist:false});else if(plan)render(plan);}catch(e){status.textContent=e.message;}};
 rows.oninput=()=>{choices.replaceChildren();status.textContent='Edits pending validation. Showing the last validated whiteboard.';};
 title.input.oninput=start.input.oninput=rows.oninput;

 formBlock.append(el('p','Create a plan with the local AI or start from the example. All views use the same steps and dependencies. Saving a plan does not create tasks or book calendar events.'),prompt.wrap,actions,title.wrap,start.wrap,assumptions.wrap,rows,choices);
 formBlock.hidden=!editOpen;

 root.replaceChildren();
 root.append(board,formBlock);
 if(workspace)root.classList.add('visual-workspace-board');

 const initialGeneration=editorGeneration;
 const restoreCurrent=()=>isCurrent()&&editorGeneration===initialGeneration;
 (async()=>{
  try{
   const plans=await loadRevisions({current:restoreCurrent});
   if(!restoreCurrent())return;
   const active=readActive();
   if(!restoreCurrent())return;
   if(active?.plan&&(!reviewId||active.plan.review_project_id===reviewId||!active.plan.review_project_id)){
    saved=active.savedId?{id:active.savedId,version:active.version,title:active.plan.title}:null;
    const latest=plans.filter(p=>p.id===active.savedId).sort((a,b)=>b.version-a.version)[0];if(latest&&evidenceScopes(latest).length&&latest.version>=Number(active.version||0)){saved=latest;show(latest);}else show(active.plan);
    status.textContent=active.version?`Restored in-progress plan · revision ${active.version}`:'Restored in-progress plan draft.';
    return;
   }
   if(!workspace)return;
   const latest=pickLatestPlan(plans,reviewId);
   if(latest){
    saved=latest;show(latest);
    status.textContent=`Loaded latest saved plan · revision ${latest.version}`;
    return;
   }
   status.textContent='No saved visual plan yet. Use Edit plan to create one.';
  }catch(e){if(restoreCurrent())status.textContent=e.message;}
 })();

 function onResize(){if(isCurrent()&&workspace&&plan){if(scope.value==='overview')render(plan);else fitBoard();}}
 window.addEventListener('resize',onResize);
 return dispose;
}

function phoneNameKey(id){
 const wireless=id.match(/^adb-(.+)-[^.]+\._adb-tls-connect\._tcp$/);
 return 'argus.phone-name.'+(wireless?wireless[1]:id);
}
const SERVER_NAMES={};// Rick 2026-11-21: the server's names (S26 phone, Watch5 Pro) when none is saved here
function phoneName(id){let saved='';try{saved=localStorage.getItem(phoneNameKey(id))||'';}catch{}return saved||SERVER_NAMES[id]||id;}
export function mountPhone({edit}){const root=document.getElementById('phone-device-workspace');if(!root)return;const status=el('p'),devices=el('select'),text=field('Selected phone information','','textarea');text.input.rows=5;const applyDevices=d=>{const list=Array.isArray(d.devices)?d.devices:[];devices.replaceChildren(new Option('Choose phone',''));for(const device of list){if(device.name)SERVER_NAMES[device.id]=device.name;devices.append(new Option(phoneName(device.id)+(device.state==='device'?'':' · '+device.state),device.id));}status.textContent=d.detail||(d.ready?'Choose a device.':'No authorized phone is ready.');};root.append(el('p','Android device controls · USB when the phone is plugged in, automatic Wi-Fi link when it is not. Refresh rediscovers the phone. Current screen capture is manual. Review and select the text you want to turn into a task.'),devices,button('Refresh devices',async()=>{applyDevices(await api('phone-device'));},status));const endpoint=field('Wireless IP:port');endpoint.input.placeholder='192.168.0.189:42827';endpoint.input.maxLength=32;const pairEndpoint=field('Pairing IP:port (first pairing only)');pairEndpoint.input.maxLength=32;const pairCode=field('Pairing code (first pairing only)');pairCode.input.maxLength=6;pairCode.input.inputMode='numeric';root.append(endpoint.wrap,pairEndpoint.wrap,pairCode.wrap,button('Connect wireless',async()=>{const value=endpoint.input.value.trim();const code=pairCode.input.value.trim();if(!value&&!code){applyDevices(await api('phone-device',{action:'reconnect'}));return;}if(!value)throw Error('Enter the connect IP:port from Wireless debugging.');applyDevices(await api('phone-device',{action:code?'pair':'connect',endpoint:value,pair_code:code||undefined,pair_endpoint:pairEndpoint.input.value.trim()||undefined}));},status));root.append(button('Open visual phone',()=>{if(!devices.value)throw Error('Choose a connected phone first.');const selected=devices.selectedOptions[0];const label=selected?selected.textContent:'';const state=label.includes(' · ')?label.split(' · ').pop():'';if(state!=='device')throw Error('Choose an authorized phone (state must be device). Plug the phone in by USB, unlock it, then refresh devices.');return openPhoneScreen(devices.value,phoneName(devices.value));},status));const name=field('Phone name');name.input.maxLength=80;
 devices.onchange=()=>{name.input.value=devices.value?phoneName(devices.value):'';};
 root.append(name.wrap,button('Save phone name',()=>{
  if(!devices.value)throw Error('Choose a connected phone first.');
  const value=name.input.value.trim();if(!value)throw Error('Enter a phone name.');
  localStorage.setItem(phoneNameKey(devices.value),value);
  for(const option of devices.options){if(option.value&&phoneNameKey(option.value)===phoneNameKey(devices.value)){const state=option.textContent.split(' · ').pop();option.textContent=value+' · '+state;}}
  status.textContent='Phone name saved in this browser.';
 },status));for(const action of ['home','back','recents','read'])root.append(button(action==='read'?'Read current screen':action[0].toUpperCase()+action.slice(1),async()=>{const d=await api('phone-device',{action,device:devices.value});status.textContent=(typeof d.warning==='string'&&d.warning)?d.warning:(d.detail||'');if(d.text!==undefined)text.input.value=d.text;},status));const apps=el('select');root.append(button('List phone apps',async()=>{const d=await api('phone-device',{action:'apps',device:devices.value});apps.replaceChildren(new Option('Choose app',''));for(const name of d.apps)apps.append(new Option(name,name));status.textContent=d.detail;},status),apps,button('Open selected app',async()=>{const d=await api('phone-device',{action:'launch',device:devices.value,package:apps.value});status.textContent=d.detail;},status));root.append(status,text.wrap,button('Review as planner task',()=>{const selected=text.input.value.slice(text.input.selectionStart,text.input.selectionEnd)||text.input.value;if(!selected.trim())throw Error('Read or enter the information first');edit({title:selected.split('\n')[0].slice(0,240),notes:selected.slice(0,5000),source:'Phone screen · user-selected text',timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,estimate:30,status:'open',priority:'normal',recurrence:'none'});},status));}

function dictation(input,status){
 const b=el('button','Dictate plan');let recorder=null,stream=null,timer=null,cancelled=false;
 const release=()=>{clearTimeout(timer);stream?.getTracks().forEach(t=>t.stop());stream=null;};
 b.onclick=async()=>{if(recorder?.state==='recording'){recorder.stop();return;}try{
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('Microphone needs a secure browser connection. You can type the plan.');
  cancelled=false;stream=await navigator.mediaDevices.getUserMedia({audio:true});const chunks=[];recorder=new MediaRecorder(stream);const capture=recorder;
  capture.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};capture.onstop=async()=>{release();recorder=null;b.textContent='Dictate plan';if(cancelled)return;b.disabled=true;status.textContent='Transcribing locally…';try{const f=new FormData();f.append('file',new Blob(chunks,{type:capture.mimeType}),'plan.'+(capture.mimeType.includes('mp4')?'mp4':'webm'));f.append('local_only','true');const r=await fetch('/api/transcribe',{method:'POST',body:f,headers:{'X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''},signal:AbortSignal.timeout(60000)});const d=await r.json();if(!r.ok)throw Error(d.error||'Transcription unavailable');if(cancelled)return;const words=[input.value,d.transcript].filter(Boolean).join(' ');if(words.length>6000)throw Error('Prompt is too long; shorten it first.');input.value=words;status.textContent='Dictation ready. Review the words, then Ask local AI.';}catch(e){status.textContent=e.message;}finally{b.disabled=false;}};
  capture.start();b.textContent='Stop dictation';status.textContent='Listening · up to 60 seconds';timer=setTimeout(()=>{if(capture.state==='recording')capture.stop();},60000);
 }catch(e){release();status.textContent=e.message;}};
 const cancel=()=>{cancelled=true;if(recorder?.state==='recording')recorder.stop();release();};document.addEventListener('visibilitychange',()=>{if(document.hidden)cancel();});window.addEventListener('pagehide',cancel);return b;
}
