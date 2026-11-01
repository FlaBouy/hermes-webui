const fs=require('fs'),vm=require('vm'),assert=require('assert');
const file=require('path').resolve(process.argv[2]),src=fs.readFileSync(file,'utf8'),lib=require(file);
const now=Date.now(),turn={schema:'biggy.watch.turn.v1',profile:'biggy',request_id:'8d3210b1-0a47-47c3-b9ec-8744d8b87887',session_id:'2b2f43a33884',title:'test',question:'test',reply:'reply',stage:'completed',voice:'biggy_austin',updated_at_ms:now};
let passed=0;function check(fn){fn();passed++;}
check(()=>assert.equal(lib.watchPresentationPolicy({profile:'biggy',turn,now}),'show'));
check(()=>assert.equal(lib.watchPresentationPolicy({profile:'biggy',turn:{...turn,updated_at_ms:now-600000},now}),'badge'));
check(()=>assert.equal(lib.watchPresentationPolicy({profile:'biggy',turn:{...turn,updated_at_ms:now+6000},now}),'ignore'));
check(()=>assert.equal(lib.watchPresentationPolicy({profile:'other',turn,now}),'ignore'));
check(()=>assert.equal(lib.watchPresentationPolicy({profile:'biggy',turn,draft:true,now}),'badge'));
check(()=>assert.equal(lib.watchPresentationPolicy({profile:'biggy',turn,ownedPane:true,now}),'badge'));
const poll=src.slice(src.indexOf('  async function pollWatchTurn(){'),src.indexOf('  watchTimer=setInterval(pollWatchTurn,2000);'));
async function run({ready=true,hidden=false,profile='biggy',embargo=false}={}){
 let calls=0,queued=0;
 const c={watchBusy:false,document:{hidden,body:{dataset:{biggyShellReady:String(ready)}}},window:{__biggyBootHydrationPhase:true,api:async()=>{calls++;return{turn}}},_profileSwitchListEmbargo:embargo,activeWatchProfile:()=>profile,watchPresentationPolicy:lib.watchPresentationPolicy,queueWatchTurn:()=>queued++,watchPending:null,watchBadge:null,watchView:null,Date};
 vm.createContext(c);vm.runInContext(poll+'\nthis.poll=pollWatchTurn;',c);await c.poll();return{calls,queued};
}
(async()=>{
 assert.deepEqual(await run(),{calls:1,queued:1});passed++;
 for(const opt of [{ready:false},{hidden:true},{profile:'other'},{embargo:true}]){assert.deepEqual(await run(opt),{calls:0,queued:0});passed++;}
 console.log(JSON.stringify({passed,live_browser:false,mutations:false}));
})().catch(e=>{console.error(e);process.exit(1)});
