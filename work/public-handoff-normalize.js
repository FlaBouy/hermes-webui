// Dependency-free SHA256 keeps current Code runner module policy unchanged.
function sha256(value){
 const s=unescape(encodeURIComponent(value)),words=[];
 for(let i=0;i<s.length;i++)words[i>>2]=(words[i>>2]||0)|(s.charCodeAt(i)<<(24-(i%4)*8));
 words[s.length>>2]=(words[s.length>>2]||0)|(0x80<<(24-(s.length%4)*8));
 const count=((s.length+8)>>6)+1;words[count*16-1]=s.length*8;
 const K=[],H=[];let n=2;
 while(K.length<64){let prime=true;for(let d=2;d*d<=n;d++)if(n%d===0){prime=false;break;}if(prime){if(H.length<8)H.push((Math.sqrt(n)%1*4294967296)|0);K.push((Math.cbrt(n)%1*4294967296)|0);}n++;}
 const rr=(v,n)=>(v>>>n)|(v<<(32-n));
 for(let j=0;j<words.length;j+=16){const w=[];for(let i=0;i<64;i++){if(i<16)w[i]=words[j+i]||0;else{const a=w[i-15],b=w[i-2];w[i]=((rr(a,7)^rr(a,18)^(a>>>3))+w[i-16]+(rr(b,17)^rr(b,19)^(b>>>10))+w[i-7])|0;}}
 let [a,b,c,d,e,f,g,h]=H;
 for(let i=0;i<64;i++){const t=(h+(rr(e,6)^rr(e,11)^rr(e,25))+((e&f)^(~e&g))+K[i]+w[i])|0,u=((rr(a,2)^rr(a,13)^rr(a,22))+((a&b)^(a&c)^(b&c)))|0;h=g;g=f;f=e;e=(d+t)|0;d=c;c=b;b=a;a=(t+u)|0;}
 [a,b,c,d,e,f,g,h].forEach((v,i)=>H[i]=(H[i]+v)|0);
 }
 return H.map(v=>(v>>>0).toString(16).padStart(8,'0')).join('');
}
function pythonCanonical(v){
 if(v===null)return 'null';if(typeof v==='boolean')return v?'true':'false';
 if(typeof v==='string')return JSON.stringify(v);
 if(typeof v==='number'){if(!Number.isSafeInteger(v))fail('canonical_number');return String(v);}
 if(Array.isArray(v))return '['+v.map(pythonCanonical).join(', ')+']';
 if(object(v))return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+': '+pythonCanonical(v[k])).join(', ')+'}';
 fail('canonical_type');
}
// Architecture A: authenticated caller/journal attestation, not independent native RPC proof.
function object(x){return x!==null&&typeof x==='object'&&!Array.isArray(x)}
function coreHasText(x){return typeof x==='string'&&x.trim().length>0}
function hash(x){return typeof x==='string'&&/^[a-f0-9]{64}$/.test(x)}
function fail(s){throw new Error('core_control_'+s)}
const bindingKeys=['request_id','session_id','conversation_scope_hash','input_hash','module_context_hash','inference_tier'];
function equal(a,b){return JSON.stringify(a)===JSON.stringify(b)}
function validateTaskSourcesContext(t){
 const bad=()=>fail('task_sources_context');
 const exact=(x,keys)=>docKeys(x,keys.split(' '));
 const integer=(n,min=0,max=9007199254740991,nullable=false)=>n===null&&nullable||Number.isSafeInteger(n)&&n>=min&&n<=max;
 const day=x=>typeof x==='string'&&/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(x);
 const days=x=>Array.isArray(x)&&x.length<=42&&x.every(day)&&new Set(x).size===x.length;
 const identity=x=>exact(x,'record_id revision')&&typeof x.record_id==='string'&&/^[A-Za-z0-9_-]{1,100}$/.test(x.record_id)&&integer(x.revision,1);
 if(!exact(t,'schema surface view selected collections')||t.schema!=='task-sources-context-v1'||t.surface!=='task_sources')bad();
 const view=t.view;if(!exact(view,'focus_date view visible_days')||!day(view.focus_date)||!['day','week','month'].includes(view.view)||!days(view.visible_days))bad();
 const selected=t.selected;if(selected!==null&&(!exact(selected,'namespace record_id revision')||!['workspace_task','office_planner'].includes(selected.namespace)||!identity({record_id:selected.record_id,revision:selected.revision})))bad();
 if(!Array.isArray(t.collections)||t.collections.length!==2)bad();
 for(let i=0;i<2;i++){
  const c=t.collections[i],office=i===1,namespace=office?'office_planner':'workspace_task',limit=office?8:200;
  const countKeys=office?'active due overdue waiting':'open scheduled unscheduled';
  if(!exact(c,'namespace revision_field state client_checked_at_ms source_time filter records summary_counts total_known included_count truncated partial invalid_identity_count')||c.namespace!==namespace||c.revision_field!==(office?'version':'revision')||!['ready','idle','loading','error'].includes(c.state)||!integer(c.client_checked_at_ms,1,9007199254740991,true)||c.source_time!==null&&(typeof c.source_time!=='string'||[...c.source_time].length>100)||!Array.isArray(c.records)||c.records.length>limit||!c.records.every(identity)||new Set(c.records.map(r=>r.record_id)).size!==c.records.length||!exact(c.summary_counts,countKeys)||!Object.values(c.summary_counts).every(n=>integer(n,0,9007199254740991,true))||!integer(c.total_known,0,9007199254740991,true)||!integer(c.included_count,0,limit)||c.included_count!==c.records.length||typeof c.truncated!=='boolean'||typeof c.partial!=='boolean'||!integer(c.invalid_identity_count)||((c.state!=='ready'||c.truncated||c.invalid_identity_count>0)&&!c.partial)||c.total_known!==null&&c.total_known<c.included_count)bad();
  const f=c.filter;
  if(!office){if(!exact(f,'kind focus_date view visible_days')||!sameData(f,{kind:'workspace_planner_view',...view}))bad();}
  else if(!exact(f,'kind statuses visible_days include_overdue render_limit')||f.kind!=='office_task_sources_view'||!sameData(f.statuses,['open','waiting'])||!sameData(f.visible_days,view.visible_days)||f.include_overdue!==true||f.render_limit!==8)bad();
 }
 // All new DTO numbers are safe integers, so compact Python canonical bytes
 // are represented exactly by this bounded, data-only serialization.
 const raw=pythonCanonical(t);
 // Canonical default spaces can occur INSIDE strings: remove only separator
 // spaces via a small string-aware scan, never alter observed source_time.
 let compact='',quoted=false,escaped=false;
 for(let i=0;i<raw.length;i++){const ch=raw[i];if(!quoted&&ch===' ')continue;compact+=ch;if(ch==='"'&&!escaped)quoted=!quoted;if(quoted&&ch==='\\'&&!escaped)escaped=true;else escaped=false;}
 if(unescape(encodeURIComponent(compact)).length>32768)bad();
 return t;
}

function validateContext(c,b){
 if(c===null)return;
 const keys=['schema','module','source','request_id','session_id','conversation_scope_hash','record_kind','record_id','record_revision','snapshot_hash','snapshot','context_authority'];
 if(!object(c)||!equal(Object.keys(c).sort(),keys.sort()))fail('context_shape');
 if(c.schema!=='biggy.module_context.v1'||c.context_authority!=='admitted_workspace_snapshot_data_only')fail('context_source');
 const moduleContext=c.snapshot?.module_context,taskContext=c.snapshot?.task_sources_context;
 const taskOrigin=moduleContext?.module==='workspace'&&moduleContext.scope_id==='task_sources'&&moduleContext.source==='task_sources';
 if(moduleContext===undefined){if(c.module!=='workspace'||c.source!=='workspace')fail('context_source');}
 else{
  if(!object(moduleContext)||!sameData(Object.keys(moduleContext).sort(),['module','scope_id','source','provenance'].sort())||moduleContext.provenance!=='owner_gui'||!(moduleContext.module==='argus'&&moduleContext.scope_id==='ask_argus'&&moduleContext.source==='ask_argus'||moduleContext.module==='library'&&moduleContext.scope_id==='library'&&moduleContext.source==='library_query'||moduleContext.module==='tool_armory'&&moduleContext.scope_id==='tool_armory'&&moduleContext.source==='tool_armory'||taskOrigin)||c.module!==moduleContext.module||c.source!==moduleContext.source||!taskOrigin&&(c.record_id!=='workspace_general'||c.record_kind!=='workspace_general'||c.record_revision!==0))fail('context_module_binding');
 }
 for(const k of ['request_id','session_id','conversation_scope_hash'])if(c[k]!==b[k])fail('context_binding');
 const limits={task_id:100,title:240,notes:4000,provenance:200};
 if(!object(c.snapshot)||!equal(Object.keys(c.snapshot).sort(),[...Object.keys(limits),'revision',...(moduleContext===undefined?[]:['module_context']),...(taskContext===undefined?[]:['task_sources_context'])].sort())||Object.entries(limits).some(([k,v])=>typeof c.snapshot[k]!=='string'||c.snapshot[k].length>v))fail('snapshot_shape');
 if(!object(c.snapshot)||!coreHasText(c.record_id)||!Number.isInteger(c.record_revision)||c.record_revision<0||!hash(c.snapshot_hash)||c.snapshot.task_id!==c.record_id||c.snapshot.revision!==c.record_revision)fail('context_record');
 if(taskContext!==undefined){
  if(!taskOrigin)fail('task_context_origin');validateTaskSourcesContext(taskContext);
  const selected=taskContext.selected;
  if(selected!==null&&selected.namespace==='workspace_task'){if(c.record_id!==selected.record_id||c.record_revision!==selected.revision)fail('task_context_selected_workspace');}
  else if(c.record_id!=='workspace_general'||c.record_revision!==0)fail('task_context_selected_office');
 }else if(taskOrigin)fail('task_context_missing');
 if(c.record_kind!==(c.record_id==='workspace_general'?'workspace_general':'captured_task'))fail('context_kind');
 // Hash calculation and authoritative snapshot availability are caller/journal responsibilities.
 // Core compares exact captured context against admission; no invented freshness TTL.
}
function normalizeControl(b,authorized,executionId){
 if(b?.source==='owner_gui_rea_software')return normalizeReaSoftwareAction(b,authorized,executionId);
 if(b?.source==='owner_gui_rea_website')return normalizeReaWebsiteAction(b,authorized,executionId);
 if(!authorized)fail('unauthorized');
 if(b?.decision_input==='owner_gui_assignment'||b?.source==='owner_gui_assignment')return normalizeOwnerAssignment(b,authorized,executionId);
 if(b?.source==='chief_gui')return normalizeChiefSend(b,authorized,executionId);
 if(b?.decision_input==='owner_gui_rea'||b?.source==='owner_gui_rea')return normalizeReaAction(b,authorized,executionId);
 if(b?.core_phase==='source_result'||b?.core_phase==='final_disposition')return normalizeRecordReturn(b,authorized,executionId);
 if(!object(b)||!['admission','disposition'].includes(b.core_phase))fail('phase');
 const allowed=['authority','source','requester','correlation_id','core_phase','objective','module_context',...bindingKeys,'admission_receipt','native_output','source_capabilities','source_capabilities_hash'];
 if(Object.keys(b).some(k=>!allowed.includes(k)))fail('unknown_member');
 if(!coreHasText(b.authority)||!b.authority.startsWith('owner_')||b.authority.startsWith('owner_chief'))fail('authority');
 if(b.requester!==undefined&&!coreHasText(b.requester))fail('requester_type');
 if(!['biggy','workspace'].includes(b.source)||!coreHasText(b.correlation_id)||!coreHasText(b.objective)||b.objective.length>4000)fail('source_or_objective');
 for(const k of ['request_id','session_id'])if(!coreHasText(b[k]))fail('identity');
 for(const k of ['conversation_scope_hash','input_hash','module_context_hash'])if(!hash(b[k]))fail('hash');
 if(b.inference_tier!=='ordinary')fail('ordinary_only');
 if(!Object.prototype.hasOwnProperty.call(b,'module_context'))fail('context_missing');
 validateContext(b.module_context,b);
 if(sha256(pythonCanonical(b.module_context))!==b.module_context_hash)fail('context_hash');
 if(b.module_context!==null&&sha256(pythonCanonical(b.module_context.snapshot))!==b.module_context.snapshot_hash)fail('snapshot_hash');
 if(b.source==='workspace'&&b.module_context===null)fail('workspace_context_missing');
 const caps=sourceCaps(b);
 const binding=Object.fromEntries(bindingKeys.map(k=>[k,b[k]]));
 const common={...binding,correlation_id:b.correlation_id,producer_kind:'delegated_native_gpt',named_agent_node_executed:false,trust_boundary:'authenticated_existing_caller_native_journal',core_execution_id:String(executionId),module_context:b.module_context,...(caps!==null?{source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash}:{})};
 if(b.core_phase==='admission'){
  if(b.native_output!==undefined||b.admission_receipt!==undefined)fail('admission_output');
  return {...common,phase:'admission',permitted:true,status:'accepted',native_rpc_allowed:true,scope_hash:b.conversation_scope_hash,operation_id:'core-admission-'+String(executionId),request:b};
 }
 const a=b.admission_receipt,o=b.native_output;
 if(caps!==null&&(!sameData(a?.source_capabilities,caps)||a.source_capabilities_hash!==b.source_capabilities_hash)||caps===null&&a?.source_capabilities!==undefined)fail('admission_capabilities');
 if(!object(a)||a.phase!=='admission'||a.permitted!==true||a.status!=='accepted'||a.native_rpc_allowed!==true||!coreHasText(a.core_execution_id)||a.operation_id!=='core-admission-'+a.core_execution_id||a.scope_hash!==b.conversation_scope_hash)fail('admission_receipt');
 for(const k of bindingKeys)if(a[k]!==b[k])fail('admission_binding');
 if(a.correlation_id!==b.correlation_id||!equal(a.module_context,b.module_context))fail('admission_context');
 if(!object(o)||!['conversation','governed_read'].includes(o.decision_kind))fail('native_output');
 const outputKeys=['decision_kind','native_output_receipt','module_context',o.decision_kind==='conversation'?'conversation_reply':'gpt_planning'];
 if(Object.keys(o).some(k=>!outputKeys.includes(k)))fail('output_member');
 const r=o.native_output_receipt;
 if(!object(r)||Object.keys(r).some(k=>!['request_id','session_id','conversation_scope_hash','input_hash','native_receiver','native_turn_id','native_response_id','inference_tier','reasoning_authority'].includes(k)))fail('native_receipt_shape');
 for(const k of ['request_id','session_id','conversation_scope_hash','input_hash','inference_tier'])if(r[k]!==b[k])fail('native_binding');
 if(r.reasoning_authority!=='native_frontier_gpt'||!['native_receiver','native_turn_id','native_response_id'].every(k=>coreHasText(r[k])))fail('native_provenance');
 if(!equal(o.module_context??null,b.module_context))fail('native_context');
 if(o.decision_kind==='conversation'){
  if(!coreHasText(o.conversation_reply)||o.conversation_reply.trim()==='AGENT_TURN')fail('conversation_reply');
  return {...common,phase:'disposition',permitted:true,operation_id:a.operation_id,admission_execution_id:a.core_execution_id,decision_kind:'conversation',conversation_reply:o.conversation_reply,status:'COMPLETED',final_answer:true,requestedTools:[],native_output:o};
 }
 const p=o.gpt_planning;
 const planKeys=['schema_version','provenance','tier','native_receiver','native_turn_id','native_response_id','handoff_request_id','read_objective','structured_intent','allowed_read_tools','delivery_presentation','weather_operation','weather_parameters','owner_request_verbatim','calendar_window','route_parameters','module_context','record_read','document_read'];
 if(!object(p)||Object.keys(p).some(k=>!planKeys.includes(k))||p.schema_version!==2||p.tier!=='ordinary'||!coreHasText(p.provenance)||!coreHasText(p.read_objective)||p.read_objective.length>4000)fail('full_plan');
 for(const k of ['native_receiver','native_turn_id','native_response_id'])if(p[k]!==r[k])fail('plan_native_binding');
 if(p.handoff_request_id!==b.request_id||!equal(p.module_context??null,b.module_context))fail('plan_binding');
 const intent=p.structured_intent;
 if(!object(intent)||!coreHasText(intent.kind)||intent.kind.length>120||typeof intent.needs_evidence!=='boolean'||intent.write_requested!==false||Object.keys(intent).some(k=>!['kind','needs_evidence','write_requested'].includes(k)))fail('write_or_intent');
 const tools=p.allowed_read_tools,known=['calendar_read','mail_read','memory_search','records_read','weather_read','rag_read','web_research_read','maps_read'];
 if(!Array.isArray(tools)||!tools.length||tools.some(t=>typeof t!=='string'||!known.includes(t))||new Set(tools).size!==tools.length)fail('unknown_tools');
 for(const k of ['owner_request_verbatim','delivery_presentation','weather_operation'])if(p[k]!==undefined&&typeof p[k]!=='string')fail('plan_member_type');
 if(p.weather_parameters!==undefined&&(!object(p.weather_parameters)||Object.values(p.weather_parameters).some(x=>typeof x!=='string')))fail('weather_parameters');
 if(tools.includes('weather_read')&&(!['regional_forecast','current_conditions','gulf_storm_tracking'].includes(p.weather_operation)||(!coreHasText(p.weather_parameters?.postal_code)&&!coreHasText(p.weather_parameters?.location_label)&&p.weather_operation!=='gulf_storm_tracking')))fail('weather_contract');
 if(tools.includes('calendar_read')&&(!object(p.calendar_window)||!coreHasText(p.calendar_window.time_min)||!coreHasText(p.calendar_window.time_max)||!Number.isFinite(Date.parse(p.calendar_window.time_min))||!Number.isFinite(Date.parse(p.calendar_window.time_max))||Date.parse(p.calendar_window.time_max)<=Date.parse(p.calendar_window.time_min)||Date.parse(p.calendar_window.time_max)-Date.parse(p.calendar_window.time_min)>31*86400000))fail('calendar_contract');
 if(p.document_read!==undefined&&!tools.includes('rag_read'))fail('unexpected_document_selection');
 if(p.record_read!==undefined&&!tools.includes('records_read'))fail('unexpected_record_selection');
 const document=selectDocumentRead(p,b,{...common,operation_id:a.operation_id,admission_execution_id:a.core_execution_id});if(document)return document;
 const record=tools.includes('records_read')?selectRecordRead(p,b,{...common,operation_id:a.operation_id,admission_execution_id:a.core_execution_id}):null;
 if(record)return record;
 // Core capability disposition: these are actual existing evidence paths, not generic record aliases.
 if(p.delivery_presentation!==undefined&&!['text_only','gulf_storm_tracking_map','weather_summary_card'].includes(p.delivery_presentation))fail('presentation_contract');
 if(tools.includes('maps_read')&&(!object(p.route_parameters)||Object.keys(p.route_parameters).sort().join(',')!=='destination,origin'||Object.values(p.route_parameters).some(v=>typeof v!=='string'||!v.trim()||v.length>500||/[\x00-\x1f]/.test(v))))fail('route_parameters');
 if(p.route_parameters!==undefined&&!tools.includes('maps_read'))fail('unexpected_route_parameters');
 const capabilities={rag_read:'rag_core',weather_read:'weather',calendar_read:'calendar_read',web_research_read:'research',maps_read:'maps'};
 const unsupported=tools.filter(t=>!Object.prototype.hasOwnProperty.call(capabilities,t));
 return {...common,phase:'disposition',permitted:true,operation_id:a.operation_id,admission_execution_id:a.core_execution_id,decision_kind:'governed_read',status:unsupported.length?'UNSUPPORTED_SOURCE':'TOOL_PENDING',final_answer:false,unsupported_capabilities:unsupported,requestedTools:unsupported.length?[]:tools.map(t=>capabilities[t]),native_output:o,full_native_plan:p,evidenceRequired:true,requiresApproval:false,memory:{action:'read_none',writeAllowed:false},routingObjective:p.read_objective,conversation_reply:null,request:b};
}
function governControl(n){
 const {request,...out}=n;
 if(n.coreControlReturn||n.phase==='admission'||n.decision_kind==='conversation'||n.status==='UNSUPPORTED_SOURCE')return {...out,coreControlReturn:true};
 const p=n.full_native_plan;
 return {...out,coreControlReturn:false,schemaVersion:1,correlationId:n.correlation_id,operationId:n.operation_id,plannerPath:'delegated_native_gpt',intent:p.structured_intent.kind,destination:'',destinationQuery:p.read_objective,origin:'',weatherLocation:p.weather_parameters?.postal_code||p.weather_parameters?.location_label||'',weather_operation:p.weather_operation||'none',weather_parameters:p.weather_parameters||{},radarRequested:p.weather_operation==='gulf_storm_tracking',calendarWindow:p.calendar_window||null,destinationResearchRequired:false,spokenText:'Core admitted this read; evidence is required before an answer.',answer:{plan:{...p,required_tools:n.requestedTools,evidence_required:true,memory_action:'read_none',requires_approval:false},evidence:null},citations:[],auditChain:[{stage:'core_disposition',producer:'delegated_native_gpt',named_agent_node_executed:false,status:'evidence_required'}]};
}

