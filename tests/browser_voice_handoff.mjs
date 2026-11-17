import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const filename=process.argv[2],source=fs.readFileSync(filename,'utf8');
const prompt='Yes, Auburn is Auburn football. And the destination is Jordan Hare.';
function setup(){
 const calls=[],label={textContent:''},nodes={gptVoiceLabel:label,gptVoiceBar:{style:{}},btnGptVoice:{setAttribute(){}},msg:{value:''},btnBiggyVoiceHandoff:{hidden:false}};
 let rid=0,speech=0;
 const ctx={document:{getElementById:id=>nodes[id]},S:{activeProfile:'biggy',session:{session_id:'gui',profile:'biggy',agent_runtime:'opencode'},pendingFiles:[]},crypto:{randomUUID:()=>String(++rid).padStart(32,'0')},setInterval:()=>1,clearInterval(){},clearTimeout(){},setTimeout:()=>1,api:async(path,opts)=>{if(path.endsWith('/status'))return {enabled:false};calls.push({path,body:JSON.parse(opts.body)});return {ok:true};}};
 ctx.window=ctx;
 const inject=`root.__test={seed(){sid='gui';lease='lease';ready=true;epoch=1;voiceOutput=false;dc={readyState:'open',send:event=>root.sentEvents.push(JSON.parse(event)),close(){}};turn=new Delivery('original-turn');turn.requestText=${JSON.stringify(prompt)};turn.responseId='resp';recoverResult=async()=>({delivery_state:'completed'});speakResult=async()=>{root.speechCalls++;return 'completed';};},onEvent,interrupt,capture(text){turn=null;captureGeneration=1;captureOrder=['input'];captureTexts.set('input',text);submitCapture(1,1);},wait:()=>inputQueue,updateHandoffControl:typeof updateHandoffControl==='function'?updateHandoffControl:()=>{},setBusy(){ending=true},setIdle(){turn=null;ending=false},owner:()=>turn};`;
 ctx.speechCalls=0;ctx.sentEvents=[];vm.createContext(ctx);vm.runInContext(source.replace("  root.api('/api/biggy/realtime/status'",inject+"\n  root.api('/api/biggy/realtime/status'"),ctx);ctx.__test.seed();
 return {ctx,calls,label,nodes};
}
const done=(output,status='completed',id='resp')=>({type:'response.done',response:{id,status,output}});
const plan={allowed_read_tools:['maps_read','calendar_read'],structured_intent:{write_requested:false}};
let x=setup();const event=done([{type:'function_call',name:'handoff_to_pa_core',call_id:'call1',arguments:JSON.stringify({read_plan:plan})}]);
x.ctx.__test.onEvent(event,1);x.ctx.__test.onEvent(event,1);await x.ctx.__test.wait();
const handoffs=x.calls.filter(c=>c.path.endsWith('/handoff'));
assert.equal(handoffs.length,1,'one provider response causes one durable handoff');assert.equal(handoffs[0].body.text,prompt);assert.deepEqual(handoffs[0].body.read_plan,plan);
assert.equal(x.calls.find(c=>c.path.endsWith('/finish')).body.state,'transferred','settle prior voice turn before backend handoff');
assert.ok(x.calls.findIndex(c=>c.path.endsWith('/finish'))<x.calls.findIndex(c=>c.path.endsWith('/handoff')));
assert.equal(x.calls.find(c=>c.path.endsWith('/result-finish')).body.state,'muted');assert.equal(x.ctx.speechCalls,0);
for(const output of [[],[{type:'function_call',name:'unsupported',arguments:'{}'}],[{type:'function_call',name:'handoff_to_pa_core',arguments:'not json'}],[{type:'function_call',name:'handoff_to_pa_core',arguments:'{"invented":true}'}],[{type:'function_call',name:'handoff_to_pa_core',arguments:'{}'},{type:'function_call',name:'handoff_to_pa_core',arguments:'{}'}]]){
 x=setup();x.ctx.__test.onEvent(done(output),1);await Promise.resolve();await Promise.resolve();await x.ctx.__test.wait();
 assert.equal(x.calls.filter(c=>c.path.endsWith('/handoff')).length,0,'invalid/empty result cannot dispatch');
 assert.equal(x.calls.find(c=>c.path.endsWith('/finish')).body.state,'uncertain');
}
x=setup();x.ctx.__test.onEvent(done([{type:'function_call',name:'handoff_to_pa_core',arguments:'{}'}],'completed','different'),1);await x.ctx.__test.wait();assert.equal(x.calls.length,0,'foreign response identity ignored');
x=setup();x.ctx.__test.onEvent(event,0);await x.ctx.__test.wait();assert.equal(x.calls.length,0,'stale epoch ignored');
x=setup();x.ctx.__test.setIdle();x.ctx.__test.updateHandoffControl();assert.equal(x.nodes.btnBiggyVoiceHandoff.hidden,true,'empty composer has no manual control');
x.nodes.msg.value='Ask ARGUS for a route';x.ctx.__test.updateHandoffControl();assert.equal(x.nodes.btnBiggyVoiceHandoff.hidden,false);x.ctx.__test.setBusy();x.ctx.__test.updateHandoffControl();assert.equal(x.nodes.btnBiggyVoiceHandoff.hidden,true);
x=setup();const explicit='Hey Biggy, have ARGUS map the next Auburn home game and check my calendar';x.ctx.__test.capture(explicit);await x.ctx.__test.wait();
assert.equal(x.calls.filter(c=>c.path.endsWith('/handoff')).length,0,'explicit voice wording cannot bypass model-selected plan');assert.equal(x.calls.find(c=>c.path.endsWith('/begin')).body.text,explicit);assert.equal(x.ctx.sentEvents[0].type,'response.create');
const built=[];x=setup();x.ctx.document.querySelector=()=>({appendChild:button=>built.push(button)});x.ctx.document.createElement=()=>({});x.nodes.msg.addEventListener=()=>{};x.ctx.$=id=>x.nodes[id];x.ctx.delegate=async()=>{};x.ctx.status=()=>{};x.ctx.updateHandoffControl=x.ctx.__test.updateHandoffControl;
const construction=source.slice(source.indexOf("    const actions=document.querySelector('#gptVoiceBar"),source.indexOf('    // Capture original listener paths'));
vm.runInContext(construction,x.ctx);assert.equal(built.length,1);assert.equal(built[0].className,'gpt-voice-talk');assert.equal(built[0].hidden,true);assert.equal(built[0].textContent,'Send work to ARGUS');
console.log('PASS: actual browser event path consumes one correlated function call, preserves exact follow-up and plan, settles ownership before handoff, refuses malformed/multiple/foreign/empty responses, retains uncertainty, suppresses text-only speech; manual shortcut conditional. No network/audio/GUI.');

for(const event of [{type:'error'}]){
 x=setup();x.ctx.__test.owner().text='Partial sentence';
 x.ctx.__test.onEvent(event,1);
 for(let i=0;i<8;i++)await Promise.resolve();
 assert.equal(x.calls.find(c=>c.path.endsWith('/finish')).body.state,'uncertain');
 assert.equal(x.calls.find(c=>c.path.endsWith('/finish')).body.text,'Partial sentence');
 x.ctx.__test.capture('Here is my new follow-up');await x.ctx.__test.wait();
 assert.equal(x.calls.find(c=>c.path.endsWith('/begin')).body.text,'Here is my new follow-up');
}
console.log('PASS partial provider error retires uncertain reply and accepts a fresh follow-up without replay.');

x=setup();x.ctx.__test.owner().text='Partial response before Stop';await x.ctx.__test.interrupt();
assert.equal(x.calls.find(c=>c.path.endsWith('/finish')).body.state,'interrupted');
x.ctx.__test.capture('New instruction after Stop');await x.ctx.__test.wait();
assert.equal(x.calls.find(c=>c.path.endsWith('/begin')).body.text,'New instruction after Stop');
console.log('PASS explicit Stop after partial output → fresh follow-up; no replay.');
