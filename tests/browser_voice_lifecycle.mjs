import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const source=fs.readFileSync(process.argv[2],'utf8');
async function run(kind,origin){
 const calls=[],nodes={msg:{value:'owner draft'},gptVoiceLabel:{textContent:''},gptVoiceBar:{style:{}},btnGptVoice:{setAttribute(){}}};let serial=0;
 const ctx={location:{origin},S:{activeProfile:'biggy',session:{session_id:'gui',profile:'biggy',agent_runtime:'opencode'},messages:[],pendingFiles:[]},document:{getElementById:id=>nodes[id]},crypto:{randomUUID:()=>String(++serial).padEnd(32,'0')},setInterval:()=>1,clearInterval(){},setTimeout:()=>1,clearTimeout(){},api:async(path,opts)=>{
  if(path.endsWith('/status'))return {enabled:false};const body=JSON.parse(opts.body);calls.push({path,body});
  if(path.endsWith('/begin'))return {input:[]};
  if(path.endsWith('/result-finish')){
   if(kind==='lost_receipt')throw Error('transport lost');
   if(kind==='session_switch')ctx.S.session.session_id='other';
   if(kind==='stop')await ctx.__test.interrupt();
   if(kind==='reset')await ctx.__test.disconnect(false,false);
   return {ok:true,session_id:'gui',request_id:kind==='foreign_receipt'?'foreign':body.request_id,state:body.state};
  }return {ok:true};
 }};ctx.window=ctx;ctx.claims=0;ctx.speeches=0;ctx.recovers=0;
 const inject=`root.__test={seed(){sid='gui';lease='lease';ready=true;epoch=1;voiceOutput=true;dc={readyState:'open',send(){},close(){}};},delegate,begin,interrupt,disconnect,retainedResult,ready:()=>ready,tool(){turn.responseStatus='completed';turn.outputTypes=['function_call'];turn.toolHandoff='handoff_to_pa_core';},stopEpoch(){epoch++;},pending:()=>pendingHandoff};
 recoverResult=async()=>{root.recovers++;return root.kind==='unknown'?false:{delivery_state:'completed'};};
 speakResult=async()=>{root.speeches++;return root.kind==='audio_error'?'unknown':'completed';};
 connect=async()=>{root.claims++;sid='gui';lease='next';ready=true;dc={readyState:'open',send(){},close(){}};};`;
 ctx.kind=kind;vm.createContext(ctx);vm.runInContext(source.replace("  root.api('/api/biggy/realtime/status'",inject+"\n  root.api('/api/biggy/realtime/status'"),ctx);ctx.__test.seed();
 await ctx.__test.delegate('first owner route',{});
 if(kind==='completed'){
  assert.equal(ctx.claims,1);assert.equal(ctx.__test.ready(),true);
  await ctx.__test.begin('fresh follow-up','new-input');ctx.__test.tool();
  await ctx.__test.delegate('second owner route',{});
  assert.equal(ctx.claims,2);assert.equal(ctx.speeches,2);
  const handoffs=calls.filter(x=>x.path.endsWith('/handoff'));assert.equal(handoffs.length,2);assert.notEqual(handoffs[0].body.request_id,handoffs[1].body.request_id);
  assert.deepEqual(handoffs.map(x=>x.body.text),['first owner route','second owner route']);
 }else{assert.equal(ctx.claims,0,kind);assert.equal(ctx.__test.ready(),false,kind);}
 assert.equal(nodes.msg.value,'owner draft','spoken handoff never clears owner draft');
 assert.equal(calls.filter(x=>x.path.endsWith('/handoff')).length,kind==='completed'?2:1,'no replay');
 // Actual retained-result selector rejects missing/foreign SID and wrong RID.
 for(const session of [{messages:[]},{session_id:'foreign',messages:[]},{session_id:'gui',messages:[{role:'assistant',tts_owner:'api_realtime_austin',voice_timing:{request_id:'wrong'},delivery_state:'completed'}]}]){
  ctx.fetch=async()=>({ok:true,json:async()=>({session})});ctx.AbortSignal={timeout:()=>undefined};assert.equal(await ctx.__test.retainedResult('gui','expected'),null);
 }
}
for(const origin of ['http://127.0.0.1:8790','https://smedley.tail061f03.ts.net:8790'])for(const kind of ['completed','unknown','audio_error','foreign_receipt','lost_receipt','session_switch','stop','reset'])await run(kind,origin);
console.log('PASS local/TD-origin protocol fixtures: completed handoff→follow-up→second route; Stop/session switch/unknown/audio error/lost or foreign receipt never auto-resume or replay. Fake network/audio only.');
