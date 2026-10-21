/* Existing Workspace UI -> same canonical task/project mutation receipts. No retry POST. */
(() => {
 'use strict';
 function canonical(v){if(Array.isArray(v))return '['+v.map(canonical).join(',')+']';if(v!==null&&typeof v==='object')return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}';return JSON.stringify(v);}
 async function digest(v){const b=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(canonical(v)));return [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');}
 function create({raw,url,storage=sessionStorage,notify=()=>{}}){
  let binding=null,prime=null,mutating=false;
  const key=()=> 'biggy-workspace-pending:'+location.origin+':'+url('/')+':'+binding;
  async function json(path,options={}){const r=await fetch(url(path),{credentials:'same-origin',...options,headers:{'Content-Type':'application/json',...(options.headers||{})}});const value=await r.json();return {ok:r.ok,value};}
  async function observe(){
   if(binding)return binding;
   if(!prime)prime=raw('/api/v1/shared/identity').then(v=>{if(!/^workspace:[a-f0-9]{32}$/.test(v.binding))throw Error('Workspace authority identity is unavailable');binding=v.binding;return binding;}).finally(()=>{prime=null;});
   return prime;
  }
  function qualified(value,pending){return value&&value.operation_id===pending.envelope.operation_id&&value.payload_hash===pending.payload_hash&&value.binding===binding&&(value.state!=='committed'||value.ref?.namespace===pending.envelope.namespace);}
  async function reconcile(pending){
   const q=new URLSearchParams({namespace:pending.envelope.namespace,payload_hash:pending.payload_hash,authority_binding:pending.envelope.authority_binding});
   const response=await json('/api/v1/shared/receipt/'+pending.envelope.operation_id+'?'+q);
   if(response.ok&&response.value.state==='committed'&&qualified(response.value,pending)){storage.removeItem(key());return response.value;}
   const error=Error('Previous Workspace save remains unconfirmed. Its original operation is retained; no task was resent.');error.uncertain=true;throw error;
  }
  function legacyResult(receipt,command){const result={[receipt.ref.namespace==='workspace_task'?'task':'project']:receipt.record};if(command)result.command=command;return result;}
  function classify(path,options={}){
   const method=(options.method||'GET').toUpperCase(),match=/^\/api\/v1\/(tasks|projects)(?:\/([A-Za-z0-9_-]+))?$/.exec(path);
   if(match&&['POST','PATCH'].includes(method))return {match,body:JSON.parse(options.body||'{}'),update:method==='PATCH'};
   if(path!=='/api/v1/commands'||method!=='POST')return null;
   const body=JSON.parse(options.body||'{}'),p=body.params||{},name=body.command;
   const commands={complete_task:()=>({status:'done'}),reopen_task:()=>({status:'open'}),schedule_task:()=>pick(['scheduled_start','scheduled_end','all_day','due_on']),unschedule_task:()=>({scheduled_start:null,scheduled_end:null,all_day:false}),move_task:()=>pick(['scheduled_start','scheduled_end','all_day']),resize_task:()=>pick(['scheduled_end','scheduled_start']),set_priority:()=>pick(['priority']),assign_project:()=>pick(['project_id']),update_task:()=>pick(['title','status','priority','due_on','notes','project_id','scheduled_start','scheduled_end','all_day'])};
   function pick(keys){return Object.fromEntries(keys.filter(k=>Object.prototype.hasOwnProperty.call(p,k)).map(k=>[k,p[k]]));}
   if(!Object.prototype.hasOwnProperty.call(commands,name))return null;
   if(typeof p.task_id!=='string'||!/^[-A-Za-z0-9_]+$/.test(p.task_id))throw Error('Original task identity required');
   return {match:[null,'tasks',p.task_id],body:{...commands[name](),revision:p.revision},update:true,command:name};
  }
  async function perform(path,options={},mutation=null){
   const method=(options.method||'GET').toUpperCase();
   if(!mutation){
    const result=await raw(path,options);
    if(method==='GET'&&/^\/api\/v1\/(?:planner|today|tasks|projects)(?:[/?]|$)/.test(path))await observe().catch(()=>{});
    return result;
   }
   if(!binding)throw Error('Workspace authority has not been observed. Refresh Workspace before saving.');
   const old=storage.getItem(key());
   if(old){const receipt=await reconcile(JSON.parse(old));notify('Previous save confirmed. Review the current form before submitting another change.');throw Error('Previous save was confirmed; this new submission was not sent. Refresh to view its saved record.');}
   const {body,update,match,command}=mutation;
   if(update&&(!match[2]||!Number.isSafeInteger(body.revision)||body.revision<1))throw Error('Original observed task/project revision required');
   if(!update&&match[2])throw Error('Invalid task/project create path');
   const values={...body};delete values.revision;
   const envelope={operation_id:crypto.randomUUID(),authority_binding:binding,namespace:match[1]==='tasks'?'workspace_task':'workspace_project',action:update?'update':'create',target_id:update?match[2]:null,expected_revision:update?body.revision:null,values};
   const pending={envelope,payload_hash:await digest(envelope)};storage.setItem(key(),JSON.stringify(pending));
   try{
    const response=await json('/api/v1/shared/action',{method:'POST',body:JSON.stringify(envelope)}),value=response.value;
    if(!qualified(value,pending))throw Error('Workspace save response identity is unconfirmed');
    if(value.state==='rejected'&&value.qualification==='authoritative_no_effect_refusal'){storage.removeItem(key());const error=Error(value.error||'Workspace rejected the stale change');error.noEffect=true;throw error;}
    if(!response.ok||value.state!=='committed')throw Error('Workspace save outcome is unconfirmed');
    storage.removeItem(key());return legacyResult(value,command);
   }catch(error){
    if(error.noEffect)throw error;
    try{return legacyResult(await reconcile(pending),command);}
    catch(uncertain){notify(uncertain.message);throw uncertain;}
   }
  }
  async function request(path,options={}){
   const mutation=classify(path,options);
   if(!mutation)return perform(path,options);
   if(mutating)throw Error('Workspace save is already in progress; no duplicate submission was sent.');
   mutating=true;try{return await perform(path,options,mutation);}finally{mutating=false;}
  }
  return {request,observe};
 }
 window.BiggySharedTaskClient={create};
})();
