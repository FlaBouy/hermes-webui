/* Actual REA worker job controls. Browser selects IDs; server owns paths and grants. */
(function(global){'use strict';
function parentScope(sessionId){
 try {return {session_id:sessionId(),profile:typeof S==='undefined'?null:S.session?.profile,
  active_profile:typeof S==='undefined'?null:(S.activeProfile||S.session?.profile),
  loading_session_id:typeof _loadingSessionId==='undefined'?null:_loadingSessionId};}
 catch(_){return null;}
}
function scopeMatches(sid,scope){return !!scope&&scope.session_id===sid&&scope.profile==='biggy'&&scope.active_profile==='biggy'
 &&(!scope.loading_session_id||scope.loading_session_id===sid);}
function mount(root,{sessionId,api,subscribeSessionChange,scope}) {
 let disposed=false,generation=0,timer=null,requestId=null,busy=false;
 const sid=sessionId();if(!sid)throw Error('Choose an existing Biggy conversation.');
 const same=()=>!disposed&&sessionId()===sid&&scopeMatches(sid,typeof scope==='function'?scope():parentScope(sessionId));
 const make=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
 const status=make('p','Choose an approved target. Start sends one explicit owner action to Core.'),select=make('select'),start=make('button','START ANALYSIS'),stop=make('button','STOP OWNED ANALYSIS'),refresh=make('button','CHECK OWNED JOB'),next=make('button','NEXT RECORDS'),out=make('pre');
 status.setAttribute('role','status');status.setAttribute('aria-live','polite');select.setAttribute('aria-label','Approved analysis target');
 [start,stop,refresh,next].forEach(b=>b.type='button');stop.disabled=true;next.disabled=true;start.disabled=true;
 out.style.cssText='white-space:pre-wrap;max-height:55vh;overflow:auto';root.append(select,start,stop,refresh,status,out,next);
 const key='biggy-rea-owned-job:'+sid;
 try{requestId=localStorage.getItem(key)||null;}catch(_){}
 function paint(v){
  if(!same()||v?.schema!=='biggy.rea.job-status.v1'||v.session_id!==sid||v.request_id!==requestId)throw Error('No matching owned job status.');
  status.textContent=`${v.job_state}: ${v.phase}; ${v.files_done}/${v.total_files} files. ${v.stop_acknowledged?'Stop acknowledged; ':''}${v.process_exited?'owned process exited.':'process exit not confirmed.'}`;
  stop.disabled=busy||v.job_state!=='running';start.disabled=busy||!['completed','cancelled','uncertain'].includes(v.job_state);
  if(v.error_code)status.textContent+=' '+v.error_code+' No automatic restart.';
  return v;
 }
 async function get(path){if(!same())throw Error('Conversation changed. Nothing was requested.');return api('/api/biggy/rea/'+path,{retries:0,timeoutMs:30000,timeoutToast:false});}
 async function getForGeneration(path,gen){try{return await get(path);}catch(e){if(!same()||gen!==generation)return null;throw e;}}
 const query=()=>'?session_id='+encodeURIComponent(sid)+'&request_id='+encodeURIComponent(requestId);
 async function result(offset=0){
  const gen=generation,value=await getForGeneration('result'+query()+'&offset='+offset,gen);
  if(!same()||gen!==generation)return;
  if(value?.schema!=='biggy.rea.result-page.v1'||value.status?.request_id!==requestId)throw Error('No matching result page.');
  paint(value.status);out.textContent=JSON.stringify({artifact_sha256:value.artifact_sha256,coverage:value.coverage,offset:value.offset,records:value.records},null,2);
  next.disabled=value.next_offset===null;next.onclick=()=>result(value.next_offset).catch(fail);
 }
 function fail(error){if(!same())return;status.textContent=String(error?.body?.error||error?.message||'Job state unavailable. Nothing was restarted.');stop.disabled=true;start.disabled=!!requestId||!select.value||busy;}
 async function check(){
  clearTimeout(timer);if(!requestId||!same())return;
  const gen=generation;const value=await getForGeneration('status'+query(),gen);if(!same()||gen!==generation)return;
  paint(value);
  if(value.job_state==='completed')await result();
  else if(['launching','running','stop_requested'].includes(value.job_state))timer=setTimeout(()=>check().catch(fail),1000);
 }
 start.onclick=async()=>{
  if(busy||!same()||!select.value)return;busy=true;start.disabled=true;stop.disabled=true;generation++;const actionGeneration=generation;requestId=crypto.randomUUID();out.textContent='';
  try{localStorage.setItem(key,requestId);}catch(_){}
  status.textContent='Retaining the explicit Start action and checking Core authorization…';
  try{const v=await api('/api/biggy/rea/start',{method:'POST',retries:0,timeoutMs:30000,body:JSON.stringify({session_id:sid,request_id:requestId,target_id:select.value})});if(same()&&actionGeneration===generation)paint(v);}
  catch(e){if(same()&&actionGeneration===generation)fail(e);}finally{busy=false;if(same()&&actionGeneration===generation){check().catch(fail);}}
 };
 stop.onclick=async()=>{
  if(busy||!same()||!requestId)return;const actionGeneration=generation;busy=true;stop.disabled=true;
  try{const v=await api('/api/biggy/rea/stop',{method:'POST',retries:0,body:JSON.stringify({session_id:sid,request_id:crypto.randomUUID(),parent_request_id:requestId})});if(same()&&actionGeneration===generation)paint(v);}
  catch(e){if(same()&&actionGeneration===generation)fail(e);}finally{busy=false;if(same()&&actionGeneration===generation)check().catch(fail);}
 };
 refresh.onclick=()=>{if(!busy)check().catch(fail);};
 const unsubscribe=subscribeSessionChange(()=>{if(!same()){generation++;clearTimeout(timer);start.disabled=stop.disabled=refresh.disabled=next.disabled=true;status.textContent='Conversation changed. The original job was not stopped or restarted.';}});
 const mountGeneration=generation;
 get('targets?session_id='+encodeURIComponent(sid)).then(v=>{
  if(!same()||mountGeneration!==generation||v?.schema!=='biggy.rea.targets.v1'||v.session_id!==sid)return;
  for(const t of v.targets){const o=make('option',t.label);o.value=t.target_id;select.append(o);}start.disabled=!!requestId||!select.value;
  if(requestId)check().catch(fail);
 }).catch(e=>{if(same()&&mountGeneration===generation)fail(e);});
 return {dispose(){disposed=true;generation++;clearTimeout(timer);unsubscribe?.();root.replaceChildren();},check};
}
global.BiggyReaExecution=Object.freeze({mount,scopeMatches});
})(window);