function sameData(a,b){const stable=x=>{if(Array.isArray(x))return x.map(stable);if(object(x))return Object.fromEntries(Object.keys(x).sort().map(k=>[k,stable(x[k])]));return x;};return JSON.stringify(stable(a))===JSON.stringify(stable(b));}
function sourceCaps(b){
 if(b.source_capabilities===undefined&&b.source_capabilities_hash===undefined)return null;
 const caps=b.source_capabilities;
 if(!Array.isArray(caps)||caps.length>5||!hash(b.source_capabilities_hash)||sha256(pythonCanonical(caps))!==b.source_capabilities_hash)fail('capability_hash');
 if(caps.some(c=>c?.namespace==='original_armory')){if(caps.length!==1)fail('original_directory_capability_set');validateOriginalDirectoryCap(caps[0],b);return caps;}
 if(caps.some(c=>c?.namespace==='original_armory_registry')){if(caps.length!==1)fail('registry_capability_set');validateRegistryCap(caps[0],b);return caps;}
 const seen=new Set();let previous='';
 for(const c of caps){
  if(c?.namespace==='tool_catalog'){if(seen.has(c.namespace)||c.namespace<previous)fail('capability_descriptor');validateCatalogCap(c,b);seen.add(c.namespace);previous=c.namespace;continue;}
  if(c?.namespace==='daily_brief'){if(seen.has(c.namespace)||c.namespace<previous)fail('capability_descriptor');validateBriefCap(c,b);seen.add(c.namespace);previous=c.namespace;continue;}
  if(c?.namespace==='library_document'){if(seen.has(c.namespace)||c.namespace<previous)fail('capability_descriptor');validateDocCap(c,b);seen.add(c.namespace);previous=c.namespace;continue;}
  const keys=['namespace','profile','session_id','qualified','description','operations','revision_field','provenance_fields','owner_approval_coverage'];
  if(!object(c)||!sameData(Object.keys(c).sort(),keys.sort())||!['office_planner','workspace_task'].includes(c.namespace)||seen.has(c.namespace)||c.namespace<previous||typeof c.profile!=='string'||!/^[-A-Za-z0-9_]{1,64}$/.test(c.profile)||c.session_id!==b.session_id||c.qualified!==true||!coreHasText(c.description)||c.description.length>4000||!sameData(c.operations,['list','detail'])||c.owner_approval_coverage!=='not_an_approval_queue')fail('capability_descriptor');
  if(sha256(c.profile+':'+b.session_id)!==b.conversation_scope_hash)fail('capability_profile_scope');
  const office=c.namespace==='office_planner';if(c.revision_field!==(office?'version':'revision')||!sameData(c.provenance_fields,office?['source','created','updated']:['provenance','source_key','created_at','updated_at']))fail('capability_provenance');
  seen.add(c.namespace);previous=c.namespace;
 }
 return caps;
}
function selectRecordRead(p,b,common){
 const q=p.record_read,caps=sourceCaps(b);
 if(q?.namespace==='daily_brief')return selectBriefRead(p,b,common);
 if(q?.namespace==='tool_catalog')return selectCatalogRead(p,b,common);
 if(q?.namespace==='original_armory_registry')return selectRegistryRead(p,b,common);
 if(q?.namespace==='original_armory')return selectOriginalDirectory(p,b,common);
 if(!q||!caps)return null;
 if(object(q)&&Object.prototype.hasOwnProperty.call(q,'sources')){
  if(!docKeys(q,['sources'])||!Array.isArray(q.sources)||q.sources.length!==2||q.sources[0]?.namespace!=='office_planner'||q.sources[1]?.namespace!=='workspace_task')fail('compound_record_selection');
  const requests=q.sources.map(selector=>selectRecordRead({...p,record_read:selector},b,common)?.source_request);
  if(requests.some(r=>!r)||requests[0].profile!==requests[1].profile)fail('compound_record_binding');
  const req={request_id:b.request_id,session_id:b.session_id,profile:requests[0].profile,namespace:'task_sources',operation_id:common.operation_id,source_capabilities_hash:b.source_capabilities_hash,sources:requests.map(r=>Object.fromEntries(['namespace','record_id','expected_revision','limit','status'].map(k=>[k,r[k]])))};
  return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
 }
 if(!object(q)||Object.keys(q).some(k=>!['namespace','record_id','expected_revision','limit','status'].includes(k)))fail('record_selection_shape');
 const cap=caps.find(c=>c.namespace===q.namespace);if(!cap)fail('record_namespace_unqualified');
 if(p.allowed_read_tools.length!==1||p.allowed_read_tools[0]!=='records_read')fail('record_mixed_tools_unqualified');
 const id=q.record_id??null,rev=q.expected_revision??null,limit=q.limit??50,status=q.status??null;
 if(id!==null&&(typeof id!=='string'||!/^[-A-Za-z0-9_]{1,128}$/.test(id)||!Number.isSafeInteger(rev)||rev<1)||id===null&&rev!==null)fail('record_identity_revision');
 if(!Number.isInteger(limit)||limit<1||limit>100||status!==null&&(typeof status!=='string'||!status.trim()||status.length>40||/[\x00-\x1f]/.test(status)))fail('record_bounds');
 if(b.module_context?.source==='workspace'&&q.namespace==='workspace_task'&&id===b.module_context.record_id&&rev!==b.module_context.record_revision)fail('record_context_revision');
 const selected=b.module_context?.snapshot?.task_sources_context?.selected;if(selected&&q.namespace===selected.namespace&&id===selected.record_id&&rev!==selected.revision)fail('record_context_revision');
 const req={request_id:b.request_id,session_id:b.session_id,profile:cap.profile,namespace:cap.namespace,operation_id:common.operation_id,record_id:id,expected_revision:rev,limit,status};
 return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
}
function sourceDisposition(b,id){
 const d=b.source_disposition_receipt;if(!object(d)||d.phase!=='disposition'||d.status!=='SOURCE_REQUESTED'||d.permitted!==true||!coreHasText(d.core_execution_id)||!object(d.native_output))fail('source_disposition_receipt');
 const request={};for(const k of ['authority','source','requester','correlation_id','objective','module_context',...bindingKeys,'source_capabilities','source_capabilities_hash','admission_receipt'])if(b[k]!==undefined)request[k]=b[k];
 request.core_phase='disposition';request.native_output=d.native_output;
 const expected=normalizeControl(request,true,id);
 if(expected.status!=='SOURCE_REQUESTED'||!sameData(expected.source_request,d.source_request)||!sameData(expected.native_output,d.native_output)||expected.operation_id!==d.operation_id)fail('source_disposition_binding');
 for(const k of [...bindingKeys,'correlation_id','source_capabilities_hash'])if(expected[k]!==d[k])fail('source_disposition_binding');
 return {d,expected};
}
function validateRecordPacket(b,req){
 const p=b.source_packet;
 const keys=['schema','namespace','profile','session_id','request_id','operation_id','source_observed_at','complete','rows','gaps','owner_approval_coverage','source_revision'];
 if(!object(p)||!sameData(Object.keys(p).sort(),keys.sort())||p.schema!=='core.canonical-record-read.v1')fail('source_packet_shape');
 for(const k of ['namespace','profile','session_id','request_id','operation_id'])if(p[k]!==req[k])fail('source_packet_binding');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision)fail('source_packet_hash');
 let canonical,rows;try{canonical=JSON.parse(b.source_packet_canonical_json);rows=JSON.parse(b.source_rows_canonical_json);}catch(e){fail('source_canonical_json');}
 if(!sameData(canonical,p)||!sameData(rows,p.rows))fail('source_canonical_values');
 if(!Array.isArray(p.rows)||p.rows.length>req.limit||typeof p.complete!=='boolean'||!Array.isArray(p.gaps)||p.gaps.some(x=>x!=='row_limit')||p.complete!==(!p.gaps.length)||p.owner_approval_coverage!=='not_an_approval_queue'||!coreHasText(p.source_observed_at)||!Number.isFinite(Date.parse(p.source_observed_at)))fail('source_coverage');
 const office=req.namespace==='office_planner',fields=office?['id','title','status','priority','notes','source','waiting_on','project','review_project_id','due','timezone','created','updated','version','source_id','record_revision','owner_approval_state']:['id','project_id','title','status','priority','notes','revision','created_at','updated_at','provenance','source_key','source_id','record_revision','owner_approval_state'];
 const ids=new Set();
 for(const row of p.rows){
  if(!object(row)||!sameData(Object.keys(row).sort(),fields.slice().sort())||!coreHasText(row.id)||!/^[-A-Za-z0-9_]{1,128}$/.test(row.id)||ids.has(row.id)||typeof row.title!=='string'||typeof row.status!=='string'||!Number.isSafeInteger(row.record_revision)||row.record_revision<1||row.record_revision!==row[office?'version':'revision']||row.source_id!==req.namespace+':'+req.profile+':'+row.id||row.owner_approval_state!=='unqualified'||unescape(encodeURIComponent(JSON.stringify(row))).length>32768)fail('source_row');
  if(req.record_id!==null&&(row.id!==req.record_id||row.record_revision!==req.expected_revision))fail('source_record_revision');
  if(req.status!==null&&row.status!==req.status)fail('source_filter');ids.add(row.id);
 }
 if(req.record_id!==null&&p.rows.length>1)fail('source_detail_count');
 return p;
}
function validateTaskSourcesPacket(b,req){
 const p=b.source_packet,keys=['schema','namespace','profile','session_id','request_id','operation_id','source_capabilities_hash','source_observed_at','complete','rows','gaps','owner_approval_coverage','source_revision'];
 if(!docKeys(p,keys)||p.schema!=='core.task-sources-read.v1')fail('compound_packet_shape');
 for(const k of ['namespace','profile','session_id','request_id','operation_id','source_capabilities_hash'])if(p[k]!==req[k])fail('compound_packet_binding');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision)fail('compound_packet_hash');
 if(unescape(encodeURIComponent(b.source_packet_canonical_json)).length>2097152)fail('compound_packet_too_large');
 let raw,rows;try{raw=JSON.parse(b.source_packet_canonical_json);rows=JSON.parse(b.source_rows_canonical_json)}catch(e){fail('compound_canonical_json')}
 if(!sameData(raw,p)||!sameData(rows,p.rows)||!docClock(p.source_observed_at)||!Array.isArray(p.rows)||p.rows.length!==2||typeof p.complete!=='boolean'||!Array.isArray(p.gaps)||p.owner_approval_coverage!=='not_an_approval_queue')fail('compound_coverage');
 const gaps=[];
 for(let i=0;i<2;i++){
  const entry=p.rows[i],selector=req.sources[i],child={request_id:req.request_id,session_id:req.session_id,profile:req.profile,namespace:selector.namespace,operation_id:req.operation_id,record_id:selector.record_id,expected_revision:selector.expected_revision,limit:selector.limit,status:selector.status};
  if(!docKeys(entry,['namespace','source_request','source_evidence','failure'])||entry.namespace!==child.namespace||!sameData(entry.source_request,child))fail('compound_child_binding');
  if(entry.failure!==null){
   if(entry.source_evidence!==null||!['source_unavailable','source_unqualified','source_read_failed'].includes(entry.failure))fail('compound_child_failure');
   gaps.push(child.namespace+':'+entry.failure);
  }else{
   if(!docKeys(entry.source_evidence,['source_packet','source_packet_canonical_json','source_rows_canonical_json','source_packet_hash']))fail('compound_child_evidence');
   const packet=validateRecordPacket(entry.source_evidence,child);
   if(!docClock(packet.source_observed_at)||Date.parse(packet.source_observed_at)>Date.parse(p.source_observed_at))fail('compound_child_clock');
   for(const gap of packet.gaps)gaps.push(child.namespace+':'+gap);
  }
 }
 const uniqueGaps=[...new Set(gaps)].sort();if(!sameData(p.gaps,uniqueGaps)||p.complete!==(!uniqueGaps.length))fail('compound_completeness');
 return p;
}
function normalizeRecordReturn(b,authorized,id){
 if(!authorized)fail('unauthorized');
 const allowed=['authority','source','requester','correlation_id','core_phase','objective','module_context',...bindingKeys,'source_capabilities','source_capabilities_hash','admission_receipt','native_output','source_disposition_receipt','source_result_receipt','source_packet','source_packet_canonical_json','source_rows_canonical_json','source_packet_hash','interpretation_admission_receipt'];
 if(!object(b)||Object.keys(b).some(k=>!allowed.includes(k)))fail('source_return_member');
 const {d,expected}=sourceDisposition(b,id);
 const envelope=b.core_phase==='final_disposition'&&object(b.source_result_receipt)?{...b,...Object.fromEntries(['source_packet','source_packet_canonical_json','source_rows_canonical_json','source_packet_hash'].map(k=>[k,b[k]??b.source_result_receipt[k]]))}:b;
 const p=expected.source_request.namespace==='original_armory_registry'?validateRegistryPacket(envelope,expected.source_request):expected.source_request.namespace==='original_armory'?validateOriginalDirectoryPacket(envelope,expected.source_request):expected.source_request.namespace==='tool_catalog'?validateCatalogPacket(envelope,expected.source_request,expected.source_capabilities):expected.source_request.namespace==='task_sources'?validateTaskSourcesPacket(envelope,expected.source_request):expected.source_request.namespace==='daily_brief'?validateBriefPacket(envelope,expected.source_request):expected.source_request.namespace==='library_document'?validateDocumentPacket(envelope,expected.source_request,expected.source_capabilities):validateRecordPacket(envelope,expected.source_request);
 const summary={namespace:p.namespace,profile:p.profile,source_revision:p.source_revision,source_observed_at:p.source_observed_at,source_complete:p.complete,source_gaps:p.gaps,source_row_count:p.rows.length,owner_approval_coverage:'not_an_approval_queue'};
 const common={...Object.fromEntries(bindingKeys.map(k=>[k,expected[k]])),correlation_id:expected.correlation_id,operation_id:expected.operation_id,admission_execution_id:expected.admission_execution_id,source_disposition_execution_id:d.core_execution_id,source_capabilities:expected.source_capabilities,source_capabilities_hash:expected.source_capabilities_hash,producer_kind:'delegated_native_gpt',named_agent_node_executed:false,trust_boundary:'authenticated_existing_caller_native_journal',core_execution_id:String(id),source_packet_hash:envelope.source_packet_hash,...summary};
 if(b.core_phase==='source_result'){
  if(b.native_output!==undefined||b.source_result_receipt!==undefined)fail('source_result_native_output');
  return {...common,phase:'source_result',permitted:true,status:'EVIDENCE_READY',final_answer:false,coreControlReturn:true,source_packet:p,source_packet_canonical_json:b.source_packet_canonical_json,source_rows_canonical_json:b.source_rows_canonical_json,requestedTools:[]};
 }
 const e=b.source_result_receipt,o=b.native_output;
 if(!object(e)||e.phase!=='source_result'||e.status!=='EVIDENCE_READY'||e.permitted!==true||e.final_answer!==false||!coreHasText(e.core_execution_id)||!sameData(e.source_packet,p))fail('source_result_receipt');
 for(const k of [...bindingKeys,'correlation_id','operation_id','source_capabilities_hash','source_packet_hash','source_disposition_execution_id'])if(e[k]!==common[k])fail('source_result_binding');
 if(!object(o)||!sameData(Object.keys(o).sort(),['decision_kind','conversation_reply','interpretation_receipt'].sort())||o.decision_kind!=='source_answer'||!coreHasText(o.conversation_reply)||o.conversation_reply.trim()==='AGENT_TURN')fail('source_answer');
 const r=o.interpretation_receipt,keys=['parent_request_id','operation_id','source_packet_hash','source_result_execution_id','request_id','session_id','conversation_scope_hash','input_hash','native_receiver','native_turn_id','native_response_id','inference_tier','reasoning_authority'];
 if(!object(r)||!sameData(Object.keys(r).sort(),keys.sort())||r.parent_request_id!==b.request_id||r.operation_id!==common.operation_id||r.source_packet_hash!==envelope.source_packet_hash||r.source_result_execution_id!==e.core_execution_id||r.session_id!==b.session_id||r.conversation_scope_hash!==b.conversation_scope_hash||r.inference_tier!=='ordinary'||r.reasoning_authority!=='native_frontier_gpt'||!hash(r.input_hash)||!['request_id','native_receiver','native_turn_id','native_response_id'].every(k=>coreHasText(r[k]))||r.request_id!==childInterpretationId(b.conversation_scope_hash,b.request_id,common.operation_id,envelope.source_packet_hash))fail('interpretation_binding');
 const child=b.interpretation_admission_receipt;
 if(!object(child)||child.phase!=='admission'||child.permitted!==true||child.status!=='accepted'||child.native_rpc_allowed!==true||!coreHasText(child.core_execution_id)||child.operation_id!=='core-admission-'+child.core_execution_id||child.request_id!==r.request_id||child.session_id!==b.session_id||child.conversation_scope_hash!==b.conversation_scope_hash||child.scope_hash!==b.conversation_scope_hash||child.input_hash!==r.input_hash||child.inference_tier!=='ordinary'||child.module_context!==null||child.module_context_hash!==sha256('null'))fail('interpretation_admission');
 sourceCaps({...b,source_capabilities:child.source_capabilities,source_capabilities_hash:child.source_capabilities_hash});
 return {...common,interpretation_admission_execution_id:child.core_execution_id,interpretation_operation_id:child.operation_id,phase:'final_disposition',permitted:true,status:p.complete?'COMPLETED':'PARTIAL_EVIDENCE',final_answer:p.complete,decision_kind:'source_answer',conversation_reply:o.conversation_reply,interpretation_receipt:r,source_result_execution_id:e.core_execution_id,coreControlReturn:true,requestedTools:[],answer_scope:p.namespace==='original_armory_registry'?'qualified_original_armory_registry_discovery_only':p.namespace==='original_armory'?'qualified_original_armory_directory_only':p.namespace==='tool_catalog'?'qualified_tool_catalog_metadata_only':p.namespace==='task_sources'?'canonical_task_sources_only':p.namespace==='daily_brief'?'qualified_daily_brief_sources_only':p.namespace==='library_document'?'qualified_library_documents_only':'canonical_task_records_only'};
}
function childInterpretationId(scope,rid,op,packet){
 const ns='6ba7b8119dad11d180b400c04fd430c8';let s='';for(let i=0;i<ns.length;i+=2)s+=String.fromCharCode(parseInt(ns.slice(i,i+2),16));s+=unescape(encodeURIComponent('biggy-core-source:'+scope+':'+rid+':'+op+':'+packet));
 const words=[];for(let i=0;i<s.length;i++)words[i>>2]=(words[i>>2]||0)|(s.charCodeAt(i)<<(24-i%4*8));words[s.length>>2]=(words[s.length>>2]||0)|(0x80<<(24-s.length%4*8));words[(((s.length+8)>>6)+1)*16-1]=s.length*8;
 const H=[0x67452301,0xefcdab89,0x98badcfe,0x10325476,0xc3d2e1f0],rot=(v,n)=>(v<<n)|(v>>>(32-n));
 for(let j=0;j<words.length;j+=16){const w=[];for(let i=0;i<80;i++)w[i]=i<16?(words[j+i]||0):rot(w[i-3]^w[i-8]^w[i-14]^w[i-16],1);let [a,b,c,d,e]=H;
 for(let i=0;i<80;i++){const f=i<20?(b&c)|(~b&d):i<40?b^c^d:i<60?(b&c)|(b&d)|(c&d):b^c^d,k=i<20?0x5a827999:i<40?0x6ed9eba1:i<60?0x8f1bbcdc:0xca62c1d6,t=(rot(a,5)+f+e+k+w[i])|0;e=d;d=c;c=rot(b,30);b=a;a=t;}[a,b,c,d,e].forEach((v,i)=>H[i]=(H[i]+v)|0);}
 let hex=H.map(v=>(v>>>0).toString(16).padStart(8,'0')).join('').slice(0,32);hex=hex.slice(0,12)+'5'+hex.slice(13,16)+((parseInt(hex[16],16)&3)|8).toString(16)+hex.slice(17);return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
}

