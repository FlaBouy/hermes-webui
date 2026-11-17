/* Original V8 mount adapter and existing Core receipt qualification. No new model/router. */
(function(global){'use strict';
const SHA=/^[a-f0-9]{64}$/,UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const clone=x=>JSON.parse(JSON.stringify(x));
const exact=(x,keys)=>x&&typeof x==='object'&&!Array.isArray(x)&&Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k));
function fail(){throw Error('No matching verified original Armory directory. Nothing was connected or invoked.');}
const SELECTION=Object.freeze({namespace:'original_armory',operation:'directory'});
const QUESTION='Read the original V8 Tool Armory provider directory through Core. Do not connect, probe, install or invoke tools.';
function snapshot(){return {task_id:'workspace_general',revision:0,title:'Original V8 Tool Armory',notes:JSON.stringify(SELECTION),provenance:'owner'};}
function isSnapshot(value){return catalogSame(value,snapshot());}
function capability(sid){return {namespace:'original_armory',profile:'biggy',session_id:sid,qualified:true,
 description:'Read the original V8 provider directory; never connect, probe, install or invoke tools',operations:['directory'],revision_field:'record_revision',
 provenance_fields:['vendor_sha256','source_observed_at'],max_result_bytes:2097152,execution_supported:false,
 inventory_scope:'original_v8_provider_directory',owner_approval_coverage:'not_an_approval_queue'};}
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
 need(exact(p,['schema','namespace','profile','session_id','request_id','operation_id','source_observed_at','source_revision','complete','rows','gaps','vendor_sha256','inventory_scope','execution_supported','owner_approval_coverage']));
 need(p.schema==='core.original-armory-directory.v1'&&p.vendor_sha256===vendor&&p.inventory_scope==='original_v8_provider_directory');
 for(const key of ['namespace','profile','session_id','request_id','operation_id'])need(p[key]===request[key]);
 need(raw===catalogCanonical(p)&&rowsRaw===catalogCanonical(p.rows)&&new TextEncoder().encode(raw).length<=2097152
   &&SHA.test(packetHash)&&await catalogHashText(raw)===packetHash&&await catalogHashText(rowsRaw)===p.source_revision);
 need(catalogClock(p.source_observed_at)&&p.execution_supported===false&&p.owner_approval_coverage==='not_an_approval_queue'
   &&p.complete===false&&catalogSame(p.gaps,['profile_connection_state_unavailable'])&&Array.isArray(p.rows)&&p.rows.length===1);
 const row=p.rows[0],d=row.directory;
 need(exact(row,['id','record_revision','directory','vendor_sha256'])&&row.id==='original-v8-armory'&&row.vendor_sha256===vendor&&row.record_revision===await catalogHash(d));
 need(exact(d,['direct','agent','hidden','connected','connection_state_qualified','google_presence_qualified'])&&d.direct.length===25
  &&catalogSame(d.agent,[])&&d.hidden===0&&d.connected===0&&d.connection_state_qualified===false&&typeof d.google_presence_qualified==='boolean');
 const stable=[];
 for(const t of d.direct){need(exact(t,['id','name','slug','auth','blurb','hint','status','host','enabled','custom'])&&t.status==='unknown'&&t.enabled===false&&t.custom===false
  &&typeof t.host==='string'&&t.host.length<=512&&!/[\x00-\x20\x7f/@?#]/.test(t.host));stable.push(Object.fromEntries(Object.entries(t).filter(([k])=>!['host','status','enabled'].includes(k))));}
 need(await catalogHash(stable)==='3047ac1827405ab94a6f357d578b3459775a572d6efdd6af2a0929c834944695');return p;
}
  async function validateRetainedFinal(record,receipt) {
    try {
      const need=ok=>{if(!ok)fail();}, snapshot=record?.snapshot;
      need(isSnapshot(snapshot)&&UUID.test(record.request_id)&&typeof record.session_id==='string'&&record.session_id.length>0&&record.session_id.length<=128
        &&record.question===QUESTION);
      const selection=SELECTION;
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
        &&f.answer_scope==='qualified_original_armory_directory_only'&&[d,e,f].every(r=>r.operation_id===a.operation_id&&r.admission_execution_id===a.core_execution_id&&r.coreControlReturn===true)
        &&new Set(chain.map(r=>r.core_execution_id)).size===4&&e.source_disposition_execution_id===d.core_execution_id
        &&f.source_disposition_execution_id===d.core_execution_id&&f.source_result_execution_id===e.core_execution_id);
      need(Array.isArray(caps)&&caps.length===1&&catalogSame(caps[0],capability(record.session_id)));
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

function createBridge({sessionId,discuss,mountRoot,present,registry}){
 const sid=sessionId();let disposed=false,inflight=null,settled=null;
 async function directory(){
  if(disposed||!sid||sessionId()!==sid)throw Error('Original Armory conversation changed.');
  if(settled)return clone(settled);
  if(inflight)return inflight;
  const rid=crypto.randomUUID(),record={session_id:sid,request_id:rid,question:QUESTION,snapshot:snapshot()};
  inflight=(async()=>{const receipt=await discuss(QUESTION,record.snapshot,rid);
   if(disposed||sessionId()!==sid)throw Error('Original Armory conversation changed. Nothing was replayed.');
   const verified=await validateRetainedFinal(record,receipt);if(!verified)fail();
   settled=verified.source_packet.rows[0].directory;return clone(settled);})();
  // A rejected/uncertain promise is retained too: never start another read on refresh.
  return inflight;
 }
 return {mountRoot,get session(){return sid;},get(path){if(path!=='/api/tools')return Promise.reject(Error('Unregistered original Armory read.'));return directory();},
  post(){return Promise.reject(Error('This original action has no registered Core execution grant. Nothing was connected, installed or invoked.'));},
  registrySearch:query=>registry.search(query),registryDetail:(rid,id)=>registry.detail(rid,id),
  actionAvailable(name){return name==='registry_search'&&!!registry;},say:text=>present(String(text)),status:text=>present(String(text)),dispose(){disposed=true;registry?.dispose();}};
}
global.BiggyOriginalArmoryCore=Object.freeze({selection:SELECTION,question:QUESTION,snapshot,isSnapshot,validateRetainedFinal,validatePacket,createBridge});
})(typeof window==='undefined'?globalThis:window);
