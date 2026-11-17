(function(root){'use strict';
const REQUEST_MS=5000, LOCAL_LEASE_MS=30000;
class DeadlineError extends Error{constructor(){super('Request deadline exceeded; no automatic retry.');this.name='DeadlineError';}}
function bounded(promise,ms,onTimeout=()=>{}){
 let timer;const timeout=new Promise((_,reject)=>{timer=setTimeout(()=>{try{onTimeout();}finally{reject(new DeadlineError());}},ms);});
 return Promise.race([Promise.resolve(promise),timeout]).finally(()=>clearTimeout(timer));
}
class BrowserReceiver{
 constructor({audio,origin,instance}){this.audio=audio;this.origin=origin;this.instance=instance;this.armed=false;this.revision=0;this.seen=new Set();this.generation=0;}
 arm(epoch){this.epoch=epoch;this.armed=true;this.revision=0;this.generation++;}
 clear(){this.audio.pause();if(this.audio.removeAttribute)this.audio.removeAttribute('src');else this.audio.src='';this.audio.load?.();}
 disarm(){this.armed=false;this.generation++;this.clear();}
 async deliver(event,allowed=()=>this.armed){
  if(!this.armed||!allowed()||this.localChanged||!event||event.epoch!==this.epoch||event.origin!==this.origin||event.library_instance!==this.instance||!Number.isFinite(event.valid_for_ms)||event.valid_for_ms<=0||event.valid_for_ms>6000||event.expected_state_revision!==this.revision)return 'not_sent_state_changed';
  if(this.seen.has(event.delivery_id))return null;this.seen.add(event.delivery_id);
  const generation=this.generation;this.delivering=true;
  try{
   if(event.action==='play_track'){
    if(!/^[A-Za-z0-9_-]{1,128}$/.test(event.track_id)||typeof event.declared_content_type!=='string')return 'not_sent_state_changed';
    if(!this.audio.canPlayType(event.declared_content_type))return 'not_sent_incompatible_format';
    this.audio.src='/biggy-music/rest/stream.view?id='+encodeURIComponent(event.track_id)+'&v=1.16.1&c=BiggyLibrary';
    const play=Promise.resolve(this.audio.play());
    // Even an implementation ignoring pause/abort cannot use a late completion
    // to revive an old epoch. Only the old owned audio element is cleared.
    play.then(()=>{if(!this.armed||generation!==this.generation||!allowed())this.clear();},()=>{});
    await bounded(play,REQUEST_MS,()=>this.disarm());
    if(!this.armed||generation!==this.generation||!allowed()){this.clear();return 'error_unknown';}
    return 'browser_playing';
   }
   if(event.action==='pause'){this.audio.pause();return 'paused';}
   if(event.action==='stop'){this.clear();return 'stopped';}
   return 'not_sent_state_changed';
  }catch(e){if(e?.name==='DeadlineError')throw e;return e?.name==='NotAllowedError'?'blocked_autoplay':'error_unknown';}
  finally{this.delivering=false;}
 }
}
if(typeof module!=='undefined')module.exports={BrowserReceiver};
if(!root.document)return;
function newId(){const bytes=new Uint8Array(16);root.crypto.getRandomValues(bytes);return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');}
const $=id=>document.getElementById('bo-'+id),tab=newId();let outputs=[],selection=null,local=null,arming=false,generation=0,controllerBusy=false;
const note=text=>$('message').textContent=text;
const stateLabel=s=>({browser_playing:'playing (browser report)',blocked_autoplay:'playback blocked by browser policy',not_sent_incompatible_format:'format unsupported; playback not started',error_unknown:'playback outcome unknown',delivery_unknown:'delivery outcome unknown',prepared:'waiting for receiver',not_sent_state_changed:'state changed; request not sent',paused_local:'paused locally'})[s]||s;
async function api(path,body,session=null){
 const abort=typeof root.AbortController==='function'?new root.AbortController():null;
 const opts={credentials:'same-origin',headers:{'X-Biggy-Document-Origin':location.origin,'X-Biggy-Audio-Request':'1'}};
 if(path==='disconnect')opts.keepalive=true;if(abort)opts.signal=abort.signal;if(session&&abort)session.aborters.add(abort);
 if(body){opts.method='POST';opts.headers['Content-Type']='application/json';opts.body=JSON.stringify(body);}
 const started=performance.now();
 const operation=(async()=>{const r=await fetch('/api/biggy/audio-receivers/'+path,opts);let data;try{data=await r.json();}catch(_){throw Error('Use an existing owner sign-in, then refresh Outputs.');}if(data.event)data.event.valid_for_ms-=performance.now()-started;if(!r.ok)throw Error(data.error||'Output request unavailable');return data;})();
 try{return await bounded(operation,REQUEST_MS,()=>abort?.abort());}
 finally{if(session&&abort)session.aborters.delete(abort);}
}
const current=session=>local===session&&session.generation===generation&&session.player.armed&&performance.now()<session.deadline;
function requireCurrent(session){if(!current(session))throw Error('Receiver epoch ended or its local lease expired.');}
function clearPlayer(player){player.audio.onended=null;player.audio.onerror=null;player.audio.onpause=null;player.audio.onplaying=()=>{if(!player.armed)player.clear();};player.disarm();}
function drop(text,session=local){
 if(session&&local!==session)return;
 generation++;arming=false;
 if(session){clearTimeout(session.tickTimer);clearTimeout(session.watchTimer);for(const a of session.aborters)a.abort();clearPlayer(session.player);}
 local=null;$('arm').disabled=false;$('disconnect').disabled=true;$('local').textContent=text;
}
function watchdog(session){
 if(local!==session)return;
 if(!current(session)){drop('Local receiver lease expired. Audio stopped and cleared. Enable again locally; no commands replayed.',session);return;}
 session.watchTimer=setTimeout(()=>watchdog(session),Math.min(1000,session.deadline-performance.now()));
}
async function observe(session,state){
 if(!current(session))return;session.player.localChanged=true;
 if(session.busy){session.pendingObservation=state;return;}
 try{const r=await api('observe',{tab_id:tab,epoch:session.registration.epoch,expected_state_revision:session.player.revision,state},session);requireCurrent(session);session.player.revision=r.state_revision;session.player.localChanged=false;$('local').textContent=`${stateLabel(state)} · Sound unverified`;}
 catch(e){if(local===session)drop('Media state acknowledgment unavailable. Audio stopped and cleared; registration expires automatically.',session);}
}
async function tick(session){
 if(!current(session)){if(local===session)watchdog(session);return;}if(session.busy)return;session.busy=true;
 try{
  const started=performance.now();
  await api('heartbeat',{tab_id:tab,epoch:session.registration.epoch},session);requireCurrent(session);
  session.deadline=started+LOCAL_LEASE_MS; // Never renew from a late/expired response.
  const {event}=await api('claim',{tab_id:tab,epoch:session.registration.epoch},session);requireCurrent(session);
  if(event){const status=await session.player.deliver(event,()=>current(session));requireCurrent(session);
   if(status){const ack=await api('receipt',{tab_id:tab,epoch:session.registration.epoch,delivery_id:event.delivery_id,status},session);requireCurrent(session);session.player.revision=ack.state_revision;$('local').textContent=`${stateLabel(status)} · Sound unverified`;}
  }
 }catch(e){if(local===session){drop('Receiver disconnected. Audio stopped and cleared. Enable again locally; commands are not replayed.',session);note(e.message);}}
 finally{session.busy=false;if(current(session)&&session.pendingObservation){const state=session.pendingObservation;session.pendingObservation=null;await observe(session,state);}if(current(session))session.tickTimer=setTimeout(()=>tick(session),2000);}
}
const target=()=>outputs.find(x=>x.id===$('target').value);
function render(){const r=target();$('state').textContent=r?`${r.availability} · ${stateLabel(r.media_state)}${r.delivery_state!=='none'?' · '+stateLabel(r.delivery_state):''} · Sound unverified`:'No enabled browser selected';$('track').replaceChildren();for(const [i,e]of(r?.queue||[]).entries())$('track').add(new Option(`${i+1}. ${e.title||'Untitled track'}${e.artist?' · '+e.artist:''}`,String(i)));for(const id of ['append','replace'])$(id).disabled=controllerBusy||!r||!selection;for(const id of ['play','pause','stop'])$(id).disabled=controllerBusy||!r||r.delivery_state!=='none'||(id==='play'&&!r.queue.length);}
async function refresh(){const attempt=generation;const old=$('target').value;const data=await api('status');if(attempt!==generation)return data;outputs=data.outputs;$('target').replaceChildren(new Option('Choose an enabled browser',''));for(const r of outputs)$('target').add(new Option(r.name,r.id));$('target').value=outputs.some(x=>x.id===old)?old:'';render();$('arm').disabled=!!local||arming;return data;}
async function command(path,body){if(controllerBusy)return;controllerBusy=true;render();try{const result=await api(path,body);note(result.status==='queue_prepared'?'Queue prepared. Playback unchanged.':`Request ${result.status}. Sound is unverified.`);await refresh();}catch(e){note(`${e.message} No automatic retry.`);}finally{controllerBusy=false;render();}}
$('arm').onclick=async()=>{
 if(local||arming)return;const attempt=++generation;arming=true;$('arm').disabled=true;let player;
 try{
  const audio=new Audio();if(!audio.canPlayType('audio/mpeg'))throw Error('This browser does not report audio support');
  const data=await refresh();if(attempt!==generation)return;
  player=new BrowserReceiver({audio,origin:location.origin,instance:data.library_instance});
  const started=performance.now();const registration=await api('arm',{tab_id:tab,name:$('name').value,library_instance:data.library_instance,local_arm:true,media_ready:true});
  if(attempt!==generation){player.disarm();return;}
  player.arm(registration.epoch);
  const session={registration,player,generation:attempt,deadline:started+LOCAL_LEASE_MS,aborters:new Set(),busy:false,pendingObservation:null};
  local=session;
  audio.onended=()=>observe(session,'ended');audio.onerror=()=>{if(!player.delivering)observe(session,'error_unknown');};audio.onpause=()=>{if(!player.delivering&&!audio.ended)observe(session,'paused_local');};
  audio.onplaying=()=>{if(!current(session))clearPlayer(player);};
  $('disconnect').disabled=false;$('arm').disabled=true;$('local').textContent='Enabled for owner commands. Playback requires explicit Play; browser policy may block it.';
  watchdog(session);await refresh();if(current(session))session.tickTimer=setTimeout(()=>tick(session),0);
 }catch(e){if(attempt===generation){if(player&&!local)player.disarm();drop('Disabled. Audio stopped and cleared. No automatic retry.');note(e.message);}}
 finally{if(attempt===generation)arming=false;}
};
$('disconnect').onclick=async()=>{const session=local;drop('Disconnected locally. Audio stopped and cleared.');if(session)try{await api('disconnect',{tab_id:tab,epoch:session.registration.epoch});await refresh();}catch(e){note('Disconnect receipt unavailable; registration expires automatically.');}};
$('refresh').onclick=()=>refresh().catch(e=>note(e.message));$('target').onchange=render;
$('find').onclick=async()=>{try{const data=await api('search?q='+encodeURIComponent($('search').value));$('results').replaceChildren();for(const [kind,rows]of[['track',data.songs||[]],['album',data.albums||[]]])for(const row of rows){const b=document.createElement('button');b.type='button';b.textContent=`${kind==='album'?'Album':'Track'} · ${row.title||row.name||'Untitled'}${row.artist?' · '+row.artist:''}`;b.onclick=()=>{selection=kind==='album'?{kind:'album',id:row.id}:{kind:'tracks',ids:[row.id]};$('selection').textContent=b.textContent;render();};$('results').append(b);}if(!(data.songs?.length||data.albums?.length))note('No Library matches. Use the Library import workflow.');}catch(e){note(e.message);}};
for(const mode of ['append','replace'])$(mode).onclick=()=>{const r=target();if(r&&selection)command('queue',{receiver_id:r.id,epoch:r.epoch,expected_queue_revision:r.queue_revision,operation_id:newId(),selection,mode});};
for(const [id,action]of[['play','play_track'],['pause','pause'],['stop','stop']])$(id).onclick=()=>{const r=target();if(r)command('command',{receiver_id:r.id,epoch:r.epoch,expected_queue_revision:r.queue_revision,expected_state_revision:r.state_revision,operation_id:newId(),action,index:action==='play_track'?Number($('track').value):null,explicit_intent:true});};
root.addEventListener('pagehide',()=>{
 const session=local;drop('Page closed. Receiver disabled.');
 if(session)api('disconnect',{tab_id:tab,epoch:session.registration.epoch}).catch(()=>{});
});
refresh().catch(e=>note(e.message));
})(typeof globalThis!=='undefined'?globalThis:this);
