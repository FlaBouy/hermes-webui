// Shared Notes is the default PA view. Legacy Obsidian remains explicit.
const states=new WeakMap();
const stamp=context=>JSON.stringify([context.profile,context.sessionId,context.epoch||0]);
export async function showNotes(panel,dialog,{context,isCurrent,legacyRender,legacyFetch,resetLegacy=false}){
 let state=states.get(panel);
 if(!state){
  panel.replaceChildren();
  const el=(tag,text)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;return node;};
  const nav=el('div'),shared=el('button','Shared Notes'),legacy=el('button','Obsidian (legacy)'),status=el('p'),sharedHost=el('div'),legacyHost=el('div');
  sharedHost.className='biggy-pa-notes-shared';
  if(!document.getElementById('biggy-pa-notes-style')){const css=el('link');css.id='biggy-pa-notes-style';css.rel='stylesheet';css.href='/static/biggy-pa-notes.css?v=pa-notes-visual-v2';document.head.append(css);}
  shared.type=legacy.type='button';shared.style.minHeight=legacy.style.minHeight='44px';status.setAttribute('role','status');nav.className='biggy-operator-actions biggy-pa-notes-source-nav';nav.append(shared,legacy);panel.append(nav,status,sharedHost,legacyHost);
  state={source:'shared',generation:0,context:null,binding:null,hosts:new Map(),legacyHosts:new Map(),sharedHost,legacyHost,status,shared,legacy,el};states.set(panel,state);
  shared.onclick=()=>{state.source='shared';void refresh();};legacy.onclick=()=>{state.source='obsidian';void refresh();};
  state.refresh=refresh;
  async function refresh(){
   const generation=++state.generation,captured=context(),session=stamp(captured),source=state.source;
   state.context=captured;for(const entry of [...state.hosts.values(),...state.legacyHosts.values()])entry.root.hidden=true;state.sharedHost.hidden=source!=='shared';state.legacyHost.hidden=source!=='obsidian';
   state.shared.setAttribute('aria-pressed',String(source==='shared'));state.legacy.setAttribute('aria-pressed',String(source==='obsidian'));
   const current=()=>generation===state.generation&&isCurrent()&&stamp(context())===session&&state.source===source;
   state.status.textContent='Loading notes…';
   try{
    if(!captured.profile||!captured.sessionId)throw Error('Open a conversation before using Notes.');
    if(source==='obsidian'){
     let entry=state.legacyHosts.get(session);if(!entry){entry={root:state.el('div'),loaded:false};state.legacyHosts.set(session,entry);state.legacyHost.append(entry.root);}entry.root.hidden=false;
     if(entry.loaded){state.status.textContent='Obsidian legacy source · existing editor retained.';return;}
     const notes=await legacyFetch('/api/notes/sources');if(!current())return;
     // The legacy renderer is unchanged and isolated from shared drafts.
     legacyRender(entry.root,dialog,notes);entry.loaded=true;state.status.textContent='Obsidian legacy source · separate from Shared Notes.';return;
    }
    const response=await fetch('/api/biggy/pa/briefing/sources',{credentials:'same-origin'}),catalog=await response.json();
    if(!response.ok||typeof catalog.binding_id!=='string'||!catalog.binding_id)throw Error('Notes profile could not be qualified.');if(!current())return;
    const binding=catalog.binding_id,key=JSON.stringify([captured.profile,binding]);
    const headers={'X-Biggy-Notes-Binding':binding,'X-Biggy-Notes-Profile':captured.profile};
    const check=await fetch('/api/biggy/pa/notes',{credentials:'same-origin',headers}),notes=await check.json();
    if(!check.ok||notes.binding_id!==binding||notes.profile!==captured.profile)throw Error('The Notes profile changed. Your existing drafts are retained.');if(!current())return;
    state.binding=binding;
    for(const [other,entry] of state.hosts)entry.root.hidden=other!==key;
    let entry=state.hosts.get(key);
    if(!entry){entry={root:state.el('div'),widget:null,tasks:[],projects:[],context:captured};state.hosts.set(key,entry);state.sharedHost.append(entry.root);}
    entry.context=captured;entry.root.hidden=false;
    const valid=()=>isCurrent()&&state.source==='shared'&&state.binding===binding&&stamp(context())===stamp(entry.context);
    const lists=captured.profile==='biggy'?await Promise.allSettled(['tasks','projects'].map(async kind=>{const r=await fetch('/biggy-workspace/api/v1/'+kind,{credentials:'same-origin'});const out=await r.json();if(!r.ok||!Array.isArray(out[kind]))throw Error('Planner links unavailable');return out[kind];})):[{status:'rejected'},{status:'rejected'}];
    if(!current())return;
    entry.tasks=lists[0].status==='fulfilled'?lists[0].value:[];entry.projects=lists[1].status==='fulfilled'?lists[1].value:[];
    if(!document.getElementById('biggy-notes-style')){const css=state.el('link');css.id='biggy-notes-style';css.rel='stylesheet';css.href='/static/biggy-notes.css?v=7965b05b1f05f234';document.head.append(css);}
    if(!entry.widget){const module=await import('/static/office-planner/notes-ui.js?v=pa-notes-bound-v1');if(!current())return;entry.widget=module.mountNotes(entry.root,{getTasks:()=>entry.tasks,getProjects:()=>entry.projects,taskKind:'workspace_task',projectKind:'workspace_project',bindingId:binding,profileName:captured.profile,isCurrent:valid,getContext:()=>JSON.stringify([stamp(context()),state.generation,state.source])});}
    else await entry.widget.refresh();
    if(current())state.status.textContent=lists.every(row=>row.status==='fulfilled')?'Notes are shared with Workspace and PA.':'Some planner links are unavailable; saved references are retained.';
   }catch(error){if(current())state.status.textContent=error.message;}
  }
 }
 // Refresh never replaces an already-mounted shared draft/editor.
 if(resetLegacy){const entry=state.legacyHosts.get(stamp(context()));if(entry)entry.loaded=false;}
 return state.refresh();
}