// Exact existing-store DTO; no document I/O or source authority is created here.
const documentGaps=['source_selection_unavailable','source_selection_changed','content_revision_conflict','source_missing','source_outside_library','source_unreadable','file_byte_limit','file_changed_during_read','unsupported_document_format','extractor_unavailable','extraction_failed','empty_extraction','text_char_limit','row_limit','packet_byte_limit','preview_revision_unverified','retrieval_unavailable','no_verified_documents','prior_revision_unqualified','pdf_text_coverage_unverified','named_document_not_found','named_document_ambiguous','named_document_catalog_incomplete'];
function docKeys(v,keys){return object(v)&&sameData(Object.keys(v).sort(),keys.slice().sort())}
function docSource(s){return typeof s==='string'&&s.length>0&&[...s].length<=2048&&s===s.trim()&&!s.startsWith('/')&&!s.includes('\\')&&!s.includes('://')&&!/(?:^|\/)api\/extensions\/smedley-engineering\/sidecar\/(?:doc|preview)\//i.test(s)&&!/[%?#]/.test(s)&&!/[\x00-\x1f]/.test(s)&&s.split('/').every(p=>p&&p!=='.'&&p!=='..')&&/\.(pdf|docx|doc)$/i.test(s)}
function docRevision(r){return r===null||typeof r==='string'&&r.length>0&&[...r].length<=200&&!/[\x00-\x1f]/.test(r)}
function docPreview(s){let rel=s;try{rel=decodeURIComponent(rel)}catch(e){}const route=/\.pdf$/i.test(rel)?'doc':'preview';const quoted=encodeURIComponent(rel).replace(/[!'()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase()).replace(/%2F/g,'/');return '/api/extensions/smedley-engineering/sidecar/'+route+'/'+quoted}
function docClock(v){return typeof v==='string'&&v.length<=80&&/T.*(?:Z|[+-]\d\d:\d\d)$/.test(v)&&Number.isFinite(Date.parse(v))}
function docSelection(s,c){
 if(!docKeys(s,['schema','namespace','profile','session_id','source','document_revision','content_sha256','provenance','selection_hash'])||s.schema!=='core.document-selection.v1'||s.namespace!=='library_document'||s.profile!==c.profile||s.session_id!==c.session_id||!docSource(s.source)||!docRevision(s.document_revision)||(s.content_sha256!==null&&!hash(s.content_sha256)))fail('document_selection');
 const p=s.provenance;if(!docKeys(p,['title','url','selection_store'])||(p.title!==null&&(typeof p.title!=='string'||[...p.title].length>512))||p.url!==docPreview(s.source)||p.selection_store!=='session.active_document')fail('document_selection_provenance');
 const raw=Object.fromEntries(Object.entries(s).filter(([k])=>k!=='selection_hash'));if(!hash(s.selection_hash)||sha256(pythonCanonical(raw))!==s.selection_hash)fail('document_selection_hash');
 return s;
}
function validateDocCap(c,b){
 const keys=['namespace','profile','session_id','qualified','description','operations','revision_field','provenance_fields','owner_approval_coverage','selected_document'];
 if(!docKeys(c,keys)||c.namespace!=='library_document'||c.qualified!==true||typeof c.profile!=='string'||!/^[-A-Za-z0-9_]{1,64}$/.test(c.profile)||c.session_id!==b.session_id||c.description!=='Existing root-confined library documents via existing Core retrieval and local same-byte extraction'||!sameData(c.operations,['search','detail'])||c.revision_field!=='content_sha256'||!sameData(c.provenance_fields,['source','document_revision','source_observed_at'])||c.owner_approval_coverage!=='not_an_approval_queue')fail('document_capability');
 if(sha256(c.profile+':'+b.session_id)!==b.conversation_scope_hash)fail('capability_profile_scope');
 if(c.selected_document!==null)docSelection(c.selected_document,c);
}
function selectDocumentRead(p,b,common){
 const q=p.document_read;if(q===undefined){const caps=sourceCaps(b);if(p.allowed_read_tools.includes('rag_read')&&caps?.some(c=>c.namespace==='library_document'))fail('document_selection_required');return null;}
 if(!object(q)||Object.keys(q).some(k=>!['operation','source','selection_hash','limit','target_title'].includes(k))||!['search','detail'].includes(q.operation)||!sameData(p.allowed_read_tools,['rag_read']))fail('document_read_shape');
 const caps=sourceCaps(b),cap=caps&&caps.find(c=>c.namespace==='library_document');if(!cap)fail('document_capability_missing');
 const limit=q.limit===undefined?3:q.limit;if(!Number.isInteger(limit)||limit<1||limit>5)fail('document_read_limit');
 const read={operation:q.operation,source:q.source??null,selection_hash:q.selection_hash??null,limit,target_title:q.target_title===undefined?null:q.target_title};
 if(!docTargetTitle(read.target_title))fail('document_target_title');
 if(read.operation==='detail'){
  const s=cap.selected_document;if(read.target_title!==null)fail('document_detail_target');if(!s||!docSource(read.source)||!hash(read.selection_hash)||read.source!==s.source||read.selection_hash!==s.selection_hash)fail('document_detail_selection');
 }else if(read.selection_hash!==null||(read.source!==null&&(!docSource(read.source)||read.target_title!==null)))fail('document_search_retarget');
 if(p.read_objective!==p.read_objective.trim())fail('document_query_binding');
 const req={request_id:b.request_id,session_id:b.session_id,profile:cap.profile,namespace:'library_document',operation_id:common.operation_id,document_read:read,query:p.read_objective};
 return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
}
function validateDocumentPacket(b,req,caps){
 const p=b.source_packet,keys=['schema','namespace','profile','session_id','request_id','operation_id','source_observed_at','complete','rows','gaps','owner_approval_coverage','source_revision','selection_hash'];
 if(!docKeys(p,keys)||p.schema!=='core.document-read.v1')fail('document_packet_shape');
 for(const k of ['namespace','profile','session_id','request_id','operation_id'])if(p[k]!==req[k])fail('document_packet_binding');
 if(p.selection_hash!==req.document_read.selection_hash)fail('document_packet_selection');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision)fail('document_packet_hash');
 let canonical,rows;try{canonical=JSON.parse(b.source_packet_canonical_json);rows=JSON.parse(b.source_rows_canonical_json)}catch(e){fail('document_canonical_json')}
 if(!sameData(canonical,p)||!sameData(rows,p.rows)||unescape(encodeURIComponent(b.source_packet_canonical_json)).length>2*1024*1024)fail('document_canonical_values');
 if(!Array.isArray(p.rows)||p.rows.length>req.document_read.limit||typeof p.complete!=='boolean'||!Array.isArray(p.gaps)||p.gaps.some(g=>!documentGaps.includes(g))||new Set(p.gaps).size!==p.gaps.length||p.complete!==(!p.gaps.length)||p.owner_approval_coverage!=='not_an_approval_queue'||!docClock(p.source_observed_at)||(!p.rows.length&&p.complete))fail('document_coverage');
 const detail=req.document_read.operation==='detail',named=req.document_read.target_title!==null,direct=!detail&&req.document_read.source!==null,cap=caps.find(c=>c.namespace==='library_document'),s=cap.selected_document,seen=new Set();if((detail||named||direct)&&p.rows.length>1)fail('document_single_source_count');
 if(detail&&s.document_revision===null&&s.content_sha256===null&&!p.gaps.includes('prior_revision_unqualified'))fail('document_prior_revision_unqualified');
 for(const r of p.rows){
  if(!docKeys(r,['source','id','content_sha256','document_revision','provenance','evidence_text','evidence_text_revision_bound','source_observed_at'])||!docSource(r.source)||r.id!==r.source||seen.has(r.source)||!hash(r.content_sha256)||!docRevision(r.document_revision)||typeof r.evidence_text!=='string'||!r.evidence_text.trim()||[...r.evidence_text].length>120000||r.evidence_text_revision_bound!==true||!docClock(r.source_observed_at))fail('document_row');seen.add(r.source);
  if(detail&&(r.source!==s.source||r.document_revision!==s.document_revision||s.content_sha256!==null&&r.content_sha256!==s.content_sha256))fail('document_row_selection');
  const v=r.provenance,e=v?.extraction;
  if(!docKeys(v,['title','url','selection_store','file_size','file_modified_at','extraction'])||(v.title!==null&&(typeof v.title!=='string'||[...v.title].length>512))||v.url!==docPreview(r.source)||v.selection_store!==(detail?'session.active_document':named||direct?'core.library_filename_metadata':'core.retrieve_documents')||!Number.isSafeInteger(v.file_size)||v.file_size<=0||v.file_size>64*1024*1024||!docClock(v.file_modified_at))fail('document_row_provenance');
  if(detail&&v.title!==s.provenance.title)fail('document_row_title_binding');
  const name=r.source.split('/').pop(),stem=name.slice(0,name.lastIndexOf('.'));
  if(named&&(![name,stem].includes(req.document_read.target_title)||v.title!==name))fail('document_named_source_binding');
  if(direct&&(r.source!==req.document_read.source||r.document_revision!==null||v.title!==name))fail('document_explicit_source_binding');
  if(!docKeys(e,['method','input_content_sha256','evidence_text_sha256','complete'])||!['existing_pdf_page_texts_same_bytes','existing_office_preview_same_bytes','existing_textutil_same_bytes','injected_same_bytes_extractor'].includes(e.method)||e.input_content_sha256!==r.content_sha256||e.evidence_text_sha256!==sha256(r.evidence_text)||typeof e.complete!=='boolean'||p.complete&&!e.complete||!e.complete&&!p.gaps.some(g=>['text_char_limit','pdf_text_coverage_unverified'].includes(g)))fail('document_extraction_binding');
 }
 return p;
}

// Exact existing connector scalar contract; no lookup, source routing or model call.
function docTargetTitle(t){return t===null||typeof t==='string'&&[...t].length>0&&[...t].length<=256&&t!=='.'&&t!=='..'&&!/[\/\\%?#:\x00-\x1f\x7f]/.test(t)&&t===t.replace(/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g,'')}

// Pure existing Core phase extension. No I/O, provider dispatch or model changes.
const briefSourceNames=['calendar','football','mail','media','news','oura','phone','planner','projects_gui','silver','subscriptions','weather','weather_alerts'];
const briefContracts=briefSourceNames.map(source_id=>({source_id,contract_revision:'brief-current-v1'}));
function briefUUID(x){return typeof x==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(x)}
function briefDate(x){return typeof x==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(x)&&!Number.isNaN(Date.parse(x+'T00:00:00Z'))&&new Date(x+'T00:00:00Z').toISOString().slice(0,10)===x}
function briefAscii(x){return JSON.stringify(x).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'))}
function validateBriefCap(c,b){
 const keys=['namespace','profile','session_id','qualified','description','operations','revision_field','provenance_fields','owner_approval_coverage','source_contracts','timezone'];
 if(!docKeys(c,keys)||c.namespace!=='daily_brief'||c.qualified!==true||typeof c.profile!=='string'||!/^[-A-Za-z0-9_]{1,64}$/.test(c.profile)||c.session_id!==b.session_id||!coreHasText(c.description)||c.description.length>4000||!sameData(c.operations,['current_refresh'])||c.revision_field!=='source_revision'||!sameData(c.provenance_fields,['source_observed_at','local_date','refresh_id'])||c.owner_approval_coverage!=='not_an_approval_queue'||c.timezone!=='America/Chicago'||!sameData(c.source_contracts,briefContracts))fail('brief_capability');
 if(sha256(c.profile+':'+b.session_id)!==b.conversation_scope_hash)fail('capability_profile_scope');
}
function selectBriefRead(p,b,common){
 const q=p.record_read,caps=sourceCaps(b),cap=caps?.find(c=>c.namespace==='daily_brief');
 if(!cap||!docKeys(q,['namespace','request_id','refresh_id','local_date'])||q.namespace!=='daily_brief'||!briefUUID(q.request_id)||q.request_id!==b.request_id||q.refresh_id!==b.request_id||!briefDate(q.local_date)||!sameData(p.allowed_read_tools,['records_read']))fail('brief_selection');
 const req={request_id:b.request_id,session_id:b.session_id,profile:cap.profile,namespace:'daily_brief',operation_id:common.operation_id,operation:'current_refresh',refresh_id:q.refresh_id,local_date:q.local_date,timezone:cap.timezone,source_contracts:cap.source_contracts};
 return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
}
function validateBriefPacket(b,req){

 // Match paired Python canonical(...): compact, sorted Unicode keys, ASCII
 // strings, and original integer/float identity. Never reserialize parsed JS
 // numbers: that would lose 1.0, -0.0 and arbitrary-size Python integers.
 const sourceSections={planner:'commitments',calendar:'commitments',mail:'changes',weather:'weather',weather_alerts:'weather',projects_gui:'projects_gui',football:'owner_feeds',silver:'owner_feeds',news:'owner_feeds',phone:'owner_feeds',subscriptions:'owner_feeds',oura:'owner_feeds',media:'owner_feeds'};
 function canonicalRowJSON(raw){
  let i=0;
  const bad=()=>fail('brief_row_canonical');
  function string(){
   const begin=i++;let escaped=false;
   for(;i<raw.length;i++){const c=raw[i];if(!escaped&&c==='"'){i++;const token=raw.slice(begin,i);let v;try{v=JSON.parse(token)}catch(e){bad()}if(briefAscii(v)!==token)bad();return {token,value:v}}if(!escaped&&c==='\\')escaped=true;else escaped=false}
   bad();
  }
  function floatToken(value){
   if(!Number.isFinite(value))bad();if(Object.is(value,-0))return '-0.0';
   const negative=value<0;value=Math.abs(value);
   // ECMAScript shortest round-trip digits preserve ties-to-even (toFixed/
   // toExponential precision rounding does not). Apply Python repr layout.
   const [mantissa,power]=value.toString().split('e'),dot=mantissa.indexOf('.');
   let digits=mantissa.replace('.',''),exponent=Number(power||0)+(dot<0?digits.length:dot)-1;
   while(digits.length>1&&digits[0]==='0'){digits=digits.slice(1);exponent--}
   digits=digits.replace(/0+$/,'')||'0';
   let out;if(exponent < -4||exponent>=16){out=digits[0]+(digits.length>1?'.'+digits.slice(1):'')+'e'+(exponent<0?'-':'+')+String(Math.abs(exponent)).padStart(2,'0')}
   else{const pos=exponent+1;out=pos<=0?'0.'+'0'.repeat(-pos)+digits:pos>=digits.length?digits+'0'.repeat(pos-digits.length)+'.0':digits.slice(0,pos)+'.'+digits.slice(pos)}
   return (negative?'-':'')+out;
  }
  function order(a,b){const x=Array.from(a,c=>c.codePointAt(0)),y=Array.from(b,c=>c.codePointAt(0));for(let n=0;n<Math.min(x.length,y.length);n++)if(x[n]!==y[n])return x[n]-y[n];return x.length-y.length}
  function value(){
   const c=raw[i];if(c==='"')return string().token;
   if(c==='['){i++;const parts=[];if(raw[i]!==']'){for(;;){parts.push(value());if(raw[i]!==',')break;i++}}if(raw[i++]!==']')bad();return '['+parts.join(',')+']'}
   if(c==='{'){i++;const parts=[];let last=null;if(raw[i]!=='}'){for(;;){if(raw[i]!=='"')bad();const k=string();if(last!==null&&order(last,k.value)>=0)bad();last=k.value;if(raw[i++]!==':')bad();parts.push(k.token+':'+value());if(raw[i]!==',')break;i++}}if(raw[i++]!=='}')bad();return '{'+parts.join(',')+'}'}
   for(const literal of ['true','false','null'])if(raw.startsWith(literal,i)){i+=literal.length;return literal}
   const match=raw.slice(i).match(/^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/);if(!match)bad();const token=match[0];i+=token.length;
   if(!/[.eE]/.test(token)){if(token==='-0'||token.length-(token[0]==='-'?1:0)>4300)bad();return token}
   if(floatToken(Number(token))!==token)bad();return token;
  }
  if(value()!==raw||i!==raw.length)bad();
 }
 const p=b.source_packet,keys=['schema','namespace','profile','session_id','request_id','operation_id','refresh_id','local_date','timezone','source_observed_at','source_revision','complete','rows','gaps','owner_approval_coverage'];
 if(!docKeys(p,keys)||p.schema!=='core.daily-brief-read.v1')fail('brief_packet_shape');
 for(const k of ['namespace','profile','session_id','request_id','operation_id','refresh_id','local_date','timezone'])if(p[k]!==req[k])fail('brief_packet_binding');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision||unescape(encodeURIComponent(b.source_packet_canonical_json)).length>2097152)fail('brief_packet_hash');
 let raw,rawRows;try{raw=JSON.parse(b.source_packet_canonical_json);rawRows=JSON.parse(b.source_rows_canonical_json)}catch(e){fail('brief_canonical_json')}
 if(!sameData(raw,p)||!sameData(rawRows,p.rows)||!docClock(p.source_observed_at)||p.owner_approval_coverage!=='not_an_approval_queue'||!Array.isArray(p.rows)||p.rows.length!==13||!Array.isArray(p.gaps)||typeof p.complete!=='boolean')fail('brief_coverage');
 const seen=new Set(),gaps=[];
 for(const r of p.rows){
  if(!docKeys(r,['name','section','state','revision','observed_at','fetched_at','coverage_json','rows_json','evidence_hash','gap'])||!briefSourceNames.includes(r.name)||seen.has(r.name)||r.section!==sourceSections[r.name]||!['verified','stale','unavailable','restricted','policy_deferred'].includes(r.state)||!hash(r.evidence_hash)||typeof r.coverage_json!=='string'||typeof r.rows_json!=='string'||r.gap!==null&&(!coreHasText(r.gap)||r.gap.length>200))fail('brief_row');
  seen.add(r.name);let coverage,rows;try{coverage=JSON.parse(r.coverage_json);rows=JSON.parse(r.rows_json)}catch(e){fail('brief_row_json')}
  if(!object(coverage)||typeof coverage.complete!=='boolean'||!Array.isArray(rows))fail('brief_row_coverage');
  canonicalRowJSON(r.coverage_json);canonicalRowJSON(r.rows_json);
  const exempt=r.name==='oura'||r.name==='media';
  if(exempt&&(r.state!==(r.name==='oura'?'restricted':'policy_deferred')||r.rows_json!=='[]'||r.revision!==null||r.observed_at!==null||r.fetched_at!==null||coverage.complete!==false||!coreHasText(r.gap)))fail('brief_restricted_payload');
  if(!exempt&&['restricted','policy_deferred'].includes(r.state))fail('brief_unqualified_exemption');
  if(r.state==='unavailable'||exempt){
   if(r.revision!==null||r.observed_at!==null||r.fetched_at!==null||r.rows_json!=='[]'||coverage.complete!==false||!coreHasText(r.gap)||r.evidence_hash!==sha256('{"gap":'+briefAscii(r.gap)+',"name":'+briefAscii(r.name)+',"state":'+briefAscii(r.state)+'}'))fail('brief_gap_evidence');
  }else{
   if(!coreHasText(r.revision)||!docClock(r.observed_at)||!docClock(r.fetched_at)||Date.parse(r.observed_at)>Date.parse(r.fetched_at)||Date.parse(r.fetched_at)>Date.parse(p.source_observed_at))fail('brief_source_clock');
   const ids=new Set();for(const row of rows){if(!object(row)||!coreHasText(row.source_id)||ids.has(row.source_id)||!['fact','inference','proposal'].includes(row.kind)||typeof row.text!=='string'||row.execution!==undefined&&!['unknown','not_started','running','complete'].includes(row.execution)||row.functional_verification!==undefined&&!['unverified','verified','failed'].includes(row.functional_verification))fail('brief_statement');ids.add(row.source_id)}
   const evidence='{"coverage":'+r.coverage_json+',"observed_at":'+briefAscii(r.observed_at)+',"revision":'+briefAscii(r.revision)+',"rows":'+r.rows_json+'}';
   if(sha256(evidence)!==r.evidence_hash||r.gap!==(coverage.complete?null:'partial_coverage'))fail('brief_source_evidence');
  }
  if(!exempt&&(r.state!=='verified'||coverage.complete!==true))gaps.push(r.name+':'+(r.gap||r.state));
 }
 gaps.sort();if(!sameData(p.gaps,gaps)||p.complete!==(!gaps.length))fail('brief_completeness');
 return p;
}

function validateCatalogCap(c,b){
 const keys=['namespace','profile','session_id','qualified','description','operations','revision_field','provenance_fields','catalog_kinds','max_age_seconds','execution_supported','owner_approval_coverage'];
 if(!docKeys(c,keys)||c.namespace!=='tool_catalog'||typeof c.profile!=='string'||!/^[-A-Za-z0-9_]{1,64}$/.test(c.profile)||c.session_id!==b.session_id||c.qualified!==true||c.description!=='Read-only metadata from already-known app and MCP inventory'||!sameData(c.operations,['list','detail'])||c.revision_field!=='record_revision'||!sameData(c.provenance_fields,['catalog_kind','inventory_scope','source_observed_at'])||!sameData(c.catalog_kinds,['mcp_server','mcp_tool','app','core_source'])||c.max_age_seconds!==60||c.execution_supported!==false||c.owner_approval_coverage!=='not_an_approval_queue')fail('catalog_capability');
 if([...c.session_id].length>128||sha256(c.profile+':'+b.session_id)!==b.conversation_scope_hash)fail('catalog_capability_scope');
 return c;
}
function catalogCoreProjection(caps){
 const allowed=['office_planner','workspace_task','daily_brief','library_document'];
 return caps.filter(c=>allowed.includes(c.namespace)).map(c=>({namespace:c.namespace,profile:c.profile,session_id:c.session_id,qualified:true,operations:c.operations}));
}
function selectCatalogRead(p,b,common){
 const q=p.record_read;
 if(!object(q)||q.namespace!=='tool_catalog'||p.allowed_read_tools.length!==1||p.allowed_read_tools[0]!=='records_read')fail('catalog_selection');
 let fields;
 if(q.operation==='list'){
  if(!docKeys(q,['namespace','operation'])&&!docKeys(q,['namespace','operation','limit']))fail('catalog_selection');
  const limit=q.limit===undefined?100:q.limit;if(!Number.isSafeInteger(limit)||limit<1||limit>100)fail('catalog_limit');fields={operation:'list',limit};
 }else if(q.operation==='detail'){
  if(!docKeys(q,['namespace','operation','catalog_id','expected_revision'])||typeof q.catalog_id!=='string'||!/^(mcp-server|mcp-tool|app|core-source)-[a-f0-9]{64}$/.test(q.catalog_id)||!hash(q.expected_revision))fail('catalog_detail');
  fields={operation:'detail',catalog_id:q.catalog_id,expected_revision:q.expected_revision};
 }else fail('catalog_operation');
 if(!/^[A-Za-z0-9_-]{1,128}$/.test(b.request_id)||!/^[A-Za-z0-9_-]{1,128}$/.test(common.operation_id))fail('catalog_request_identity');
 const caps=sourceCaps(b),cap=caps?.find(c=>c.namespace==='tool_catalog');
 if(!cap)return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'UNSUPPORTED_SOURCE',final_answer:false,coreControlReturn:true,unsupported_capabilities:['tool_catalog'],requestedTools:[],native_output:b.native_output,full_native_plan:p};
 const req={request_id:b.request_id,operation_id:common.operation_id,namespace:'tool_catalog',profile:cap.profile,session_id:b.session_id,...fields};
 return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
}
function catalogCoreRow(c,stale){
 const labels={office_planner:'Office Planner',workspace_task:'Workspace tasks',daily_brief:'Daily Brief sources',library_document:'Library documents'};
 const row={id:'core-source-'+sha256(pythonCanonical([c.namespace])),name:labels[c.namespace],catalog_kind:'core_source',availability:stale?'stale':'declared',execution_supported:false,namespace:c.namespace,enabled:true,operations:[...c.operations],capability_coverage:['declared_core_source_operations']};
 return {...row,record_revision:sha256(pythonCanonical(row))};
}
function catalogTextCompare(a,b){
 const aa=[...a].map(c=>c.codePointAt(0)),bb=[...b].map(c=>c.codePointAt(0));
 for(let i=0;i<Math.min(aa.length,bb.length);i++)if(aa[i]!==bb[i])return aa[i]-bb[i];
 return aa.length-bb.length;
}
function catalogClock(value){
 if(typeof value!=='string')return false;
 const m=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-](\d{2}):(\d{2}))$/.exec(value);
 if(!m)return false;
 const [year,month,day,hour,minute,second]=m.slice(1,7).map(Number);
 const leap=year%4===0&&(year%100!==0||year%400===0),days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
 if(year<1||month<1||month>12||day<1||day>days[month-1]||hour>23||minute>59||second>59)return false;
 // Python datetime.fromisoformat accepts minute overflow in fixed offsets;
 // qualification uses its normalized absolute offset (<24 hours).
 return m[7]===undefined||Number(m[7])*60+Number(m[8])<1440;
}
function validateCatalogPacket(b,req,caps){
 const p=b.source_packet,keys=['schema','namespace','profile','session_id','request_id','operation_id','source_observed_at','source_revision','complete','rows','gaps','availability','coverage','inventory_scope','freshness','execution_supported','owner_approval_coverage','core_capabilities_hash'];
 if(!docKeys(p,keys)||p.schema!=='core.tool-catalog-read.v1')fail('catalog_packet_shape');
 for(const k of ['namespace','profile','session_id','request_id','operation_id'])if(p[k]!==req[k])fail('catalog_packet_binding');
 const projection=catalogCoreProjection(caps);if(p.core_capabilities_hash!==sha256(pythonCanonical(projection)))fail('catalog_core_capabilities');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision)fail('catalog_packet_hash');
 if(unescape(encodeURIComponent(b.source_packet_canonical_json)).length>2097152)fail('catalog_packet_size');
 if(b.source_packet_canonical_json!==pythonCanonical(p)||b.source_rows_canonical_json!==pythonCanonical(p.rows))fail('catalog_canonical_json');
 if(!catalogClock(p.source_observed_at)||p.inventory_scope!=='already_known_runtime_only'||p.execution_supported!==false||p.owner_approval_coverage!=='not_an_approval_queue'||!Array.isArray(p.rows)||p.rows.length>100||typeof p.complete!=='boolean'||!Array.isArray(p.gaps))fail('catalog_packet_scope');
 const sections=['mcp_servers','mcp_tools','apps','core_sources'];
 if(!Array.isArray(p.coverage)||p.coverage.length!==4)fail('catalog_coverage');
 for(let i=0;i<4;i++){const c=p.coverage[i];if(!docKeys(c,['section','state','item_count'])||c.section!==sections[i]||!['available','partial','unavailable'].includes(c.state)||!Number.isSafeInteger(c.item_count)||c.item_count<0||c.item_count>1000||c.state==='unavailable'&&c.item_count!==0)fail('catalog_coverage');}
 const cc=p.coverage[3];if(cc.state!==(projection.length?'available':'unavailable')||cc.item_count!==projection.length)fail('catalog_core_coverage');
 if(!docKeys(p.freshness,['state','max_age_seconds'])||p.freshness.max_age_seconds!==60||!['current','stale'].includes(p.freshness.state))fail('catalog_freshness');
 const stale=p.freshness.state==='stale',total=p.coverage.reduce((n,c)=>n+c.item_count,0),limited=req.operation==='list'&&total>req.limit;
 const gaps=p.coverage.filter(c=>c.state!=='available').map(c=>c.section+':'+c.state);if(stale)gaps.push('inventory_stale');if(limited)gaps.push('row_limit');
 const state=p.coverage.every(c=>c.state==='unavailable')?'unavailable':stale?'stale':gaps.length?'partial':'available';
 if(!sameData(p.gaps,gaps)||p.complete!==(gaps.length===0)||p.availability!==state)fail('catalog_completeness');
 if(req.operation==='list'&&p.rows.length!==Math.min(total,req.limit)||req.operation==='detail'&&(p.rows.length!==1||p.rows[0].id!==req.catalog_id||p.rows[0].record_revision!==req.expected_revision))fail('catalog_selection_result');
 const extras={app:['installed_id','known_status'],mcp_server:['last_known_active','known_status','transport'],mcp_tool:['last_known_active','known_status','server_id','parameters'],core_source:['namespace','operations']},coverage={app:['installed_extension_metadata'],mcp_server:['configured_server_metadata'],mcp_tool:['already_known_tool_parameter_types'],core_source:['declared_core_source_operations']},prefix={app:'app',mcp_server:'mcp-server',mcp_tool:'mcp-tool',core_source:'core-source'};
 const text=(v,max=160)=>typeof v==='string'&&[...v].length>0&&[...v].length<=max&&v===v.replace(/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g,'')&&!/[\x00-\x1f\x7f]/.test(v);
 let previous='';const coreRows=[];
 for(const row of p.rows){
  const kind=row?.catalog_kind;if(!Object.prototype.hasOwnProperty.call(extras,kind)||!docKeys(row,['id','name','catalog_kind','availability','execution_supported','record_revision','enabled','capability_coverage',...extras[kind]])||typeof row.id!=='string'||!new RegExp('^'+prefix[kind]+'-[a-f0-9]{64}$').test(row.id)||row.id<=previous||!text(row.name)||typeof row.enabled!=='boolean'||row.execution_supported!==false||!sameData(row.capability_coverage,coverage[kind])||!['installed','declared','disabled','unknown','last_known_active','invalid','configured','stale'].includes(row.availability)||stale&&row.availability!=='stale')fail('catalog_row');
  previous=row.id;const content={...row};delete content.record_revision;if(row.record_revision!==sha256(pythonCanonical(content)))fail('catalog_row_revision');
  if(kind==='core_source'){const cap=projection.find(c=>c.namespace===row.namespace);if(!cap||!sameData(row,catalogCoreRow(cap,stale)))fail('catalog_core_declaration');coreRows.push(row);}
  if(kind==='app'&&(!text(row.installed_id)||!['enabled','disabled','invalid','unknown'].includes(row.known_status)))fail('catalog_app');
  if(kind==='mcp_server'&&(!['http','stdio','invalid'].includes(row.transport)||typeof row.last_known_active!=='boolean'||!['active','configured','disabled','invalid_config','unknown'].includes(row.known_status)))fail('catalog_server');
  if(kind==='mcp_tool'){
   if(typeof row.server_id!=='string'||!/^mcp-server-[a-f0-9]{64}$/.test(row.server_id)||typeof row.last_known_active!=='boolean'||!['active','configured','disabled','invalid_config','unknown'].includes(row.known_status)||!Array.isArray(row.parameters)||row.parameters.length>64)fail('catalog_tool');
   let last=null;for(const param of row.parameters){if(!docKeys(param,['name','type','required'])||!text(param.name,128)||last!==null&&catalogTextCompare(param.name,last)<=0||!['string','number','integer','object','array','boolean','null','unknown','union'].includes(param.type)||typeof param.required!=='boolean')fail('catalog_parameter');last=param.name;}
  }
 }
 const countOrder=[['app',2],['core_source',3],['mcp_server',0],['mcp_tool',1]];
 if(req.operation==='list'){
  let remaining=req.limit;
  for(const [kind,index] of countOrder){const wanted=Math.min(remaining,p.coverage[index].item_count);if(p.rows.filter(r=>r.catalog_kind===kind).length!==wanted)fail('catalog_kind_coverage');remaining-=wanted;}
 }else{
  const index=countOrder.find(([kind])=>kind===p.rows[0].catalog_kind)?.[1];if(index===undefined||p.coverage[index].item_count<1)fail('catalog_kind_coverage');
 }
 let expectedCore=projection.map(c=>catalogCoreRow(c,stale)).sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0);
 expectedCore=req.operation==='detail'?expectedCore.filter(r=>r.id===req.catalog_id):expectedCore.slice(0,Math.max(0,req.limit-p.coverage[2].item_count));
 if(!sameData(coreRows,expectedCore))fail('catalog_core_projection');
 return p;
}

