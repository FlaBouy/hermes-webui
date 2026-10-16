/* Original V8 mount adapter and existing Core receipt qualification. No new model/router. */
(function(global){'use strict';
const SHA=/^[a-f0-9]{64}$/,UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const clone=x=>JSON.parse(JSON.stringify(x));
const exact=(x,keys)=>x&&typeof x==='object'&&!Array.isArray(x)&&Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k));
function fail(){throw Error('No matching verified original registry discovery. Nothing was connected or invoked.');}
const NS='original_armory_registry';
function selection(v){
 if(!v||v.namespace!==NS)fail();
 if(v.operation==='search'){if(!exact(v,['namespace','operation','query','limit'])||!catalogText(v.query,200)||v.limit!==8)fail();}
 else if(v.operation==='detail'){if(!exact(v,['namespace','operation','search_request_id','search_revision','candidate_id','candidate_revision'])||!catalogText(v.search_request_id,128)||!SHA.test(v.search_revision)||!SHA.test(v.candidate_revision)||v.candidate_id!=='registry-'+v.candidate_revision)fail();}
 else fail();return clone(v);
}
function question(v){selection(v);return v.operation==='search'?'Search the public original MCP registry for '+JSON.stringify(v.query)+'. Discovery only; do not connect, install or invoke tools.':'Read the exact retained original registry selection '+v.candidate_id+'. Discovery only; do not connect, install or invoke tools.';}
function snapshot(v){selection(v);return {task_id:'workspace_general',revision:0,title:'Original V8 registry discovery',notes:JSON.stringify(v,Object.keys(v).sort()),provenance:'owner'};}
function isSnapshot(v){try{const q=selection(JSON.parse(v.notes));return exact(v,['task_id','revision','title','notes','provenance'])&&v.task_id==='workspace_general'&&v.revision===0&&v.title==='Original V8 registry discovery'&&v.provenance==='owner'&&q.namespace===NS;}catch(_){return false;}}
function capability(sid){return {namespace:NS,profile:'biggy',session_id:sid,qualified:true,description:'Read public original MCP registry discovery or exact retained selection; never connect, install or invoke tools',operations:['search','detail'],revision_field:'record_revision',provenance_fields:['vendor_sha256','source_observed_at'],max_result_bytes:2097152,execution_supported:false,inventory_scope:'original_v8_registry_bounded_discovery',owner_approval_coverage:'not_an_approval_queue'};}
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
    const m=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,6})?(?:Z|[+-](\d{2}):(\d{2}))$/.exec(value);
    if(!m)return false;
    const [y,mo,d,h,mi,s]=m.slice(1,7).map(Number),leap=y%4===0&&(y%100!==0||y%400===0);
    const days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
    return y>=1&&mo>=1&&mo<=12&&d>=1&&d<=days[mo-1]&&h<=23&&mi<=59&&s<=59
      &&(m[7]===undefined||Number(m[7])*60+Number(m[8])<1440);
  };

