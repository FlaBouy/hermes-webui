import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const storage=new Map([['opencode-start:biggy:gui',JSON.stringify({session_id:'gui',request_id:'original'})]]);
const buttons=[{},{}];const label={textContent:''};const bar={hidden:true,querySelector:()=>label,querySelectorAll:()=>buttons};
let refresh;let response={held:true,session_id:'gui',request_id:'original',state:'accepted',requested_state:'accepted',native_request_id:'original',native_phase:'submitted',native_stream_id:'stream'};const requests=[];
const ctx={S:{activeProfile:'biggy',session:{agent_runtime:'opencode',session_id:'gui',profile:'biggy'}},LIVE_STREAMS:{gui:{streamId:'stream',source:{readyState:1}}},document:{getElementById:id=>id==='opencodeStartRecovery'?bar:null},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},window:{addEventListener:()=>{}},setInterval:fn=>{refresh=fn},setTimeout:()=>{},api:async(q,opts)=>{requests.push([q,opts]);if(response instanceof Error)throw response;return response},showToast:()=>{}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);
await refresh();assert.equal(bar.hidden,true,'normal same-request live tool work has no recovery warning');assert.ok(storage.has('opencode-start:biggy:gui'),'reservation marker retained');
for(const change of [{native_phase:'unresolved'},{native_request_id:'different'},{native_stream_id:'different'},{native_phase:undefined},{state:'prepared',native_phase:undefined}]){
 const original=response;response={...response,...change};await refresh();assert.equal(bar.hidden,false,JSON.stringify(change));response=original;
}
ctx.LIVE_STREAMS.gui.source.readyState=0;await refresh();assert.equal(bar.hidden,false,'connecting/lost stream remains uncertain');ctx.LIVE_STREAMS.gui.source.readyState=1;
response=new Error('status unavailable');await refresh();assert.equal(bar.hidden,false);assert.match(label.textContent,/status unavailable/);assert.equal(buttons[1].disabled,true);
response=Object.assign(new Error('Session not found'),{status:404});await refresh();
assert.match(label.textContent,/session is missing/);assert.match(label.textContent,/Retained request original/);assert.equal(buttons[1].disabled,true);
assert.ok(storage.has('opencode-start:biggy:gui'),'missing session does not retire retained request');
storage.set('draft-sentinel','owner graphic');storage.delete('opencode-start:biggy:gui');await refresh();
assert.match(label.textContent,/Retained request original/,'deleting a local marker does not erase observed uncertainty');
response={held:false};await refresh();response=Object.assign(new Error('Session not found'),{status:404});await refresh();
assert.match(label.textContent,/session is missing/);assert.doesNotMatch(label.textContent,/unresolved|status unavailable|Retained request/);
assert.equal(storage.get('draft-sentinel'),'owner graphic');
storage.set('opencode-start:biggy:gui',JSON.stringify({session_id:'gui',request_id:'original'}));
response=Object.assign(new Error('journal failure'),{status:503});await refresh();assert.match(label.textContent,/status unavailable/);
response={held:false,requested_state:'settled'};await refresh();assert.equal(bar.hidden,true);assert.ok(!storage.has('opencode-start:biggy:gui'),'only terminal settlement retires exact marker');
assert.ok(requests.every(([q,o])=>q.startsWith('/api/opencode/start-reservation?')&&!o.method),'only status reads; no replay/cancel/reconcile action');
console.log('PASS: exact connected active request omits premature warning; lost/mismatched/unresolved/failed status remains warned; no hold released; exact terminal marker cleanup only; no writes/replays/cancellation.');

response=new Error('network');await refresh();assert.match(label.textContent,/status check unavailable/);assert.doesNotMatch(label.textContent,/Do not resend/);
response={held:true,request_id:'native-only',state:'accepted'};await refresh();response=new Error('network');await refresh();assert.match(label.textContent,/native-only/);assert.match(label.textContent,/Do not resend/);
ctx.S.activeProfile='other';await refresh();assert.doesNotMatch(label.textContent,/native-only/);assert.match(label.textContent,/status check unavailable/);
assert.equal(storage.get('draft-sentinel'),'owner graphic');
console.log('PASS no-ID transport failure is a status-check issue; cached native request retains uncertainty; profiles isolate; drafts untouched.');
