import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const source=fs.readFileSync(process.argv[2],'utf8');
async function run(kind){
 const calls=[],nodes={msg:{value:''},gptVoiceLabel:{textContent:''},gptVoiceBar:{style:{}},btnGptVoice:{setAttribute(){}}};
 let claims=0,recoveries=0;
 const root={S:{activeProfile:'biggy',session:{session_id:'gui',profile:'biggy'},messages:[]},document:{getElementById:id=>nodes[id]},crypto:{randomUUID:()=> 'a'.repeat(32)},setInterval:()=>1,clearInterval(){},setTimeout:()=>1,clearTimeout(){},api:async(path,opts)=>{
  if(path.endsWith('/status'))return {enabled:false};const body=JSON.parse(opts.body);calls.push({path,body});
  if(path.endsWith('/handoff')){if(kind==='session_changed')root.S.session.session_id='other';const error=Error('Read plan was invalid');error.status=409;
   error.body=JSON.stringify({request_id:kind==='foreign'?'different':body.request_id,session_id:'gui',reason_code:'read_plan_invalid',request_state:kind==='unknown'?'check_retained':'not_admitted',error:'Read plan was invalid'});throw error;}
  if(kind==='release_error'&&path.endsWith('/release'))throw Error('release transport unknown');
  if(path.endsWith('/begin'))return {input:[]};return {ok:true};
 }};root.window=root;
 const inject=`root.__test={seed(){sid='gui';lease='lease';ready=true;epoch=1;voiceOutput=false;dc={readyState:'open',send(){},close(){}};},delegate,begin,bound,ready:()=>ready,clearSession(){S.session.session_id='other';},recoveries:()=>root.recoveries};
 recoverResult=async()=>{root.recoveries++;return false;};
 connect=async()=>{root.claims++;sid='gui';lease='new';ready=true;dc={readyState:'open',send(){},close(){}};};`;
 root.claims=0;root.recoveries=0;vm.createContext(root);vm.runInContext(source.replace("  root.api('/api/biggy/realtime/status'",inject+"\n  root.api('/api/biggy/realtime/status'"),root);root.__test.seed();
 await root.__test.delegate('Map next game',{});
 if(kind==='conclusive'){
  assert.equal(root.claims,1);assert.equal(root.recoveries,0);assert.equal(root.__test.ready(),true);
  assert.equal(calls.filter(x=>x.path.endsWith('/release')).length,1);
  assert.equal(calls.filter(x=>x.path.endsWith('/result-finish')).length,0);
  await root.__test.begin('My new follow-up','fresh-input');
  assert.equal(calls.filter(x=>x.path.endsWith('/begin')).length,1);
 }else if(kind==='session_changed'){assert.equal(root.claims,0);assert.equal(root.recoveries,0);assert.equal(root.S.session.session_id,'other');}else if(kind==='release_error'){assert.equal(root.claims,0);assert.equal(root.recoveries,0);assert.equal(root.__test.ready(),false);}else{assert.equal(root.claims,0);assert.equal(root.recoveries,1);assert.equal(root.__test.ready(),false);}
 assert.equal(calls.filter(x=>x.path.endsWith('/handoff')).length,1,'never replay');
}
for(const kind of ['conclusive','unknown','foreign','release_error','session_changed'])await run(kind);
console.log('PASS exact pre-reservation rejection → release/reconnect → new follow-up; foreign/unknown retain checking, never replay. Stubbed network/audio.');
