import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const source=fs.readFileSync(process.argv[2],'utf8');
async function run(origin,rejectFirst=false){
 let sequence=0,claims=0,micRequests=0,speechRequests=0;let handoffCount=0;const calls=[],rows=[],file={name:'preserved-attachment'},nodes={msg:{value:'owner draft'},gptVoiceLabel:{textContent:''},gptVoiceBar:{style:{}},btnGptVoice:{setAttribute(){}}};
 const track=()=>({stop(){}}),stream=()=>({getAudioTracks:()=>[track()],getTracks:()=>[track()]});
 class Peer{addTransceiver(){return {sender:{replaceTrack:async()=>{}}};}createDataChannel(){this.channel={readyState:'open',send(){},close(){}};return this.channel;}async createOffer(){return {sdp:'fixture'};}async setLocalDescription(){}async setRemoteDescription(){this.channel.onopen();}close(){}}
 class Context{async resume(){}createMediaStreamDestination(){return {stream:stream()};}createGain(){return {gain:{value:1},connect(){}};}createOscillator(){return {connect(){},start(){},stop(){}};}async close(){}}
 const audio={pause(){},removeAttribute(){},load(){},play(){Promise.resolve().then(()=>this.onended?.());return Promise.resolve();}};
 const ctx={location:{origin},isSecureContext:true,RTCPeerConnection:Peer,AudioContext:Context,navigator:{mediaDevices:{getUserMedia:async()=>{micRequests++;return stream();}}},S:{activeProfile:'biggy',session:{session_id:'s',profile:'biggy',agent_runtime:'opencode'},messages:[],pendingFiles:[file]},document:{getElementById:id=>nodes[id]},crypto:{randomUUID:()=>String(++sequence).padEnd(32,'0')},setInterval:()=>1,clearInterval(){},setTimeout:()=>1,clearTimeout(){},AbortController,AbortSignal:{timeout:()=>undefined},URL:{createObjectURL:()=> 'fixture-only',revokeObjectURL(){}},fixtureAudio:audio,
 api:async(path,options)=>{
  if(path.endsWith('/status'))return {enabled:false};const body=JSON.parse(options.body);calls.push({path,body});
  if(path.endsWith('/claim')){claims++;return {lease:'lease-'+claims,value:'fixture-provider-value'};}
  if(path.endsWith('/begin')){rows.push({role:'user',content:body.text});return {input:[]};}
  if(path.endsWith('/handoff')){handoffCount++;if(rejectFirst&&handoffCount===1){const error=Error('fixture invalid plan');error.body=JSON.stringify({session_id:'s',request_id:body.request_id,request_state:'not_admitted',reason_code:'read_plan_invalid'});throw error;}rows.push({role:'assistant',tts_owner:'api_realtime_austin',voice_timing:{request_id:body.request_id},delivery_state:'completed',voice_personality:'argus',assistant_identity:'argus',map_view_model:{schema:'argus.map_view_model.v1',emitted_by:'A.R.G.U.S. PA Tool',available:true}});return {ok:true};}
  if(path.endsWith('/result-finish'))return {ok:true,session_id:'s',request_id:body.request_id,state:body.state};
  return {ok:true};
 },fetch:async(url,options)=>{
  if(url.startsWith('https://api.openai.com/'))return {ok:true,text:async()=> 'fixture-answer'};
  if(url.startsWith('/api/session?'))return {ok:true,json:async()=>({session:{session_id:'s',messages:rows}})};
  if(url==='/api/biggy/realtime/result-speech'){speechRequests++;return {ok:true,blob:async()=>({})};}
  throw Error('Unexpected fixture route '+url);
 }};ctx.window=ctx;vm.createContext(ctx);
 const inject=`root.__test={connect,ready:()=>ready,ownerId:()=>turn?.id,epoch:()=>epoch,onEvent,submitCapture,microphone,hold(value){holdWanted=value;},wait:()=>inputQueue,seedAudio(){audio=root.fixtureAudio;}};`;
 vm.runInContext(source.replace("  root.api('/api/biggy/realtime/status'",inject+"\n  root.api('/api/biggy/realtime/status'"),ctx);ctx.__test.seedAudio();await ctx.__test.connect();assert.equal(ctx.__test.ready(),true);assert.equal(micRequests,0,'connect never opens mic');
 for(let index=1;index<=2;index++){
  const epoch=ctx.__test.epoch(),item='input-'+index;ctx.__test.hold(true);await ctx.__test.microphone(true);
  ctx.__test.onEvent({type:'input_audio_buffer.speech_started',item_id:item},epoch);
  ctx.__test.hold(false);await ctx.__test.microphone();
  ctx.__test.onEvent({type:'input_audio_buffer.speech_stopped',item_id:item},epoch);
  ctx.__test.onEvent({type:'conversation.item.input_audio_transcription.completed',item_id:item,transcript:'Owner route '+index},epoch);
  ctx.__test.submitCapture();await ctx.__test.wait();
  const response='response-'+index;ctx.__test.onEvent({type:'response.created',response:{id:response,metadata:{turn_id:ctx.__test.ownerId()}}},epoch);
  ctx.__test.onEvent({type:'response.done',response:{id:response,status:'completed',output:[{type:'function_call',name:'handoff_to_pa_core',arguments:JSON.stringify({read_plan:{allowed_read_tools:['maps_read']}})}]}},epoch);
  await ctx.__test.wait();assert.equal(ctx.__test.ready(),true,'settled result reconnects normal transport');assert.equal(micRequests,index,'reconnect never auto-captures mic');
 }
 assert.equal(claims,3);assert.equal(speechRequests,rejectFirst?1:2);assert.equal(nodes.msg.value,'owner draft');assert.equal(ctx.S.pendingFiles[0],file);
 assert.deepEqual(calls.filter(x=>x.path.endsWith('/handoff')).map(x=>x.body.text),['Owner route 1','Owner route 2']);assert.ok(calls.filter(x=>x.path.endsWith('/finish')).every(x=>x.body.state==='transferred'));
}
for(const origin of ['http://127.0.0.1:8790','https://smedley.tail061f03.ts.net:8790'])for(const rejected of [false,true])await run(origin,rejected);
console.log('PASS real client connect/mic/STT/turn/tool/handoff/result-player/reconnect/second-request functions with fake RTC, transport and audio; local/TD-origin contexts; exact drafts/files, no auto mic or replay.');