// Closed direct-owner assignment arm. No source/model/worker/card I/O.
// The authenticated existing caller attests retained owner action and runtime facts;
// Core checks exact schema/hash/binding, not independent session/source authentication.
function assignmentKeys(v,keys){return object(v)&&sameData(Object.keys(v).sort(),keys.split(' ').sort())}
function assignmentText(v,max){return typeof v==='string'&&v.trim().length>0&&v.length<=max&&!/[\u0000-\u0008\u000b-\u001f]/.test(v)}
function assignmentUUID(v){return typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(v)}
function assignmentClock(v){
 if(typeof v!=='string'||v.length>40)return false;
 const m=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,6})?(?:Z|([+-])(\d{2}):(\d{2}))$/.exec(v);if(!m)return false;
 const [y,mo,d,h,mi,s]=m.slice(1,7).map(Number),leap=y%4===0&&(y%100!==0||y%400===0),days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
 return y>=1&&mo>=1&&mo<=12&&d>=1&&d<=days[mo-1]&&h<24&&mi<60&&s<60&&(!m[7]||(Number(m[8])<24&&Number(m[9])<60));
}
function assignmentHash(v){return sha256(pythonCanonical(v))}
function assignmentOperation(b){
 const h=assignmentHash(Object.fromEntries(['request_id','assignment_request_hash','owner_decision_receipt_hash','runtime_binding_hash'].map(k=>[k,b[k]])));
 const x=h.slice(0,12)+'8'+h.slice(13,16)+(8+(parseInt(h[16],16)&3)).toString(16)+h.slice(17,32);return x.slice(0,8)+'-'+x.slice(8,12)+'-'+x.slice(12,16)+'-'+x.slice(16,20)+'-'+x.slice(20);
}
function validateAssignmentRequest(q,b){
 if(!assignmentKeys(q,'schema request_id session_id profile conversation_scope_hash input_hash record_ref inspection disposition owner_decision repository_scope worker limits')||q.schema!=='core.owner-codex-assignment.v1')fail('assignment_request_shape');
 if(!assignmentUUID(q.request_id)||!assignmentText(q.session_id,100)||q.profile!=='biggy'||q.conversation_scope_hash!==sha256(q.profile+':'+q.session_id))fail('assignment_identity');
 for(const k of ['request_id','session_id','profile','conversation_scope_hash','input_hash'])if(q[k]!==b[k])fail('assignment_binding');
 const r=q.record_ref;
 if(!assignmentKeys(r,'namespace record_id native_revision source_packet_hash row_evidence_hash')||!['office_planner','workspace_task'].includes(r.namespace)||typeof r.record_id!=='string'||! /^[A-Za-z0-9_-]{1,128}$/.test(r.record_id)||!Number.isSafeInteger(r.native_revision)||r.native_revision<1||!hash(r.source_packet_hash)||!hash(r.row_evidence_hash))fail('assignment_record');
 const i=q.inspection,d=q.disposition,o=q.owner_decision,repo=q.repository_scope,w=q.worker,l=q.limits;
 if(!assignmentKeys(i,'issue_id issue_evidence_hash inspection_receipt_hash')||!assignmentText(i.issue_id,200)||!hash(i.issue_evidence_hash)||!hash(i.inspection_receipt_hash))fail('assignment_inspection');
 if(!assignmentKeys(d,'kind scope_text_hash source_approval_claimed')||!['investigate_issue','implement_owner_approved_scope'].includes(d.kind)||!hash(d.scope_text_hash)||d.source_approval_claimed!==false)fail('assignment_disposition');
 if(!assignmentKeys(o,'action_id actor_id action authenticated_action_receipt_hash decision_input_hash')||!assignmentUUID(o.action_id)||!assignmentText(o.actor_id,200)||o.action!=='assign_codex'||!hash(o.authenticated_action_receipt_hash)||o.decision_input_hash!==q.input_hash)fail('assignment_owner');
 if(!assignmentKeys(repo,'scope_id canonical_repository allowed_relative_paths scope_hash')||!assignmentText(repo.scope_id,200)||!assignmentText(repo.canonical_repository,2048)||!repo.canonical_repository.startsWith('/')||repo.canonical_repository.split('/').includes('..')||!Array.isArray(repo.allowed_relative_paths)||repo.allowed_relative_paths.length<1||repo.allowed_relative_paths.length>100||new Set(repo.allowed_relative_paths).size!==repo.allowed_relative_paths.length||repo.allowed_relative_paths.some(p=>!assignmentText(p,1000)||p.startsWith('/')||p.split('/').includes('..'))||!hash(repo.scope_hash)||assignmentHash(Object.fromEntries(Object.entries(repo).filter(([k])=>k!=='scope_hash')))!==repo.scope_hash)fail('assignment_repository');
 if(!assignmentKeys(w,'kind binding_id')||w.kind!=='codex'||!assignmentText(w.binding_id,160))fail('assignment_worker');
 if(!assignmentKeys(l,'sandbox deploy_allowed merge_allowed credentials_change_allowed automatic_retry_allowed')||l.sandbox!==(d.kind==='investigate_issue'?'read-only':'workspace-write')||['deploy_allowed','merge_allowed','credentials_change_allowed','automatic_retry_allowed'].some(k=>l[k]!==false))fail('assignment_limits');
 const base=Object.fromEntries(Object.entries(q).filter(([k])=>!['input_hash','owner_decision'].includes(k)));
 if(!hash(q.input_hash)||assignmentHash(base)!==q.input_hash||assignmentHash(q)!==b.assignment_request_hash)fail('assignment_request_hash');
}
function validateAssignmentOwner(r,q,b){
 if(!assignmentKeys(r,'schema action_id actor_id action authentication_source auth_session_hash request_id session_id profile conversation_scope_hash input_hash decision_input_hash record_ref inspection_receipt_hash disposition repository_scope_hash worker limits created_at source_approval_claimed')||r.schema!=='biggy.authenticated-owner-assignment-action.v1'||r.authentication_source!=='verified_server_auth_session'||!hash(r.auth_session_hash)||!assignmentClock(r.created_at)||r.source_approval_claimed!==false)fail('assignment_owner_receipt');
 for(const k of ['request_id','session_id','profile','conversation_scope_hash','input_hash'])if(r[k]!==q[k])fail('assignment_owner_binding');
 if(r.decision_input_hash!==q.input_hash||r.action_id!==q.owner_decision.action_id||r.actor_id!==q.owner_decision.actor_id||r.action!=='assign_codex'||r.inspection_receipt_hash!==q.inspection.inspection_receipt_hash||r.repository_scope_hash!==q.repository_scope.scope_hash||!sameData(r.record_ref,q.record_ref)||!sameData(r.disposition,q.disposition)||!sameData(r.worker,q.worker)||!sameData(r.limits,q.limits))fail('assignment_owner_evidence');
 if(assignmentHash(r)!==b.owner_decision_receipt_hash||b.owner_decision_receipt_hash!==q.owner_decision.authenticated_action_receipt_hash)fail('assignment_owner_hash');
}
function validateAssignmentRuntime(r,q,b){
 if(!assignmentKeys(r,'schema requested_binding_id binding_id repository_scope_hash sandbox worker_kind execution_interface executable checks qualified unavailable_reasons')||r.schema!=='core.codex-runtime-binding.v1'||r.requested_binding_id!==q.worker.binding_id||r.repository_scope_hash!==q.repository_scope.scope_hash||r.sandbox!==q.limits.sandbox||r.worker_kind!=='codex'||r.execution_interface!=='qualified_codex_exec')fail('assignment_runtime_binding');
 const names=['interface_qualified','auth_runtime_qualified','model_runtime_qualified','tool_config_qualified','path_enforcement_qualified','external_consumer_qualified'];
 if(!assignmentKeys(r.checks,names.join(' '))||names.some(k=>typeof r.checks[k]!=='boolean')||typeof r.qualified!=='boolean'||!Array.isArray(r.unavailable_reasons)||r.binding_id!==null&&r.binding_id!==r.requested_binding_id)fail('assignment_runtime_checks');
 const e=r.executable;
 if(!assignmentKeys(e,'absolute_path sha256 version')||e.absolute_path!=='/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'||e.sha256!=='0d5ac7aae20c4eda6242428d5e218c55ba96d8763fda2a271088ff37104b9d28'||e.version!=='codex-cli 0.162.0-alpha.17.2')fail('assignment_runtime_executable');
 const reasons=names.filter(k=>!r.checks[k]).map(k=>k.replace(/_qualified$/,'_unqualified'));if(r.binding_id===null)reasons.push('binding_unregistered');reasons.sort();
 if(!sameData(reasons,r.unavailable_reasons)||r.qualified!==(reasons.length===0)||assignmentHash(r)!==b.runtime_binding_hash)fail('assignment_runtime_qualification');
 return reasons;
}
function normalizeOwnerAssignment(b,authorized,id){
 if(authorized!==true)fail('unauthorized');
 const fields='authority source decision_input core_phase correlation_id request_id session_id profile conversation_scope_hash input_hash assignment_request assignment_request_hash owner_decision_receipt owner_decision_receipt_hash runtime_binding runtime_binding_hash';
 if(!object(b)||!['admission','disposition'].includes(b.core_phase)||!assignmentKeys(b,fields+(b.core_phase==='disposition'?' admission_receipt':'')))fail('assignment_phase_shape');
 if(b.authority!=='core_gateway'||b.source!=='owner_gui_assignment'||b.decision_input!=='owner_gui_assignment'||b.correlation_id!==b.request_id||(typeof id!=='string'||!/^[1-9][0-9]{0,19}$/.test(id)))fail('assignment_authenticated_caller');
 for(const k of ['assignment_request_hash','owner_decision_receipt_hash','runtime_binding_hash'])if(!hash(b[k]))fail('assignment_hash');
 const q=b.assignment_request;validateAssignmentRequest(q,b);validateAssignmentOwner(b.owner_decision_receipt,q,b);const reasons=validateAssignmentRuntime(b.runtime_binding,q,b);
 const common={schema:b.core_phase==='admission'?'core.codex-assignment-admission.v1':'core.codex-assignment-authorization.v1',phase:b.core_phase,decision_kind:'owner_assignment',source:'owner_gui_assignment',request_id:q.request_id,session_id:q.session_id,profile:q.profile,conversation_scope_hash:q.conversation_scope_hash,input_hash:q.input_hash,correlation_id:b.correlation_id,operation_id:assignmentOperation(b),core_execution_id:String(id),assignment_request_hash:b.assignment_request_hash,owner_decision_receipt_hash:b.owner_decision_receipt_hash,runtime_binding_hash:b.runtime_binding_hash,record_ref:q.record_ref,inspection_receipt_hash:q.inspection.inspection_receipt_hash,disposition:q.disposition,repository_scope:q.repository_scope,worker_binding_id:q.worker.binding_id,worker_kind:'codex',execution_interface:'qualified_codex_exec',limits:q.limits,producer_kind:'authenticated_owner_gui',trust_boundary:'authenticated_existing_caller_retained_owner_action',named_agent_node_executed:false,native_rpc_allowed:false,final_answer:false,coreControlReturn:true,requestedTools:[]};
 if(b.core_phase==='disposition'){
  const a=b.admission_receipt;
  if(!object(a)||(typeof a.core_execution_id!=='string'||!/^[1-9][0-9]{0,19}$/.test(a.core_execution_id)))fail('assignment_admission_missing');
  const admissionBody={...b,core_phase:'admission'};delete admissionBody.admission_receipt;
  const expected=normalizeOwnerAssignment(admissionBody,true,a.core_execution_id);
  if(!sameData(a,expected)||expected.permitted!==true||expected.status!=='ASSIGNMENT_ADMITTED')fail('assignment_admission_receipt');
  common.admission_execution_id=a.core_execution_id;
 }
 if(reasons.length)return {...common,status:'ASSIGNMENT_UNAVAILABLE',permitted:false,unavailable_reasons:reasons};
 return {...common,status:b.core_phase==='admission'?'ASSIGNMENT_ADMITTED':'ASSIGNMENT_AUTHORIZED',permitted:true};
}

