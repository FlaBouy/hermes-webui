const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[2]||require('node:path').resolve(__dirname,'../../../static/chief-live-dialog-adapter.js'),'utf8');
const ROOM='212320ea54408196a7cdc61cb03f148a';
async function scene(ttl){
 let now=100000,seq=0,revision=0,reads=0,connects=0,actions=0,mode='ready',hold=null;
 const timers=new Map(),listeners={},transitions=[];
 const flush=async()=>{for(let i=0;i<35;i++)await Promise.resolve();};
 const button={dataset:{},classList:{toggle(name,on){if(name==='is-online'&&button.online!==on){button.online=on;transitions.push({now,on});}}},setAttribute(){},online:undefined};
 const document={hidden:false,body:{dataset:{biggyShellReady:'true'}},getElementById:()=>button,addEventListener:(n,fn)=>listeners[n]=fn};
 const connected=()=>({schema:'chief.connect-status.v1',phase:mode==='disconnect'?'unavailable':'connected',reason:mode==='disconnect'?'observer_stale':'observer_verified'});
 const receipt=()=>({schema:'chief.gui-relay.v1',room:ROOM,connection:'ready',messages:[],snapshot_fresh:true,connection_verified:true,observed_at_ms:Math.floor(now),call_readiness:{schema:'chief.call-readiness.v2',ready:true,phase:'idle',revision:++revision,observed_at_ms:Math.floor(now),expires_at_ms:Math.floor(now)+(mode==='expired'?0:ttl)}});
 const provider={connect:async()=>{connects++;return connected();},connectStatus:async()=>connected(),read:async()=>{reads++;if(mode==='failure')throw Error('offline');if(mode==='stall')return new Promise(r=>hold=r);return receipt();},ensure:async()=>{actions++;throw Error('ensure forbidden in passive polling');},submit:()=>{actions++;throw Error('send forbidden');},callRequest:()=>{actions++;throw Error('call forbidden');}};
 const window={__chiefGuiRelayProvider:provider,addEventListener:(n,fn)=>listeners[n]=fn};
 const context={window,document,performance:{now:()=>now},Date:{now:()=>now},crypto:{randomUUID:()=>String(++seq)},setTimeout:(fn,ms)=>{const id=++seq;timers.set(id,{at:now+ms,fn});return id;},clearTimeout:id=>timers.delete(id),setInterval:(fn,ms)=>{const id=++seq;timers.set(id,{at:now+ms,fn,repeat:ms});return id;},clearInterval:id=>timers.delete(id)};
 vm.runInNewContext(source,context);await flush();
 async function advance(ms){const end=now+ms;for(let i=0;i<10000;i++){let next=[...timers.entries()].filter(([,t])=>t.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!next)break;now=next[1].at;timers.delete(next[0]);if(next[1].repeat)timers.set(next[0],{...next[1],at:now+next[1].repeat});next[1].fn();await flush();if(i===9999)throw Error('timer loop');}now=end;await flush();}
 return {button,transitions,timers,listeners,document,advance,flush,get reads(){return reads},get connects(){return connects},get actions(){return actions},set mode(v){mode=v},resolveHeld(){hold?.(receipt());}};
}
(async()=>{
 for(const ttl of [100,415,637,727,1000,5000]){const s=await scene(ttl);assert.equal(s.button.online,true);await s.advance(3000);assert.equal(s.button.online,true,`lease ${ttl}ms final; ${JSON.stringify(s.transitions)}`);assert.equal(s.transitions.filter(t=>!t.on).length,1,`lease ${ttl}ms must renew without expiry flashes`);assert.equal(s.actions,0);assert.equal(s.connects,1);assert.ok(s.reads<=65,'renewal must be bounded');}
 console.log('PASS short/long leases renew before expiry without Call/Send or repeated connect');
 {const s=await scene(415);s.mode='stall';await s.advance(420);assert.equal(s.button.online,false,'a stalled refresh must never retain expired green');const n=s.reads;await s.advance(2000);assert.equal(s.reads,n,'one in-flight poll only');s.resolveHeld();await s.flush();assert.equal(s.button.online,true);assert.equal(s.actions,0);}
 console.log('PASS stalled refresh expires truthfully, single flight, recovery');
 {const s=await scene(415);s.mode='expired';await s.advance(220);assert.equal(s.button.online,false);await s.advance(2000);assert.equal(s.button.online,false);s.mode='ready';await s.advance(800);assert.equal(s.button.online,true);}
 console.log('PASS expired receipts never green, fresh recovery');
 {const s=await scene(415);s.mode='failure';await s.advance(220);assert.equal(s.button.online,false);s.mode='ready';await s.advance(800);assert.equal(s.button.online,true);s.mode='disconnect';await s.advance(800);assert.equal(s.button.online,false);s.mode='ready';await s.advance(800);assert.equal(s.button.online,true);assert.equal(s.actions,0);}
 console.log('PASS failure/disconnect clears green; fresh reconnect restores; no actions');
 {const s=await scene(415);s.listeners.pagehide();assert.equal(s.button.online,false);const n=s.reads;await s.advance(2000);assert.equal(s.reads,n);s.listeners.pageshow();await s.flush();assert.equal(s.button.online,true);s.document.hidden=true;s.listeners.visibilitychange();await s.advance(500);assert.equal(s.button.online,false);const hidden=s.reads;await s.advance(1000);assert.equal(s.reads,hidden);s.document.hidden=false;s.listeners.visibilitychange();await s.flush();assert.equal(s.button.online,true);assert.equal(s.actions,0);}
 console.log('PASS pagehide/hidden cancels renewal, expiry preserved; pageshow/visible resumes');
 {const s=await scene(415);s.mode='stall';await s.advance(210);s.listeners.pagehide();s.listeners.pageshow();s.mode='ready';s.resolveHeld();await s.flush();assert.equal(s.button.online,true,'pageshow during an old in-flight read must queue a fresh resume');assert.equal(s.actions,0);}
 console.log('PASS pending read across pagehide/pageshow cannot repaint old epoch; fresh resume runs');
})().catch(e=>{console.error(e);process.exitCode=1;});
