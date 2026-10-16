/* Tool Armory's owned adapter to the existing Biggy discussion bridge.
 * No fetch, route, source/tool invocation, receipt synthesis or auto-read.
 */
(function (global) {
  'use strict';
  const ORIGIN = Object.freeze({module:'tool_armory',scope_id:'tool_armory',source:'tool_armory',provenance:'owner_gui'});
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
  const ID = /^(app|core-source|mcp-server|mcp-tool)-[a-f0-9]{64}$/;
  const SHA = /^[a-f0-9]{64}$/;
  const clone = value => JSON.parse(JSON.stringify(value));
  function fail() { throw new Error('Tool Armory request or retained result does not match. Nothing was resent.'); }
  function exact(value, keys) {
    return value && typeof value === 'object' && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.prototype.hasOwnProperty.call(value,key));
  }
  function selectionForRead(value) {
    if (!value || value.namespace !== 'tool_catalog') fail();
    if (value.operation === 'list') {
      const keys = value.limit === undefined ? ['namespace','operation'] : ['namespace','operation','limit'];
      if (!exact(value,keys)) fail();
      const limit = value.limit === undefined ? 100 : value.limit;
      if (!Number.isSafeInteger(limit) || limit < 1 || limit > 100) fail();
      return {limit,namespace:'tool_catalog',operation:'list'};
    }
    if (value.operation !== 'detail' || !exact(value,['namespace','operation','catalog_id','expected_revision'])
        || !ID.test(value.catalog_id) || !SHA.test(value.expected_revision)) fail();
    return {catalog_id:value.catalog_id,expected_revision:value.expected_revision,namespace:'tool_catalog',operation:'detail'};
  }
  function snapshotForSelection(value) {
    const selection = selectionForRead(value);
    return {task_id:'workspace_general',title:'Tool Armory catalog',notes:JSON.stringify(selection),
      provenance:'owner_gui',revision:0,module_context:{...ORIGIN}};
  }
  function questionForSelection(value) {
    return 'Read only the already-known Tool Armory catalog metadata through Core. Requested selection (intent, not authority): '
      + JSON.stringify(selectionForRead(value)) + '. Do not start, probe, install, connect or invoke any tool.';
  }
  function createReadCatalog(options) {
    if (typeof options?.discuss !== 'function' || typeof options?.sessionId !== 'function') fail();
    const pending = new Map();
    function validateResult(result, expected, selection) {
      if (options.sessionId() !== expected.session_id || result?.current_scope === false
          || result?.request_id !== expected.request_id || result?.session_id !== expected.session_id) fail();
      const retained = result?.core_source_disposition_receipt?.source_request;
      const keys = ['profile','session_id','request_id','operation_id',...Object.keys(selection)];
      if (!exact(retained,keys) || retained.profile !== 'biggy' || retained.session_id !== expected.session_id
          || retained.request_id !== expected.request_id || typeof retained.operation_id !== 'string'
          || !retained.operation_id || Object.keys(selection).some(key => retained[key] !== selection[key])) fail();
      global.BiggyToolArmoryView.packetFromCoreFinal(result, expected);
      return result;
    }
    async function readCatalog(raw, expected) {
      const selection = selectionForRead(raw);
      if (!exact(expected,['request_id','session_id']) || !UUID.test(expected.request_id)
          || typeof expected.session_id !== 'string' || !expected.session_id
          || options.sessionId() !== expected.session_id) fail();
      const snapshot = snapshotForSelection(selection);
      const result = await options.discuss(questionForSelection(selection), clone(snapshot), expected.request_id);
      if (options.sessionId() !== expected.session_id || result?.current_scope === false) fail();
      if (result?.request_id !== expected.request_id || result?.session_id !== expected.session_id) fail();
      if (result.pending === true) { pending.set(expected.request_id,{expected:clone(expected),selection}); return result; }
      // Server/Core own validation. The frozen view independently checks receipt
      // correlation; this adapter additionally binds the owner's exact selection.
      return validateResult(result,expected,selection);
    }
    readCatalog.validateRetainedFinal = result => {
      const retained = pending.get(result?.request_id);
      if (!retained) return false;
      try { validateResult(result,retained.expected,retained.selection); return true; } catch (_) { return false; }
    };
    readCatalog.releaseRetainedFinal = result => pending.delete(result?.request_id);
    readCatalog.clearForSessionChange = () => pending.clear();
    return readCatalog;
  }
  function createController(root, options = {}) {
    if (typeof options.subscribeSessionChange !== 'function')
      throw new Error('Tool Armory session binding is pending.');
    const readCatalog = createReadCatalog(options);
    const view = global.BiggyToolArmoryView.createView(root,{sessionId:options.sessionId,requestId:options.requestId,readCatalog});
    let disposed = false;
    const unsubscribe = options.subscribeSessionChange(() => {
      if (!disposed) { readCatalog.clearForSessionChange(); view.clearForSessionChange(); }
    });
    if (typeof unsubscribe !== 'function') { view.dispose(); throw new Error('Tool Armory session binding is pending.'); }
    return {view,dispose() { if (disposed) return; disposed=true; unsubscribe(); readCatalog.clearForSessionChange(); view.dispose(); },
      async acceptRetainedFinal(result) {
        if (disposed) return false;
        if (readCatalog.validateRetainedFinal(result)) {
          if (!view.acceptRetainedFinal(result)) return false;
          readCatalog.releaseRetainedFinal(result); return true;
        }
        // Explicit recovery after reload has no in-memory Browse promise.
        // Requalify the full parent-enriched retained proof before hydrating.
        const version = view.retainedVersion();
        const sid = options.sessionId();
        if (!sid || result?.session_id !== sid || result?.current_scope === false) return false;
        let retained;
        try { retained = clone(result); } catch (_) { return false; }
        const record = {session_id:sid, request_id:retained.request_id,
          snapshot:retained.workspace_snapshot, question:retained.question};
        const qualified = await validateRetainedCatalogFinal(record,retained);
        if (!qualified) return false;
        if (disposed || options.sessionId() !== sid) return false;
        let selection;
        try { selection = selectionForRead(JSON.parse(record.snapshot.notes)); }
        catch (_) { return false; }
        return view.hydrateRetainedFinal(qualified,{session_id:sid,request_id:record.request_id},selection,version);
      }};
  }
  // Catalog-only retained receipt validation. No source grants, I/O or journals.
  const catalogCanonical = value => value && typeof value === 'object'
    ? (Array.isArray(value) ? '['+value.map(catalogCanonical).join(', ')+']'
      : '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+': '+catalogCanonical(value[key])).join(', ')+'}')
    : JSON.stringify(value);
  const catalogSame = (left,right) => catalogCanonical(left) === catalogCanonical(right);
  const catalogHashText = async value => Array.from(new Uint8Array(await global.crypto.subtle.digest(
    'SHA-256',new TextEncoder().encode(value))),byte=>byte.toString(16).padStart(2,'0')).join('');
  const catalogHash = value => catalogHashText(catalogCanonical(value));
  const catalogText = (value,max=160) => typeof value==='string' && [...value].length>0 && [...value].length<=max
    && value===value.replace(/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g,'')
    && !/[\x00-\x1f\x7f]/.test(value);
  const catalogClock = value => {
    if(typeof value!=='string')return false;
    const m=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-](\d{2}):(\d{2}))$/.exec(value);
    if(!m)return false;
    const [y,mo,d,h,mi,s]=m.slice(1,7).map(Number),leap=y%4===0&&(y%100!==0||y%400===0);
    const days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
    return y>=1&&mo>=1&&mo<=12&&d>=1&&d<=days[mo-1]&&h<=23&&mi<=59&&s<=59
      &&(m[7]===undefined||Number(m[7])*60+Number(m[8])<1440);
  };
  async function validateCatalogPacketForParent(p,request,caps,raw,rowsRaw,packetHash) {
    const need=ok=>{if(!ok)fail();};
    const fields=['schema','namespace','profile','session_id','request_id','operation_id','source_observed_at','source_revision','complete','rows','gaps','availability','coverage','inventory_scope','freshness','execution_supported','owner_approval_coverage','core_capabilities_hash'];
    need(exact(p,fields)&&p.schema==='core.tool-catalog-read.v1');
    for(const key of ['namespace','profile','session_id','request_id','operation_id'])need(p[key]===request[key]);
    need(typeof raw==='string'&&typeof rowsRaw==='string'&&new TextEncoder().encode(raw).length<=2097152
      &&raw===catalogCanonical(p)&&rowsRaw===catalogCanonical(p.rows)&&SHA.test(packetHash)
      &&await catalogHashText(raw)===packetHash&&await catalogHashText(rowsRaw)===p.source_revision);
    need(catalogClock(p.source_observed_at)&&p.inventory_scope==='already_known_runtime_only'
      &&p.execution_supported===false&&p.owner_approval_coverage==='not_an_approval_queue'
      &&Array.isArray(p.rows)&&p.rows.length<=100&&typeof p.complete==='boolean'&&Array.isArray(p.gaps));
    const sections=['mcp_servers','mcp_tools','apps','core_sources'];
    need(Array.isArray(p.coverage)&&p.coverage.length===4);
    for(let i=0;i<4;i++) {const c=p.coverage[i];need(exact(c,['section','state','item_count'])&&c.section===sections[i]
      &&['available','partial','unavailable'].includes(c.state)&&Number.isSafeInteger(c.item_count)&&c.item_count>=0&&c.item_count<=1000
      &&(c.state!=='unavailable'||c.item_count===0));}
    const projection=caps.filter(c=>c.namespace!=='tool_catalog').map(c=>({namespace:c.namespace,profile:c.profile,session_id:c.session_id,qualified:true,operations:c.operations}));
    need(p.core_capabilities_hash===await catalogHash(projection));
    need(p.coverage[3].state===(projection.length?'available':'unavailable')&&p.coverage[3].item_count===projection.length);
    need(exact(p.freshness,['state','max_age_seconds'])&&p.freshness.max_age_seconds===60&&['current','stale'].includes(p.freshness.state));
    const stale=p.freshness.state==='stale',total=p.coverage.reduce((n,c)=>n+c.item_count,0),limited=request.operation==='list'&&total>request.limit;
    const gaps=p.coverage.filter(c=>c.state!=='available').map(c=>c.section+':'+c.state);
    if(stale)gaps.push('inventory_stale');if(limited)gaps.push('row_limit');
    need(catalogSame(p.gaps,gaps)&&p.complete===(gaps.length===0)
      &&p.availability===(p.coverage.every(c=>c.state==='unavailable')?'unavailable':stale?'stale':gaps.length?'partial':'available'));
    need(request.operation==='list'?p.rows.length===Math.min(total,request.limit):p.rows.length===1&&p.rows[0].id===request.catalog_id&&p.rows[0].record_revision===request.expected_revision);
    const extras={app:['installed_id','known_status'],mcp_server:['last_known_active','known_status','transport'],mcp_tool:['last_known_active','known_status','server_id','parameters'],core_source:['namespace','operations']};
    const coverage={app:['installed_extension_metadata'],mcp_server:['configured_server_metadata'],mcp_tool:['already_known_tool_parameter_types'],core_source:['declared_core_source_operations']};
    const prefix={app:'app',mcp_server:'mcp-server',mcp_tool:'mcp-tool',core_source:'core-source'};
    let previous='';const coreRows=[];
    for(const row of p.rows) {
      const kind=row?.catalog_kind;
      need(Object.hasOwn(extras,kind)&&exact(row,['id','name','catalog_kind','availability','execution_supported','record_revision','enabled','capability_coverage',...extras[kind]])
        &&typeof row.id==='string'&&new RegExp('^'+prefix[kind]+'-[a-f0-9]{64}$').test(row.id)&&row.id>previous
        &&catalogText(row.name)&&typeof row.enabled==='boolean'&&row.execution_supported===false&&catalogSame(row.capability_coverage,coverage[kind])
        &&['installed','declared','disabled','unknown','last_known_active','invalid','configured','stale'].includes(row.availability)&&(!stale||row.availability==='stale'));
      previous=row.id;const content={...row};delete content.record_revision;need(row.record_revision===await catalogHash(content));
      if(kind==='core_source')coreRows.push(row);
      if(kind==='app')need(catalogText(row.installed_id)&&['enabled','disabled','invalid','unknown'].includes(row.known_status));
      if(kind==='mcp_server'||kind==='mcp_tool')need(typeof row.last_known_active==='boolean'&&['active','configured','disabled','invalid_config','unknown'].includes(row.known_status));
      if(kind==='mcp_server')need(['http','stdio','invalid'].includes(row.transport));
      if(kind==='mcp_tool') {
        need(typeof row.server_id==='string'&&/^mcp-server-[a-f0-9]{64}$/.test(row.server_id)&&Array.isArray(row.parameters)&&row.parameters.length<=64);
        let last=null;
        const compare=(a,b)=>{const aa=[...a].map(c=>c.codePointAt(0)),bb=[...b].map(c=>c.codePointAt(0));for(let i=0;i<Math.min(aa.length,bb.length);i++)if(aa[i]!==bb[i])return aa[i]-bb[i];return aa.length-bb.length;};
        for(const param of row.parameters){need(exact(param,['name','type','required'])&&catalogText(param.name,128)&&(last===null||compare(param.name,last)>0)
          &&['string','number','integer','object','array','boolean','null','unknown','union'].includes(param.type)&&typeof param.required==='boolean');last=param.name;}
      }
    }
    const order=[['app',2],['core_source',3],['mcp_server',0],['mcp_tool',1]];
    if(request.operation==='list') {let remaining=request.limit;for(const [kind,i] of order){const count=Math.min(remaining,p.coverage[i].item_count);need(p.rows.filter(r=>r.catalog_kind===kind).length===count);remaining-=count;}}
    else need(p.coverage[order.find(([kind])=>kind===p.rows[0].catalog_kind)[1]].item_count>=1);
    const labels={office_planner:'Office Planner',workspace_task:'Workspace tasks',daily_brief:'Daily Brief sources',library_document:'Library documents'};
    let expectedCore=[];
    for(const c of projection) {
      const row={id:'core-source-'+await catalogHash([c.namespace]),name:labels[c.namespace],catalog_kind:'core_source',availability:stale?'stale':'declared',execution_supported:false,
        namespace:c.namespace,operations:c.operations,enabled:true,capability_coverage:['declared_core_source_operations']};
      row.record_revision=await catalogHash(row);expectedCore.push(row);
    }
    expectedCore.sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0);
    expectedCore=request.operation==='detail'?expectedCore.filter(r=>r.id===request.catalog_id):expectedCore.slice(0,Math.max(0,request.limit-p.coverage[2].item_count));
    need(catalogSame(coreRows,expectedCore));return p;
  }
  async function validateRetainedCatalogFinal(record,receipt) {
    try {
      const need=ok=>{if(!ok)fail();}, snapshot=record?.snapshot;
      need(exact(snapshot,['task_id','revision','title','notes','provenance','module_context'])&&snapshot.task_id==='workspace_general'&&snapshot.revision===0
        &&catalogSame(snapshot.module_context,ORIGIN)&&typeof snapshot.title==='string'&&snapshot.title.length<=240
        &&typeof snapshot.notes==='string'&&snapshot.notes.length<=4000&&typeof snapshot.provenance==='string'&&snapshot.provenance.length<=200
        &&UUID.test(record.request_id)&&typeof record.session_id==='string'&&record.session_id&&record.session_id.length<=128
        &&typeof record.question==='string'&&record.question.trim()&&record.question.length<=2000);
      const selection=selectionForRead(JSON.parse(snapshot.notes));
      need(snapshot.notes===JSON.stringify(selection));
      const scopeHash=await catalogHashText('biggy:'+record.session_id),snapshotHash=await catalogHash(snapshot);
      if(record.snapshot_hash!==undefined)need(record.snapshot_hash===snapshotHash);
      const context={schema:'biggy.module_context.v1',module:'tool_armory',source:'tool_armory',request_id:record.request_id,session_id:record.session_id,
        conversation_scope_hash:scopeHash,record_kind:'workspace_general',record_id:'workspace_general',record_revision:0,snapshot_hash:snapshotHash,snapshot,
        context_authority:'admitted_workspace_snapshot_data_only'};
      const contextHash=await catalogHash(context);
      need(receipt?.request_id===record.request_id&&receipt.session_id===record.session_id&&receipt.submission_accepted===true&&receipt.replay_allowed===false
        &&receipt.backend==='governed_pa'&&receipt.execution_backend==='governed_pa'&&receipt.pending===false&&receipt.terminal===true
        &&catalogSame(receipt.module_context,context)&&receipt.module_context_hash===contextHash&&catalogText(receipt.operation_id,200)&&catalogText(receipt.correlation_id,200));
      const a=receipt.core_admission_receipt,d=receipt.core_source_disposition_receipt,e=receipt.core_source_result_receipt,f=receipt.core_disposition_receipt,c=receipt.interpretation_admission_receipt;
      const chain=[a,d,e,f],caps=a?.source_capabilities;
      need(chain.every(r=>r&&r.request_id===record.request_id&&r.session_id===record.session_id&&r.conversation_scope_hash===scopeHash
        &&r.module_context_hash===contextHash&&r.inference_tier==='ordinary'&&r.correlation_id===receipt.correlation_id&&r.permitted===true
        &&r.producer_kind==='delegated_native_gpt'&&r.named_agent_node_executed===false&&catalogText(r.core_execution_id,200)));
      need(SHA.test(a.input_hash)&&chain.every(r=>r.input_hash===a.input_hash)&&catalogSame(a.module_context,context)&&catalogSame(d.module_context,context)
        &&[e,f].every(r=>r.module_context===undefined||catalogSame(r.module_context,context)));
      need(a.phase==='admission'&&a.status==='accepted'&&a.native_rpc_allowed===true&&a.scope_hash===scopeHash&&a.operation_id===receipt.operation_id
        &&a.operation_id==='core-admission-'+a.core_execution_id&&d.phase==='disposition'&&d.status==='SOURCE_REQUESTED'&&d.final_answer===false&&d.decision_kind==='governed_read'
        &&e.phase==='source_result'&&e.status==='EVIDENCE_READY'&&e.final_answer===false&&f.phase==='final_disposition'&&f.decision_kind==='source_answer'
        &&f.answer_scope==='qualified_tool_catalog_metadata_only'&&[d,e,f].every(r=>r.operation_id===a.operation_id&&r.admission_execution_id===a.core_execution_id&&r.coreControlReturn===true)
        &&new Set(chain.map(r=>r.core_execution_id)).size===4&&e.source_disposition_execution_id===d.core_execution_id
        &&f.source_disposition_execution_id===d.core_execution_id&&f.source_result_execution_id===e.core_execution_id);
      need(Array.isArray(caps)&&caps.length>=1&&caps.length<=5&&new Set(caps.map(x=>x?.namespace)).size===caps.length
        &&caps.map(x=>x.namespace).join(',')===caps.map(x=>x.namespace).sort().join(','));
      const operations={office_planner:['list','detail'],workspace_task:['list','detail'],daily_brief:['current_refresh'],library_document:['search','detail'],tool_catalog:['list','detail']};
      for(const cap of caps)need(cap&&Object.hasOwn(operations,cap.namespace)&&cap.qualified===true&&cap.profile==='biggy'&&cap.session_id===record.session_id&&catalogSame(cap.operations,operations[cap.namespace]));
      const own=caps.filter(x=>x.namespace==='tool_catalog');
      need(own.length===1&&exact(own[0],['namespace','profile','session_id','qualified','description','operations','revision_field','provenance_fields','catalog_kinds','max_age_seconds','execution_supported','owner_approval_coverage'])
        &&own[0].description==='Read-only metadata from already-known app and MCP inventory'&&own[0].revision_field==='record_revision'
        &&catalogSame(own[0].provenance_fields,['catalog_kind','inventory_scope','source_observed_at'])&&catalogSame(own[0].catalog_kinds,['mcp_server','mcp_tool','app','core_source'])
        &&own[0].max_age_seconds===60&&own[0].execution_supported===false&&own[0].owner_approval_coverage==='not_an_approval_queue');
      const capsHash=await catalogHash(caps);need(a.source_capabilities_hash===capsHash&&[d,e,f].every(r=>r.source_capabilities_hash===capsHash&&catalogSame(r.source_capabilities,caps)));
      const expectedRequest={request_id:record.request_id,operation_id:receipt.operation_id,profile:'biggy',session_id:record.session_id,...selection};
      need(catalogSame(d.source_request,expectedRequest));
      const plan=d.full_native_plan,native=d.native_output,nativeReceipt=native?.native_output_receipt;
      need(catalogSame(plan?.record_read,selection)&&catalogSame(plan.allowed_read_tools,['records_read'])&&plan.document_read==null
        &&plan.owner_request_verbatim===record.question&&plan.handoff_request_id===record.request_id&&catalogSame(plan.module_context,context)
        &&exact(native,['decision_kind','gpt_planning','module_context','native_output_receipt'])&&native.decision_kind==='governed_read'
        &&catalogSame(native.gpt_planning,plan)&&catalogSame(native.module_context,context));
      const nativeKeys=['request_id','session_id','conversation_scope_hash','input_hash','inference_tier','native_receiver','native_response_id','native_turn_id','reasoning_authority'];
      need(exact(nativeReceipt,nativeKeys)&&nativeReceipt.request_id===record.request_id&&nativeReceipt.session_id===record.session_id&&nativeReceipt.conversation_scope_hash===scopeHash
        &&nativeReceipt.input_hash===a.input_hash&&nativeReceipt.inference_tier==='ordinary'&&nativeReceipt.reasoning_authority==='native_frontier_gpt'
        &&['native_receiver','native_response_id','native_turn_id'].every(k=>catalogText(nativeReceipt[k],200)&&nativeReceipt[k]===plan[k])
        &&nativeKeys.every(k=>receipt.native_planning_receipt?.[k]===nativeReceipt[k]));
      const p=await validateCatalogPacketForParent(e.source_packet,d.source_request,caps,e.source_packet_canonical_json,e.source_rows_canonical_json,e.source_packet_hash);
      need(catalogSame(receipt.source_packet,p)&&catalogSame(receipt.evidence,p)&&receipt.source_packet_canonical_json===e.source_packet_canonical_json
        &&receipt.source_packet_hash===e.source_packet_hash&&receipt.source_revision===p.source_revision);
      for(const r of [e,f])need(r.namespace===p.namespace&&r.profile===p.profile&&r.source_revision===p.source_revision&&r.source_observed_at===p.source_observed_at
        &&r.source_complete===p.complete&&catalogSame(r.source_gaps,p.gaps)&&r.source_row_count===p.rows.length
        &&r.source_packet_hash===e.source_packet_hash&&r.owner_approval_coverage==='not_an_approval_queue'&&catalogSame(r.requestedTools,[]));
      need(receipt.source_complete===p.complete&&catalogSame(receipt.source_gaps,p.gaps)&&receipt.owner_approval_coverage==='not_an_approval_queue'
        &&f.status===(p.complete?'COMPLETED':'PARTIAL_EVIDENCE')&&f.final_answer===p.complete&&catalogText(f.conversation_reply,20000));
      need(p.complete
        ? receipt.status==='discussion_completed'&&receipt.response_status==='COMPLETED'&&receipt.source_status==='COMPLETED'&&receipt.delivery_state==='completed'
          &&receipt.ok===true&&receipt.final_answer===true&&receipt.final_answer_recorded===true&&!receipt.error&&receipt.reply===f.conversation_reply&&receipt.spoken_text===receipt.reply
        : receipt.status==='discussion_requires_review'&&receipt.response_status==='NO_VERIFIED_EVIDENCE'&&receipt.source_status==='PARTIAL_EVIDENCE'
          &&receipt.delivery_state==='governed_read_failed'&&receipt.ok===false&&receipt.final_answer===false&&receipt.final_answer_recorded===false
          &&receipt.error==='NO_VERIFIED_EVIDENCE'&&receipt.reply===''&&receipt.spoken_text==='');
      const namespace=Uint8Array.from('6ba7b8119dad11d180b400c04fd430c8'.match(/../g),v=>parseInt(v,16));
      const name=new TextEncoder().encode('biggy-core-source:'+scopeHash+':'+record.request_id+':'+receipt.operation_id+':'+e.source_packet_hash);
      const input=new Uint8Array(namespace.length+name.length);input.set(namespace);input.set(name,namespace.length);
      const uuid=new Uint8Array(await global.crypto.subtle.digest('SHA-1',input)).slice(0,16);uuid[6]=(uuid[6]&15)|80;uuid[8]=(uuid[8]&63)|128;
      const hex=Array.from(uuid,x=>x.toString(16).padStart(2,'0')).join(''),childId=hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
      const parentIds=new Set(chain.flatMap(r=>[r.core_execution_id,r.operation_id])),interpretation=receipt.interpretation_receipt;
      need(c&&c.phase==='admission'&&c.status==='accepted'&&c.permitted===true&&c.native_rpc_allowed===true&&c.request_id===childId&&childId!==record.request_id
        &&catalogText(c.core_execution_id,200)&&!parentIds.has(c.core_execution_id)&&catalogText(c.operation_id,200)&&!parentIds.has(c.operation_id)&&c.operation_id==='core-admission-'+c.core_execution_id
        &&c.session_id===record.session_id&&c.conversation_scope_hash===scopeHash&&c.scope_hash===scopeHash&&c.module_context===null&&c.module_context_hash===await catalogHash(null)
        &&c.inference_tier==='ordinary'&&c.producer_kind==='delegated_native_gpt'&&c.named_agent_node_executed===false&&SHA.test(c.input_hash)
        &&f.interpretation_admission_execution_id===c.core_execution_id&&f.interpretation_operation_id===c.operation_id);
      need(exact(interpretation,['parent_request_id','operation_id','source_packet_hash','source_result_execution_id','request_id','session_id','conversation_scope_hash','input_hash','native_receiver','native_turn_id','native_response_id','inference_tier','reasoning_authority'])
        &&catalogSame(interpretation,f.interpretation_receipt)&&interpretation.request_id===childId&&interpretation.parent_request_id===record.request_id
        &&interpretation.session_id===record.session_id&&interpretation.conversation_scope_hash===scopeHash&&interpretation.operation_id===receipt.operation_id
        &&interpretation.source_packet_hash===e.source_packet_hash&&interpretation.source_result_execution_id===e.core_execution_id&&interpretation.input_hash===c.input_hash
        &&interpretation.inference_tier==='ordinary'&&interpretation.reasoning_authority==='native_frontier_gpt'
        &&['native_receiver','native_turn_id','native_response_id'].every(k=>catalogText(interpretation[k],200))&&Array.isArray(receipt.citations)&&receipt.citations.length===0);
      return {...clone(receipt),workspace_snapshot:clone(snapshot),question:record.question,history_recorded:false,
        history_acknowledgement_performed:false,history_verification:'not_confirmed_by_matching_assistant_row',read_only_recovery:true,recovered_from:'retained_core_final'};
    } catch (_) { return null; }
  }
  global.BiggyToolArmoryBridge = Object.freeze({origin:ORIGIN,selectionForRead,snapshotForSelection,questionForSelection,createReadCatalog,createController,validateRetainedCatalogFinal});
})(typeof window === 'undefined' ? globalThis : window);
