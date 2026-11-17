// Presentation only. Original IDs, states, evidence and prerequisites stay in the plan.
export function evidenceMeta(task){try{const m=JSON.parse(task.source);return m.schema==='office-evidence-node-v1'?{...m,reason:m.reason||m.problem||'',next:m.next||m.remaining||'',verified:m.verified||'See dated linked receipt; presentation is not a new functional test'}:null;}catch{return null;}}
const categories=[
 ['conversation','Conversation and continuity',['gui_chat','gui_model','gui_biggy','gui_chief','gui_ask','gui_receipts','gui_notes']],
 ['planning','Planning and records',['gui_planner','gui_ideas','gui_records','gui_tasks','gui_diagrams','gui_pa']],
 ['documents','Documents and engineering',['gui_library','gui_argus','gui_engineering','gui_extract','gui_sentinel']],
 ['operations','Navigation and operations',['gui_shell','gui_fleet','gui_glass','gui_dismissal','gui_badges','gui_prism','gui_cursor','gui_files','gui_skills','gui_auth','gui_operations','gui_objects']],
 ['voice','Voice, devices and media',['gui_reflex','gui_voice','gui_audio','gui_vision','gui_presentation','gui_media','gui_music','gui_phone']],
];
function scopes(plan){
 const ids=new Set(plan.tasks.map(t=>t.id)),gui=ids.has('gui_diagrams');
 const groups=gui?categories.map(([id,title,families])=>({id:'scope_'+id,title,members:plan.tasks.filter(t=>families.includes(t.id)||families.includes(evidenceMeta(t)?.parent)).map(t=>t.id)})):
 plan.tasks.filter(t=>evidenceMeta(t)?.kind==='overview').map(t=>({id:t.id,title:clean(t.title),members:plan.tasks.filter(x=>x.id===t.id||evidenceMeta(x)?.parent===t.id).map(x=>x.id)}));
 if(gui)groups.push({id:'workflows',title:'Seven daily workflows',members:plan.tasks.filter(t=>t.id.startsWith('workflow_')).map(t=>t.id)});
 groups.push({id:'gates',title:'Capability and acceptance gates',members:plan.tasks.filter(t=>evidenceMeta(t)?.group==='gates').map(t=>t.id)});
 return groups.filter(g=>g.members.length);
}
function clean(title){return title.replace(/^(?:REFERENCE · )?(?:COMPLETE(?: \(source tests\))?|PENDING(?: \(partial\)| \(unreleased\))?|BLOCKED|ACTIVE) · /,'');}
export function evidenceScopes(plan){return plan.tasks.some(evidenceMeta)?[{id:'overview',title:'Scope tree · current position'},...scopes(plan),{id:'all',title:'All nodes · recorded prerequisites'}]:[];}
function groupTask(id,title,members,plan){
 const nodes=plan.tasks.filter(t=>members.includes(t.id)),active=nodes.filter(t=>evidenceMeta(t)?.state==='active'),accepted=nodes.filter(t=>['accepted','accepted_source_tests'].includes(evidenceMeta(t)?.state));
 return {id,title:title+' · '+members.length+' nodes',days:0,depends:[],source:JSON.stringify({schema:'office-evidence-node-v1',kind:'scope_group',members,state:active.length?'active':'partial',purpose:'Open this branch to review its original nodes and recorded prerequisites.',reason:active.length?'Executing: '+active.map(t=>clean(t.title)).join('; '):'Acceptance remains open. '+accepted.length+' bounded child scopes have accepted evidence.',completed:accepted.map(t=>clean(t.title)).join('; ')||'No complete group acceptance claimed.',remaining:'Review all original nodes; accepted child repairs do not close their parent families.',next:'Select a named node below, or choose this branch in the Subflow control.',owner:'Existing named node owners; no new assignment',evidence:['Presentation grouping only; stored nodes, revisions and prerequisites are unchanged.']})};
}
export function evidenceView(plan,scope='overview'){
 if(!evidenceScopes(plan).length||scope==='all')return plan;
 const groups=scopes(plan);
 // Generic boards without overview groups open their complete recorded graph.
 if(!groups.length)return plan;
 if(scope!=='overview'){
  const primary=new Set(groups.find(g=>g.id===scope)?.members||[]),refs=new Set(plan.tasks.filter(t=>primary.has(t.id)).flatMap(t=>t.depends).filter(id=>!primary.has(id)));
  return {...plan,tasks:plan.tasks.filter(t=>primary.has(t.id)||refs.has(t.id)).map(t=>primary.has(t.id)?t:{...t,title:'REFERENCE · '+t.title,depends:[]})};
 }
 const root=groupTask('__scope_root',plan.tasks.some(t=>t.id==='gui_diagrams')?'GUI · 38 families, 10 child repairs, 7 workflows, 5 gates':plan.title,plan.tasks.map(t=>t.id),plan);
 const rootMeta=JSON.parse(root.source);rootMeta.state='partial';root.source=JSON.stringify(rootMeta);
 const tasks=[root],edges=[];
 for(const g of groups){
  const original=plan.tasks.find(t=>t.id===g.id),node=original||groupTask('__'+g.id,g.title,g.members,plan);
  tasks.push({...node,depends:[]});edges.push([root.id,node.id]);
  for(const t of plan.tasks.filter(t=>g.members.includes(t.id)&&evidenceMeta(t)?.state==='active'&&t.id!==node.id)){tasks.push({...t,depends:[]});edges.push([node.id,t.id]);}
 }
 return {...plan,evidence_scope:'overview',hierarchy_edges:edges,tasks};
}
export function overviewLayout(plan,availableWidth,wrap){
 const width=Math.max(620,availableWidth),gap=24,pad=20,cols=width<900?2:3,w=(width-pad*2-gap*(cols-1))/cols;
 const branches=plan.tasks.filter(t=>plan.hierarchy_edges.some(e=>e[0]==='__scope_root'&&e[1]===t.id)),positions=new Map(),root=plan.tasks[0];
 const rootW=Math.min(width-40,520),rootLines=wrap(root.title,Math.max(24,Math.floor(rootW/7)));
 positions.set(root.id,{x:(width-rootW)/2,y:16,w:rootW,h:Math.max(72,38+rootLines.length*15),lines:rootLines,task:root});
 let y=positions.get(root.id).h+60;
 for(let start=0;start<branches.length;start+=cols){
  const row=branches.slice(start,start+cols);let rowHeight=0;
  for(const [col,t]of row.entries()){
   const lines=wrap(t.title,Math.max(20,Math.floor((w-24)/7))),h=Math.max(80,38+lines.length*15),x=pad+col*(w+gap);
   positions.set(t.id,{x,y,w,h,lines,task:t});let height=h;
   for(const edge of plan.hierarchy_edges.filter(e=>e[0]===t.id)){
    const child=plan.tasks.find(n=>n.id===edge[1]),childLines=wrap(clean(child.title),Math.max(20,Math.floor((w-44)/7))),ch=Math.max(80,38+childLines.length*15);
    positions.set(child.id,{x:x+16,y:y+height+30,w:w-16,h:ch,lines:childLines,task:child});height+=ch+30;
   }
   rowHeight=Math.max(rowHeight,height);
  }
  y+=rowHeight+48;
 }
 return {positions,width,height:y};
}
export function evidenceColor(task){const state=evidenceMeta(task)?.state;return state==='accepted'||state==='accepted_source_tests'?'#165738':state==='active'?'#164a80':state?.startsWith('blocked')||['pending_review','pending_selection','pending_capability'].includes(state)?'#742b32':'#364451';}
