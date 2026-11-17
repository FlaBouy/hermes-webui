/* Watch GUI audio: explicit Play, or page-live pending→ready after trusted Enable. Never replay hydration/history. */
(() => {
  'use strict';
  const UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
  const SHA=/^[0-9a-f]{64}$/;
  const STATES=new Set(['awaiting_play','ready','preparing','received','playing','segment_completed','completed','paused','failed']);
  const MAX_AUDIO=2*1024*1024;
  function outputFor(turn) {
    const o=turn?.output;
    return turn?.profile==='biggy'&&UUID.test(turn.request_id||'')&&/^[A-Za-z0-9_-]{6,128}$/.test(turn.session_id||'')
      &&typeof turn.reply==='string'&&o&&['phone','gui'].includes(o.destination)&&['phone','gui'].includes(o.preference)
      &&Number.isSafeInteger(o.revision)&&o.revision>=0&&['capable','preference_control','gui_creation_enabled','gui_control','gui_attempt_consumed'].every(k=>typeof o[k]==='boolean')
      &&STATES.has(o.gui_state)&&(o.gui_playback_id===undefined||o.gui_playback_id===''||UUID.test(o.gui_playback_id))?o:null;
  }
  function readiness(turn,env) {
    const o=outputFor(turn);
    if(env.hidden())return 'page_hidden';
    if(env.context().profile!=='biggy')return 'biggy_profile_required';
    if(!o)return 'watch_context_unavailable';
    // A fixed marker is read from THIS qualified projection only. It never
    // substitutes for the unchanged server owner/origin/CSRF/grant checks.
    if(o.gui_request_transport!==undefined&&!['session_csrf','owner_serve'].includes(o.gui_request_transport))return 'owner_session_required';
    if(env.csrf())return 'ready';
    return o.gui_request_transport==='owner_serve'?'ready':'owner_csrf_required';
  }
  function choiceMessage(s) {
    if(s.unavailableReason==='page_hidden')return 'Return to Biggy to change audio output.';
    if(s.unavailableReason==='biggy_profile_required')return 'Open Biggy to change audio output.';
    if(!s.available)return 'Audio controls unavailable. Reopen Biggy.';
    const reason=s.output?.preference_unavailable_reason;
    if(reason==='watch_connection_required')return 'Approve the Watch connection to change output.';
    if(reason==='watch_context_unavailable')return 'Audio output is unavailable for this conversation.';
    if(!s.canChoose)return 'Open your Biggy owner connection to change output.';
    if(!s.output?.capable)return 'GUI audio is unavailable from this phone.';
    if(!s.output?.gui_creation_enabled)return 'GUI audio is unavailable. Choose Phone.';
    return '';
  }
  function playbackMessage(message) {
    return ({
      'Claiming GUI output · reply retained':'Preparing audio…',
      'Preparing GUI audio · reply retained':'Preparing audio…',
      'GUI audio verified · waiting for playback':'Audio ready.',
      'Audio ready · press Play in GUI to allow playback':'Press Play to allow audio.',
      'Playing in GUI':'Playing…',
      'GUI audio ended · confirming completion':'Finishing…',
      'GUI segment ended · confirming delivery':'Finishing…',
      'GUI playback completed':'Finished.',
      'GUI playback paused · reply retained':'Audio paused.',
      'GUI audio stopped · reply retained':'Audio stopped.',
      'GUI unavailable · stopped · reply retained':'Playback unavailable for this saved reply.',
      'GUI playback failed · reply retained':'Playback unavailable for this saved reply.',
      'GUI unavailable · reply retained':'Playback unavailable for this saved reply.',
      'GUI authority unavailable · playback stopped · reply retained':'Playback permission unavailable. Audio stopped.',
      'Stopped locally · server cleanup unconfirmed · reply retained':'Audio stopped. Stop confirmation unavailable.',
      'Conversation changed · GUI playback stopped · reply retained':'Conversation changed. Audio stopped.',
      'Connection lost · GUI playback stopped · reply retained':'Connection lost. Audio stopped.'
    })[message]||message;
  }
  async function digest(crypto,bytes) {
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
  }
  function createPlayer(env) {
    let turn=null,active=null,local=null,disposed=false,armed=null;
    const observed=new Set();let eligible=null;
    const consumed=new Set(),clientId=env.crypto.randomUUID();
    const contextKey=()=>JSON.stringify(env.context());
    const securityKey=()=>JSON.stringify([outputFor(turn)?.gui_request_transport||(env.csrf()?'session_csrf':'unavailable'),turn?.session_id]);
    const requestReady=()=>readiness(turn,env)==='ready';
    const notify=()=>env.changed?.(snapshot());
    const common=a=>({request_id:a.rid,session_id:a.sid,playback_id:a.pid,client_id:clientId});
    function disarm() {
      if(armed)env.clearInterval(armed.monitor);
      armed=null;eligible=null;
    }
    function armUsable() {
      return !!armed&&!disposed&&!env.hidden()&&env.context().profile==='biggy'&&env.context().visible===true
        &&contextKey()===armed.context&&env.csrf()===armed.csrf&&requestReady()&&securityKey()===armed.security;
    }
    function checkContext() {
      if((armed&&!armUsable())||(active&&!usable(active)))stop();
    }
    function enable(event) {
      if(event?.isTrusted!==true||disposed)return;
      if(armed){stop();return;}
      const o=outputFor(turn);
      if(!o?.preference_control||!o.capable||!o.gui_creation_enabled||o.preference!=='gui'||env.hidden()
        ||env.context().profile!=='biggy'||env.context().visible!==true||!requestReady()||(o.destination==='gui'&&!o.gui_control)||observed.size>=256)return;
      eligible=null;armed={context:contextKey(),csrf:env.csrf(),security:securityKey()};
      armed.monitor=env.setInterval(checkContext,500);notify();
    }
    function usable(a) {
      return !disposed&&active===a&&!a.cancelled&&!env.hidden()&&env.context().profile==='biggy'
        &&contextKey()===a.context&&env.csrf()===a.csrf&&requestReady()&&securityKey()===a.security&&env.now()<a.expires;
    }
    async function post(op,data,a,{timeout=8000,keepalive=false}={}) {
      const controller=new AbortController();
      const abort=()=>controller.abort();a?.abort.signal.addEventListener('abort',abort,{once:true});
      const timer=env.setTimeout(abort,timeout);
      const done=()=>{env.clearTimeout(timer);a?.abort.signal.removeEventListener('abort',abort);};
      try {
        if(a&&!usable(a))throw Error('inactive');
        const response=await env.fetch('/api/phone-watch/ptt/'+op,{method:'POST',credentials:'same-origin',redirect:'error',cache:'no-store',
          headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':env.csrf()},body:JSON.stringify(data),signal:controller.signal,keepalive});
        if(!response.ok)throw Error('unavailable');
        response._watchDone=done;return response;
      } catch(error){done();throw error;}
    }
    async function jsonPost(op,data,a,options){const response=await post(op,data,a,options);try{return await response.json();}finally{response._watchDone();}}
    function clearAudio(a) {
      if(a.audio){a.audio.onplaying=a.audio.onended=a.audio.onerror=a.audio.onpause=null;a.audio.pause();a.audio.removeAttribute('src');a.audio.load();}
      if(a.url){env.URL.revokeObjectURL(a.url);a.url=null;}
    }
    function finish(a,state,message,confirmed=false) {
      if(active!==a)return;
      // Silence and revoke local output before any remote cleanup is attempted.
      a.cancelled=true;clearAudio(a);a.abort.abort();env.clearInterval(a.monitor);active=null;
      local={rid:a.rid,state,message,confirmed};notify();
    }
    function retire(a) {
      // Exact old claimant only; a failed/ambiguous cleanup never becomes a retry.
      jsonPost('gui-retire',common(a),null,{keepalive:true,timeout:1500}).then(result=>{
        if(result.request_id!==a.rid||result.playback_id!==a.pid||result.destination!=='gui'||!['paused','completed','failed'].includes(result.state))throw Error('cleanup identity');
        if(local?.rid===a.rid){
          if(result.state==='paused')local={...local,confirmed:true,message:local.state==='failed'?'GUI unavailable · stopped · reply retained':'GUI audio stopped · reply retained'};
          else local={rid:a.rid,state:result.state,confirmed:true,message:result.state==='completed'?'GUI playback completed':'GUI playback failed · reply retained'};
          notify();
        }
      }).catch(()=>{
        if(local?.rid===a.rid&&!local.confirmed){local={...local,message:'Stopped locally · server cleanup unconfirmed · reply retained'};notify();}
      });
    }
    function stop(message='GUI playback paused · reply retained') {
      disarm();notify();
      let a=active;
      if(!a){
        const o=outputFor(turn);
        if(!o||o.destination!=='gui'||!o.gui_control||['paused','failed','completed'].includes(o.gui_state)||
          (!UUID.test(o.gui_playback_id||'')&&(o.gui_attempt_consumed||consumed.has(turn.request_id))))return;
        a={rid:turn.request_id,sid:turn.session_id,pid:o.gui_playback_id||env.crypto.randomUUID()};consumed.add(a.rid);
        local={rid:a.rid,state:'paused',message};notify();retire(a);return;
      }
      finish(a,'paused',message);retire(a);
    }
    function fail(a,message='GUI unavailable · reply retained') {if(active===a){disarm();finish(a,'failed',message);retire(a);}}
    async function authority(a) {
      if(!usable(a)){stop();return false;}
      if(a.checking)return true;
      a.checking=true;
      try {
        const r=await jsonPost('gui-authority',common(a),a,{timeout:1000});
        if(!usable(a))return false;
        if(r.active!==true||r.destination!=='gui'||r.request_id!==a.rid||r.playback_id!==a.pid||!Number.isSafeInteger(r.expires_at_ms)||r.expires_at_ms<=env.now())throw Error('authority');
        a.expires=Math.min(a.expires,r.expires_at_ms);return true;
      } catch(_){fail(a,'GUI authority unavailable · playback stopped · reply retained');return false;}
      finally {a.checking=false;}
    }
    function receipt(a,stage) {
      a.receipts=a.receipts.then(async()=>{
        if(!usable(a))throw Error('inactive');
        const result=await jsonPost('gui-playback',{...common(a),stage,sequence:++a.sequence},a,{timeout:1500});
        if(!usable(a))throw Error('inactive');
        if(result.destination!=='gui'||result.request_id!==a.rid||result.playback_id!==a.pid||
          !(result.state===stage||(stage==='segment_completed'&&result.state==='completed')))throw Error('receipt');
        return result;
      });
      return a.receipts;
    }
    async function bytes(response,a) {
      const length=response.headers.get('Content-Length');
      if(length!==null&&(!/^\d+$/.test(length)||Number(length)>MAX_AUDIO))throw Error('audio size');
      if(!response.body?.getReader)throw Error('bounded audio reader required');
      const reader=response.body.getReader(),parts=[];let count=0;
      try {
        while(true){const result=await reader.read();if(!usable(a))throw Error('inactive');if(result.done)break;
          count+=result.value.byteLength;if(count>MAX_AUDIO)throw Error('audio size');parts.push(result.value);}
      }catch(error){await reader.cancel().catch(()=>{});throw error;}
      if(!count||(length!==null&&count!==Number(length)))throw Error('audio size');
      const full=new Uint8Array(count);let offset=0;for(const part of parts){full.set(part,offset);offset+=part.byteLength;}return full;
    }
    async function tryAudio(a) {
      if(!usable(a)){stop();return;}
      a.waiting=false;local={rid:a.rid,state:'received',message:'GUI audio verified · waiting for playback'};notify();
      try {await a.audio.play();}
      catch(error){
        if(!usable(a))return;
        if(error?.name==='NotAllowedError'){
          a.waiting=true;local={rid:a.rid,state:'received',message:'Audio ready · press Play in GUI to allow playback'};notify();
        }else fail(a);
      }
    }
    async function segment(a,offset) {
      if(!usable(a))return;
      local={rid:a.rid,state:'preparing',message:'Preparing GUI audio · reply retained'};notify();
      const response=await post('gui-reply-audio',{...common(a),enrollment_epoch:a.enrollment,audio_sha256:a.requestAudio,current_epoch:a.epoch,offset},a,
        {timeout:Math.max(1,Math.min(75000,a.expires-env.now()))});
      try {
      const h=k=>response.headers.get('X-Biggy-'+k);
      const nextRaw=h('Next-Offset'),next=Number(nextRaw),audioHash=h('Audio-SHA256');
      if(response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase()!=='audio/mpeg'||
        h('Request')!==a.rid||h('Playback')!==a.pid||h('Conversation')!==a.sid||h('Epoch')!==a.epoch||h('Reply-SHA256')!==a.replyHash||
        h('Speaker')!=='biggy'||h('Voice-Profile')!=='austin'||h('Offset')!==String(offset)||!SHA.test(audioHash||'')||
        !/^(?:-1|0|[1-9]\d*)$/.test(nextRaw||'')||!Number.isSafeInteger(next)||(next!==-1&&!(next>offset&&next<=10000)))throw Error('audio identity');
      const buffer=await bytes(response,a);
      if(await digest(env.crypto,buffer)!==audioHash)throw Error('audio digest');
      response._watchDone(); // Fetch budget ends at verified bytes, before receipts or a gesture wait.
      if(!usable(a))return;
      await receipt(a,'received');
      if(!usable(a))return;
      clearAudio(a);a.url=env.URL.createObjectURL(new env.Blob([buffer],{type:'audio/mpeg'}));a.audio=new env.Audio();
      a.playing=false;a.audio.preload='none';a.audio.src=a.url;
      a.audio.onplaying=()=>{
        if(!usable(a)){stop();return;}
        if(a.playing)return;a.playing=true;
        local={rid:a.rid,state:'playing',message:'Playing in GUI'};notify();
        receipt(a,'playing').catch(()=>fail(a));
      };
      a.audio.onended=async()=>{
        if(!usable(a)||!a.playing)return;
        a.playing=false;a.finalizing=next===-1;
        local={rid:a.rid,state:'segment_completed',message:next===-1?'GUI audio ended · confirming completion':'GUI segment ended · confirming delivery'};notify();
        try {
          const result=await receipt(a,'segment_completed');
          if(!usable(a))return;
          if(next===-1){if(result.state!=='completed')throw Error('completion');finish(a,'completed','GUI playback completed',true);}
          else {if(result.state!=='segment_completed')throw Error('segment');await segment(a,next);}
        }catch(_){fail(a);}
      };
      a.audio.onerror=()=>fail(a);
      a.audio.onpause=()=>{if(usable(a)&&!a.audio.ended&&!a.waiting)stop();};
      await tryAudio(a);
      } finally {response._watchDone();}
    }
    async function play(event) {
      if(event?.isTrusted!==true||disposed)return;
      return start();
    }
    // Private entry: update may invoke only after consuming this page's observed pending identity.
    async function start() {
      if(disposed)return;
      if(active){if(active.waiting&&usable(active))await tryAudio(active);return;}
      const o=outputFor(turn);
      if(!o||o.destination!=='gui'||!o.gui_control||!o.capable||!o.gui_creation_enabled||o.gui_attempt_consumed||consumed.has(turn.request_id)||!turn.reply||!['ready','completed'].includes(turn.stage)||env.hidden()||env.context().profile!=='biggy'||!requestReady())return;
      const a={rid:turn.request_id,sid:turn.session_id,pid:env.crypto.randomUUID(),context:contextKey(),csrf:env.csrf(),security:securityKey(),
        expires:env.now()+75000,abort:new AbortController(),sequence:0,receipts:Promise.resolve(),cancelled:false};
      active=a;consumed.add(a.rid);local={rid:a.rid,state:'preparing',message:'Claiming GUI output · reply retained'};notify();
      a.monitor=env.setInterval(()=>{if(!usable(a))stop();else if(a.claimed&&!a.finalizing)authority(a);},500);
      try {
        const replyHash=await digest(env.crypto,new TextEncoder().encode(turn.reply));
        const claim=await jsonPost('gui-play',{...common(a),reply_sha256:replyHash},a);
        if(!usable(a))return;
        if(claim.destination!=='gui'||claim.request_id!==a.rid||claim.playback_id!==a.pid||claim.reply_sha256!==replyHash||
          !SHA.test(claim.audio_sha256||'')||!['enrollment_epoch','current_epoch'].every(k=>typeof claim[k]==='string'&&claim[k].length>0&&claim[k].length<=128)||
          !Number.isSafeInteger(claim.expires_at_ms)||claim.expires_at_ms<=env.now())throw Error('claim identity');
        a.replyHash=replyHash;a.requestAudio=claim.audio_sha256;a.epoch=claim.current_epoch;a.enrollment=claim.enrollment_epoch;a.expires=Math.min(a.expires,claim.expires_at_ms);a.claimed=true;
        if(await authority(a))await segment(a,0);
      }catch(_){fail(a);}
    }
    function snapshot() {
      const o=outputFor(turn),same=local?.rid===turn?.request_id,own=active?.rid===turn?.request_id;
      const unavailableReason=readiness(turn,env);
      const accessible=!disposed&&unavailableReason==='ready';
      return {output:o,state:same?local.state:o?.gui_state,message:same?local.message:null,available:accessible,unavailableReason:accessible?null:unavailableReason,playUnavailableReason:!accessible?unavailableReason:o?.destination!=='gui'?'reply_selected_phone':!o.gui_control?'gui_controller_required':!o.capable?'phone_capability_required':!o.gui_creation_enabled?'gui_creation_disabled':null,canChoose:accessible&&o?.preference_control,
        armed:armUsable(),canEnable:!!(accessible&&env.context().visible===true&&o?.preference_control&&o.capable&&o.gui_creation_enabled&&o.preference==='gui'&&(o.destination!=='gui'||o.gui_control)&&observed.size<256),
        playing:!!(own&&active.playing),waiting:!!(own&&active.waiting),
        canPlay:!!(accessible&&o&&o.destination==='gui'&&o.gui_control&&o.capable&&o.gui_creation_enabled&&turn.reply&&
          ((!o.gui_attempt_consumed&&!consumed.has(turn.request_id)&&['ready','completed'].includes(turn.stage))||(own&&active.waiting))),
        canStop:!!(own||(accessible&&o&&o.destination==='gui'&&o.gui_control&&!['paused','failed','completed'].includes(o.gui_state)&&
          (UUID.test(o.gui_playback_id||'')||(!o.gui_attempt_consumed&&!consumed.has(turn.request_id))))),
        active:!!active};
    }
    function update(view) {
      checkContext();
      if(active&&(view?.request_id!==active.rid||view?.session_id!==active.sid||view?.reply!==turn?.reply))stop('Conversation changed · GUI playback stopped · reply retained');
      const prior=outputFor(turn),next=outputFor(view);
      if(turn?.request_id===view?.request_id&&prior&&next&&next.revision<prior.revision)view={...view,output:{...next,preference:prior.preference,revision:prior.revision}};
      turn=view;
      if(active&&!usable(active))stop();
      // Page memory records every observed ID, including the initial hydrated view.
      // Never evict an old ID into eligibility: reaching the bound disables automatic audio.
      const rid=view?.request_id,fresh=UUID.test(rid||'')&&!observed.has(rid);
      if(fresh){if(observed.size>=256)disarm();else observed.add(rid);}
      if(armed&&(!armUsable()||!next||!next.preference_control||next.preference!=='gui'||!next.capable||!next.gui_creation_enabled||(next.destination==='gui'&&!next.gui_control)))disarm();
      if(fresh&&armUsable()&&next?.destination==='gui'&&next.gui_control&&!next.gui_attempt_consumed&&['received','processing'].includes(view.stage))
        eligible={rid,sid:view.session_id};
      if(eligible&&(rid!==eligible.rid||view.session_id!==eligible.sid||!next||next.destination!=='gui'||next.gui_attempt_consumed||['failed','paused','completed'].includes(view.stage)))eligible=null;
      const autoReady=!!(armUsable()&&eligible&&next?.destination==='gui'&&next.gui_control&&view.stage==='ready'&&view.reply&&next.gui_state==='awaiting_play'&&!active&&!consumed.has(rid));
      // A terminal server receipt can arrive after this page lost a cleanup/receipt ACK.
      // Reconcile text only; this never recreates a claim, buffer, or playback.
      if(!active&&local?.rid===view?.request_id&&next&&['completed','failed'].includes(next.gui_state))
        local={rid:view.request_id,state:next.gui_state,confirmed:true,message:next.gui_state==='completed'?'GUI playback completed':'GUI playback failed · reply retained'};
      if(active&&next&&['failed','completed','paused'].includes(next.gui_state)){if(next.gui_state!=='completed')disarm();finish(active,next.gui_state,next.gui_state==='completed'?'GUI playback completed':next.gui_state==='failed'?'GUI playback failed · reply retained':'GUI playback paused · reply retained',true);}
      else if(active&&(!next||next.destination!=='gui'||!next.gui_control||!next.gui_creation_enabled))stop();
      notify();
      if(autoReady){eligible=null;void start();} // Same existing claim/hash/custody/audio path; no synthetic gesture.
    }
    async function preference(destination,event) {
      const o=outputFor(turn),view=turn;
      if(event?.isTrusted!==true||disposed||env.hidden()||env.context().profile!=='biggy'||!o?.preference_control||!requestReady()||!['phone','gui'].includes(destination)||
        (destination==='gui'&&(!o.capable||!o.gui_creation_enabled)))return false;
      try {
        const result=await jsonPost('output-preference',{request_id:view.request_id,session_id:view.session_id,destination,expected_revision:o.revision});
        if(result.preference!==destination||result.revision!==o.revision+1||result.applies_to!=='future_requests')throw Error('preference');
        if(turn?.request_id===view.request_id){turn={...turn,output:{...turn.output,preference:result.preference,revision:result.revision}};notify();}return true;
      }catch(_){return false;}
    }
    return {play,stop,enable,update,snapshot,preference,dispose(){stop();disposed=true;},checkContext};
  }
  function mount(root,options={}) {
    const doc=root.ownerDocument,win=doc.defaultView;
    const label=doc.createElement('label'),select=doc.createElement('select'),future=doc.createElement('span'),current=doc.createElement('p'),notice=doc.createElement('p');
    label.textContent='Audio output ';select.setAttribute('aria-label','Audio output for future Watch replies');
    for(const [value,text]of [['phone','Phone'],['gui','GUI']]){const o=doc.createElement('option');o.value=value;o.textContent=text;select.append(o);}
    label.append(select);future.textContent='For new replies';current.hidden=true;
    const actions=doc.createElement('div'),play=doc.createElement('button'),stop=doc.createElement('button');play.type=stop.type='button';play.textContent='Play';stop.textContent='Stop';
    const enable=doc.createElement('button'),automatic=doc.createElement('p');enable.type='button';enable.setAttribute('aria-pressed','false');automatic.setAttribute('role','status');automatic.setAttribute('aria-live','polite');
    const choiceStatus=doc.createElement('p');choiceStatus.setAttribute('role','status');choiceStatus.setAttribute('aria-live','polite');choiceStatus.id='biggy-watch-output-choice-'+win.crypto.randomUUID();select.setAttribute('aria-describedby',choiceStatus.id);
    actions.append(play,stop,enable);root.className='biggy-watch-output';root.setAttribute('role','group');root.setAttribute('aria-label','Watch reply audio output');
    notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');root.append(label,future,current,notice,actions,automatic,choiceStatus);
    let changing=false;
    const labels={awaiting_play:'Ready to play.',ready:'Preparing audio…',preparing:'Preparing audio…',received:'Audio ready.',playing:'Playing…',segment_completed:'Finishing…',completed:'Finished.',paused:'Audio paused.',failed:'Playback unavailable for this saved reply.'};
    const player=createPlayer({fetch:win.fetch.bind(win),crypto:win.crypto,Audio:win.Audio,Blob:win.Blob,URL:win.URL,
      now:()=>Date.now(),setInterval:win.setInterval.bind(win),clearInterval:win.clearInterval.bind(win),setTimeout:win.setTimeout.bind(win),clearTimeout:win.clearTimeout.bind(win),
      hidden:()=>doc.hidden,context:options.context,csrf:()=>win.__HERMES_CONFIG__?.csrfToken||'',changed:s=>{
        const o=s.output;select.value=o?.preference||'phone';select.disabled=changing||!s.canChoose;
        select.options[1].disabled=!o?.capable||!o?.gui_creation_enabled;
        choiceStatus.textContent=choiceMessage(s);choiceStatus.hidden=!choiceStatus.textContent;
        current.textContent='';
        play.disabled=!s.canPlay;stop.disabled=!s.canStop;
        enable.disabled=!s.armed&&!s.canEnable;enable.textContent=s.armed?'Disable auto-read':'Enable auto-read';enable.setAttribute('aria-pressed',String(s.armed));
        automatic.textContent=s.armed?'Auto-read on · new replies.':'Auto-read off.';
        notice.textContent=playbackMessage(s.message)||(o?.destination==='phone'?'Phone audio.':
          !s.available?choiceMessage(s):!o?.gui_control?'Playback unavailable for this saved reply.':!o?.capable||!o?.gui_creation_enabled?'GUI audio unavailable.':
          o.gui_attempt_consumed&&!s.active&&!['completed','paused','failed'].includes(s.state)?'Playback unavailable for this saved reply.':labels[s.state]||'GUI audio unavailable.');
      }});
    enable.addEventListener('click',event=>player.enable(event));
    play.addEventListener('click',event=>player.play(event));stop.addEventListener('click',event=>{if(event.isTrusted)player.stop();});
    select.addEventListener('change',async event=>{if(changing)return;changing=true;select.disabled=true;const ok=await player.preference(select.value,event);changing=false;player.update(options.turn());if(!ok)notice.textContent='Audio output was not changed. Refresh and try again.';});
    const check=()=>player.checkContext(),hide=()=>{if(doc.hidden)player.stop();},leave=()=>player.stop(),offline=()=>player.stop('Connection lost · GUI playback stopped · reply retained');
    doc.addEventListener('visibilitychange',hide);win.addEventListener('pagehide',leave);win.addEventListener('offline',offline);
    player.update(options.turn());
    return {update:player.update,dispose(){player.dispose();doc.removeEventListener('visibilitychange',hide);win.removeEventListener('pagehide',leave);win.removeEventListener('offline',offline);root.remove();},checkContext:check};
  }
  const api={createPlayer,outputFor,choiceMessage,readiness,mount};
  if(typeof module!=='undefined')module.exports=api;
  if(typeof window!=='undefined')window.BiggyWatchOutput=api;
})();