// Explicit authenticated owner action. The existing caller attests retention,
// target and runtime qualification; Core hashes do not prove those facts exist.
function reaActionKeys(v,s){return docKeys(v,s.split(' '));}
function reaActionClock(v){return typeof v==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(v)&&catalogClock(v);}
function reaActionPath(v,absolute){return typeof v==='string'&&v.length>0&&[...v].length<=2048&&!/[\x00-\x1f\x7f\\]/.test(v)&&v.startsWith('/')===absolute&&(absolute?v.slice(1):v).split('/').every(s=>s&&s!=='.'&&s!=='..');}
function reaActionJobId(profile,sid,rid){
 const ns='6ba7b8119dad11d180b400c04fd430c8';let s='';for(let i=0;i<ns.length;i+=2)s+=String.fromCharCode(parseInt(ns.slice(i,i+2),16));s+=unescape(encodeURIComponent('biggy-rea:'+profile+':'+sid+':'+rid));
 const words=[];for(let i=0;i<s.length;i++)words[i>>2]=(words[i>>2]||0)|(s.charCodeAt(i)<<(24-i%4*8));words[s.length>>2]=(words[s.length>>2]||0)|(0x80<<(24-s.length%4*8));words[(((s.length+8)>>6)+1)*16-1]=s.length*8;
 const H=[0x67452301,0xefcdab89,0x98badcfe,0x10325476,0xc3d2e1f0],rot=(v,n)=>(v<<n)|(v>>>(32-n));
 for(let j=0;j<words.length;j+=16){const w=[];for(let i=0;i<80;i++)w[i]=i<16?(words[j+i]||0):rot(w[i-3]^w[i-8]^w[i-14]^w[i-16],1);let [a,b,c,d,e]=H;
 for(let i=0;i<80;i++){const f=i<20?(b&c)|(~b&d):i<40?b^c^d:i<60?(b&c)|(b&d)|(c&d):b^c^d,k=i<20?0x5a827999:i<40?0x6ed9eba1:i<60?0x8f1bbcdc:0xca62c1d6,t=(rot(a,5)+f+e+k+w[i])|0;e=d;d=c;c=rot(b,30);b=a;a=t;}[a,b,c,d,e].forEach((v,i)=>H[i]=(H[i]+v)|0);}
 let hex=H.map(v=>(v>>>0).toString(16).padStart(8,'0')).join('').slice(0,32);hex=hex.slice(0,12)+'5'+hex.slice(13,16)+((parseInt(hex[16],16)&3)|8).toString(16)+hex.slice(17);return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
}
function normalizeReaAction(b,authorized,id){
 if(authorized!==true)fail('unauthorized');
 const keys='source authority requester correlation_id request_id session_id profile conversation_scope_hash core_phase owner_action owner_action_hash owner_verification owner_verification_hash target_manifest target_manifest_hash runtime_binding runtime_binding_hash job_binding job_binding_hash input_hash';
 if(!object(b)||!['admission','disposition'].includes(b.core_phase)||!reaActionKeys(b,keys+(b.core_phase==='disposition'?' admission_receipt':'')))fail('rea_action_body');
 if(b.source!=='owner_gui_rea'||b.authority!=='owner_local_biggy_chat'||b.requester!=='owner_gui'||b.profile!=='biggy'||!assignmentUUID(b.request_id)||typeof b.session_id!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(b.session_id)||b.correlation_id!=='biggy-rea-'+b.request_id||b.conversation_scope_hash!==sha256('biggy:'+b.session_id)||typeof id!=='string'||!/^[1-9][0-9]{0,19}$/.test(id))fail('rea_action_identity');
 for(const pair of [['owner_action','owner_action_hash'],['owner_verification','owner_verification_hash'],['target_manifest','target_manifest_hash'],['runtime_binding','runtime_binding_hash'],['job_binding','job_binding_hash']])if(!hash(b[pair[1]])||sha256(pythonCanonical(b[pair[0]]))!==b[pair[1]])fail('rea_action_hash');
 const unhashed=Object.fromEntries(Object.entries(b).filter(([k])=>!['core_phase','input_hash','admission_receipt'].includes(k)));if(!hash(b.input_hash)||sha256(pythonCanonical(unhashed))!==b.input_hash||unescape(encodeURIComponent(pythonCanonical(unhashed))).length>131072)fail('rea_action_input_hash');
 const q=b.owner_action,o=b.owner_verification,t=b.target_manifest,r=b.runtime_binding,j=b.job_binding;
 if(!reaActionKeys(q,'schema action profile session_id request_id job_id target_manifest_hash runtime_binding_hash captured_at owner_input parent_request_id reason')||q.schema!=='biggy.rea.owner-action.v1'||!['start','stop'].includes(q.action)||q.profile!==b.profile||q.session_id!==b.session_id||q.request_id!==b.request_id||q.target_manifest_hash!==b.target_manifest_hash||q.runtime_binding_hash!==b.runtime_binding_hash||q.owner_input!=='explicit_button'||!reaActionClock(q.captured_at)||q.reason!==(q.action==='start'?'owner_requested_analysis':'owner_requested_stop'))fail('rea_owner_action');
 if(q.action==='start'?q.parent_request_id!==null:!assignmentUUID(q.parent_request_id)||q.parent_request_id===b.request_id)fail('rea_parent_request');
 const parent=q.action==='start'?b.request_id:q.parent_request_id;if(q.job_id!==reaActionJobId(b.profile,b.session_id,parent))fail('rea_job_identity');
 if(!reaActionKeys(o,'schema qualified actor_id auth_type profile session_id request_id action_hash scope_hash retention retained source captured_at')||o.schema!=='biggy.rea.authenticated-owner.v1'||typeof o.qualified!=='boolean'||o.profile!==b.profile||o.session_id!==b.session_id||o.request_id!==b.request_id||o.action_hash!==b.owner_action_hash||o.scope_hash!==b.conversation_scope_hash||o.retention!=='existing_native_journal'||o.retained!==true||o.source!=='ensure_trusted_auth_session'||o.captured_at!==q.captured_at||(o.qualified? !hash(o.actor_id)||o.auth_type!=='trusted':o.actor_id!==null||o.auth_type!==null))fail('rea_owner_verification');
 if(!reaActionKeys(t,'schema profile session_id target_id root files manifest_revision captured_at')||t.schema!=='biggy.rea.target-manifest.v1'||t.profile!==b.profile||t.session_id!==b.session_id||t.target_id!=='original-v8-viewer'||!reaActionPath(t.root,true)||!reaActionClock(t.captured_at)||!Array.isArray(t.files)||t.files.length<1||t.files.length>128||t.manifest_revision!==sha256(pythonCanonical(t.files)))fail('rea_target_manifest');
 let previous=null,total=0;for(const f of t.files){if(!reaActionKeys(f,'relative_path sha256 bytes kind')||!reaActionPath(f.relative_path,false)||!/\.(?:js|cjs|mjs)$/.test(f.relative_path)||f.kind!=='javascript'||!hash(f.sha256)||!Number.isSafeInteger(f.bytes)||f.bytes<0||f.bytes>1048576||previous!==null&&catalogTextCompare(previous,f.relative_path)>=0)fail('rea_target_file');previous=f.relative_path;total+=f.bytes;}if(total>8388608)fail('rea_target_bytes');
 const limits={wall_seconds:30,cpu_seconds:20,max_files:128,max_file_bytes:1048576,max_input_bytes:8388608,max_output_bytes:67108864,node_budget_per_file:10000,heap_mib:128};
 if(!reaActionKeys(r,'schema qualified execution_interface worker_sha256 node_sha256 policy_sha256 supervisor_sha256 consumer_sha256 limits output_root network target_execution host_process_inspection review_receipt_sha256')||r.schema!=='biggy.rea.runtime-binding.v1'||typeof r.qualified!=='boolean'||r.execution_interface!=='qualified_rea_static_worker_v1'||r.worker_sha256!=='dce09f9721a5e82db8a39dd0f48bafc374b743108dc74ceedbc651851209c052'||r.node_sha256!=='5d9d3872911e2340a43b707962e68143de8a4e8d54628845c0c4f2de1fb7cd5c'||!['policy_sha256','supervisor_sha256','consumer_sha256'].every(k=>hash(r[k]))||!docKeys(r.limits,Object.keys(limits))||!sameData(r.limits,limits)||!reaActionPath(r.output_root,true)||r.network!==false||r.target_execution!==false||r.host_process_inspection!==false||(r.review_receipt_sha256!==null&&!hash(r.review_receipt_sha256)||r.qualified&&!hash(r.review_receipt_sha256)))fail('rea_runtime_binding');
 if(!reaActionKeys(j,'schema job_id profile session_id request_id target_id target_manifest_hash runtime_binding_hash operation output_scope parent_process')||j.schema!=='biggy.rea.job-binding.v1'||j.job_id!==q.job_id||j.profile!==b.profile||j.session_id!==b.session_id||j.request_id!==parent||j.target_id!==t.target_id||j.target_manifest_hash!==b.target_manifest_hash||j.runtime_binding_hash!==b.runtime_binding_hash||j.operation!=='javascript_static_analysis'||j.output_scope!==r.output_root+'/'+q.job_id)fail('rea_job_binding');
 if(q.action==='start'){if(j.parent_process!==null)fail('rea_start_process');}else{const p=j.parent_process;if(!reaActionKeys(p,'pid pgid start_token attempt_id')||!Number.isSafeInteger(p.pid)||p.pid<2||p.pid>2147483647||p.pgid!==p.pid||typeof p.start_token!=='string'||!p.start_token||p.start_token.length>256||/[\x00-\x1f\x7f]/.test(p.start_token)||typeof p.attempt_id!=='string'||!/^[a-f0-9]{32}$/.test(p.attempt_id))fail('rea_stop_process');}
 const reasons=[];if(!o.qualified)reasons.push('owner_identity_unqualified');if(!r.qualified)reasons.push('runtime_unqualified');
 const common={schema:b.core_phase==='admission'?'core.rea-action-admission.v1':'core.rea-action-authorization.v1',phase:b.core_phase,decision_kind:'rea_action',source:b.source,request_id:b.request_id,session_id:b.session_id,profile:b.profile,correlation_id:b.correlation_id,conversation_scope_hash:b.conversation_scope_hash,input_hash:b.input_hash,operation_id:'rea-action-'+sha256(pythonCanonical({request_id:b.request_id,input_hash:b.input_hash})),core_execution_id:id,action:q.action,job_id:q.job_id,parent_request_id:q.parent_request_id,owner_action_hash:b.owner_action_hash,owner_verification_hash:b.owner_verification_hash,target_manifest_hash:b.target_manifest_hash,runtime_binding_hash:b.runtime_binding_hash,job_binding_hash:b.job_binding_hash,producer_kind:'authenticated_owner_gui',trust_boundary:'authenticated_existing_caller_retained_owner_action',native_rpc_allowed:false,named_agent_node_executed:false,coreControlReturn:true,requestedTools:[],final_answer:false,execution_authorized:false};
 if(b.core_phase==='disposition'){const ad=b.admission_receipt;if(!object(ad)||typeof ad.core_execution_id!=='string'||!/^[1-9][0-9]{0,19}$/.test(ad.core_execution_id)||ad.core_execution_id===id)fail('rea_admission_missing');const body={...b,core_phase:'admission'};delete body.admission_receipt;const expected=normalizeReaAction(body,true,ad.core_execution_id);if(!sameData(ad,expected))fail('rea_admission_binding');common.admission_execution_id=ad.core_execution_id;}
 if(reasons.length)return {...common,status:'ACTION_UNAVAILABLE',permitted:false,unavailable_reasons:reasons};
 return {...common,status:b.core_phase==='admission'?'ACTION_ADMITTED':'ACTION_AUTHORIZED',permitted:true,execution_authorized:b.core_phase==='disposition'};
}

