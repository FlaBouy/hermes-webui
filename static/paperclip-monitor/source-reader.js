import {decodeSnapshot} from './model.js?v=20261030.12';
// Session metadata survives partial source failures. Retention never renews activity.
export function createMonitorReader({fetch,storage,wallNow=Date.now,monotonic=()=>performance.now(),timeoutMs=8000}){
 const key='biggy.worker-monitor.retained.v1';let last=null,pending=null,clock=null;
 const valid=v=>v?.schema==='biggy.worker-project-monitor.v1'&&Array.isArray(v.workers)&&v.workers.length<=2000&&Number.isFinite(v.observed_at_ms);
 try{const value=JSON.parse(storage?.getItem(key)||'null');if(valid(value))last={...value,connection:'offline',warnings:[...(value.warnings||[]),'Retained session metadata; awaiting source.']};}catch{}
 const now=()=>clock?clock.utc+Math.max(0,monotonic()-clock.tick):wallNow();
 const unavailable=()=>last?{...last,connection:'offline',warnings:[...(last.warnings||[]),'Monitor source unavailable; retained metadata.']}:{schema:'biggy.worker-project-monitor.v1',observed_at_ms:now(),connection:'offline',workers:[],warnings:['Monitor source unavailable; no retained metadata.'],sourceUnavailable:true};
 async function read(){if(pending)return pending;pending=(async()=>{
  const controller=new AbortController();let timer;
  try{
   // The deadline releases this reader even if a fetch implementation ignores abort.
   const work=(async()=>{const r=await fetch('/paperclip/api/worker-monitor',{credentials:'same-origin',cache:'no-store',signal:controller.signal});if(!r.ok)throw Error('HTTP '+r.status);return {r,raw:await r.json()};})();
   const {r,raw}=await Promise.race([work,new Promise((_,reject)=>{timer=setTimeout(()=>{controller.abort();reject(Error('Monitor source deadline'));},timeoutMs);})]);
   let next=decodeSnapshot(raw);if(!valid(next))throw Error('Invalid monitor metadata');
   const utc=Date.parse(r.headers?.get('Date')||'');if(Number.isFinite(utc)&&Math.abs(utc-next.observed_at_ms)<120000)clock={utc:utc+1000,tick:monotonic()};
   if(last&&next.observed_at_ms<last.observed_at_ms)return {...last,connection:'offline',warnings:[...(last.warnings||[]),'Older source response retained; awaiting current metadata.']};
   // An envelope can be fresh while its independent native source is absent or older.
   // Preserve exact native bindings as sampled history without renewing execution.
   let nativeRetained=0;
   const previous=new Map((last?.workers||[]).map(row=>[row.id,row]));
   next.workers=next.workers.map(row=>{
    const prior=previous.get(row.id),a=prior?.identity,b=row.identity;
    if(prior?.recordClass!=='native-worker'||!prior.identity_source_verified||!row.identity_source_verified||a?.runtime_id!==b?.runtime_id||a?.host!==b?.host||a?.kind!==b?.kind)return row;
    if(row.recordClass==='native-worker'&&Number.isFinite(row.nativeSampledAt)&&row.nativeSampledAt>=prior.nativeSampledAt&&row.nativeSampledAt<=next.observed_at_ms+1000)return row;
    nativeRetained++;
    return {...row,recordClass:'native-worker',retainedMetadata:true,project:row.project||(!row.projectConflict?prior.project:null),nativeStatus:'unknown',nativeSampledAt:prior.nativeSampledAt,nativeTurn:prior.nativeTurn,sharedWorkerCards:prior.sharedWorkerCards,nativeThreadTitle:prior.nativeThreadTitle,nativeProjectLinked:prior.nativeProjectLinked,assignmentReport:row.assignmentReport||{lifecycle:row.task?.lifecycle,basis:row.task?.lifecycle_basis||'Source task tracking'},timing:prior.timing,runtime:null,source_refs:[...new Set([...(row.source_refs||[]),...(prior.source_refs||[])])],observed_at_ms:prior.observed_at_ms,task:{...row.task,lifecycle:'unknown',lifecycle_basis:'Retained native sample; current worker activity unknown'},blocker:'Native source missing or older; retained native metadata, current activity unknown.'};
   });
   if(nativeRetained)next={...next,connection:'degraded',coverage:{...next.coverage,projects_reported:next.workers.filter(r=>r.project&&!r.projectConflict).length,projects_unassigned:next.workers.filter(r=>!r.project&&!r.projectConflict).length},nativeSource:{...next.nativeSource,incomplete:true,retained_bindings:nativeRetained},warnings:[...next.warnings,'Native metadata missing or older for '+nativeRetained+' known bindings; current activity unknown.']};
   const complete=raw.tracking?.available===true&&raw.lifecycle?.available===true&&raw.monitor_inventory?.qualified===true&&!next.coverage?.truncated&&!next.nativeSource?.incomplete;
   if(!complete){
    const seen=new Set(next.workers.map(row=>row.id));
    const retained=(last?.workers||[]).filter(row=>!seen.has(row.id)).map(row=>({...row,retainedMetadata:true,runtime:null,nativeStatus:'unknown',assignmentReport:row.assignmentReport||{lifecycle:row.task?.lifecycle,basis:'Retained source metadata'},task:{...row.task,lifecycle:'unknown'},blocker:'Source unavailable or incomplete; retained metadata, current activity unknown.'}));
    const coordination=new Map((last?.coordinationRecords||[]).map(row=>[row.id,{...row,phase:'unknown',display:'unknown'}]));for(const row of next.coordinationRecords||[])coordination.set(row.id,row);
    next={...next,connection:'degraded',workers:[...next.workers,...retained].slice(0,2000),coordinationRecords:[...coordination.values()],coverage:{...next.coverage,retained:retained.length,truncated:!!next.coverage?.truncated||next.workers.length+retained.length>2000},warnings:[...next.warnings,'One or more metadata sources are incomplete; absent records retained with unknown activity.']};
   }
   last=next;try{const encoded=JSON.stringify(last);if(encoded.length<=512000)storage?.setItem(key,encoded);}catch{}return last;
  }catch{return unavailable();}finally{clearTimeout(timer);}
 })();try{return await pending;}finally{pending=null;}}
 return {read,now};
}
