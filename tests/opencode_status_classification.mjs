import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const storage=new Map(),buttons=[{},{}],label={textContent:''},bar={hidden:true,querySelector:()=>label,querySelectorAll:()=>buttons};let refresh,response=Error('transport unavailable');
const ctx={S:{activeProfile:'biggy',session:{agent_runtime:'opencode',session_id:'s'}},document:{getElementById:id=>id==='opencodeStartRecovery'?bar:null},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},window:{addEventListener(){}},setInterval:fn=>refresh=fn,setTimeout(){},api:async()=>{if(response instanceof Error)throw response;return response;}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);await refresh();
assert.match(label.textContent,/status check unavailable/);assert.doesNotMatch(label.textContent,/Do not resend/);assert.equal(buttons[1].disabled,true);
response={held:true,request_id:'pending-source',state:'accepted'};await refresh();response=Error('transport');await refresh();assert.match(label.textContent,/pending-source/);assert.match(label.textContent,/Do not resend/);
response={held:false};await refresh();assert.equal(bar.hidden,true);response=Error('transport');await refresh();assert.doesNotMatch(label.textContent,/pending-source/);assert.match(label.textContent,/status check unavailable/);
console.log('PASS failed status check without work identity vs retained unknown request; no writes, cancel or replay.');
