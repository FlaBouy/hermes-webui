import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert/strict';
const source=fs.readFileSync(process.argv[2],'utf8'),labels=[],posted=[],label={};Object.defineProperty(label,'textContent',{get:()=>labels.at(-1),set:v=>labels.push(v)});
const audio={pause(){},removeAttribute(){},load(){},play(){Promise.resolve().then(()=>this.onended?.());return Promise.resolve();}};
const row={role:'assistant',tts_owner:'api_realtime_austin',voice_timing:{request_id:'r'},delivery_state:'completed',voice_personality:'argus'};
const ctx={S:{activeProfile:'biggy',session:{session_id:'s',profile:'biggy'}},document:{getElementById:id=>id==='gptVoiceLabel'?label:id==='gptVoiceBar'?{style:{}}:null},api:async()=>({enabled:false}),setInterval:()=>1,clearInterval(){},setTimeout:()=>1,clearTimeout(){},AbortController,URL:{createObjectURL:()=> 'fixture-only',revokeObjectURL(){}},fixtureAudio:audio,fetch:async(url,options)=>{
 if(url.startsWith('/api/session?'))return {ok:true,json:async()=>({session:{session_id:'s',messages:[row]}})};
 posted.push(JSON.parse(options.body));return {ok:true,headers:{get:()=> 'argus'},blob:async()=>({})};
}};ctx.window=ctx;vm.createContext(ctx);
const inject=`root.__test={seed(){epoch=1;ready=false;connecting=false;audio=root.fixtureAudio;},speakResult};`;
vm.runInContext(source.replace("  root.api('/api/biggy/realtime/status'",inject+"\n  root.api('/api/biggy/realtime/status'"),ctx);ctx.__test.seed();
assert.equal(await ctx.__test.speakResult('s','r',{sid:'s',lease:'fixture-lease'}),'completed');
assert.ok(labels.includes('ARGUS · result · Stop interrupts playback'));assert.ok(!labels.includes('Austin · ARGUS result · Stop interrupts playback'));
assert.equal(posted.length,1);assert.deepEqual(posted[0],{session_id:'s',request_id:'r',lease:'fixture-lease'});
console.log('PASS actual result-player path: ARGUS label, one correlated mocked speech response and fake ended; no real network/audio.');

row.voice_personality='biggy';labels.length=0;
assert.equal(await ctx.__test.speakResult('s','r',{sid:'s',lease:'fixture-lease'}),'completed');
assert.ok(labels.includes('ARGUS · result · Stop interrupts playback'),'actual selected-speaker header wins over contradictory retained actor');
console.log('PASS legacy actor conflict uses selected-speaker response metadata without accepting a client voice ID.');