// Original component directory read only; no connection/install/use authority.
function validateOriginalDirectoryCap(c,b){
 const expected={namespace:'original_armory',profile:'biggy',session_id:b.session_id,qualified:true,description:'Read the original V8 provider directory; never connect, probe, install or invoke tools',operations:['directory'],revision_field:'record_revision',provenance_fields:['vendor_sha256','source_observed_at'],max_result_bytes:2097152,execution_supported:false,inventory_scope:'original_v8_provider_directory',owner_approval_coverage:'not_an_approval_queue'};
 if(!docKeys(c,Object.keys(expected))||!sameData(c,expected)||typeof b.session_id!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(b.session_id)||b.conversation_scope_hash!==sha256('biggy:'+b.session_id))fail('original_directory_capability');
}
function selectOriginalDirectory(p,b,common){
 if(!docKeys(p.record_read,['namespace','operation'])||p.record_read.namespace!=='original_armory'||p.record_read.operation!=='directory'||!sameData(p.allowed_read_tools,['records_read']))fail('original_directory_selection');
 const caps=sourceCaps(b),cap=caps?.find(c=>c.namespace==='original_armory');
 if(!cap)return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'UNSUPPORTED_SOURCE',final_answer:false,coreControlReturn:true,unsupported_capabilities:['original_armory'],requestedTools:[],native_output:b.native_output,full_native_plan:p};
 const req={namespace:'original_armory',operation:'directory',profile:cap.profile,session_id:b.session_id,request_id:b.request_id,operation_id:common.operation_id};
 if(![req.request_id,req.operation_id].every(x=>typeof x==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(x)))fail('original_directory_identity');
 return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
}
function validateOriginalDirectoryPacket(b,req){
 const p=b.source_packet,keys=['schema','namespace','profile','session_id','request_id','operation_id','source_observed_at','source_revision','complete','rows','gaps','vendor_sha256','inventory_scope','execution_supported','owner_approval_coverage'],vendor='d1a904cb6907caba817b1e4ea7e4e1567744a02d56a8b3a0808a331fc33eb8f6';
 if(!docKeys(p,keys)||p.schema!=='core.original-armory-directory.v1')fail('original_directory_packet');
 for(const k of ['namespace','profile','session_id','request_id','operation_id'])if(p[k]!==req[k])fail('original_directory_binding');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision)fail('original_directory_hash');
 if(unescape(encodeURIComponent(b.source_packet_canonical_json)).length>2097152||b.source_packet_canonical_json!==pythonCanonical(p)||b.source_rows_canonical_json!==pythonCanonical(p.rows))fail('original_directory_canonical');
 if(!reaActionClock(p.source_observed_at)||p.vendor_sha256!==vendor||p.inventory_scope!=='original_v8_provider_directory'||p.execution_supported!==false||p.owner_approval_coverage!=='not_an_approval_queue'||p.complete!==false||!sameData(p.gaps,['profile_connection_state_unavailable'])||!Array.isArray(p.rows)||p.rows.length!==1)fail('original_directory_scope');
 const row=p.rows[0],d=row.directory;
 if(!docKeys(row,['id','record_revision','directory','vendor_sha256'])||row.id!=='original-v8-armory'||row.vendor_sha256!==vendor||row.record_revision!==sha256(pythonCanonical(d))||!docKeys(d,['direct','agent','hidden','connected','connection_state_qualified','google_presence_qualified'])||!Array.isArray(d.direct)||d.direct.length!==25||!sameData(d.agent,[])||d.hidden!==0||d.connected!==0||d.connection_state_qualified!==false||typeof d.google_presence_qualified!=='boolean')fail('original_directory_row');
 const stable=[];
 for(const tile of d.direct){if(!docKeys(tile,['id','name','slug','auth','blurb','hint','status','host','enabled','custom'])||tile.status!=='unknown'||tile.enabled!==false||tile.custom!==false||typeof tile.host!=='string'||tile.host.length>512||/[\x00-\x20\x7f/@?#]/.test(tile.host))fail('original_directory_tile');stable.push(Object.fromEntries(Object.entries(tile).filter(([k])=>!['host','status','enabled'].includes(k))));}
 if(sha256(pythonCanonical(stable))!=='3047ac1827405ab94a6f357d578b3459775a572d6efdd6af2a0929c834944695')fail('original_directory_original_tiles');
 return p;
}

// Dedicated single-send action: existing authenticated caller attests owner,
// session, retention and observer readiness. This is never a read/tool grant.
function normalizeChiefSend(b,authorized,id,issuedOverride){
 if(authorized!==true)fail('unauthorized');
 const fields=['source','authority','request_id','session_id','correlation_id','core_phase','binding','binding_hash','qualification','qualification_hash',...(b?.core_phase==='disposition'?['admission_receipt']:[])];
 if(!docKeys(b,fields)||b.source!=='chief_gui'||b.authority!=='owner_chief'||!['admission','disposition'].includes(b.core_phase)||typeof id!=='string'||!/^[1-9][0-9]{0,19}$/.test(id))fail('chief_send_envelope');
 const q=b.binding,qual=b.qualification,keys=['schema','source','authority','action','profile','session_id','request_id','room','runtime_host','gui_origin','owner_scope_hash','input_hash','baseline_hash','observer_binding_hash','baseline_observed_at_ms','requested_at_ms'];
 if(!docKeys(q,keys)||b.request_id!==q.request_id||b.session_id!==q.session_id||b.correlation_id!==q.request_id||q.schema!=='chief.owner-send.admission.v2'||q.source!=='chief_gui'||q.authority!=='owner_chief'||q.action!=='chief_send_once'||q.profile!=='biggy'||typeof q.session_id!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(q.session_id)||!assignmentUUID(q.request_id)||q.room!=='212320ea54408196a7cdc61cb03f148a'||q.runtime_host!=='SMEDLEY'||q.gui_origin!=='https://smedley.tail061f03.ts.net:8790'||!['owner_scope_hash','input_hash','baseline_hash','observer_binding_hash'].every(k=>hash(q[k]))||!['baseline_observed_at_ms','requested_at_ms'].every(k=>Number.isSafeInteger(q[k])&&q[k]>0))fail('chief_send_binding');
 if(!hash(b.binding_hash)||sha256(pythonCanonical(q))!==b.binding_hash||!hash(b.qualification_hash)||sha256(pythonCanonical(qual))!==b.qualification_hash)fail('chief_send_hash');
 const checks=['owner_scope_verified','parent_session_verified','owner_action_retained','observer_bound','baseline_fresh','writer_readiness_verified','submission_consumer_ready'];
 if(!docKeys(qual,['schema','binding_hash','checks'])||qual.schema!=='chief.owner-send.qualification.v2'||qual.binding_hash!==b.binding_hash||!docKeys(qual.checks,checks)||!checks.every(k=>typeof qual.checks[k]==='boolean'))fail('chief_send_qualification');
 const now=issuedOverride===undefined?Date.now():issuedOverride;if(!Number.isSafeInteger(now)||now<=0)fail('chief_send_clock');
 const reasons=checks.filter(k=>!qual.checks[k]).map(k=>k+'_unqualified');
 if(q.baseline_observed_at_ms>q.requested_at_ms||q.requested_at_ms-q.baseline_observed_at_ms>5000||now<q.requested_at_ms||now>=q.baseline_observed_at_ms+5000)reasons.push('binding_freshness_unqualified');
 const common={...q,phase:b.core_phase,decision_kind:'chief_send',binding_hash:b.binding_hash,qualification_hash:b.qualification_hash,correlation_id:q.request_id,operation_id:'chief-send-'+b.binding_hash,core_execution_id:id,issued_at_ms:now,expires_at_ms:q.baseline_observed_at_ms+5000,producer_kind:'authenticated_owner_gui',trust_boundary:'authenticated_existing_caller_retained_owner_action',native_rpc_allowed:false,named_agent_node_executed:false,final_answer:false,coreControlReturn:true,requestedTools:[],max_submissions:1,send_authorized:false};
 if(b.core_phase==='disposition'){
  const ad=b.admission_receipt;if(!object(ad)||typeof ad.core_execution_id!=='string'||!/^[1-9][0-9]{0,19}$/.test(ad.core_execution_id)||ad.core_execution_id===id||!Number.isSafeInteger(ad.issued_at_ms)||ad.issued_at_ms>now)fail('chief_send_admission');
  const ab={...b,core_phase:'admission'};delete ab.admission_receipt;const expected=normalizeChiefSend(ab,true,ad.core_execution_id,ad.issued_at_ms);if(!sameData(ad,expected))fail('chief_send_admission_binding');common.admission_execution_id=ad.core_execution_id;
  if(ad.permitted!==true||ad.status!=='accepted')reasons.push('admission_unqualified');
 }
 if(reasons.length)return {...common,permitted:false,status:'rejected',unavailable_reasons:reasons};
 return {...common,permitted:true,status:'accepted',send_authorized:b.core_phase==='disposition'};
}

// Discovery only. Caller verifies actual retained SOURCE_REQUESTED/reservation
// before its one GET, and actual prior search chain/600s age before cache detail.
function registryText(v,max){return typeof v==='string'&&[...v].length>0&&[...v].length<=max&&!/[\x00-\x1f]/.test(v)&&v===v.replace(/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g,'');}
function validateRegistryCap(c,b){
 const expected={namespace:'original_armory_registry',profile:'biggy',session_id:b.session_id,qualified:true,description:'Read public original MCP registry discovery or exact retained selection; never connect, install or invoke tools',operations:['search','detail'],revision_field:'record_revision',provenance_fields:['vendor_sha256','source_observed_at'],max_result_bytes:2097152,execution_supported:false,inventory_scope:'original_v8_registry_bounded_discovery',owner_approval_coverage:'not_an_approval_queue'};
 if(!docKeys(c,Object.keys(expected))||!sameData(c,expected)||!registryText(b.session_id,128)||b.conversation_scope_hash!==sha256('biggy:'+b.session_id))fail('registry_capability');
}
function validateRegistrySelection(q){
 if(!object(q)||q.namespace!=='original_armory_registry')fail('registry_selection');
 if(q.operation==='search'){
  if(!docKeys(q,['namespace','operation','query','limit'])||!registryText(q.query,200)||q.limit!==8)fail('registry_search_selection');
 }else if(q.operation==='detail'){
  if(!docKeys(q,['namespace','operation','search_request_id','search_revision','candidate_id','candidate_revision'])||!registryText(q.search_request_id,128)||!hash(q.search_revision)||!hash(q.candidate_revision)||q.candidate_id!=='registry-'+q.candidate_revision)fail('registry_detail_selection');
 }else fail('registry_operation');
 return q;
}
function selectRegistryRead(p,b,common){
 const q=validateRegistrySelection(p.record_read);if(!sameData(p.allowed_read_tools,['records_read']))fail('registry_mixed_tools');
 const caps=sourceCaps(b),cap=caps?.find(c=>c.namespace==='original_armory_registry');
 if(!cap)return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'UNSUPPORTED_SOURCE',final_answer:false,coreControlReturn:true,unsupported_capabilities:['original_armory_registry'],requestedTools:[],native_output:b.native_output,full_native_plan:p};
 if(!registryText(b.request_id,128)||!registryText(common.operation_id,200))fail('registry_request_identity');
 const req={request_id:b.request_id,operation_id:common.operation_id,profile:cap.profile,session_id:b.session_id,...q};
 return {...common,phase:'disposition',permitted:true,decision_kind:'governed_read',status:'SOURCE_REQUESTED',final_answer:false,coreControlReturn:true,source_request:req,source_capabilities:caps,source_capabilities_hash:b.source_capabilities_hash,requestedTools:[],native_output:b.native_output,full_native_plan:p,owner_approval_coverage:'not_an_approval_queue'};
}
function registryBracketHost(host){
 if(host.startsWith('v'))return /^v[a-fA-F0-9]+\.[\s\S]+$/u.test(host);
 const scoped=host.split('%');if(scoped.length>2||scoped.length===2&&!scoped[1])return false;let ip=scoped[0];
 if(ip.includes('.')){const cut=ip.lastIndexOf(':'),tail=ip.slice(cut+1).split('.');if(cut<0||tail.length!==4||tail.some(x=>!(/^(?:0|[1-9][0-9]{0,2})$/).test(x)||Number(x)>255))return false;ip=ip.slice(0,cut+1)+'0:0';}
 const parts=ip.split('::');if(parts.length>2)return false;const left=parts[0]?parts[0].split(':'):[],right=parts.length===2&&parts[1]?parts[1].split(':'):[];
 return [...left,...right].every(x=>/^[0-9a-fA-F]{1,4}$/.test(x))&&(parts.length===2?left.length+right.length<8:left.length===8);
}
function registryCandidateURL(value){
 // Match frozen Python urlsplit's metadata check, not a URL connection policy.
 const v=value.replace(/^[\x00-\x20]+/,'');if(!/^https:\/\//i.test(v))return false;
 const fragment=v.indexOf('#');if(fragment!==-1&&fragment!==v.length-1)return false;
 const netloc=v.slice(v.indexOf(':')+3).split(/[/?#]/,1)[0];if(!netloc)return false;
 const at=netloc.lastIndexOf('@');if(at>=0){const userinfo=netloc.slice(0,at);if(userinfo!==''&&userinfo!==':')return false;}
 if(netloc.includes('[')!==netloc.includes(']'))return false;
 const norm=netloc.replace(/[@:#?]/g,'');if(/[/?#@:]/.test(norm.normalize('NFKC')))return false;
 const hostinfo=netloc.slice(at+1),open=hostinfo.indexOf('[');
 if(open>=0){const close=hostinfo.indexOf(']',open+1);return open===0&&close>=0&&(!hostinfo.slice(close+1)||hostinfo.slice(close+1).startsWith(':'))&&registryBracketHost(hostinfo.slice(open+1,close));}
 return Boolean(hostinfo.split(':',1)[0]);
}
function validateRegistryCandidate(c){
 if(!docKeys(c,['name','full_name','description','url','package','runner'])||!registryText(c.name,256)||!registryText(c.full_name,512))fail('registry_candidate_name');
 for(const [k,max]of [['description',220],['url',2048],['package',256],['runner',3]])if(typeof c[k]!=='string'||[...c[k]].length>max||/[\x00-\x1f]/.test(c[k]))fail('registry_candidate_text');
 if(!c.url&&!c.package||c.url&&!registryCandidateURL(c.url)||c.package&&!['npx','uvx'].includes(c.runner)||!c.package&&c.runner)fail('registry_candidate_target');
}
function validateRegistryPacket(b,req){
 const p=b.source_packet,keys=['schema','namespace','profile','session_id','request_id','operation_id','operation','selector_hash','source_observed_at','source_revision','complete','rows','gaps','vendor_sha256','inventory_scope','execution_supported','owner_approval_coverage'],vendor='d1a904cb6907caba817b1e4ea7e4e1567744a02d56a8b3a0808a331fc33eb8f6';
 if(!docKeys(p,keys)||p.schema!=='core.original-armory-registry.v1')fail('registry_packet_shape');
 const select=Object.fromEntries(Object.entries(req).filter(([k])=>!['profile','session_id','request_id','operation_id'].includes(k)));validateRegistrySelection(select);
 for(const k of ['namespace','profile','session_id','request_id','operation_id','operation'])if(p[k]!==req[k])fail('registry_packet_binding');
 if(p.selector_hash!==sha256(pythonCanonical(select)))fail('registry_selector_hash');
 if(typeof b.source_packet_canonical_json!=='string'||typeof b.source_rows_canonical_json!=='string'||!hash(b.source_packet_hash)||sha256(b.source_packet_canonical_json)!==b.source_packet_hash||!hash(p.source_revision)||sha256(b.source_rows_canonical_json)!==p.source_revision)fail('registry_packet_hash');
 if(unescape(encodeURIComponent(b.source_packet_canonical_json)).length>2097152||b.source_packet_canonical_json!==pythonCanonical(p)||b.source_rows_canonical_json!==pythonCanonical(p.rows))fail('registry_canonical');
 const clock=p.source_observed_at;if(!registryText(clock,40)||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(clock)||!catalogClock(clock)||p.vendor_sha256!==vendor||p.inventory_scope!=='original_v8_registry_bounded_discovery'||p.execution_supported!==false||p.owner_approval_coverage!=='not_an_approval_queue'||typeof p.complete!=='boolean'||!Array.isArray(p.rows)||p.rows.length>(req.operation==='search'?8:1)||!Array.isArray(p.gaps))fail('registry_packet_scope');
 const gaps=['registry_query_failed','registry_response_invalid','registry_response_limit','registry_retained_result_unavailable'];
 if(!sameData(p.gaps,[...new Set(p.gaps)].sort())||p.gaps.some(g=>!gaps.includes(g))||p.complete!==(p.gaps.length===0)||p.gaps.length&&p.rows.length||req.operation==='search'&&p.gaps.includes('registry_retained_result_unavailable')||req.operation==='detail'&&p.gaps.length&&!sameData(p.gaps,['registry_retained_result_unavailable']))fail('registry_coverage');
 const seen=new Set();for(const row of p.rows){if(!docKeys(row,['id','record_revision','candidate','vendor_sha256'])||row.vendor_sha256!==vendor)fail('registry_row');validateRegistryCandidate(row.candidate);const revision=sha256(pythonCanonical(row.candidate));if(row.record_revision!==revision||row.id!=='registry-'+revision||seen.has(row.id))fail('registry_revision');seen.add(row.id);}
 if(req.operation==='detail'&&!p.gaps.length&&(p.rows.length!==1||p.rows[0].id!==req.candidate_id||p.rows[0].record_revision!==req.candidate_revision))fail('registry_detail_result');
 return p;
}

if($json.corePhaseInput){return [{json:normalizeControl($json.corePhaseInput,$json.coreAuthorized,String($execution.id))}];}
const raw=String($json.output||$json.text||$json.response||'').trim();
let text=raw.replace(/^```(?:json)?\s*/i,'').replace(/\s*```$/,'').trim();
const first=text.indexOf('{'); const last=text.lastIndexOf('}');
if(first>=0&&last>first) text=text.slice(first,last+1);
let plan={}; try{plan=JSON.parse(text)}catch(e){}
const realtimePublic=$('Validate PA Request').first().json.mode==='realtime_public_tool_handoff';
if(realtimePublic && (!Array.isArray(plan.required_tools) || plan.required_tools.some(t=>!['maps','lodging_poi','research'].includes(t)))) throw new Error('public_tool_scope_mismatch');
const allowed=['rag_core','maps','lodging_poi','calendar_read','weather','gmail_read','research'];
const required=Array.isArray(plan.required_tools)?plan.required_tools.map(String).filter(x=>allowed.includes(x)):[];
const window=plan.calendar_window&&typeof plan.calendar_window==='object'?plan.calendar_window:null;
const valid=Boolean(String(plan.intent||'').trim())&&Array.isArray(plan.required_tools);
if(!valid){return [{json:{plannerPath:'agentic_120b',body:{choices:[{message:{content:JSON.stringify({intent:'ambiguous',required_tools:[],origin:'',destination:'',evidence_required:true,memory_action:'read_none',requires_approval:false,spoken_summary:'I could not form a governed plan for that request.',calendar_window:null})}}]},agentPlanValid:false}}];}
plan={...plan,required_tools:required,calendar_window:window,memory_action:'read_none',requires_approval:false};
return [{json:{plannerPath:'agentic_120b',body:{choices:[{message:{content:JSON.stringify(plan)}}]},agentPlanValid:true}}];
// Distinct Biggy PUBLIC WEBSITE action. Does not widen parser or fixture actions.
// Insert source branch before generic normalizeControl phase handling:
// if(b?.source==='owner_gui_rea_website')return normalizeReaWebsiteAction(b,authorized,executionId);
function rwKeys(value, keys){return docKeys(value,keys.split(' '));}
function rwFail(){fail('rea_website_scope_invalid');}
function rwHash(value){return sha256(pythonCanonical(value));}
function rwID(value){return typeof value==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(value);}
function rwReceipt(b,id,ad){
 const admission=b.core_phase==='admission';
 return {schema:'core.rea-website.'+b.core_phase+'.v1',status:admission?'ACTION_ADMITTED':'ACTION_AUTHORIZED',
  request_id:b.request_id,input_hash:b.input_hash,correlation_id:b.correlation_id,core_execution_id:id,
  admission_execution_id:ad||null,execution_authorized:!admission,native_rpc_allowed:false,named_agent:false,
  final_answer:false,coreControlReturn:true};
}
function normalizeReaWebsiteAction(b,authorized,id){
 if(authorized!==true)fail('unauthorized');
 if(typeof id!=='string'||!(/^[1-9][0-9]{0,19}$/).test(id))rwFail();
 const phase=b?.core_phase;
 if(!['admission','disposition'].includes(phase)||!rwKeys(b,'request_id session_id scope_hash owner url question_hash runtime operations limits created_at action source authority requester profile correlation_id input_hash core_phase'+(phase==='disposition'?' admission_receipt':'')))rwFail();
 if(b.source!=='owner_gui_rea_website'||b.authority!=='owner_local_biggy_chat'||b.requester!=='owner_gui'||b.profile!=='biggy'||!rwID(b.request_id)||typeof b.session_id!=='string'||!(/^[A-Za-z0-9_-]{1,128}$/).test(b.session_id)||b.correlation_id!=='biggy-rea-web-'+b.request_id||b.scope_hash!==sha256('biggy:'+b.session_id)||b.action!=='start'||!hash(b.question_hash))rwFail();
 const now=Math.floor(Date.now()/1000);
 if(!Number.isSafeInteger(b.created_at)||b.created_at>now||b.created_at<now-300)rwFail();
 const raw=Object.fromEntries(Object.entries(b).filter(([k])=>!['input_hash','core_phase','admission_receipt'].includes(k)));
 if(!hash(b.input_hash)||rwHash(raw)!==b.input_hash)rwFail();
 const o=b.owner;
 if(!rwKeys(o,'actor_hash qualified auth_type scope_hash expires_at')||o.qualified!==true||!hash(o.actor_hash)||!['biggy_session','trusted_local'].includes(o.auth_type)||o.scope_hash!==b.scope_hash||!Number.isSafeInteger(o.expires_at)||o.expires_at<=now)rwFail();
 if(typeof b.url!=='string'||b.url.length>2048||/[\\\s\x00]/.test(b.url))rwFail();
 // URL syntax only at Core; Biggy wrapper resolves each destination before request.
 // n8n's installed vm task runner does not provide global URL. Parse only
 // the server-normalized URL syntax here; the browser wrapper checks DNS/IP.
 const syntax=/^(https?):\/\/([^/?#]+)(\/[^#]*)?$/.exec(b.url);
 if(!syntax)rwFail();
 const authority=/^([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+)(?::(80|443))?$/.exec(syntax[2]);
 if(!authority||/(?:\.localhost$|\.local$|\.internal$|\.ts\.net$)/i.test(authority[1]))rwFail();
 if(!sameData(b.operations,['inspect-web-page','analyze-web-bundle','capture-web-screenshot'])||!sameData(b.limits,{wall_seconds:300,observation_ms:7000,max_output_bytes:33554432}))rwFail();
 const r=b.runtime,base='/Users/rick/Documents/Codex/2026-10-15/task/rea-sample-qualification/runtime/package';
 if(!rwKeys(r,'version package chrome paths')||r.version!=='6.5.0'||r.package!==base||r.chrome!=='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'||!rwKeys(r.paths,'node cli worker playwright cli_runtime'))rwFail();
 const paths={node:'/Users/rick/.hermes/node/bin/node',cli:base+'/scripts/rea.mjs',worker:'/Users/rick/hermes-webui/api/biggy-rea-browser.mjs',playwright:base+'/node_modules/playwright-core/package.json',cli_runtime:base+'/dist/cli-runtime/cli.js'};
 for(const [key,expected] of Object.entries(paths))if(!rwKeys(r.paths[key],'path sha256')||r.paths[key].path!==expected||!hash(r.paths[key].sha256))rwFail();
 if(phase==='disposition'){
  const ad=b.admission_receipt;
  if(!object(ad)||typeof ad.core_execution_id!=='string'||!(/^[1-9][0-9]{0,19}$/).test(ad.core_execution_id)||ad.core_execution_id===id)rwFail();
  const original={...b,core_phase:'admission'};delete original.admission_receipt;
  if(!sameData(ad,normalizeReaWebsiteAction(original,true,ad.core_execution_id)))rwFail();
  return rwReceipt(b,id,ad.core_execution_id);
 }
 return rwReceipt(b,id,null);
}
function governReaWebsiteReceipt(r,id){
 if(!rwKeys(r,'schema status request_id input_hash correlation_id core_execution_id admission_execution_id execution_authorized native_rpc_allowed named_agent final_answer coreControlReturn')||!rwID(r.request_id)||!hash(r.input_hash)||r.correlation_id!=='biggy-rea-web-'+r.request_id||r.core_execution_id!==id||!(/^[1-9][0-9]{0,19}$/).test(id)||r.native_rpc_allowed!==false||r.named_agent!==false||r.final_answer!==false||r.coreControlReturn!==true)rwFail();
 if(r.schema==='core.rea-website.admission.v1'){
  if(r.status!=='ACTION_ADMITTED'||r.admission_execution_id!==null||r.execution_authorized!==false)rwFail();
 }else if(r.schema==='core.rea-website.disposition.v1'){
  if(r.status!=='ACTION_AUTHORIZED'||r.execution_authorized!==true||typeof r.admission_execution_id!=='string'||!(/^[1-9][0-9]{0,19}$/).test(r.admission_execution_id)||r.admission_execution_id===id)rwFail();
 }else rwFail();
 return r;
}

// Separate Core action for fixed Apple Notes static evidence. No app/browser/model grant.
function swKeys(v,s){return docKeys(v,s.split(' '));}
function swFail(){fail('rea_software_scope_invalid');}
function swUUID(v){return typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(v);}
function swHash(v){return sha256(pythonCanonical(v));}
function swReceipt(b,id,ad){const yes=b.core_phase==='disposition';return {schema:'core.rea-software.'+b.core_phase+'.v1',status:yes?'ACTION_AUTHORIZED':'ACTION_ADMITTED',request_id:b.request_id,input_hash:b.input_hash,correlation_id:b.correlation_id,core_execution_id:id,admission_execution_id:ad||null,execution_authorized:yes,native_rpc_allowed:false,named_agent:false,final_answer:false,coreControlReturn:true};}
function normalizeReaSoftwareAction(b,authorized,id){
 if(authorized!==true)fail('unauthorized');
 if(typeof id!=='string'||!(/^[1-9][0-9]{0,19}$/).test(id))swFail();
 const phase=b?.core_phase;
 if(!['admission','disposition'].includes(phase)||!swKeys(b,'request_id session_id scope_hash owner target_manifest target_manifest_hash question_hash runtime operations limits created_at action source authority requester profile correlation_id input_hash core_phase'+(phase==='disposition'?' admission_receipt':'')))swFail();
 if(b.source!=='owner_gui_rea_software'||b.authority!=='owner_local_biggy_chat'||b.requester!=='owner_gui'||b.profile!=='biggy'||!swUUID(b.request_id)||typeof b.session_id!=='string'||!(/^[A-Za-z0-9_-]{1,128}$/).test(b.session_id)||b.correlation_id!=='biggy-rea-software-'+b.request_id||b.scope_hash!==sha256('biggy:'+b.session_id)||b.action!=='start'||!hash(b.question_hash))swFail();
 const now=Math.floor(Date.now()/1000);if(!Number.isSafeInteger(b.created_at)||b.created_at>now||b.created_at<now-300)swFail();
 const raw=Object.fromEntries(Object.entries(b).filter(([k])=>!['input_hash','core_phase','admission_receipt'].includes(k)));if(!hash(b.input_hash)||swHash(raw)!==b.input_hash)swFail();
 const o=b.owner;if(!swKeys(o,'actor_hash qualified auth_type scope_hash expires_at')||o.qualified!==true||!hash(o.actor_hash)||!['biggy_session','trusted_local'].includes(o.auth_type)||o.scope_hash!==b.scope_hash||!Number.isSafeInteger(o.expires_at)||o.expires_at<=now)swFail();
 const t=b.target_manifest,root='/System/Applications/Notes.app';
 if(!object(t)||t.schema!=='biggy.rea.software-target.v1'||t.target_id!=='apple_notes'||t.bundle_path!==root||t.info_path!==root+'/Contents/Info.plist'||t.main_path!==root+'/Contents/MacOS/Notes'||t.metadata?.CFBundleIdentifier!=='com.apple.Notes'||!hash(b.target_manifest_hash)||swHash(t)!==b.target_manifest_hash)swFail();
 const scope=['selected_bundle_Info.plist','declared_main_MachO','declared_Plugins_Info.plist','bounded_resource_names_sizes'];
 const excluded=['app_launch','browser','native_UI','personal_Notes_database','iCloud_protocol','external_framework_bytes','disassembly','function_bodies'];
 if(!sameData(t.scope,scope)||!sameData(t.exclusions,excluded)||!Array.isArray(t.files)||t.files.length<2||t.files.length>18||!Array.isArray(t.plugins)||t.plugins.length>16||!Array.isArray(t.resources?.rows)||t.resources.rows.length>128)swFail();
 for(const f of t.files){if(!swKeys(f,'path sha256 bytes')||!hash(f.sha256)||!Number.isSafeInteger(f.bytes)||f.bytes<0||f.bytes>67108864||typeof f.path!=='string'||!f.path.startsWith(root+'/Contents/')||f.path.includes('/../')||f.path.includes('\\'))swFail();
  if(![t.info_path,t.main_path].includes(f.path)&&!(/^\/System\/Applications\/Notes\.app\/Contents\/PlugIns\/[^/]+\.appex\/Contents\/Info\.plist$/).test(f.path))swFail();}
 if(t.files[0].path!==t.info_path||t.files[1].path!==t.main_path)swFail();
 if(!sameData(b.operations,['inspect-plist','inspect-macho'])||!sameData(b.limits,{wall_seconds:60,command_seconds:20,stdout_bytes:4194304,stderr_bytes:16384,max_entries:4096,max_plugins:16,max_resource_rows:128,max_file_bytes:67108864,max_text_bytes:131072}))swFail();
 const r=b.runtime,base='/Users/rick/Documents/Codex/2026-10-15/task/rea-sample-qualification/runtime/package';
 if(!swKeys(r,'version package paths')||r.version!=='6.5.0'||r.package!==base||!swKeys(r.paths,'node cli cli_runtime worker python'))swFail();
 const paths={node:'/Users/rick/.hermes/node/bin/node',cli:base+'/scripts/rea.mjs',cli_runtime:base+'/dist/cli-runtime/cli.js',worker:'/Users/rick/hermes-webui/api/biggy_rea_software_worker.py',python:'/Users/rick/.local/share/uv/python/cpython-3.11.15-macos-aarch64-none/bin/python3.11'};
 for(const [key,value]of Object.entries(paths))if(!swKeys(r.paths[key],'path sha256')||r.paths[key].path!==value||!hash(r.paths[key].sha256))swFail();
 if(phase==='disposition'){
  const ad=b.admission_receipt;if(!object(ad)||typeof ad.core_execution_id!=='string'||!(/^[1-9][0-9]{0,19}$/).test(ad.core_execution_id)||ad.core_execution_id===id)swFail();
  const original={...b,core_phase:'admission'};delete original.admission_receipt;if(!sameData(ad,normalizeReaSoftwareAction(original,true,ad.core_execution_id)))swFail();
  return swReceipt(b,id,ad.core_execution_id);
 }
 return swReceipt(b,id,null);
}
function governReaSoftwareReceipt(r,id){
 if(!swKeys(r,'schema status request_id input_hash correlation_id core_execution_id admission_execution_id execution_authorized native_rpc_allowed named_agent final_answer coreControlReturn')||!swUUID(r.request_id)||!hash(r.input_hash)||r.correlation_id!=='biggy-rea-software-'+r.request_id||r.core_execution_id!==id||!(/^[1-9][0-9]{0,19}$/).test(id)||r.native_rpc_allowed!==false||r.named_agent!==false||r.final_answer!==false||r.coreControlReturn!==true)swFail();
 if(r.schema==='core.rea-software.admission.v1'){if(r.status!=='ACTION_ADMITTED'||r.admission_execution_id!==null||r.execution_authorized!==false)swFail();}
 else if(r.schema==='core.rea-software.disposition.v1'){if(r.status!=='ACTION_AUTHORIZED'||r.execution_authorized!==true||typeof r.admission_execution_id!=='string'||!(/^[1-9][0-9]{0,19}$/).test(r.admission_execution_id)||r.admission_execution_id===id)swFail();}
 else swFail();return r;
}
