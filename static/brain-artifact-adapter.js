'use strict';
// Separate artifact admission. Existing brain.activity.v2 / Decisions adapter is unchanged.
const ArtifactVisualOwner=new WeakMap();
const ArtifactTasks=Object.freeze(['BIGGY-TRAINING-TRANSPORT-20261115-SOL-03','BIGGY-BRAIN-AUTHORITY-20261115-SOL-04']);
const ArtifactEvidencePins={"BIGGY-TRAINING-TRANSPORT-20261115-SOL-03":{"spec_sha256":"2e1c50ee1144ecc217c11b2782d83c4492c1e57ba684734badd92249a84b1ec1","assignment_sha256":"58b610e45be80ac60bdc141dba294ca1fd35f220ed28b933b7406e74e88684f9","host_work_binding":"5da3d4ca-e18a-486a-9545-e3b2d3f6125d","result_message_id":"msg_0fa0368f730d6665016af99f1508b087d289b2eb94c5b8c7ee","native_turn_id":"01a1df0a-6fb6-71d0-b25f-95ea16ec8d2d","destination_message_id":"artifact:6b6219ddece6a174b644ab89e6c4df25cda54381e7bfadbeeaef8aa309b30135","result_sha256":"9f68ea886ab2f0e4ab549332694542e7b53d231fc9422efc943e2f6c098a70d7","report_sha256":"a1af9015505cee4c639d37dbf0b4e86e9cc11bbdc1966bc64f2da9ffe2110874","manifest_sha256":"1b07fed7eb212ea1ce85d68c7c7eb56ca91a168017774ddbc725e3684af8311a","source_docs":{"Paperclip/Biggy-Coordinator-2026-11-09/BIGGY-TRAINING-TRANSPORT-20261115-SOL-03.md":"ec88eb54eb4a78280da9e5d3e9cc10ab3161c7d173b2350743554c8cd2a51435","Paperclip/Biggy-Coordinator-2026-11-09/WORKER-COORDINATION-POLICY.md":"0645d6bced673bcaa66281783cda2d104b97c61aafd199f1f3bda175cd4a268b"}},"BIGGY-BRAIN-AUTHORITY-20261115-SOL-04":{"spec_sha256":"3a5ae08cee47e262ba078570de8a73d5aeb0ea5533eef93e2e80605171a02c6c","assignment_sha256":"aec80bf565cfacc7c85a1d1f97df6dddec585ba75daa5bfd0638398c5821c717","host_work_binding":"2f7970ea-ef77-4d7c-95bd-844704acb6f5","result_message_id":"msg_018e75fc7a7310bf016af9a070e17887d29cf0cfc652888592","native_turn_id":"01a1df0a-91e0-7530-bbc1-c231be956338","destination_message_id":"artifact:310610928a7118747b2cc1771f341c50ff217451f61c88588d8672a1eb48f631","result_sha256":"2b597d11ad129d5dd44079d6a4ed06feb905af3bf4e5f514ed309a62599594d6","report_sha256":"37e65e8ad6d414c6c0fe9b250f9ab18aeea022744f534fc0e95448964e0dfbd8","manifest_sha256":"6b11aed239254652a465cf20318a6394609980c91c2511f729a80364baae727f","source_docs":{"Paperclip/Biggy-Coordinator-2026-11-09/BIGGY-BRAIN-AUTHORITY-20261115-SOL-04.md":"611ffe88e3f04ada1b425cc68f9280ed8fd5f458ec3c693b7be5b26dd3c56e52","Paperclip/Biggy-Coordinator-2026-11-09/WORKER-COORDINATION-POLICY.md":"0645d6bced673bcaa66281783cda2d104b97c61aafd199f1f3bda175cd4a268b"}}};
const artifactCanonical=v=>JSON.stringify(v,(_k,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.entries(x).sort(([a],[b])=>a.localeCompare(b))):x);
const artifactFrozen=value=>{const v=JSON.parse(JSON.stringify(value));const f=x=>{if(x&&typeof x==='object'){Object.values(x).forEach(f);Object.freeze(x);}return x;};return f(v);};
class BrainArtifactClient {
 #facade;#serial=0;#dead=false;#seen=new Set();#receipt=null;#visible=true;#controllers=new Set();#expiryTimer=null;#expires=0;#onVisibility;#onPagehide;
 constructor(facade){
  this.#facade=facade;
  if(!facade.pathways().some(n=>n.id==='tasks'&&n.label==='Tasks'&&n.tier===1&&n.category===true&&n.parent==='planner'))throw Error('artifact mapping catalog mismatch');
  this.#onVisibility=()=>{if(document.hidden)this.lifecycle('hide');};this.#onPagehide=()=>this.lifecycle('teardown');document.addEventListener('visibilitychange',this.#onVisibility);window.addEventListener('pagehide',this.#onPagehide);
 }
 get evidence(){if(this.#expires&&Date.now()>=this.#expires)this.clear();return this.#receipt;}
 clear(){this.#serial++;clearTimeout(this.#expiryTimer);this.#expiryTimer=null;this.#expires=0;for(const c of this.#controllers)c.abort();this.#receipt=null;if(ArtifactVisualOwner.get(this.#facade)===this){ArtifactVisualOwner.delete(this.#facade);this.#facade.deactivate();}}
 lifecycle(state){this.clear();if(state==='teardown'){this.#dead=true;document.removeEventListener('visibilitychange',this.#onVisibility);window.removeEventListener('pagehide',this.#onPagehide);}this.#visible=state==='restore';}
 #validate(r){
  const falseFields=['skill_qualification','lesson_delivered','action_success','owner_approval','publish'];
  if(!r||r.schema!=='biggy.brain.artifact-receipt.v1'||r.kind!=='artifact_verification'||falseFields.some(k=>r[k]!==false)||r.renderer_admissible!==true||JSON.stringify(r.node_ids)!=='["tasks"]'||r.mapping!=='tasks_artifact_evidence_v1'||!Number.isFinite(r.issued_at)||r.max_age_seconds!==30||Date.now()/1000-r.issued_at<0||Date.now()/1000-r.issued_at>30)throw Error('artifact receipt refused');
  if(!/^[a-f0-9]{64}$/.test(r.principal_ref)||!/^([a-f0-9]{32})$/.test(r.grant_ref)||!Number.isSafeInteger(r.grant_generation)||r.grant_generation<1||!Array.isArray(r.events)||r.events.length!==2)throw Error('artifact grant refused');
  const seen=new Set();
  for(const e of r.events){
   if(!ArtifactTasks.includes(e.task_id)||seen.has(e.task_id)||e.artifact_verified!==true||e.execution_outcome!=='staged_partial'||e.source_state!=='VERIFIED'||e.owner_disposition!=='not_projected'||e.pending_decisions!=='not_projected'||!Number.isFinite(e.observed_at)||Date.now()/1000-e.observed_at<0||Date.now()/1000-e.observed_at>30||!/^[a-f0-9]{64}$/.test(e.artifact_id))throw Error('artifact source refused');seen.add(e.task_id);
   if(artifactCanonical(e.evidence)!==artifactCanonical(ArtifactEvidencePins[e.task_id]))throw Error('artifact evidence pin mismatch');
   for(const k of ['spec_sha256','assignment_sha256','result_sha256','report_sha256','manifest_sha256'])if(!/^[a-f0-9]{64}$/.test(e.evidence?.[k]))throw Error('artifact evidence refused');
  }
  return r;
 }
 async #get(serial,deadline){
  const controller=new AbortController();this.#controllers.add(controller);const timeout=setTimeout(()=>controller.abort(),Math.max(1,Math.min(5000,deadline-performance.now())));let reader=null;
  try{
   if(this.#dead||serial!==this.#serial||performance.now()>=deadline)throw Error('artifact fetch expired');
   const response=await fetch('/temporal/brain-artifacts',{credentials:'same-origin',cache:'no-store',redirect:'error',signal:controller.signal});
   if(!response.ok||response.redirected)throw Error('artifact source unavailable');
   const length=response.headers.get('Content-Length');if(length!==null&&(!/^\d+$/.test(length)||Number(length)>16384))throw Error('artifact receipt bound');
   if(!response.body)throw Error('artifact response stream unavailable');reader=response.body.getReader();let total=0;const chunks=[];
   while(true){
    if(this.#dead||serial!==this.#serial||performance.now()>=deadline)throw Error('artifact fetch expired');
    const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>16384)throw Error('artifact receipt bound');chunks.push(value);
   }
   if(this.#dead||serial!==this.#serial||performance.now()>=deadline)throw Error('artifact fetch expired');
   const raw=new Uint8Array(total);let offset=0;for(const chunk of chunks){raw.set(chunk,offset);offset+=chunk.byteLength;}
   return this.#validate(JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw)));
  }finally{clearTimeout(timeout);controller.abort();if(reader)try{await reader.cancel();}catch{}this.#controllers.delete(controller);}
 }

 #binding(r){return JSON.stringify([r.principal_ref,r.grant_ref,r.grant_generation,r.events.map(e=>[e.task_id,e.artifact_id,e.evidence])]);}
 async query(){
  if(this.#dead)return false;this.clear();const serial=this.#serial,deadline=performance.now()+8000;
  try{
   const first=await this.#get(serial,deadline);const current=await this.#get(serial,deadline);
   if(this.#binding(first)!==this.#binding(current))throw Error('artifact source changed');
   if(serial!==this.#serial||this.#dead)return false;
   this.#expires=Math.min(first.issued_at+first.max_age_seconds,current.issued_at+current.max_age_seconds)*1000;if(Date.now()>=this.#expires)throw Error('artifact receipt expired');this.#expiryTimer=setTimeout(()=>{if(serial===this.#serial)this.clear();},Math.max(1,this.#expires-Date.now()));
   this.#receipt=artifactFrozen(current);const key=current.events.map(e=>e.artifact_id).join(':');
   // Only the finite authenticated service mapping admits actual source evidence.
   if(!this.#visible)return false;
   const labels=current.events.map(e=>`${e.task_id.endsWith('SOL-03')?'Training transport':'Brain authority'}: ${e.source_state}, ${e.execution_outcome}; report ${e.evidence.report_sha256.slice(0,12)}`);
   const activated=this.#facade.activate('tasks',{title:'Task artifact evidence',note:'Real verified task records · not learning or action success',text:labels.join(' | ')+'. No owner approval.',sticky:true});if(activated)ArtifactVisualOwner.set(this.#facade,this);return activated;

  }catch(error){if(serial===this.#serial)this.clear();throw error;}
 }
 async validateCurrent(){
  if(this.#dead||!this.#receipt)return false;const serial=this.#serial;
  try{if(Date.now()>=this.#expires)throw Error('artifact receipt expired');const r=await this.#get(serial,performance.now()+5000);if(this.#binding(r)!==this.#binding(this.#receipt))throw Error('artifact changed');return serial===this.#serial&&!this.#dead;}
  catch{if(serial===this.#serial)this.clear();return false;}
 }
}

window.BiggyBrainArtifacts=Object.freeze({create:facade=>new BrainArtifactClient(facade)});
