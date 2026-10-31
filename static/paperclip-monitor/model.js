export const GROUPS=['Hermes','Cursor','GPT','Claude','Unverified'];
export const VIEWS=['active','scheduled','completed','attention'];
const kinds={hermes:'Hermes',cursor:'Cursor',codex:'GPT',gpt:'GPT',claude:'Claude'};
const labels={active:'Active',scheduled:'Scheduled',completed:'Completed',blocked:'Needs attention',held:'Held',cancelled:'Cancelled',archived:'Archived',unknown:'Unknown'};
const states={Active:'active',Scheduled:'scheduled',Complete:'completed',Archived:'completed',Attention:'blocked',in_progress:'active',running:'active',active:'active',scheduled:'scheduled',request:'scheduled',pending:'scheduled',blocked:'blocked',held:'held',done:'completed',completed:'completed',cancelled:'cancelled',archived:'archived'};
const text=(v,n=240)=>typeof v==='string'?v.replace(/[\u0000-\u001f]/g,' ').slice(0,n):'';
export function safeHref(value){return typeof value==='string'&&/^\/(?!\/)/.test(value)&&!/[\\\u0000-\u0020]/.test(value)?value:null;}
export function stamp(v){if(v===null||v===undefined||v==='')return null;const t=typeof v==='number'?(v<1e11?v*1000:v):typeof v==='string'?Date.parse(v):NaN;return Number.isFinite(t)&&t>=0?t:null;}
const state=v=>states[v]||'unknown';
const timeField=(r,key,source)=>{const at=stamp(r?.[key]);return at===null?null:{at,source};};
export function projectAssociation(raw,source){
 const value=raw?.project&&typeof raw.project==='object'?raw.project:{},id=value.id??raw?.project_id;
 if(typeof id!=='string'||!id.trim()||id.length>240||/[\u0000-\u001f]/.test(id))return null;
 const ref=value.source_ref||raw.project_source||source;if(typeof ref!=='string'||!ref)return null;
 return {id,name:value.name||raw.project_name||'Project name unreported',source_ref:ref,url:value.url||raw.project_url};
}
function mergeProject(row,raw,source){
 const next=projectAssociation(raw,source);if(!next)return;
 row.source_refs??=[];if(!row.source_refs.includes(next.source_ref))row.source_refs.push(next.source_ref);
 if(row.projectConflict||row.project&&row.project.id!==next.id){row.projectConflict=true;row.project=null;row.links=(row.links||[]).filter(l=>l.label!=='Project');return;}
 row.project=next;row.links=(row.links||[]).filter(l=>l.label!=='Project');if(next.url)row.links.push({label:'Project',href:next.url,source_ref:next.source_ref});
}
export function decodeSnapshot(s){
 if(s?.schema!=='agent-operations.live.v1')throw Error('Unqualified monitor source');
 const source='/api/biggy/agent-operations/snapshot', inventory=s.monitor_inventory||{},items=new Map(),unmatched=[],conflicts=[],coordinationRecords=[];
 const add=(id,row)=>{if(items.has(id)){conflicts.push(id);return;}items.set(id,row);};
 for(const w of s.workers||[]){
  if(w.provider==='nats_fleet')continue;
  const id=w.card_id||w.native_task_id;if(!id){unmatched.push(w.worker_id||'Unbound worker');continue;}
  const ref=w.source_reference||source,kind=w.runtime_kind||(w.provider==='codex_local'?'codex':null);
  add(id,{id,name:w.display_name||'Worker',identity_source_verified:!!(w.identity_source_verified&&w.worker_id&&w.host&&w.source_sha256),identity:{kind,runtime_id:w.worker_id,host:w.host,task_id:id,source_ref:ref},task:{id,title:w.task_title||'Untitled task',lifecycle:state(w.external_lifecycle||w.native_state),lifecycle_basis:w.lifecycle_basis||'Source task tracking',source_ref:ref},project:projectAssociation(w,ref),observed_at_ms:stamp(w.observed_at),blocker:w.blocker||'',timing:{activity:timeField(w,'last_activity_at',ref),started:timeField(w,'started_at',ref),completed:timeField(w,'completed_at',ref),status:timeField(w,'lifecycle_changed_at',ref)},runtime:w.runtime,source_refs:[ref],links:[...(w.task_url?[{label:'Task',href:w.task_url,source_ref:ref}]:[]),...(w.project_url?[{label:'Project',href:w.project_url,source_ref:w.project_source||ref}]:[])]});
 }
 // Native inventory fills coverage gaps without inventing a provider/worker identity.
 for(const t of s.tracking?.inventory||[]){if(!t?.id||items.has(t.id))continue;items.set(t.id,{id:t.id,name:'Worker unreported',identity_source_verified:false,identity:{task_id:t.id,source_ref:source},task:{id:t.id,title:t.title||'Untitled task',lifecycle:state(t.status),source_ref:source},project:projectAssociation(t,source),observed_at_ms:stamp(s.tracking.observed_at),timing:{activity:timeField(t,'last_activity_at',source),started:timeField(t,'started_at',source),completed:timeField(t,'completed_at',source)},source_refs:[source],links:[]});}
 for(const row of items.values())if(row.project){row.source_refs.push(row.project.source_ref);if(row.project.url&&!row.links.some(l=>l.label==='Project'))row.links.push({label:'Project',href:row.project.url,source_ref:row.project.source_ref});}
 // Inventory rows are source observations, never transitions or execution authority.
 const inventorySeen=new Set();
 for(const r of inventory.rows||[]){
  if(!r?.id)continue;if(inventorySeen.has(r.id)){conflicts.push(r.id);const prior=items.get(r.id);if(prior){prior.task.lifecycle='unknown';prior.blocker='Duplicate inventory identity; lifecycle unqualified.';}continue;}inventorySeen.add(r.id);const id=r.id,ref=inventory.source||'HAL task inventory';let row=items.get(id);
  const identity=!!(r.external_worker_thread_id&&r.external_worker_kind&&r.external_worker_host_verified===true&&r.external_worker_host);
  if(row&&identity&&(row.identity.runtime_id!==r.external_worker_thread_id||row.identity.host!==r.external_worker_host||row.identity.kind!==r.external_worker_kind)){
   conflicts.push(id);row.blocker='Conflicting source identity; lifecycle not merged.';row.task.lifecycle='unknown';continue;
  }
  if(!row){row={id,name:'Worker unreported',identity_source_verified:identity,identity:{kind:r.external_worker_kind,runtime_id:r.external_worker_thread_id,host:r.external_worker_host,task_id:id,source_ref:ref},task:{id,title:r.title||'Untitled task',lifecycle:'unknown',source_ref:ref},project:null,timing:{},source_refs:[],links:[]};items.set(id,row);}
  row.source_refs.push(ref);row.task.title=r.title||row.task.title;
  if(identity){row.identity_source_verified=true;row.identity={kind:r.external_worker_kind,runtime_id:r.external_worker_thread_id,host:r.external_worker_host,task_id:id,source_ref:ref};}
  const valid=inventory.qualified===true&&r.external_lifecycle_valid===true&&r.external_lifecycle_stale===false&&r.external_lifecycle_revision_conflict===false&&!r.external_worker_identity_error;
  if(valid){row.task.lifecycle=state(r.external_lifecycle_state);row.task.lifecycle_basis='HAL reported lifecycle';row.task.source_ref=ref;row.observed_at_ms=stamp(inventory.observed_at);row.timing.status=timeField(r,'external_lifecycle_updated_at',ref);}
  else if(r.external_lifecycle_valid||r.external_lifecycle_stale||r.external_lifecycle_revision_conflict){row.task.lifecycle='unknown';row.blocker='Lifecycle report stale, conflicting or unqualified.';}
  else if(inventory.qualified===true&&r.source_status){row.task.lifecycle=state(r.source_status);row.task.lifecycle_basis='Native task tracking';row.observed_at_ms=stamp(inventory.observed_at);}
  row.blocker=r.external_lifecycle_attention_reason||r.attention_reason||row.blocker||'';
  row.timing.activity=timeField(r,'last_activity_at',ref)||row.timing.activity;
  row.timing.started=timeField(r,'started_at',ref)||row.timing.started;
  row.timing.completed=timeField(r,'completed_at',ref)||row.timing.completed;
  if(inventory.qualified===true)mergeProject(row,r,ref);
 }
 for(const t of s.tasks||[]){
  if(!t?.task_id)continue;
  // Only explicit native/card identity binds a canonical record to another row.
  const match=[...items.values()].filter(r=>r.id===t.task_id||t.native_task_id&&r.id===t.native_task_id);
  const ref=s.lifecycle?.source||'Biggy canonical coordination';
  if(match.length>1){conflicts.push(t.task_id);continue;}
  let row=match[0];if(!row){coordinationRecords.push({id:t.task_id,phase:t.state||'unknown',display:state(t.execution_lifecycle||t.display_state||t.state),worker_id:t.worker_id||null,native_task_id:t.native_task_id||null,project:projectAssociation(t,ref),source_ref:ref,source_checked_at:stamp(s.lifecycle?.observed_at)});continue;}
  mergeProject(row,t,ref);
  row.canonical={id:t.task_id,state:t.state,revision:t.revision};row.source_refs.push(ref);if(match.length&&state(t.execution_lifecycle||t.display_state||t.state)!=='unknown'&&row.task.lifecycle!=='unknown'&&state(t.execution_lifecycle||t.display_state||t.state)!==row.task.lifecycle){conflicts.push(t.task_id);row.task.lifecycle='unknown';row.blocker='Canonical and reporting lifecycle disagree; review both sources.';}
  if(t.execution_lifecycle){row.task.lifecycle=state(t.execution_lifecycle);row.task.lifecycle_basis=t.lifecycle_basis||'Native operation receipt';}
  // Canonical authority remains visible independently of reporting lifecycle.
  row.canonical.observed_at=s.lifecycle?.observed_at;
  row.timing.started=timeField(t,'started_at',ref)||row.timing.started;row.timing.completed=timeField(t,'completed_at',ref)||row.timing.completed;row.timing.activity=timeField(t,'last_activity_at',ref)||row.timing.activity;
  if(!match.length)row.observed_at_ms=stamp(s.lifecycle?.observed_at);
 }
 const native=s.native_worker_observations, nativeValid=native?.schema==='biggy.native-worker-observations.v1'&&native.authority==='observations_only'&&Array.isArray(native.rows),nativeStamp=nativeValid?stamp(native.sampled_at):null;
 for(const row of items.values())row.recordClass=row.runtime?.verified===true&&row.runtime?.state==='completed'?'paperclip-execution':'historical-inventory';
 const nativeUnmatched=[],nativeWorkerKeys=new Set();let nativeMatched=0;
 if(nativeValid)for(const n of native.rows){
  const nativeKey=n.thread_id+'|'+n.host;if(nativeWorkerKeys.has(nativeKey))continue;nativeWorkerKeys.add(nativeKey);const matches=[...items.values()].filter(row=>row.recordClass!=='paperclip-execution'&&n.kind==='codex'&&n.thread_id===row.identity.runtime_id&&n.host===row.identity.host&&row.identity_source_verified===true);if(!matches.length){nativeUnmatched.push(n.thread_id);continue;}
  for(const row of matches){nativeMatched++;row.sharedWorkerCards=matches.map(r=>r.id);row.nativeThreadTitle=n.title||'';
  row.assignmentReport={lifecycle:row.task.lifecycle,basis:row.task.lifecycle_basis||'Source task tracking'};
  row.recordClass='native-worker';row.nativeStatus=n.native_status;row.nativeSampledAt=nativeStamp;row.observed_at_ms=nativeStamp;row.source_refs.push(n.source_reference);
  const turn=n.last_turn,ref=n.source_reference;
  row.nativeTurn=turn?{id:turn.id,status:turn.status,started_at:stamp(turn.started_at),completed_at:stamp(turn.completed_at),duration_ms:turn.duration_ms}:null;
  row.task.lifecycle=n.native_status==='active'&&turn?.status==='inProgress'?'active':turn?.status==='completed'&&n.native_status==='idle'?'completed':['failed','interrupted'].includes(turn?.status)?'blocked':'unknown';row.task.lifecycle_basis='Codex native turn status; task disposition retained separately';
  if(turn){row.timing.started=timeField(turn,'started_at',ref);row.timing.completed=timeField(turn,'completed_at',ref);const activity=stamp(turn.completed_at??turn.started_at);row.timing.activity=activity===null?null:{at:activity,source:ref};}
  row.runtime={runtime_id:n.thread_id,run_id:turn?.id||null,state:n.native_status==='active'&&turn?.status==='inProgress'?'running':n.native_status==='idle'?'idle':'unknown',verified:!!turn,source_ref:ref,observed_at_ms:nativeStamp};
  row.historicalBlocker=row.blocker||'';row.blocker='';row.nativeProjectLinked=typeof n.project_id==='string'&&!!n.project_id;
  if(n.project_id)mergeProject(row,{project_id:n.project_id,project_name:n.project_name||'Native project name unavailable',project_source:ref},ref);
 }
 }
 const nativeSource={sampled_at:nativeStamp,continuous_feed:native?.continuous_feed===true&&native?.collector?.permanent_backend_service===true&&native?.collector?.task_context_bound===false&&nativeStamp!==null&&stamp(s.observed_at)!==null&&stamp(s.observed_at)>=nativeStamp&&stamp(s.observed_at)-nativeStamp<=30000,rows:nativeWorkerKeys.size,card_bindings:nativeValid?new Set(native.rows.flatMap(n=>n.card_ids||[n.card_id]).filter(Boolean)).size:0,matched:nativeMatched,unmatched:nativeUnmatched,available:nativeValid&&nativeStamp!==null,incomplete:nativeUnmatched.length>0};
 const rows=[...items.values()];
 return {schema:'biggy.worker-project-monitor.v1',coordinationRecords,nativeSource,observed_at_ms:stamp(s.observed_at),connection:nativeSource.incomplete?'degraded':'connected',workers:rows,coverage:{canonical:(s.tasks||[]).length,inventory:(inventory.rows||[]).length,tracking:(s.tracking?.inventory||s.workers||[]).length,shown:rows.length,projects_reported:rows.filter(r=>r.project&&!r.projectConflict).length,projects_unassigned:rows.filter(r=>!r.project&&!r.projectConflict).length,project_conflicts:rows.filter(r=>r.projectConflict).map(r=>r.id),unmatched,conflicts:[...new Set(conflicts)],inventory_available:inventory.qualified===true,tracking_only:(s.workers||[]).filter(w=>w.card_id&&inventory.qualified===true&&!inventorySeen.has(w.card_id)).map(w=>w.card_id),truncated:!!(s.tracking?.truncated||s.lifecycle?.truncated||inventory.truncated)},warnings:[...(s.source_errors||[]),...(inventory.errors||[])]};
}
export function snapshotView(value,now=Date.now()){
 const empty={at:0,connection:'unknown',rows:[],counts:{active:0,scheduled:0,completed:0,attention:0},groups:GROUPS.map(name=>({name,rows:[]})),coverage:{},warnings:[],coordinationRecords:[],nativeSource:{available:false}};
 if(!value||value.schema!=='biggy.worker-project-monitor.v1'||!Array.isArray(value.workers)||!Number.isFinite(value.observed_at_ms))return empty;
 const clockSkew=value.observed_at_ms>now+1000;
 const connection=clockSkew?'unknown':['connected','degraded','offline','unknown'].includes(value.connection)?value.connection:'unknown',rows=[],seen=new Set();
 for(const raw of value.workers){if(!raw||typeof raw.id!=='string'||seen.has(raw.id))continue;seen.add(raw.id);
  const identity=raw.identity||{},task=raw.task||{},project=raw.project||{};
  const bound=!!(kinds[identity.kind]&&identity.runtime_id&&identity.host&&identity.source_ref&&identity.task_id===task.id&&raw.identity_source_verified===true);
  const group=bound?kinds[identity.kind]:'Unverified';const lifecycle=Object.hasOwn(labels,task.lifecycle)?task.lifecycle:'unknown';
  const observed=raw.observed_at_ms,age=Number.isFinite(observed)&&observed<=now?now-observed:null;
  const freshness=raw.retainedMetadata?'offline':connection==='offline'?'offline':age===null?'unknown':Math.max(age,now-value.observed_at_ms)>60000?'stale':'recent';
  const runtime=raw.runtime||{},actualRunning=bound&&freshness==='recent'&&['connected','degraded'].includes(connection)&&!raw.retainedMetadata&&(lifecycle==='active'||raw.recordClass==='native-worker')&&runtime.runtime_id===identity.runtime_id&&runtime.run_id&&runtime.verified===true&&runtime.state==='running'&&runtime.source_ref&&Number.isFinite(runtime.observed_at_ms)&&runtime.observed_at_ms<=now&&now-runtime.observed_at_ms<=30000;
  const actualCompleted=bound&&runtime.runtime_id===identity.runtime_id&&!!runtime.run_id&&runtime.verified===true&&runtime.state==='completed'&&!!runtime.source_ref&&Number.isFinite(runtime.observed_at_ms)&&runtime.observed_at_ms<=now;
  const timing={};for(const key of ['activity','started','completed','status']){const t=raw.timing?.[key];timing[key]=t?.source&&Number.isFinite(t.at)&&t.at<=now?t:null;}
  const duration=timing.started&&timing.completed&&timing.completed.at>=timing.started.at&&timing.started.source===timing.completed.source?timing.completed.at-timing.started.at:null;
  const links=[];for(const l of raw.links||[]){const href=safeHref(l?.href);if(href&&['Task','Project'].includes(l.label)&&l.source_ref&&[...(raw.source_refs||[]),identity.source_ref,task.source_ref,project.source_ref].includes(l.source_ref))links.push({label:l.label,href});}
  const nativeStale=raw.recordClass==='native-worker'&&(freshness!=='recent'||age===null||age>30000);
  const nativeStatus=raw.recordClass==='native-worker'&&(nativeStale||raw.nativeStatus==='active'&&!actualRunning)?'unknown':raw.nativeStatus;
  const displayLifecycle=raw.recordClass==='native-worker'&&lifecycle==='active'&&!actualRunning?'unknown':lifecycle;
  const bucket=raw.recordClass==='native-worker'?(actualRunning?'active':raw.nativeStatus==='active'?'attention':['completed','cancelled','archived'].includes(lifecycle)?'completed':['blocked','held','unknown'].includes(lifecycle)?'attention':'scheduled'):lifecycle==='active'?'active':lifecycle==='scheduled'?'scheduled':['completed','cancelled','archived'].includes(lifecycle)?'completed':'attention';
  rows.push({recordClass:raw.recordClass||'historical-inventory',nativeStatus,nativeTurn:raw.nativeTurn,assignmentReport:raw.assignmentReport,sharedWorkerCards:raw.sharedWorkerCards,nativeThreadTitle:raw.nativeThreadTitle,historicalBlocker:raw.historicalBlocker||'',nativeProjectLinked:raw.nativeProjectLinked,id:raw.id,workerKey:identity.runtime_id||raw.id,name:bound?(raw.name==='Worker'||!raw.name?`${group} · ${text(identity.host,35)}`:text(raw.name)): 'Worker identity unverified',host:bound?text(identity.host,35):'',group,bound,task:text(task.title)||'Untitled task',project:project.id&&project.source_ref?text(project.name)||'Project name unreported':(raw.projectConflict?'Project association conflict':'No project association recorded'),projectStatus:raw.projectConflict?'conflict':project.id&&project.source_ref?'reported':'unassigned',status:labels[displayLifecycle],lifecycleBasis:text(task.lifecycle_basis)||'Source task tracking',lifecycle:displayLifecycle,bucket,freshness,sourceObserved:age===null?null:observed,timing,duration,actualRunning:!!actualRunning,actualCompleted:!!actualCompleted,runtimeLabel:actualRunning?'Running · source verified':actualCompleted?'Completed · source verified':raw.recordClass==='native-worker'?nativeStale?'Native status sample stale':runtime.state==='idle'?'Idle · native snapshot':'Native turn status unavailable':'No native execution receipt',blocker:text(raw.blocker,500),links,canonical:raw.canonical,sourceRefs:(raw.source_refs||[identity.source_ref,task.source_ref]).filter(Boolean).map(x=>text(x,500))});
 }
 const counts=Object.fromEntries(VIEWS.map(k=>[k,rows.filter(r=>r.bucket===k).length]));return {at:value.observed_at_ms,connection,rows,counts,coordinationRecords:Array.isArray(value.coordinationRecords)?value.coordinationRecords:[],nativeSource:value.nativeSource||{available:false},groups:GROUPS.map(name=>({name,rows:rows.filter(r=>r.group===name)})),coverage:value.coverage||{},warnings:[...(clockSkew?['Viewer clock differs from source; current activity unknown.']:[]),...(value.warnings||[])].map(x=>text(x,300))};
}
export function timeLabel(t){return t?new Date(t.at).toISOString().replace('T',' ').replace('.000Z',' UTC'):'Unknown';}
export function durationLabel(ms){if(ms===null)return 'Unknown';if(ms<10000)return `${(ms/1000).toFixed(3).replace(/0+$/,'').replace(/\.$/,'')}s`;const s=Math.floor(ms/1000);return s<60?`${s}s`:`${Math.floor(s/60)}m ${s%60}s`;}
export function ageLabel(age){if(age===null)return 'Unknown';const s=Math.floor(age/1000);return s<60?`${s}s ago`:s<3600?`${Math.floor(s/60)}m ago`:`${Math.floor(s/3600)}h ago`;}
