import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const storage=new Map([['opencode-start:biggy:gui',JSON.stringify({session_id:'gui',request_id:'same'})]]);
const label={textContent:''},buttons=[{},{}],bar={hidden:true,querySelector:()=>label,querySelectorAll:()=>buttons};
let refresh,response={held:true,session_id:'gui',request_id:'same',state:'prepared',requested_state:'prepared'};
const requests=[];
const ctx={S:{activeProfile:'biggy',session:{agent_runtime:'opencode',session_id:'gui',profile:'biggy'}},_sendInProgress:true,_sendInProgressSid:'gui',_openCodeStartAttempt:{session_id:'gui',request_id:'same',profile:'biggy'},LIVE_STREAMS:{},document:{getElementById:id=>id==='opencodeStartRecovery'?bar:null},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},window:{addEventListener(){}},setInterval:fn=>refresh=fn,setTimeout(){},api:async(q,opts)=>{requests.push([q,opts]);if(response instanceof Error)throw response;return response;}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);
await refresh();assert.equal(bar.hidden,true,'exact actively awaited prepared request is submission, not recovery');
for(const state of ['starting_guarded','started']){response={...response,state,native_request_id:'same',native_phase:'starting'};await refresh();assert.equal(bar.hidden,true,state);}
const good={...response};
for(const changes of [{request_id:'foreign'},{native_request_id:'foreign'},{native_phase:'unresolved'},{state:'unrecognized'},{native_phase:'failed'}]){response={...good,...changes};await refresh();assert.equal(bar.hidden,false,JSON.stringify(changes));}
response=good;
for(const [field,bad] of [['_sendInProgress',false],['_sendInProgressSid','other'],['_openCodeStartAttempt',null],['_openCodeStartAttempt',{session_id:'other',request_id:'same',profile:'biggy'}],['_openCodeStartAttempt',{session_id:'gui',request_id:'other',profile:'biggy'}],['_openCodeStartAttempt',{session_id:'gui',request_id:'same',profile:'other'}]]){const prior=ctx[field];ctx[field]=bad;await refresh();assert.equal(bar.hidden,false,field);ctx[field]=prior;}
response=new Error('lost status');await refresh();assert.equal(bar.hidden,false);assert.match(label.textContent,/status unavailable/);assert.equal(buttons[1].disabled,true);
response=good;ctx._openCodeStartAttempt=null;ctx._sendInProgress=false;await refresh();assert.equal(bar.hidden,false,'reloaded/disconnected retained request remains warned');
assert.ok(storage.has('opencode-start:biggy:gui'),'admission identity preserved');
assert.ok(requests.every(([q,o])=>q.startsWith('/api/opencode/start-reservation?')&&!o.method),'classification only reads; no cancel/reconcile/replay');
console.log('PASS exact active submission hides premature warning; every foreign/lost/unresolved/failed/ended case retains warning and admission hold.');