async function validatePacket(p,request,caps,raw,rowsRaw,packetHash){
 const need=ok=>{if(!ok)fail();},vendor='d1a904cb6907caba817b1e4ea7e4e1567744a02d56a8b3a0808a331fc33eb8f6';
 need(exact(p,['schema','namespace','profile','session_id','request_id','operation_id','operation','selector_hash','source_observed_at','source_revision','complete','rows','gaps','vendor_sha256','inventory_scope','execution_supported','owner_approval_coverage']));
 const q=selection(Object.fromEntries(Object.entries(request).filter(([k])=>!['profile','session_id','request_id','operation_id'].includes(k))));
 need(catalogSame(caps,[capability(request.session_id)])&&p.schema==='core.original-armory-registry.v1'&&p.vendor_sha256===vendor&&p.inventory_scope==='original_v8_registry_bounded_discovery');
 for(const k of ['namespace','profile','session_id','request_id','operation_id','operation'])need(p[k]===request[k]);
 need(p.selector_hash===await catalogHash(q)&&raw===catalogCanonical(p)&&rowsRaw===catalogCanonical(p.rows)&&new TextEncoder().encode(raw).length<=2097152&&SHA.test(packetHash)&&await catalogHashText(raw)===packetHash&&await catalogHashText(rowsRaw)===p.source_revision);
 need(catalogClock(p.source_observed_at)&&p.execution_supported===false&&p.owner_approval_coverage==='not_an_approval_queue'&&typeof p.complete==='boolean'&&Array.isArray(p.rows)&&p.rows.length<=(q.operation==='search'?8:1)&&Array.isArray(p.gaps));
 const allowed=q.operation==='search'?['registry_query_failed','registry_response_invalid','registry_response_limit']:['registry_retained_result_unavailable'];
 need(catalogSame(p.gaps,[...new Set(p.gaps)].sort())&&p.gaps.every(g=>allowed.includes(g))&&p.complete===(p.gaps.length===0)&&(!p.gaps.length||p.rows.length===0));
 const seen=new Set();for(const row of p.rows){const c=row.candidate;need(exact(row,['id','record_revision','candidate','vendor_sha256'])&&row.vendor_sha256===vendor&&exact(c,['name','full_name','description','url','package','runner'])&&catalogText(c.name,256)&&catalogText(c.full_name,512));
 for(const [k,max] of [['description',220],['url',2048],['package',256],['runner',3]])need(typeof c[k]==='string'&&[...c[k]].length<=max&&!/[\x00-\x1f]/.test(c[k]));
 need(c.url||c.package);if(c.url){const u=new URL(c.url);need(u.protocol==='https:'&&u.hostname&&!u.username&&!u.password&&!u.hash);}
 need(c.package?['npx','uvx'].includes(c.runner):c.runner==='');need(row.record_revision===await catalogHash(c)&&row.id==='registry-'+row.record_revision&&!seen.has(row.id));seen.add(row.id);
 if(q.operation==='detail')need(row.id===q.candidate_id&&row.record_revision===q.candidate_revision);}
 if(q.operation==='detail'&&p.complete)need(p.rows.length===1);return p;
}
  async function validateRetainedFinal(record,receipt) {
    try {
      const need=ok=>{if(!ok)fail();}, snapshot=record?.snapshot;
      need(isSnapshot(snapshot)&&UUID.test(record.request_id)&&typeof record.session_id==='string'&&record.session_id.length>0&&record.session_id.length<=128
        &&record.question===question(selection(JSON.parse(snapshot.notes))));
      const selected=selection(JSON.parse(snapshot.notes));
      const scopeHash=await catalogHashText('biggy:'+record.session_id),snapshotHash=await catalogHash(snapshot);
      if(record.snapshot_hash!==undefined)need(record.snapshot_hash===snapshotHash);
      const context={schema:'biggy.module_context.v1',module:'workspace',source:'workspace',request_id:record.request_id,session_id:record.session_id,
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
        &&f.answer_scope==='qualified_original_armory_registry_discovery_only'&&[d,e,f].every(r=>r.operation_id===a.operation_id&&r.admission_execution_id===a.core_execution_id&&r.coreControlReturn===true)
        &&new Set(chain.map(r=>r.core_execution_id)).size===4&&e.source_disposition_execution_id===d.core_execution_id
        &&f.source_disposition_execution_id===d.core_execution_id&&f.source_result_execution_id===e.core_execution_id);
      need(Array.isArray(caps)&&caps.length===1&&catalogSame(caps[0],capability(record.session_id)));
      const capsHash=await catalogHash(caps);need(a.source_capabilities_hash===capsHash&&[d,e,f].every(r=>r.source_capabilities_hash===capsHash&&catalogSame(r.source_capabilities,caps)));
      const expectedRequest={request_id:record.request_id,operation_id:receipt.operation_id,profile:'biggy',session_id:record.session_id,...selected};
      need(catalogSame(d.source_request,expectedRequest));
      const plan=d.full_native_plan,native=d.native_output,nativeReceipt=native?.native_output_receipt;
      need(catalogSame(plan?.record_read,selected)&&catalogSame(plan.allowed_read_tools,['records_read'])&&plan.document_read==null
        &&plan.owner_request_verbatim===record.question&&plan.handoff_request_id===record.request_id&&catalogSame(plan.module_context,context)
        &&exact(native,['decision_kind','gpt_planning','module_context','native_output_receipt'])&&native.decision_kind==='governed_read'
        &&catalogSame(native.gpt_planning,plan)&&catalogSame(native.module_context,context));
      const nativeKeys=['request_id','session_id','conversation_scope_hash','input_hash','inference_tier','native_receiver','native_response_id','native_turn_id','reasoning_authority'];
      need(exact(nativeReceipt,nativeKeys)&&nativeReceipt.request_id===record.request_id&&nativeReceipt.session_id===record.session_id&&nativeReceipt.conversation_scope_hash===scopeHash
        &&nativeReceipt.input_hash===a.input_hash&&nativeReceipt.inference_tier==='ordinary'&&nativeReceipt.reasoning_authority==='native_frontier_gpt'
        &&['native_receiver','native_response_id','native_turn_id'].every(k=>catalogText(nativeReceipt[k],200)&&nativeReceipt[k]===plan[k])
        &&nativeKeys.every(k=>receipt.native_planning_receipt?.[k]===nativeReceipt[k]));
      const p=await validatePacket(e.source_packet,d.source_request,caps,e.source_packet_canonical_json,e.source_rows_canonical_json,e.source_packet_hash);
      need(catalogSame(receipt.source_packet,p)&&(catalogSame(receipt.evidence,p)||(!p.complete&&receipt.evidence===undefined))&&receipt.source_packet_canonical_json===e.source_packet_canonical_json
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

function createBridge({sessionId,discuss,clock=()=>Date.now()}){
 const sid=sessionId();let disposed=false,busy=null;const searches=new Map(),attempts=new Map();
 const same=()=>!disposed&&sid&&sessionId()===sid;
 function read(q){
  if(!same())return Promise.reject(Error('Registry conversation changed. Nothing was sent.'));
  const key=catalogCanonical(selection(q));
  let promise=attempts.get(key);
  if(!promise){promise=perform(q);attempts.set(key,promise);}
  // Scope must still match at delivery, including an already settled cache.
  return promise.then(value=>{if(!same())throw Error('Registry conversation changed.');return clone(value);});
 }
 async function perform(q){
  if(!same())throw Error('Registry conversation changed. Nothing was sent.');selection(q);
  if(busy)throw Error('Registry read still pending. Nothing was resent.');
  const rid=global.crypto.randomUUID(),record={request_id:rid,session_id:sid,question:question(q),snapshot:snapshot(q)};
  const token={rid};busy=token;
  try{const reply=await discuss(record.question,record.snapshot,rid);if(!same())throw Error('Registry conversation changed.');
   const verified=await validateRetainedFinal(record,reply);if(!same()||!verified)fail();
   if(q.operation==='search'&&verified.source_packet.complete)searches.set(rid,clone(verified));
   return verified;
  }finally{if(busy===token)busy=null;}
 }
 return {search:query=>read({namespace:NS,operation:'search',query,limit:8}),
  async detail(searchId,id){const saved=searches.get(searchId),packet=saved?.source_packet;
   if(!same()||!packet||!packet.complete||clock()-Date.parse(packet.source_observed_at)<0||clock()-Date.parse(packet.source_observed_at)>600000)fail();
   const row=packet.rows.find(r=>r.id===id);if(!row)fail();
   return read({namespace:NS,operation:'detail',search_request_id:searchId,search_revision:packet.source_revision,candidate_id:row.id,candidate_revision:row.record_revision});},
  dispose(){disposed=true;searches.clear();}};
}
global.BiggyOriginalRegistryCore=Object.freeze({selection,question,snapshot,isSnapshot,capability,validatePacket,validateRetainedFinal,createBridge});
})(typeof window==='undefined'?globalThis:window);
