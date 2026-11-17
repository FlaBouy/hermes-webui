/* Biggy API Voice: native GUI session + TEXT-only Realtime + Austin only. */
(function (root) {
  'use strict';
  // Pure state seam used by offline adversarial tests as well as the GUI.
  class Delivery {
    constructor(id) { this.id=id; this.text=''; this.queued=0; this.heard=''; this.stopped=false; this.done=false; }
    segments(final=false) {
      const parts=[];
      while(this.queued<this.text.length) {
        const tail=this.text.slice(this.queued), m=tail.match(/[.!?](?:\s|$)|\n/);
        const size=m?m.index+m[0].length:final?tail.length:0;
        if(!size)break;
        const start=this.queued; this.queued+=size; parts.push({start,text:tail.slice(0,size)});
      }
      return parts;
    }
    played(part) {
      if(this.stopped || part.start!==this.heard.length)return false;
      this.heard+=part.text;return true;
    }
    receipt(state) {return {turn_id:this.id,text:this.text,heard:this.heard,state};}
  }
  const explicitWork=text=>/^\s*(?:(?:hey\s+)?bigg(?:y|ie)\s*[,!:]?\s*)?(?:ask|have)\s+ARGUS\b/i.test(text);
  if(typeof module!=='undefined'&&module.exports){module.exports={Delivery,explicitWork};return;}
  const $=id=>document.getElementById(id);
  let pc=null,dc=null,sender=null,mic=null,lease='',sid='',epoch=0,ready=false;
  let voiceOutput=true,yielding=false,heartbeatBusy=false;
  let turn=null,chain=Promise.resolve(),write=Promise.resolve(),heartbeat=null,poll=null;
  let abortSpeech=null,stopAudio=null,audio=null,connecting=false,capture=null;
  let silentTrack=null,silentContext=null,silentOsc=null;
  let nativeSend=null,installed=false,ending=false,inputQueue=Promise.resolve(),pendingHandoff=null,resultPlayback=null;
  const inputIds=new Set();let holdWanted=false,inputCapture=false,captureGeneration=0,captureError='';const captureItems=new Map();let captureOrder=[],captureTexts=new Map(),captureSpeaking=false,captureFinalize=null,captureDeadline=null;const capturePending=new Set();
  const guiState=()=>typeof S!=='undefined'?S:root.S;
  const isBiggy=()=>{const state=guiState(),profile=state?.activeProfile;return String(profile||state?.session?.profile||'').toLowerCase()==='biggy';};
  const usesOpenCode=()=> (guiState()?.session?.agent_runtime||$('biggyConversationRuntime')?.value)==='opencode';
  const currentSid=()=>String(root.biggyWorkspaceParentSessionId?.()||guiState()?.session?.session_id||'');
  const status=text=>{const label=$('gptVoiceLabel');if(label)label.textContent=text;};
  const bound=(mine=epoch)=>mine===epoch&&!!lease&&currentSid()===sid;
  const api=async(op,body={},identity={lease,sid})=>{
    const result=await root.api('/api/biggy/realtime/'+op,{method:'POST',retries:0,
      timeoutMs:op==='handoff'?185000:25000,timeoutToast:false,body:JSON.stringify({...body,lease:identity.lease,session_id:identity.sid})});
    if(result?.error)throw Error(result.error);return result;
  };
  function sendEvent(event){if(!dc||dc.readyState!=='open')throw Error('Voice connection is closed.');dc.send(JSON.stringify(event));}
  function stopPlayback(){
    abortSpeech?.abort();abortSpeech=null;stopAudio?.();stopAudio=null;
    if(audio){audio.pause();audio.removeAttribute('src');audio.load();}
  }
  function renderDraft(owner){
    if(owner!==turn||owner.stopped||!bound())return;
    const state=guiState();
    if(!state?.session||state.session.session_id!==sid||!Array.isArray(state.messages))return;
    // This is an ephemeral projection onto the existing visible conversation
    // lane. Backend history remains canonical; no browser history is submitted.
    const row=state.messages.find(item=>item.role==='assistant'&&item.biggy_realtime?.turn_id===owner.id);
    if(!row)return;
    row.content=owner.text+(owner.audible?'\n[Generated text; Austin playback pending]':'\n[Text response pending]');
    row._biggyApiVoiceDraft=true;
    root.__biggyPresentApiVoiceTurn?.(sid,owner.id);
  }
  async function refresh(mine=epoch,turnId=turn?.id){
    if(turn&&turn.id!==turnId)return;
    if(bound(mine)&&typeof root.loadSession==='function')await root.loadSession(sid,{force:true,externalRefreshReason:'biggy-api-voice'});
    if(turn&&turn.id!==turnId)return;
    if(bound(mine)&&turnId)root.__biggyPresentApiVoiceTurn?.(sid,turnId);
  }
  function enqueue(part,owner,mine){
    chain=chain.then(async()=>{
      if(!bound(mine)||owner.stopped||owner!==turn)return;
      const requestAbort=new AbortController();abortSpeech=requestAbort;
      // Existing api() owns CSRF; speech needs bytes, so use authenticated fetch
      // with the same CSRF token getter used by the native wrapper.
      const headers={'Content-Type':'application/json'};
      const csrf=root.__HERMES_CONFIG__?.csrfToken;
      if(csrf)headers['X-Hermes-CSRF-Token']=csrf;
      const response=await fetch('/api/biggy/realtime/speech',{method:'POST',credentials:'same-origin',headers,
        body:JSON.stringify({session_id:sid,lease,turn_id:owner.id,text:part.text}),signal:requestAbort.signal});
      if(!response.ok)throw Error('Austin speech unavailable. No alternate voice used.');
      const bytes=await response.blob();
      if(!bound(mine)||owner.stopped||owner!==turn)return;
      const url=URL.createObjectURL(bytes);
      try {
        await new Promise((resolve,reject)=>{
          let settled=false;
          const done=error=>{if(settled)return;settled=true;clearTimeout(timer);audio.onended=null;audio.onerror=null;stopAudio=null;error?reject(error):resolve();};
          const timer=setTimeout(()=>done(Error('Austin playback timed out.')),45000);
          stopAudio=()=>done();
          audio.onended=()=>{owner.played(part);done();};
          audio.onerror=()=>done(Error('Austin playback failed.'));
          audio.src=url;
          audio.play().catch(error=>done(error));
        });
      } finally {URL.revokeObjectURL(url);}
    }).catch(async()=>{
      if(bound(mine)&&turn===owner&&!owner.stopped){status('Austin failed; delivery is uncertain.');await finish('uncertain');}
    });
  }
  async function interrupt(){stopPlayback();if(turn)await finish('interrupted');}
  async function finish(state){
    const owner=turn;if(!owner||owner.stopped)return;
    owner.stopped=true;
    stopPlayback();
    try{if(dc?.readyState==='open'&&!owner.done)sendEvent({type:'response.cancel',...(owner.responseId?{response_id:owner.responseId}:{})});}catch{}
    const mine=epoch;
    // Stop accepting new input until canonical heard-context save succeeds.
    ending=true;
    try {
      write=api('finish',owner.receipt(state));await write;
      if(!bound(mine))return;
      turn=null;chain=Promise.resolve();ending=false;status('Austin · connected · microphone '+(mic?'on':'off'));await refresh(mine,owner.id);
    } catch {status('Delivery saving failed. Reconnect explicitly; nothing will be resent.');await disconnect(false);}
  }
  async function begin(text,inputId){
    if(!ready||!bound()||ending)return;
    if(inputId&&inputIds.has(inputId))return;
    if(turn)await finish('interrupted');
    if(!ready||!bound()||ending)return;
    if(inputId)inputIds.add(inputId);
    const mine=epoch,id='v_'+crypto.randomUUID().replaceAll('-','').slice(0,28);
    const owner=new Delivery(id);owner.audible=voiceOutput;turn=owner;status('Biggy is responding…');
    try {
      const saved=await api('begin',{turn_id:id,text,delivery_mode:owner.audible?'audio':'displayed'});
      if(!bound(mine)||turn!==owner)return;
      await refresh(mine);
      root.__biggyRevealConversationLaneForOutgoingTurn?.(sid);root.__biggyRenderArgusConversationLaneNow?.();
      // Out-of-band responses have NO provider conversation context. Every turn
      // receives only the canonical durable heard transcript, including this user.
      sendEvent({type:'response.create',response:{conversation:'none',metadata:{turn_id:id},
        output_modalities:['text'],input:saved.input}});
      return true;
    } catch {if(bound(mine)){status('Question was not resubmitted. Reconnect explicitly.');await disconnect(false);}}
  }
  function discardCapture(message){captureError=message;inputCapture=false;capturePending.clear();captureOrder=[];captureTexts.clear();clearTimeout(captureFinalize);clearTimeout(captureDeadline);status(message);}
  function submitCapture(mine=epoch,generation=captureGeneration){
    clearTimeout(captureFinalize);
    if(!bound(mine)||generation!==captureGeneration||holdWanted||captureSpeaking||capturePending.size||!captureTexts.size)return;
    const text=captureOrder.map(id=>captureTexts.get(id)||'').join(' ').trim(),id='capture_'+generation;
    captureOrder=[];captureTexts.clear();inputCapture=false;clearTimeout(captureDeadline);
    inputQueue=inputQueue.then(async()=>{await write;if(!bound(mine))return;
      if(explicitWork(text))await delegate(text);else await begin(text,id);
    }).catch(()=>disconnect());
  }
  function scheduleCapture(){
    const mine=epoch,generation=captureGeneration;
    clearTimeout(captureFinalize);captureFinalize=setTimeout(()=>submitCapture(mine,generation),200);
  }
  function onEvent(event,mine){
    if(!bound(mine))return;
    if(event.type==='input_audio_buffer.speech_started'){
      if(mic&&inputCapture){captureSpeaking=true;
        if(!event.item_id){discardCapture('Speech identity is unavailable. Hold to speak again.');return;}
        captureItems.set(event.item_id,captureGeneration);capturePending.add(event.item_id);if(!captureOrder.includes(event.item_id))captureOrder.push(event.item_id);
        if(turn)finish('interrupted');}return;
    }
    if(event.type==='input_audio_buffer.speech_stopped'){
      captureSpeaking=false;
      if(inputCapture){
        if(!event.item_id){discardCapture('Speech identity is unavailable. Hold to speak again.');return;}
        if(!captureOrder.includes(event.item_id))captureOrder.push(event.item_id);
        captureItems.set(event.item_id,captureGeneration);capturePending.add(event.item_id);
      }
      scheduleCapture();return;
    }
    if(event.type==='input_audio_buffer.committed'){
      if(inputCapture&&event.item_id){captureItems.set(event.item_id,captureGeneration);capturePending.add(event.item_id);if(!captureOrder.includes(event.item_id))captureOrder.push(event.item_id);}return;
    }
    if(event.type==='conversation.item.input_audio_transcription.completed'){
      if(inputCapture&&captureItems.get(event.item_id)===captureGeneration&&!inputIds.has(event.item_id)){
        if(!event.transcript?.trim()){discardCapture('Speech transcript was empty. Hold to speak again.');return;}
        inputIds.add(event.item_id);capturePending.delete(event.item_id);captureTexts.set(event.item_id,event.transcript);scheduleCapture();
      }return;
    }
    if(event.type==='conversation.item.input_audio_transcription.failed'){
      if(captureItems.get(event.item_id)===captureGeneration)discardCapture('Speech transcription failed. Hold to speak again.');return;
    }
    const owner=turn;if(!owner||owner.stopped)return;
    if(event.type==='response.created'){
      if(event.response?.metadata?.turn_id!==owner.id)return;
      owner.responseId=event.response.id;return;
    }
    if(event.response_id&&event.response_id!==owner.responseId)return;
    if(event.type==='response.output_text.delta'){
      owner.text+=event.delta||'';if(owner.audible)for(const part of owner.segments())enqueue(part,owner,mine);
      status('Austin · responding');renderDraft(owner);
    }
    if(event.type==='response.done'&&event.response?.id===owner.responseId){
      owner.done=true;
      if(event.response.status!=='completed'){finish('uncertain');return;}
      if(!owner.audible){finish('displayed');return;}
      for(const part of owner.segments(true))enqueue(part,owner,mine);
      chain.then(()=>{if(bound(mine)&&turn===owner&&!owner.stopped)finish(owner.heard===owner.text?'completed':'uncertain');});
    }
    if(event.type==='error'){status('API error; response was not replayed.');finish('uncertain');}
  }
  async function disconnect(save=true,releaseOwner=true){
    if(save&&turn&&!turn.stopped)await finish('interrupted');
    const identity={lease,sid};epoch++;ready=false;lease='';sid='';connecting=false;capture=null;holdWanted=false;inputCapture=false;captureGeneration++;captureItems.clear();capturePending.clear();captureOrder=[];captureTexts.clear();captureSpeaking=false;clearTimeout(captureFinalize);clearTimeout(captureDeadline);
    clearInterval(heartbeat);clearInterval(poll);heartbeat=null;poll=null;
    stopPlayback();if(turn)turn.stopped=true;turn=null;chain=Promise.resolve();ending=false;
    mic?.getTracks().forEach(track=>track.stop());mic=null;
    if(dc){dc.onmessage=null;dc.onclose=null;dc.close();dc=null;}
    if(pc){pc.onconnectionstatechange=null;pc.close();pc=null;}sender=null;
    silentTrack?.stop();silentTrack=null;try{silentOsc?.stop();}catch{}silentOsc=null;
    silentContext?.close().catch(()=>{});silentContext=null;
    root.__biggyApiVoiceActive=false;$('btnGptVoice')?.setAttribute('aria-pressed','false');status('Austin · disconnected');
    const bar=$('gptVoiceBar');if(bar)bar.style.display='none';
    if(identity.lease&&releaseOwner)await api('release',{},identity).catch(()=>{});
  }
  async function connect(options={}){
    if(ready||connecting||pendingHandoff)return;
    voiceOutput=options.audio!==false;
    const target=currentSid();if(!target)throw Error('Select an existing Biggy conversation.');
    if(guiState()?.busy||guiState()?.activeStreamId||root.__biggyV6VoicePending)throw Error('Wait for the current Biggy turn to finish.');
    connecting=true;const mine=++epoch;sid=target;
    const bar=$('gptVoiceBar');if(bar)bar.style.display='';status('Connecting Austin…');
    try {
      const token=await api('claim',{}, {lease:'',sid:target});
      if(mine!==epoch||currentSid()!==target){await api('release',{}, {lease:token.lease,sid:target});return;}
      lease=token.lease;
      const peer=new RTCPeerConnection();pc=peer;const audioSender=peer.addTransceiver('audio',{direction:'sendrecv'}).sender;sender=audioSender;
      const Context=root.AudioContext||root.webkitAudioContext;
      if(Context){const context=new Context();silentContext=context;await context.resume();
        if(!bound(mine)){await context.close();return;}
        const destination=context.createMediaStreamDestination(),gain=context.createGain();
        gain.gain.value=0;silentOsc=context.createOscillator();silentOsc.connect(gain);gain.connect(destination);silentOsc.start();
        silentTrack=destination.stream.getAudioTracks()[0];await audioSender.replaceTrack(silentTrack);if(!bound(mine))return;}
      peer.ontrack=()=>{}; // Never attach OpenAI audio to an output device.
      const channel=peer.createDataChannel('oai-events');dc=channel;
      const opened=new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>reject(Error('Voice connection timed out.')),20000);
        channel.onopen=()=>{clearTimeout(timer);resolve();};
        channel.onerror=()=>{clearTimeout(timer);reject(Error('Voice connection failed.'));};
      });opened.catch(()=>{});
      channel.onmessage=e=>{try{onEvent(JSON.parse(e.data),mine);}catch{status('Voice event could not be handled.');disconnect();}};
      channel.onclose=()=>{if(bound(mine))disconnect();};
      const offer=await peer.createOffer();await peer.setLocalDescription(offer);
      const response=await fetch('https://api.openai.com/v1/realtime/calls',{method:'POST',
        headers:{Authorization:'Bearer '+token.value,'Content-Type':'application/sdp'},body:offer.sdp,signal:AbortSignal.timeout(20000)});
      if(!response.ok)throw Error('Voice provider refused connection.');
      if(!bound(mine))return;
      await peer.setRemoteDescription({type:'answer',sdp:await response.text()});await opened;
      if(!bound(mine))return;
      ready=true;connecting=false;root.__biggyApiVoiceActive=voiceOutput;$('btnGptVoice')?.setAttribute('aria-pressed',voiceOutput?'true':'false');
      peer.onconnectionstatechange=()=>{if(bound(mine)&&['disconnected','failed','closed'].includes(peer.connectionState))disconnect();};
      heartbeat=setInterval(async()=>{
        if(heartbeatBusy||yielding)return;
        if(!bound(mine)){disconnect();return;}
        heartbeatBusy=true;
        try{const result=await api('heartbeat');if(bound(mine)&&result.yield_nonce)await yieldPhysical(result.yield_nonce,mine);}
        catch{if(bound(mine))disconnect();}finally{heartbeatBusy=false;}
      },500);
      poll=setInterval(()=>{if(currentSid()!==sid)disconnect();},400);
      status('Austin · connected · microphone off');
    } catch(error){if(mine===epoch){await disconnect();status(error.message);const errorBar=$('gptVoiceBar');if(errorBar)errorBar.style.display='';root.showToast?.(error.message);}}
  }
  async function yieldPhysical(nonce,mine){
    if(!bound(mine)||yielding)return;
    yielding=true;const identity={lease,sid};holdWanted=false;
    mic?.getTracks().forEach(track=>track.stop());mic=null;stopPlayback();
    try{
      if(turn)await finish('interrupted');
      if(!bound(mine)||turn)throw Error('Previous voice context did not settle.');
      await disconnect(false,false);
      await api('yield-ack',{yield_nonce:nonce},identity);
      status('CENTER owns this turn. Voice resumes only on your next explicit action.');
      const bar=$('gptVoiceBar');if(bar)bar.style.display='';
    }catch{status('CENTER transfer could not settle safely; nothing was resent.');}
    finally{yielding=false;}
  }
  async function microphone(requireHold=false){
    if(!ready||!bound()||capture)return;
    if(!silentTrack)throw Error('Microphone requires the supported silent audio routing context.');
    const mine=epoch,ownerSender=sender,ticket={};capture=ticket;
    try {
      if(mic){
        const previous=mic;mic=null;
        try {await ownerSender.replaceTrack(silentTrack);} finally {previous.getTracks().forEach(track=>track.stop());}
        if(bound(mine))status(captureError||'Austin · microphone off');return;
      }
      const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}});
      if(!bound(mine)||capture!==ticket||(requireHold&&!holdWanted)){stream.getTracks().forEach(track=>track.stop());return;}
      mic=stream;captureError='';inputCapture=true;captureGeneration++;captureItems.clear();capturePending.clear();captureOrder=[];captureTexts.clear();captureSpeaking=false;
      try {await ownerSender.replaceTrack(stream.getAudioTracks()[0]);}
      catch(error){stream.getTracks().forEach(track=>track.stop());if(mic===stream)mic=null;throw error;}
      if(!bound(mine)){stream.getTracks().forEach(track=>track.stop());return;}
      status('Austin · listening');
    } finally {if(capture===ticket)capture=null;}
  }
  async function retainedResult(target,rid){
    const response=await fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(5000)});
    if(!response.ok)return null;
    const data=await response.json(),session=data.session;
    if(session?.session_id&&session.session_id!==target)return null;
    return session?.messages?.findLast(item=>item.role==='assistant'&&item.tts_owner==='api_realtime_austin'&&item.voice_timing?.request_id===rid&&item.delivery_state==='completed')||null;
  }
  async function recoverResult(target,rid){
    // Read-only bounded recovery after either a returned native start or an
    // uncertain POST. Never issue a second inference/task submission.
    const deadline=Date.now()+120000;
    for(let attempt=0;attempt<80&&Date.now()<deadline;attempt++){
      if(currentSid()!==target)return false;
      try {if(await retainedResult(target,rid))return true;}catch{}
      status('ARGUS request '+rid+' · checking retained result; nothing is resent');
      await new Promise(resolve=>setTimeout(resolve,1500));
    }
    return false;
  }
  function composerSnapshot(){return {sid:currentSid(),raw:$('msg')?.value||'',files:[...(guiState()?.pendingFiles||[])]};}
  function clearSubmittedDraft(snapshot){
    const box=$('msg');
    if(!box||currentSid()!==snapshot.sid||box.value!==snapshot.raw)return;
    const files=guiState()?.pendingFiles||[];
    if(files.length!==snapshot.files.length||files.some((file,index)=>file!==snapshot.files[index]))return;
    // Native helper cancels debounce and suppresses restoration of the exact
    // submitted draft during subsequent session refreshes.
    if(typeof root._clearComposerDraft==='function')root._clearComposerDraft(snapshot.sid,snapshot.raw,snapshot.files);
    box.value='';root.autoResize?.();root.updateSendBtn?.();
  }
  async function delegate(spoken){
    const submitted=typeof spoken==='string'?null:composerSnapshot();
    const text=typeof spoken==='string'?spoken:submitted.raw.trim(),target=currentSid();
    if(!text||!ready||!bound()||ending||pendingHandoff)return;
    if(turn)await finish('interrupted');
    if(!ready||!bound()||ending)return;
    ending=true;
    const rid='h_'+crypto.randomUUID().replaceAll('-','').slice(0,28);
    pendingHandoff={rid,target,state:'pending',identity:{sid,lease}};
    const ownership=pendingHandoff.identity;let ownerRenew=null,displayTimer=null,delivery='unknown';
    try {
      const pending=api('handoff',{request_id:rid,text});
      await disconnect(false,false);
      const pendingBar=$('gptVoiceBar');if(pendingBar)pendingBar.style.display='';status('ARGUS request '+rid+' · governed disposition pending');
      ownerRenew=setInterval(()=>api('heartbeat',{},ownership).catch(()=>stopPlayback()),10000);
      displayTimer=setInterval(()=>{if(currentSid()===target&&typeof root.loadSession==='function')root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-handoff-pending'}).then(()=>{if(currentSid()===target&&pendingHandoff?.rid===rid)root.__biggyPresentApiVoiceTurn?.(target,rid);}).catch(()=>{});},3000);
      let accepted=false;await pending.then(()=>{accepted=true;}).catch(()=>{status('Work disposition uncertain; checking this exact retained request. Nothing was resent.');});
      if(accepted&&submitted)clearSubmittedDraft(submitted);
      if(currentSid()!==target)return;
      const retained=await recoverResult(target,rid);
      if(!retained){status('Request '+rid+' remains uncertain. No automatic resend; inspect its retained conversation.');return;}
      if(submitted)clearSubmittedDraft(submitted);
      if(typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-handoff'});
      if(currentSid()===target)root.__biggyPresentApiVoiceTurn?.(target,rid);
      delivery=await speakResult(target,rid,ownership)||'unknown';
    } catch {status('Request '+rid+' delivery is uncertain. Nothing was resent.');}
    finally {
      clearInterval(ownerRenew);clearInterval(displayTimer);
      await api('result-finish',{request_id:rid,state:delivery},ownership).catch(()=>{});
      pendingHandoff=null;
    }
  }
  async function speakResult(target,rid,ownership){
    if(currentSid()!==target||ready||connecting)return;
    const mine=epoch;
    const response=await fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store'});
    if(!response.ok)return;
    const data=await response.json(),session=data.session;
    const row=session?.messages?.findLast(item=>item.role==='assistant'&&item.tts_owner==='api_realtime_austin'&&item.voice_timing?.request_id===rid);
    if(!row||row.delivery_state!=='completed'){
      status('ARGUS is governed by the existing conversation. A final voice result is not yet verified.');return;
    }
    const requestAbort=new AbortController();abortSpeech=requestAbort;
    const speech=await fetch('/api/biggy/realtime/result-speech',{method:'POST',credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},
      body:JSON.stringify({session_id:target,request_id:rid,lease:ownership.lease}),signal:requestAbort.signal});
    if(!speech.ok){status('ARGUS result is displayed; Austin delivery is unavailable.');return;}
    const bytes=await speech.blob();
    if(epoch!==mine||currentSid()!==target||ready||connecting)return;
    const url=URL.createObjectURL(bytes);
    const bar=$('gptVoiceBar');if(bar)bar.style.display='';status('Austin · ARGUS result · Stop interrupts playback');
    let delivered='unknown';
    try {
      await new Promise(resolve=>{
        let settled=false;const done=()=>{if(settled)return;settled=true;clearTimeout(timer);audio.onended=null;audio.onerror=null;stopAudio=null;resolve();};
        const timer=setTimeout(()=>{audio.pause();done();},45000);
        stopAudio=()=>{delivered='interrupted';audio.pause();done();};audio.onended=()=>{delivered='completed';done();};audio.onerror=done;audio.src=url;resultPlayback={target,rid};audio.play().catch(done);
      });
    } finally {URL.revokeObjectURL(url);resultPlayback=null;if(epoch===mine){status('Austin · disconnected');if(bar)bar.style.display='none';}}
    return delivered;
  }
  let physicalViewBusy=false;
  const physicalViews=new Map();
  async function presentPhysical(){
    if(!isBiggy()||turn||pendingHandoff||connecting||yielding||physicalViewBusy)return;
    const target=currentSid();if(!target)return;
    physicalViewBusy=true;
    try{
      const response=await fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(3000)});
      if(!response.ok)return;
      const data=await response.json(),rows=data.session?.messages||[];
      const row=rows.findLast(item=>item.role==='assistant');
      const meta=row?.biggy_realtime;
      const id=meta?.transport==='physical_pedal'?meta.turn_id:row?.biggy_physical_press_id?row?.voice_timing?.request_id:null;
      if(!id)return;
      const signature=id+':'+String(meta?.state||row.delivery_state)+':'+String(row.content?.length||0);
      if(physicalViews.get(target)===signature)return;
      if(currentSid()!==target||!isBiggy()||turn||pendingHandoff||connecting||yielding)return;
      if(typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-center-realtime'});
      if(currentSid()!==target||!isBiggy()||turn||pendingHandoff||connecting||yielding)return;
      if(root.__biggyPresentApiVoiceTurn?.(target,id))physicalViews.set(target,signature);
    }catch{}finally{physicalViewBusy=false;}
  }
  function install(){
    if(installed||!root.__biggyV6VoiceController||typeof root.__biggyPresentApiVoiceTurn!=='function'||typeof root.send!=='function'||typeof root.api!=='function')return;
    const old=root.__biggyV6VoiceController;
    if(old.isActive?.()||(typeof root._gptVoiceActive==='function'?root._gptVoiceActive():!!root._gptVoiceActive)||root.__biggyV6VoicePending)return;
    installed=true;nativeSend=root.send;audio=document.createElement('audio');audio.setAttribute('playsinline','');audio.hidden=true;document.body.appendChild(audio);
    root.__biggyV6VoiceController={isActive:()=>voiceOutput&&(ready||connecting),start:()=>{if(ready){voiceOutput=true;root.__biggyApiVoiceActive=true;$('btnGptVoice')?.setAttribute('aria-pressed','true');}else return connect();},stop:disconnect,
      toggle:()=>ready&&!voiceOutput?(voiceOutput=true,root.__biggyApiVoiceActive=true,$('btnGptVoice')?.setAttribute('aria-pressed','true'),status('Austin · connected · microphone off')):ready||connecting?disconnect():connect(),
      beginTalk:async()=>{voiceOutput=true;if(turn||resultPlayback)interrupt();if(inputCapture&&!mic){status('Waiting for the previous hold transcript.');return;}holdWanted=true;await microphone(true);if(!holdWanted&&mic)await microphone();},
      endTalk:()=>{holdWanted=false;if(mic)microphone();scheduleCapture();const mine=epoch,generation=captureGeneration;
        clearTimeout(captureDeadline);captureDeadline=setTimeout(()=>{if(bound(mine)&&generation===captureGeneration&&inputCapture)discardCapture('Speech capture expired. Hold to speak again; nothing was resent.');},8000);},stopResponse:interrupt};
    // Original capture-loss listener reads its private legacy STATE.talking.
    // The replacement owns its hold state and must release hardware on loss.
    for(const name of ['lostpointercapture','pointercancel'])$('btnGptVoiceTalk')?.addEventListener(name,()=>{
      if(ready&&holdWanted)root.__biggyV6VoiceController.endTalk();
    });
    root.__biggyV6VoiceSubmit=text=>begin(String(text||''));
    root.send=async function(){
      const selectedRuntime=guiState()?.session?.agent_runtime||$('biggyConversationRuntime')?.value;
      if(selectedRuntime==='opencode')return nativeSend.apply(this,arguments);
      if(pendingHandoff){status('ARGUS request retained; wait for its result. Nothing was resent.');return;}if(!isBiggy())return nativeSend.apply(this,arguments);
      if(!currentSid()){
        const draft=$('msg')?.value||'';
        if(typeof root.newSession!=='function'){status('Create a Biggy conversation before sending.');return;}
        await root.newSession(false);
        if(!currentSid()||$('msg')?.value!==draft){status('Conversation changed; review this draft before sending.');return;}
      }
      const submitted=composerSnapshot(),text=submitted.raw.trim();if(!text)return;
      if(submitted.files.length){status('Attachments need a supported explicit work path; this text was not submitted.');return;}
      if(!ready&&!connecting)await connect({audio:false});
      if(!ready||ending||yielding){status('Wait for exclusive Biggy context; this draft was not submitted.');return;}
      if(explicitWork(text))await delegate();else if(await begin(text))clearSubmittedDraft(submitted);};
    document.body.dataset.biggyVoicePath='api-realtime-austin';
    const actions=document.querySelector('#gptVoiceBar .gpt-voice-actions');
    if(actions){const handoff=document.createElement('button');handoff.type='button';handoff.textContent='Send work to ARGUS';handoff.onclick=()=>delegate().catch(error=>status(error.message));actions.appendChild(handoff);}
    // Capture original listener paths so cached references cannot double-submit.
    $('btnSend')?.addEventListener('click',event=>{if(isBiggy()&&!usesOpenCode()){event.preventDefault();event.stopImmediatePropagation();root.send();}},true);
    $('msg')?.addEventListener('keydown',event=>{if(isBiggy()&&!usesOpenCode()&&event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();event.stopImmediatePropagation();root.send();}},true);
    root.addEventListener('pagehide',()=>disconnect());
    const priorMicLive=root._gptVoiceMicLive,priorTalking=root._gptVoiceTalking;
    root._gptVoiceMicLive=()=>ready?!!mic:typeof priorMicLive==='function'?priorMicLive():false;
    root._gptVoiceTalking=()=>ready?holdWanted:typeof priorTalking==='function'?priorTalking():false;
    $('btnGptVoiceStop')?.addEventListener('click',event=>{
      if(ready||connecting||resultPlayback){event.preventDefault();event.stopImmediatePropagation();
        if(turn||resultPlayback)interrupt();else disconnect();}
    },true);
    root.BiggyRealtime={connect,disconnect,microphone,interrupt,delegate};
    setInterval(presentPhysical,1000);
  }
  root.api('/api/biggy/realtime/status',{retries:0}).then(capability=>{
    if(!capability?.enabled)return;
    const installTimer=setInterval(()=>{install();if(installed)clearInterval(installTimer);},250);
  }).catch(()=>{});
})(typeof window==='undefined'?globalThis:window);
