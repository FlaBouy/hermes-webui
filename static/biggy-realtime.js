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
        const available=m?m.index+m[0].length:final?tail.length:tail.length>=2500?2500:0;
        let size=Math.min(2500,available);
        // Keep exact text/offsets without splitting a Unicode surrogate pair.
        if(size&&size<tail.length&&/[\uD800-\uDBFF]/.test(tail[size-1])&&/[\uDC00-\uDFFF]/.test(tail[size]))size--;
        if(!size)break;
        const start=this.queued; this.queued+=size; parts.push({start,text:tail.slice(0,size)});
      }
      return parts;
    }
    played(part) {
      if(this.stopped || part.start!==this.heard.length)return false;
      this.heard+=part.text;return true;
    }
    receipt(state) {return {turn_id:this.id,text:this.text,heard:this.heard,state,provider_response_status:this.responseStatus,provider_output_types:this.outputTypes,provider_tool_handoff:this.toolHandoff};}
  }
  const explicitWork=text=>/^\s*(?:(?:hey\s+)?bigg(?:y|ie)\s*[,!:]?\s*)?(?:ask|have)\s+ARGUS\b/i.test(text);
  if(typeof module!=='undefined'&&module.exports){module.exports={Delivery,explicitWork};return;}
  root.__biggyVoiceConfiguredMode='loading';
  const $=id=>document.getElementById(id);
  let pc=null,dc=null,sender=null,mic=null,lease='',sid='',browserCloseToken='',browserSelection='',epoch=0,ready=false;
  let voiceOutput=true,yielding=false,heartbeatBusy=false,heartbeatPending=null,resumeSerial=0;
  let turn=null,chain=Promise.resolve(),write=Promise.resolve(),heartbeat=null,poll=null;
  let abortSpeech=null,stopAudio=null,audio=null,connecting=false,capture=null,connectTicket=null,teardownPending=null,pendingRelease=null;
  let silentTrack=null,silentContext=null,silentOsc=null;
  const pendingAudioPlays=new Set();
  let apiMicToken=null;
  function releaseApiMic(token=apiMicToken){root.BiggyCapture?.release(token);if(apiMicToken===token)apiMicToken=null;}
  let installed=false,ending=false,inputQueue=Promise.resolve(),pendingHandoff=null,resultPlayback=null;
  const inputIds=new Set();let holdWanted=false,inputCapture=false,captureGeneration=0,captureError='';const captureItems=new Map();let captureOrder=[],captureTexts=new Map(),captureSpeaking=false,captureFinalize=null,captureDeadline=null;const capturePending=new Set();
  const guiState=()=>typeof S!=='undefined'?S:root.S;
  const isBiggy=()=>{const state=guiState(),profile=state?.activeProfile;return String(profile||state?.session?.profile||'').toLowerCase()==='biggy';};
  const currentSid=()=>String(root.biggyWorkspaceParentSessionId?.()||guiState()?.session?.session_id||'');
  const status=text=>{const label=$('gptVoiceLabel');if(label)label.textContent=text;if(typeof text==='string'&&(text.startsWith('Voice cleanup remains unconfirmed.')||text.startsWith('Finishing voice cleanup.'))){const bar=$('gptVoiceBar');if(bar)bar.style.display='';}};
  const bound=(mine=epoch)=>mine===epoch&&!!lease&&currentSid()===sid&&composerGeneration()===browserSelection;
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
  function playAudioOnce(url,owns,onState=null){
    if(!root.BiggyCapture||root.BiggyCapture.busy())return Promise.resolve('unknown');
    root.__biggyBrowserAudioActive=true;
    return new Promise(resolve=>{
      let settled=false,started=false,playbackTimer=null;
      const done=state=>{
        if(settled)return;settled=true;
        clearTimeout(startupTimer);clearTimeout(playbackTimer);clearInterval(contextTimer);
        audio.onplaying=audio.onended=audio.onerror=audio.onpause=null;stopAudio=null;root.__biggyBrowserAudioActive=false;
        if(state!=='completed')audio.pause();
        try{onState?.(state);}catch(_){}
        resolve(state);
      };
      const startedPlaying=()=>{
        if(settled||started)return;
        if(!owns()){done('interrupted');return;}
        started=true;clearTimeout(startupTimer);
        try{onState?.('playing');}catch(_){}
        const duration=Number(audio.duration);
        const timeout=Number.isFinite(duration)&&duration>0?Math.min(300000,Math.max(15000,(duration+5)*1000)):300000;
        playbackTimer=setTimeout(()=>done('unknown'),timeout);
      };
      const startupTimer=setTimeout(()=>done('unknown'),15000);
      const contextTimer=setInterval(()=>{if(!owns())done('interrupted');},250);
      stopAudio=()=>done('interrupted');
      audio.onplaying=startedPlaying;
      audio.onended=()=>done(owns()?'completed':'interrupted');
      audio.onerror=()=>done('unknown');audio.onpause=()=>{if(!audio.ended)done('interrupted');};
      audio.src=url;
      try{
        const pending=Promise.resolve(audio.play()).then(()=>{
          if(settled||!owns()){
            try{audio.pause();return audio.paused===true;}catch(_){return false;}
          }
          startedPlaying();return true;
        },()=>{done('unknown');return audio.paused===true;});
        pendingAudioPlays.add(pending);pending.finally(()=>pendingAudioPlays.delete(pending));
      }catch(_){done('unknown');}
    });
  }
  async function settleBrowserAudio(){
    const plays=[...pendingAudioPlays];let timer,settled;
    try{settled=await Promise.race([Promise.allSettled(plays),new Promise(resolve=>{timer=setTimeout(()=>resolve(null),2500);})]);}
    finally{clearTimeout(timer);}
    if(!settled)return false; // The original promises remain tracked; timeout is not stopped proof.
    try{audio?.pause();}catch(_){return false;}
    return (!audio||audio.paused===true)&&settled.every(value=>value.status==='fulfilled'&&value.value===true);
  }
  function renderDraft(owner){
    if(owner!==turn||owner.stopped||!bound())return false;
    const state=guiState();
    if(!state?.session||state.session.session_id!==sid||!Array.isArray(state.messages))return false;
    // This is an ephemeral projection onto the existing visible conversation
    // lane. Backend history remains canonical; no browser history is submitted.
    return root.__biggyPresentApiVoiceDraft?.(sid,owner.id,owner.text)===true;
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
      // Formatting has no audio. Advance its offset in queue order, after
      // preceding playback settles; never send an empty segment to speech.
      if(!part.text.trim()){owner.played(part);return;}
      const requestAbort=new AbortController();abortSpeech=requestAbort;
      // Existing api() owns CSRF; speech needs bytes, so use authenticated fetch
      // with the same CSRF token getter used by the native wrapper.
      const headers={'Content-Type':'application/json'};
      const csrf=root.__HERMES_CONFIG__?.csrfToken;
      if(csrf)headers['X-Hermes-CSRF-Token']=csrf;
      const speechDeadline=setTimeout(()=>requestAbort.abort(),45000);
      let bytes;
      try{
        const response=await fetch('/api/biggy/realtime/speech',{method:'POST',credentials:'same-origin',headers,
          body:JSON.stringify({session_id:sid,lease,turn_id:owner.id,text:part.text}),signal:requestAbort.signal});
        if(!response.ok)throw Error('Austin speech unavailable. No alternate voice used.');
        bytes=await response.blob();
        if(!bytes.size||bytes.size>5*1024*1024)throw Error('Austin audio size unavailable.');
      }finally{clearTimeout(speechDeadline);requestAbort.abort();if(abortSpeech===requestAbort)abortSpeech=null;}
      if(!bound(mine)||owner.stopped||owner!==turn)return;
      const url=URL.createObjectURL(bytes);
      try {
        const delivered=await playAudioOnce(url,()=>bound(mine)&&turn===owner&&!owner.stopped);
        if(delivered!=='completed')throw Error('Austin playback was not completed.');
        owner.played(part);
      } finally {URL.revokeObjectURL(url);}
    }).catch(async()=>{
      if(bound(mine)&&turn===owner&&!owner.stopped){status('Austin failed; delivery is uncertain.');await finish('uncertain');}
    });
  }
  let coordinatedVoice=null;
  function coordinatedOutputStatus(op){
    if(turn?.id!==op.turn||!bound())return;
    if(op.playbackState==='playing')status('Audio is playing · Stop interrupts playback.');
    else if(op.playbackState==='completed')status('Audio segment ended.');
    else if(op.playbackState)status('Audio playback is unconfirmed. Nothing was resent.');
  }
  function coordinator(){
    if(coordinatedVoice)return coordinatedVoice;
    const clientId=root.BiggyInputCapture?.env?.clientId;
    if(!clientId||typeof root.BiggyCoordinatedBrowserTurn!=='function')throw Error('Coordinated browser output is unavailable.');
    coordinatedVoice=new root.BiggyCoordinatedBrowserTurn({
      clientId,key:'biggy:coordinated-voice-output:v1:'+clientId,storage:root.localStorage,
      uuid:()=>root.crypto.randomUUID(),secret:()=>{const bytes=new Uint8Array(32);root.crypto.getRandomValues(bytes);return btoa(String.fromCharCode(...bytes)).replaceAll('+','-').replaceAll('/','_').replaceAll('=','');},
      now:()=>Date.now(),sleep:ms=>new Promise(resolve=>setTimeout(resolve,ms)),status,
      api:(op,body,options)=>root.api('/api/biggy/realtime/'+op,{method:'POST',retries:0,timeoutMs:25000,timeoutToast:false,...options,body:JSON.stringify(body)}),
      cleanup:record=>root.api('/api/biggy/realtime/coordinator-browser-cleanup',{method:'POST',retries:0,timeoutMs:5000,timeoutToast:false,body:JSON.stringify({session_id:record.session_id,client_id:record.client_id,playback_id:record.playback_id,cleanup_token:record.cleanup_token,stopped:true})}),
      cleanupStatus:(op,record)=>root.api('/api/biggy/realtime/coordinator-browser-cleanup-status',{method:'POST',retries:0,timeoutMs:5000,timeoutToast:false,body:JSON.stringify({session_id:record.session_id,client_id:record.client_id,playback_id:record.playback_id,cleanup_token:record.cleanup_token,lease:op.lease})}),
      audio:async(body,signal)=>{const headers={'Content-Type':'application/json'},csrf=root.__HERMES_CONFIG__?.csrfToken;if(csrf)headers['X-Hermes-CSRF-Token']=csrf;
        const controller=new AbortController(),abort=()=>controller.abort();if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});
        const deadline=setTimeout(abort,45000);
        try{const response=await fetch('/api/biggy/realtime/coordinator-browser-speech',{method:'POST',credentials:'same-origin',headers,body:JSON.stringify(body),signal:controller.signal});
          if(!response.ok)throw Error('Voice audio generation is unconfirmed.');const blob=await response.blob();if(!blob.size||blob.size>16*1024*1024)throw Error('Voice audio is unavailable.');return blob;
        }finally{clearTimeout(deadline);signal.removeEventListener('abort',abort);}},
      play:async(blob,op)=>{const url=URL.createObjectURL(blob);try{const state=await playAudioOnce(url,()=>bound()&&turn?.id===op.turn&&!op.stopWanted,state=>{op.playbackState=state;coordinatedOutputStatus(op);});return {state,stopped:await settleBrowserAudio()};}finally{URL.revokeObjectURL(url);}},
      stopSink:async()=>{stopPlayback();return await settleBrowserAudio();},
      diagnostic:(stage,name)=>{const allowed=['awaiting_decision','authorized','segment','audio_fetch','playback','receipt','complete','cleanup','display'];const phase=allowed.includes(stage)?stage:'other';const kind=['Error','TypeError','AbortError','TimeoutError'].includes(name)?name:'OtherError';console.warn('Biggy Voice stage',phase,kind);},
      accepted:op=>{op.presentation=root.__biggyCaptureDocumentCompletion?.(op.session,op.request)||null;},
      authorized:async(op,text)=>{
        const owner=turn,mine=epoch;if(!owner||owner.id!==op.turn||!bound(mine))return;
        owner.text=text;await refresh(mine,op.turn);
        // The qualified document is already committed at output authorization.
        // Present it concurrently with audio generation; existing identity,
        // surface, citation and once-only checks remain authoritative.
        let documentShown=false;
        if(turn===owner&&bound(mine)&&op.presentation){try{documentShown=await root.__biggyCompleteDocumentPresentation?.(op.presentation)===true;}catch(_){}}
        if(turn===owner&&bound(mine)){owner.answerShown=renderDraft(owner);if(op.playbackState)coordinatedOutputStatus(op);else status(documentShown?'Document is on screen; audio is pending.':owner.answerShown?'Written answer shown; audio is pending.':'Written answer display is unconfirmed; audio is pending.');}
      },
      finished:(op,result)=>{if(turn?.id!==op.turn)return;const owner=turn,text=typeof op.authorizedText==='string'?op.authorizedText:'';let shown=owner.answerShown===true;if(text&&!shown){owner.text=text;shown=renderDraft(owner);}turn=null;ending=false;if(result==='completed'||result==='transferred'){status(result==='transferred'?'REA analysis started; its report is pending.':'Austin · connected · microphone '+(mic?'on':'off'));(async()=>{const mine=epoch;try{await refresh(mine,op.turn);if(result==='completed'&&op.presentation)await root.__biggyCompleteDocumentPresentation?.(op.presentation);}finally{if(result==='completed'&&op.mode==='displayed'&&!voiceOutput&&!turn&&ready&&bound(mine)&&currentSid()===op.session)await disconnect(false,true);}})().catch(()=>{});}else{status('Voice delivery is unconfirmed. Nothing was resent.');const stopped=disconnect(false,true,null,shown||!!text),mine=epoch;stopped.then(async()=>{let verifiedShown=false;const bar=$('gptVoiceBar');if(bar)bar.style.display='';if(text&&currentSid()===op.session&&epoch===mine&&!turn&&!ready&&!connecting&&!guiState()?.busy&&!guiState()?.activeStreamId){try{await Promise.race([op.projection||Promise.resolve(),new Promise(resolve=>setTimeout(resolve,3000))]);if(currentSid()===op.session&&epoch===mine&&!turn&&!ready&&!connecting&&!guiState()?.busy&&!guiState()?.activeStreamId){shown=false;if(typeof root.loadSession==='function')await root.loadSession(op.session,{force:true,preserveActiveInput:true,externalRefreshReason:'biggy-api-voice-uncertain'});if(currentSid()===op.session&&epoch===mine&&!turn&&!ready&&!connecting&&!guiState()?.busy&&!guiState()?.activeStreamId)verifiedShown=root.__biggyPresentApiVoiceDraft?.(op.session,op.turn,text)===true;}}catch(_){}}if(currentSid()===op.session&&epoch===mine&&!turn)status(verifiedShown?'Written answer is temporary; audio delivery is unconfirmed. Nothing was resent.':text?'Written answer display is unconfirmed; audio delivery is unconfirmed. Nothing was resent.':'Voice delivery is unconfirmed. Nothing was resent.');}).catch(()=>{});}}
    });root.BiggyCoordinatedVoice=coordinatedVoice;return coordinatedVoice;
  }
  async function interrupt(){resumeSerial++;stopPlayback();if(turn)await finish('interrupted');}
  async function finish(state){
    if(!turn)return;ending=true;stopPlayback();
    try{const stopped=await coordinator().stop();if(!stopped)status('Voice stopped; exact cleanup remains pending.');}
    catch{status('Voice stop is unconfirmed. Nothing was resent.');}
    finally{ending=false;}
  }
  async function begin(text,inputId,requestedMode,documentOnly=false,olympus=null){
    if(!ready||!bound()||ending||(olympus&&(!olympus.current()||turn)))return;
    if(inputId&&inputIds.has(inputId))return;
    if(turn)await finish('interrupted');
    if(!ready||!bound()||ending||turn)return;
    if(inputId)inputIds.add(inputId);
    const mode=requestedMode==='displayed'?'displayed':(voiceOutput?'audio':'displayed');
    const mine=epoch,id='v_'+crypto.randomUUID().replaceAll('-','').slice(0,28),owner=new Delivery(id);
    owner.audible=mode==='audio';owner.requestText=text;turn=owner;status('Biggy is responding…');
    let dispatched=false;
    const beforeSubmit=olympus?()=>{
      if(!olympus.current()||!bound(mine)||turn!==owner)return false;
      olympus.dispatched();dispatched=true;return true;
    }:null;
    try{
      const accepted=await coordinator().begin(sid,id,text,lease,mode,documentOnly,beforeSubmit);
      if(olympus&&accepted?.accepted===true)olympus.accepted();
      if(!bound(mine))return;
      if(accepted?.accepted!==true)throw Error('Voice admission is unconfirmed.');
      await refresh(mine);root.__biggyRevealConversationLaneForOutgoingTurn?.(sid);root.__biggyRenderArgusConversationLaneNow?.();return true;
    }catch(error){if(bound(mine)&&turn===owner){
      turn=null;
      if(olympus&&!dispatched){status('Biggy chat was not sent.');return false;}
      let rejected=null;try{rejected=JSON.parse(error?.body||'null');}catch(_){}
      // Only explicit pre-submission refusals from readiness or admission are
      // safe here; ambiguous post-admission failures still fence the session.
      const preSubmission=rejected?.reason_code==='voice_ready_busy'||
        (rejected?.reason_code==='voice_admission_busy'&&rejected.turn_id===id);
      if(error?.status===409&&preSubmission&&rejected.request_state==='not_submitted'&&rejected.session_id===sid&&rejected.auto_resend===false){
        status('Voice is busy. Your question was not sent.');return false;
      }
      status(error?.message||'Voice admission is unconfirmed. Nothing was resent.');await disconnect(false);
    }}
  }
  function discardCapture(message){captureError=message;inputCapture=false;capturePending.clear();captureOrder=[];captureTexts.clear();clearTimeout(captureFinalize);clearTimeout(captureDeadline);status(message);}
  function submitCapture(mine=epoch,generation=captureGeneration){
    clearTimeout(captureFinalize);
    if(!bound(mine)||generation!==captureGeneration||holdWanted||captureSpeaking||capturePending.size||!captureTexts.size)return;
    const text=captureOrder.map(id=>captureTexts.get(id)||'').join(' ').trim(),id='capture_'+generation;
    captureOrder=[];captureTexts.clear();inputCapture=false;clearTimeout(captureDeadline);
    inputQueue=inputQueue.then(async()=>{await write;if(!bound(mine))return;
      // Voice always uses its current heard context and advertised tool plan.
      // A command-phrase shortcut would bypass that plan on OpenCode sessions.
      const selection=textOnlySnapshot();
      if(await begin(text,id,selection.enabled?'displayed':undefined,selection.enabled))consumeTextOnly(selection);
    }).catch(()=>disconnect());
  }
  function scheduleCapture(){
    const mine=epoch,generation=captureGeneration;
    clearTimeout(captureFinalize);captureFinalize=setTimeout(()=>submitCapture(mine,generation),200);
  }
  function onEvent(event,mine){
    if(!event||typeof event!=='object'||Array.isArray(event)||!bound(mine))return;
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
    // Provider responses and tool calls are server-owned; this browser WebRTC
    // connection is used only for transcription and never streams speech.
    if(event.type==='error')status('Voice transcription is unavailable. Nothing was resent.');

  }
  async function disconnect(save=true,releaseOwner=true,yieldNonce=null,preserveAnswer=false){
    // A repeated Stop with no new connection must not invalidate the exact
    // teardown already in progress. An in-flight connection is never skipped.
    if(!lease&&!browserCloseToken&&!connecting&&!pc&&!capture&&!turn){if(pendingRelease){status('Voice cleanup remains unconfirmed. Nothing was resent.');return pendingRelease.promise||false;}return;}
    preserveAnswer=preserveAnswer||turn?.answerShown===true;
    resumeSerial++;
    // Start stopping the exact current response immediately; do not wait for
    // network cleanup before closing the local peer and microphone.
    const finishing=(save&&turn&&!turn.stopped)?finish('interrupted'):Promise.resolve();
    if(!preserveAnswer)root.__biggyClearApiVoiceDraft?.(sid);
    const oldCapture=capture,oldConnect=connectTicket,oldChain=chain,oldPlays=[...pendingAudioPlays];
    const oldMic=mic,oldPeer=pc,oldChannel=dc,oldContext=silentContext,oldSilentTrack=silentTrack;
    const oldHeartbeat=heartbeatPending;
    const pendingMicToken=oldCapture?.micToken;
    const identity={lease,sid,close:browserCloseToken,selection:browserSelection};epoch++;const closedEpoch=epoch;
    ready=false;lease='';sid='';browserCloseToken='';browserSelection='';connecting=false;capture=null;holdWanted=false;inputCapture=false;captureGeneration++;captureItems.clear();capturePending.clear();captureOrder=[];captureTexts.clear();captureSpeaking=false;clearTimeout(captureFinalize);clearTimeout(captureDeadline);
    clearInterval(heartbeat);clearInterval(poll);heartbeat=null;poll=null;
    let localClosed=true;
    try{stopPlayback();}catch(_){localClosed=false;}
    if(turn)turn.stopped=true;turn=null;chain=Promise.resolve();ending=false;
    const oldTracks=oldMic?.getTracks?.()||[];
    try{oldTracks.forEach(track=>track.stop());}catch(_){localClosed=false;}mic=null;
    if(!pendingMicToken)releaseApiMic();
    try{if(dc){dc.onmessage=null;dc.onclose=null;dc.close();}}catch(_){localClosed=false;}dc=null;
    try{if(oldPeer){oldPeer.onconnectionstatechange=null;oldPeer.close();}}catch(_){localClosed=false;}pc=null;sender=null;
    try{silentTrack?.stop();}catch(_){localClosed=false;}silentTrack=null;try{silentOsc?.stop();}catch(_){localClosed=false;}silentOsc=null;
    let contextClosed=Promise.resolve(true);
    if(oldContext)contextClosed=Promise.resolve().then(()=>oldContext.close()).then(()=>true,()=>oldContext.state==='closed');silentContext=null;
    root.__biggyApiVoiceActive=false;$('btnGptVoice')?.setAttribute('aria-pressed','false');status('Austin · disconnected');
    const bar=$('gptVoiceBar');if(bar)bar.style.display=preserveAnswer?'':'none';
    if(preserveAnswer)status('Written answer is temporary; audio delivery is unconfirmed. Nothing was resent.');
    if(!identity.lease||(!releaseOwner&&!yieldNonce)){
      // A claim may already be committed while its response is still in flight.
      // Keep later connection attempts fenced until that exact attempt settles.
      if(!identity.lease&&oldConnect){const pending=oldConnect.done;teardownPending=pending;void pending.finally(()=>{if(teardownPending===pending)teardownPending=null;});}
      return;
    }
    // Stop is a single request; a lost response is never automatically resent.
    const revoke=yieldNonce&&!identity.close?Promise.resolve(true):api('release',{},identity).catch(()=>null);
    if(!identity.close&&!yieldNonce){await revoke;return;} // Schema-2 compatibility only.
    const stopped=coordinatedVoice?coordinatedVoice.stop().catch(()=>false):Promise.resolve(true);
    // Never attest while setup, media acquisition, output, or cleanup may still
    // finish later. A lost page or unresolved promise leaves custody held.
    const pending={identity,state:'pending',promise:null,values:null,terminalAttempted:false,finalize:null,preserveAnswer};pendingRelease=pending;
    status('Finishing voice cleanup. Stop checks status; nothing was resent.');
    pending.finalize=async outputStopped=>{
      const values=pending.values;if(!values)return false;
      const mediaSettled=values[0].status==='fulfilled'&&outputStopped===true
        &&values[2].status==='fulfilled'&&values[2].value===true&&values[3].status==='fulfilled'&&values[4].status==='fulfilled'
        &&values[5].status==='fulfilled'&&values[5].value===true
        &&values.slice(7).every(result=>result.status==='fulfilled'&&result.value===true);
      const tracksStopped=oldTracks.every(track=>track.readyState==='ended');
      const peerStopped=!oldPeer||oldPeer.signalingState==='closed';
      const channelStopped=!oldChannel||oldChannel.readyState==='closed';
      const silentStopped=!oldSilentTrack||oldSilentTrack.readyState==='ended';
      const contextStopped=!oldContext||oldContext.state==='closed';
      const elementStopped=!audio||audio.paused===true;
      if(!localClosed||!mediaSettled||!tracksStopped||!peerStopped||!channelStopped||!silentStopped||!contextStopped||!elementStopped||epoch!==closedEpoch){status('Voice cleanup remains unconfirmed. Nothing was resent.');return false;}
      if(pending.terminalAttempted)return false;pending.terminalAttempted=true;
      try{
        const shared=!!identity.close;
        const result=yieldNonce
          ? identity.close
            ? await api('shared-browser-yield',{close_token:identity.close,proof:'original-page-media-stopped-v1',yield_nonce:yieldNonce},identity)
            : await api('yield-ack',{yield_nonce:yieldNonce},identity)
          : await api('shared-browser-terminal',{close_token:identity.close,proof:'original-page-media-stopped-v1'},identity);
        if(result?.ok!==true||(identity.close&&result.browser_teardown_attested!==true))throw Error('cleanup unconfirmed');
        identity.close='';pending.state='settled';
        return yieldNonce&&shared?result.yield_acknowledged===true:true;
      }catch(error){
        // Only a server-confirmed pre-mutation lock refusal permits the same
        // page to offer another trusted cleanup check. Unknown transport or
        // generic errors stay fenced; no voice turn or audio is replayed.
        let detail;try{detail=JSON.parse(error?.body||'null');}catch(_){}
        if(error?.status===409&&detail?.reason_code==='browser_teardown_busy'
            &&detail.request_state==='not_applied'&&detail.session_id===identity.sid)
          pending.terminalAttempted=false;
        status('Voice cleanup remains unconfirmed. Nothing was resent.');return false;
      }
    };
    const teardown=Promise.allSettled([finishing,stopped,oldCapture?.done||Promise.resolve(true),oldConnect?.done||Promise.resolve(),oldChain,contextClosed,revoke,...oldPlays,...(oldHeartbeat?[oldHeartbeat.then(()=>true,()=>true)]:[])]).then(values=>{pending.values=values;return pending.finalize(values[1].status==='fulfilled'&&values[1].value===true);});
    pending.promise=teardown;teardownPending=teardown;
    void teardown.then(ok=>{if(pendingRelease===pending){if(ok===true||pending.state==='settled'){pendingRelease=null;if(!preserveAnswer){const bar=$('gptVoiceBar');if(bar)bar.style.display='none';status('Austin · disconnected');}}else pending.state='unknown';}},()=>{if(pendingRelease===pending){pending.state='unknown';status('Voice cleanup remains unconfirmed. Nothing was resent.');}});
    void teardown.finally(()=>{if(teardownPending===teardown)teardownPending=null;});
    if(yieldNonce){let timer;try{return await Promise.race([teardown,new Promise(resolve=>{timer=setTimeout(()=>resolve(false),2500);})]);}finally{clearTimeout(timer);}}
  }
  async function recoverPendingRelease(event){
    const pending=pendingRelease;
    if(event?.isTrusted!==true||!pending||pending.state!=='unknown'){status('Voice cleanup remains unconfirmed. Nothing was resent.');return false;}
    if(pending.terminalAttempted){
      try{const identity=pending.identity;const result=await api('shared-browser-terminal-status',{close_token:identity.close},identity);
        if(pendingRelease!==pending||result?.ok!==true||result.session_id!==identity.sid||result.state!=='stopped'||result.browser_teardown_attested!==true)throw Error('unconfirmed');
        identity.close='';identity.lease='';pending.state='settled';pendingRelease=null;status(pending.preserveAnswer?'Written answer is temporary; audio delivery is unconfirmed. Voice stopped; nothing was replayed.':'Voice stopped; no audio was replayed.');return true;
      }catch(_){status('Voice cleanup remains unconfirmed. Nothing was resent.');return false;}
    }
    if(!pending.values||!coordinatedVoice){status('Voice cleanup remains unconfirmed. Nothing was resent.');return false;}
    const knownStopped=pending.values[1].status==='fulfilled'&&pending.values[1].value===true;
    if(!(knownStopped||await coordinatedVoice.confirmStopped(event))||pendingRelease!==pending){status('Voice cleanup remains unconfirmed. Nothing was resent.');return false;}
    const result=await pending.finalize(true);
    if(pendingRelease===pending&&pending.state==='settled')pendingRelease=null;
    status(pending.state==='settled'?(pending.preserveAnswer?'Written answer is temporary; audio delivery is unconfirmed. Voice stopped; nothing was replayed.':'Voice stopped; no audio was replayed.'):'Voice cleanup remains unconfirmed. Nothing was resent.');
    return result;
  }
  async function connect(options={}){
    const openingCurrent=()=>!options.current||options.current();
    const checkOpening=()=>{if(!openingCurrent())throw Error('OLYMPUS conversation changed before sending.');};
    if(!openingCurrent())return;
    if(teardownPending||pendingRelease){status('Voice cleanup remains unconfirmed. Nothing was resent.');return;}
    if(ready||connecting||pendingHandoff)return;
    voiceOutput=options.audio!==false;
    connecting=true;const mine=++epoch;let resolveConnect,selectionAtConnect;
    const ticket={done:new Promise(resolve=>{resolveConnect=resolve;})};connectTicket=ticket;
    try {
      if(guiState()?.busy||guiState()?.activeStreamId||root.__biggyV6VoicePending)throw Error('Wait for the current Biggy turn to finish.');
      if(root.isSecureContext===false)throw Error('Biggy Voice needs the existing HTTPS WebUI entry for microphone access.');
      let target=currentSid();
      if(!target){
        const draft=composerSnapshot(),runtime=draft.runtime;
        if(typeof root.newSession!=='function')throw Error('Create a Biggy conversation before starting Voice.');
        if(typeof _newSessionInFlight!=='undefined'&&_newSessionInFlight)throw Error('Wait for the current conversation preparation. Your draft was preserved.');
        const preparing=$('gptVoiceBar');if(preparing)preparing.style.display='';status('Preparing Biggy Voice conversation…');
        let adopted='',adoptedRuntime='',preparedGeneration=draft.generation;
        await root.newSession(false,{shouldAdoptNewSession:created=>{
          if(mine!==epoch||!emptyPreparationCurrent(draft)||!created?.session_id||created.profile!=='biggy'||(runtime&&created.agent_runtime!==runtime)||(!runtime&&created.agent_runtime!=='hermes'))return false;
          adopted=created.session_id;adoptedRuntime=created.agent_runtime;return true;
        },onAdoptedNewSession:created=>{if(created.session_id===adopted)preparedGeneration=composerGeneration();}});
        if(mine!==epoch)return;
        if(!adopted||currentSid()!==adopted||!composerUnchanged({...draft,generation:preparedGeneration,runtime:adoptedRuntime},false))throw Error('Conversation changed; review your preserved draft before starting Voice.');
        target=currentSid();
        if(!target)throw Error('Conversation creation did not complete. Start Voice again after selecting a conversation.');
        if(runtime&&guiState()?.session?.agent_runtime!==runtime)throw Error('Conversation runtime changed; review it before starting Voice.');
      }
      if(mine!==epoch)return;
      sid=target;selectionAtConnect=composerGeneration();
      const bar=$('gptVoiceBar');if(bar)bar.style.display=voiceOutput?'':'none';status('Connecting Austin…');
      checkOpening();
      const token=await api('claim',{}, {lease:'',sid:target});
      if(mine!==epoch||currentSid()!==target||composerGeneration()!==selectionAtConnect||!openingCurrent()){
        const identity={lease:token.lease,sid:target};
        await api('release',{},identity).catch(()=>{});
        if(token.browser_close_token){
          identity.close=token.browser_close_token;
          try{const result=await api('shared-browser-terminal',{close_token:identity.close,proof:'original-page-media-stopped-v1'},identity);if(result?.ok!==true||result.browser_teardown_attested!==true)throw Error('unconfirmed');identity.close='';}
          catch(_){pendingRelease={identity,state:'unknown',terminalAttempted:true,promise:Promise.resolve(false)};status('Voice cleanup remains unconfirmed. Nothing was resent.');}
        }
        if(options.current&&mine===epoch){connecting=false;status('Austin · disconnected');}
        return;
      }
      lease=token.lease;browserCloseToken=token.browser_close_token||'';browserSelection=selectionAtConnect;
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
      const offer=await peer.createOffer();checkOpening();if(!bound(mine))return;
      await peer.setLocalDescription(offer);checkOpening();if(!bound(mine))return;
      const response=await fetch('https://api.openai.com/v1/realtime/calls',{method:'POST',
        headers:{Authorization:'Bearer '+token.value,'Content-Type':'application/sdp'},body:offer.sdp,signal:AbortSignal.timeout(20000)});
      if(!response.ok)throw Error('Voice provider refused connection.');
      checkOpening();if(!bound(mine))return;
      const answer=await response.text();checkOpening();if(!bound(mine))return;
      await peer.setRemoteDescription({type:'answer',sdp:answer});checkOpening();if(!bound(mine))return;await opened;
      checkOpening();if(!bound(mine))return;
      ready=true;connecting=false;root.__biggyApiVoiceActive=voiceOutput;$('btnGptVoice')?.setAttribute('aria-pressed',voiceOutput?'true':'false');
      const peerReadyAt=performance.now();
      peer.onconnectionstatechange=()=>{const state=['new','connecting','connected','disconnected','failed','closed'].includes(peer.connectionState)?peer.connectionState:'other';if(['disconnected','failed','closed'].includes(state)){console.warn('Biggy Voice peer',state,Math.round(performance.now()-peerReadyAt));if(bound(mine))disconnect();}};
      heartbeat=setInterval(async()=>{
        if(heartbeatBusy||yielding)return;
        if(!bound(mine)){disconnect();return;}
        heartbeatBusy=true;const heartbeatAt=performance.now();
        try{const renewal=api('heartbeat');heartbeatPending=renewal;const result=await renewal;if(bound(mine)&&result.yield_nonce)await yieldPhysical(result.yield_nonce,mine);}
        catch(error){const kind=['Error','TypeError','AbortError','TimeoutError'].includes(error?.name)?error.name:'OtherError';console.warn('Biggy Voice stage','heartbeat',kind,Math.round(performance.now()-heartbeatAt));if(bound(mine))disconnect();}finally{heartbeatBusy=false;heartbeatPending=null;}
      },500);
      poll=setInterval(()=>{if(currentSid()!==sid)disconnect();},400);
      status('Austin · connected · microphone off');
    } catch(error){if(mine===epoch){
      const cancelled=!openingCurrent();
      await disconnect();
      if(!cancelled){status(error.message);const errorBar=$('gptVoiceBar');if(errorBar)errorBar.style.display='';root.showToast?.(error.message);}
    }}
    finally{resolveConnect();if(connectTicket===ticket)connectTicket=null;}
  }
  let physicalYield=null;
  function yieldPhysical(nonce,mine){
    if(physicalYield)return physicalYield;
    const operation=yieldPhysicalNow(nonce,mine);physicalYield=operation;
    const clear=()=>{if(physicalYield===operation)physicalYield=null;};operation.then(clear,clear);return operation;
  }
  async function preparePhysicalPress(intent){
    const target=intent?.session_id;
    if(!target||currentSid()!==target||pendingHandoff||ending||connecting)return false;
    const kind=root.BiggyCapture?.kind();
    if((kind&&kind!=='api_voice')||root._micActive||(typeof root._voiceModeActive==='function'&&root._voiceModeActive()))return false;
    if(physicalYield){if(!await physicalYield)return false;}
    else if(ready&&bound()){if(!await yieldPhysical(intent.press_nonce,epoch))return false;}
    return currentSid()===target&&!ready&&!lease&&!mic&&!capture&&!turn&&!pendingHandoff
      &&!!root.BiggyCapture&&!root.BiggyCapture.busy();
  }
  async function yieldPhysicalNow(nonce,mine){
    if(!bound(mine)||yielding)return false;
    yielding=true;holdWanted=false;
    try{
      if(!await disconnect(true,true,nonce))throw Error('Previous voice context did not settle.');
      status('Browser voice stopped; CENTER is connecting.');
      const bar=$('gptVoiceBar');if(bar)bar.style.display='';
      return true;
    }catch{status('CENTER transfer could not settle safely; nothing was resent.');return false;}
    finally{yielding=false;}
  }
  async function microphone(requireHold=false){
    if(!ready||!bound()||capture)return;
    if(!silentTrack)throw Error('Microphone requires the supported silent audio routing context.');
    const mine=epoch,ownerSender=sender;let resolveCapture;
    const ticket={done:new Promise(resolve=>{resolveCapture=resolve;}),tracks:[]};capture=ticket;
    try {
      if(mic){
        const previous=mic,previousToken=apiMicToken;ticket.tracks=previous.getTracks();mic=null;
        try {await ownerSender.replaceTrack(silentTrack);} finally {previous.getTracks().forEach(track=>track.stop());releaseApiMic(previousToken);}
        if(bound(mine))status(captureError||'Austin · microphone off');return;
      }
      const token=root.BiggyCapture?.acquire('api_voice');
      if(!token){status('Another microphone or voice output is active. Stop it before using Biggy Voice.');return;}
      ticket.micToken=token;apiMicToken=token;
      const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}});
      ticket.tracks=stream.getTracks();
      if(!bound(mine)||capture!==ticket||(requireHold&&!holdWanted)){stream.getTracks().forEach(track=>track.stop());return;}
      mic=stream;captureError='';inputCapture=true;captureGeneration++;captureItems.clear();capturePending.clear();captureOrder=[];captureTexts.clear();captureSpeaking=false;
      try {await ownerSender.replaceTrack(stream.getAudioTracks()[0]);}
      catch(error){stream.getTracks().forEach(track=>track.stop());if(mic===stream)mic=null;throw error;}
      if(!bound(mine)){stream.getTracks().forEach(track=>track.stop());return;}
      status('Austin · listening');
    } finally {if(!mic||!bound(mine))releaseApiMic(ticket.micToken);if(capture===ticket)capture=null;resolveCapture(ticket.tracks.every(track=>track.readyState==='ended'));}
  }
  async function retainedResult(target,rid){
    const response=await fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(5000)});
    if(response.status===404||response.status===410){const error=Error('Original conversation is unavailable');error.status=response.status;throw error;}
    if(!response.ok)return null;
    const data=await response.json(),session=data.session;
    if(session?.session_id!==target)return null;
    return session?.messages?.findLast(item=>item.role==='assistant'&&item.tts_owner==='api_realtime_austin'&&item.voice_timing?.request_id===rid&&item.delivery_state==='completed')||null;
  }
  async function recoverResult(target,rid){
    // Read-only bounded recovery after either a returned native start or an
    // uncertain POST. Never issue a second inference/task submission.
    const deadline=Date.now()+120000;
    for(let attempt=0;attempt<80&&Date.now()<deadline;attempt++){
      if(currentSid()!==target)return false;
      try {if(await retainedResult(target,rid))return true;}catch(error){
        if(error?.status===404||error?.status===410){status('Original conversation is unavailable. Request '+rid+' was not resent.');return false;}
      }
      status('ARGUS request '+rid+' · checking retained result; nothing is resent');
      await new Promise(resolve=>setTimeout(resolve,1500));
    }
    return false;
  }
  let textOnlyRevision=0;
  document.addEventListener('change',event=>{if(event.target?.id==='biggyTextOnlyNextSend')textOnlyRevision++;});
  const textOnlySnapshot=()=>({control:$('biggyTextOnlyNextSend'),enabled:!!$('biggyTextOnlyNextSend')?.checked,revision:textOnlyRevision});
  function consumeTextOnly(selection){if(selection.enabled&&selection.control===$('biggyTextOnlyNextSend')&&selection.control?.checked&&selection.revision===textOnlyRevision)selection.control.checked=false;}
  const composerGeneration=()=>typeof root.__biggyPromptSelectionSerial==='function'?'selection:'+root.__biggyPromptSelectionSerial():'load:'+(typeof _loadSessionGeneration==='number'?_loadSessionGeneration:0);
  function composerSnapshot(){return {sid:currentSid(),raw:$('msg')?.value||'',files:[...(guiState()?.pendingFiles||[])],profile:guiState()?.activeProfile,runtime:guiState()?.session?.agent_runtime||$('biggyConversationRuntime')?.value,generation:composerGeneration(),textOnly:textOnlySnapshot()};}
  function composerUnchanged(snapshot,checkSid=true){
    const files=guiState()?.pendingFiles||[];
    return (!checkSid||currentSid()===snapshot.sid)&&guiState()?.activeProfile===snapshot.profile
      &&composerGeneration()===snapshot.generation&&($('msg')?.value||'')===snapshot.raw
      &&textOnlyRevision===snapshot.textOnly.revision&&!!$('biggyTextOnlyNextSend')?.checked===snapshot.textOnly.enabled
      &&(guiState()?.session?.agent_runtime||$('biggyConversationRuntime')?.value)===snapshot.runtime
      &&files.length===snapshot.files.length&&files.every((file,index)=>file===snapshot.files[index]);
  }
  function emptyPreparationCurrent(snapshot){return !currentSid()&&!guiState()?.session&&isBiggy()&&composerUnchanged(snapshot);}
  async function submitOlympusChat(olympus){
    const submitted=composerSnapshot(),state=guiState();
    const current=()=>olympus.current()&&isBiggy()&&composerUnchanged(submitted)
      &&submitted.sid===state?.session?.session_id&&!state.session.read_only&&!state.session.is_read_only
      &&!state.busy&&!state.activeStreamId&&!root.__biggyV6VoicePending
      &&!pendingRelease&&!teardownPending&&!pendingHandoff&&!resultPlayback&&!mic&&!holdWanted&&!inputCapture
      &&!root.BiggyCoordinatedVoice?.state()?.pending;
    if(!submitted.sid||submitted.runtime==='opencode'||submitted.raw||submitted.files.length||submitted.textOnly.enabled
      ||connecting||ending||yielding||turn||!current()||typeof root.__biggyPreparePrompt!=='function')return;
    const admitted=await root.__biggyPreparePrompt({readOnly:true,current});
    if(!admitted||!current()||connecting||ending||yielding||turn)return;
    let connectionEpoch;
    if(!ready){
      const connectingVoice=connect({audio:false,current});
      connectionEpoch=epoch;
      await connectingVoice;
    }
    let accepted=false;
    try{
      if(!current()||!ready||!bound()||ending||yielding||turn)return;
      await begin(olympus.text,undefined,'displayed',false,{
        current,dispatched:olympus.dispatched,accepted:()=>{accepted=true;olympus.accepted();},
      });
    }finally{
      if(!accepted&&connectionEpoch!==undefined&&bound(connectionEpoch)&&!turn&&!voiceOutput)void disconnect(false);
    }
  }
  async function prepareNativeText(){
    if(!isBiggy())return true;
    const snapshot=composerSnapshot();
    const refuse=()=>{const message='Voice is active or cleanup is unconfirmed. Your draft is preserved; stop Voice before sending.';status(message);root.showToast?.(message,6000,'error');return false;};
    // Typing must never interrupt admitted speech, microphone capture, or an
    // uncertain turn. Only an idle connection can yield to native Send.
    if(connecting||ending||yielding||turn||capture||mic||holdWanted||inputCapture
        ||pendingHandoff||resultPlayback||pendingRelease||teardownPending
        ||root.BiggyCoordinatedVoice?.state()?.pending||root.BiggyCoordinatedVoice?.state()?.live)return refuse();
    if(!lease&&!browserCloseToken&&!pc)return true;
    if(!ready||!bound())return refuse();
    await disconnect(false,true);
    const pending=teardownPending;let timer;
    try{
      if(pending)await Promise.race([pending,new Promise(resolve=>{timer=setTimeout(resolve,5000);})]);
    }finally{clearTimeout(timer);}
    if(lease||browserCloseToken||pc||pendingRelease||teardownPending)return refuse();
    // Teardown performs no submission. A changed draft/context requires a new
    // explicit Send, so an old click cannot send the owner's later edits.
    if(!composerUnchanged(snapshot))return false;
    return true;
  }
  function clearSubmittedDraft(snapshot){
    const box=$('msg');
    if(!box||currentSid()!==snapshot.sid||box.value!==snapshot.raw||guiState()?.activeProfile!==snapshot.profile)return;
    const files=guiState()?.pendingFiles||[];
    if(files.length!==snapshot.files.length||files.some((file,index)=>file!==snapshot.files[index]))return;
    // Native helper cancels debounce and suppresses restoration of the exact
    // submitted draft during subsequent session refreshes.
    if(typeof root._clearComposerDraft==='function')root._clearComposerDraft(snapshot.sid,snapshot.raw,snapshot.files);
    box.value='';root.autoResize?.();root.updateSendBtn?.();
  }
  async function quickAck(target,rid,ownership,owns){
    let durable=false;
    const deadline=Date.now()+5000;
    for(let check=0;check<8&&Date.now()<deadline&&owns();check++){
      try{const progress=await root.api('/api/biggy/sync-progress?session_id='+encodeURIComponent(target),{retries:0,timeoutMs:1000,timeoutToast:false});const ack=progress?.governed_quick_ack;if(ack?.request_id===rid&&ack.state==='durable_handoff_received'&&ack.queued===true&&ack.client_playback===true&&ack.native_admission_claimed===false){durable=true;break;}}catch(_){}
      if(check<7)await new Promise(resolve=>setTimeout(resolve,250));
    }
    if(!durable){status('Accepted-request acknowledgment was not ready; the business result continues without it.');return true;}
    const controller=new AbortController();let delivery={state:'unknown',stopped:true},url=null,finishRequired=true;
    const timer=setTimeout(()=>controller.abort(),45000);
    try{
      const headers={'Content-Type':'application/json'},csrf=root.__HERMES_CONFIG__?.csrfToken;if(csrf)headers['X-Hermes-CSRF-Token']=csrf;
      const response=await fetch('/api/biggy/realtime/quick-ack-speech',{method:'POST',credentials:'same-origin',headers,body:JSON.stringify({session_id:target,lease:ownership.lease,request_id:rid}),signal:controller.signal});
      if(!response.ok){let detail;try{detail=await response.json();}catch(_){}if(detail?.ack_attempted===false&&detail?.ack_finish_required===false){finishRequired=false;return true;}throw Error('Short acknowledgment was unavailable.');}
      if(response.headers.get('X-Biggy-Ack-Request-Id')!==rid||response.headers.get('X-Biggy-Ack-Template-Sha256')!=='5179dad09edbbe176af499524ea56a17b9f173415ba495ec6b1d1086f04f0eb5')throw Error('Acknowledgment identity changed.');
      const bytes=await response.blob(),length=response.headers.get('Content-Length');if(!bytes.size||bytes.size>1024*1024||(length!==null&&Number(length)!==bytes.size))throw Error('Acknowledgment bytes are incomplete.');
      clearTimeout(timer);
      if(!owns())throw Error('Acknowledgment context changed.');
      if(!root.BiggyOutputRenderer?.media||!root.BiggyCapture||root.BiggyCapture.busy())throw Error('Acknowledgment player is unavailable or another audio owner is active.');
      delivery=await root.BiggyOutputRenderer.media(bytes,{signal:controller.signal,isCurrent:owns,registerStop:callback=>{stopAudio=callback;},kind:'ack'});
    }catch(_){status('Short acknowledgment unavailable or uncertain; the actual request continues.');}
    finally{clearTimeout(timer);if(url)URL.revokeObjectURL(url);}
    if(!finishRequired)return true;
    if(!delivery.stopped){status('Acknowledgment stop is unconfirmed. Final audio remains off; the business result is retained.');return false;}
    try{const receipt=await api('quick-ack-finish',{request_id:rid,state:delivery.state,stopped:true},ownership);return receipt?.ok===true&&receipt.session_id===target&&receipt.request_id===rid&&receipt.state===delivery.state;}
    catch(_){status('Acknowledgment cleanup is unconfirmed. The business result remains available; nothing was replayed.');return false;}
  }
  async function delegate(spoken,toolArgs={}){
    const submitted=typeof spoken==='string'?null:composerSnapshot();
    const text=typeof spoken==='string'?spoken:submitted.raw.trim(),target=currentSid();
    if(!text||!ready||!bound()||ending||pendingHandoff)return;
    const sourceTurnId=turn?.toolHandoff==='handoff_to_pa_core'&&turn.responseStatus==='completed'&&turn.outputTypes?.length===1&&turn.outputTypes[0]==='function_call'&&!turn.text&&!turn.heard?turn.id:null;
    if(turn)await finish(turn.toolHandoff==='handoff_to_pa_core'&&turn.responseStatus==='completed'&&turn.outputTypes.length===1&&turn.outputTypes[0]==='function_call'&&!turn.text&&!turn.heard?'transferred':'interrupted');
    if(!ready||!bound()||ending)return;
    ending=true;
    const rid='h_'+crypto.randomUUID().replaceAll('-','').slice(0,28);
    const documentOwner=root.__biggyCaptureDocumentCompletion?.(target,rid)||null;
    pendingHandoff={rid,target,state:'pending',identity:{sid,lease}};
    const ownership=pendingHandoff.identity;let ownerRenew=null,displayTimer=null,delivery='unknown',rejected=null,resumeEpoch=null,resumeTicket=null,released=false,verifiedResult=false,terminalAck=false,ackPromise=null;
    try {
      const requestEpoch=epoch,requestResume=resumeSerial;
      const pending=api('handoff',{request_id:rid,text,...toolArgs,...(sourceTurnId?{source_turn_id:sourceTurnId}:{})});
      await disconnect(false,false);resumeEpoch=requestEpoch+1;resumeTicket=requestResume+1;
      const pendingBar=$('gptVoiceBar');if(pendingBar)pendingBar.style.display='';status('ARGUS request '+rid+' · governed disposition pending');
      if(voiceOutput)ackPromise=quickAck(target,rid,ownership,()=>epoch===resumeEpoch&&resumeSerial===resumeTicket&&currentSid()===target&&!ready&&!connecting);
      ownerRenew=setInterval(()=>api('heartbeat',{},ownership).catch(()=>stopPlayback()),10000);
      displayTimer=setInterval(()=>{if(currentSid()===target&&typeof root.loadSession==='function')root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-handoff-pending'}).then(()=>{if(currentSid()===target&&pendingHandoff?.rid===rid)root.__biggyPresentApiVoiceTurn?.(target,rid);}).catch(()=>{});},3000);
      let accepted=false;await pending.then(()=>{accepted=true;}).catch(error=>{
        let detail;try{detail=JSON.parse(error.body||'null');}catch{}
        if(detail?.request_state==='not_admitted'&&detail.reason_code==='read_plan_invalid'&&detail.session_id===target&&detail.request_id===rid){rejected=detail;return;}
        status('Work disposition uncertain: '+String(error.message||'status unavailable')+'. Checking this exact retained request. Nothing was resent.');
      });
      if(rejected){root.showToast?.('ARGUS did not accept this request: '+rejected.error);return;}
      if(accepted&&submitted)clearSubmittedDraft(submitted);
      if(currentSid()!==target){if(accepted)root.showToast?.('ARGUS returned for conversation '+target+'. Open that original conversation to inspect its retained result.');return;}
      const retained=await recoverResult(target,rid);
      if(!retained){status('Request '+rid+' remains uncertain. No automatic resend; inspect its retained conversation.');return;}
      verifiedResult=true;
      if(submitted)clearSubmittedDraft(submitted);
      if(typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-handoff'});
      if(currentSid()===target){root.__biggyPresentApiVoiceTurn?.(target,rid);await root.__biggyCompleteDocumentPresentation?.(documentOwner);}
      const ackSettled=!ackPromise||await ackPromise;
      delivery=voiceOutput?(epoch!==resumeEpoch||resumeSerial!==resumeTicket?'interrupted':ackSettled?(await speakResult(target,rid,ownership)||'unknown'):'unknown'):'muted';
    } catch {status('Request '+rid+' delivery is uncertain. Nothing was resent.');}
    finally {
      clearInterval(ownerRenew);clearInterval(displayTimer);
      if(ackPromise)await ackPromise;
      if(rejected){try{released=(await api('release',{},ownership))?.ok===true;}catch{status('Request was not admitted, but voice release is unconfirmed. Reconnect explicitly; nothing was resent.');}}
      else {try{const ack=await api('result-finish',{request_id:rid,state:delivery},ownership);terminalAck=verifiedResult&&['completed','muted'].includes(delivery)&&ack?.ok===true&&ack.session_id===target&&ack.request_id===rid&&ack.state===delivery;}catch{}}
      if(sourceTurnId&&currentSid()===target&&typeof root.loadSession==='function'){
        try{await root.loadSession(target,{force:true,preserveActiveInput:true,externalRefreshReason:'biggy-api-handoff-disposition'});}catch{}
      }
      pendingHandoff=null;
      if(((rejected&&released)||terminalAck)&&epoch===resumeEpoch&&resumeSerial===resumeTicket&&currentSid()===target){
        await connect({audio:voiceOutput});
        if(ready&&bound())status(rejected?'ARGUS request was not admitted. Voice connected · hold to speak again. Nothing was resent.':'ARGUS result settled. Voice connected · hold to speak again.');
      }
    }
  }
  async function speakResult(target,rid,ownership){
    if(currentSid()!==target||ready||connecting)return;
    const mine=epoch,ticket=resumeSerial;
    const owns=()=>epoch===mine&&resumeSerial===ticket&&currentSid()===target&&!ready&&!connecting;
    const response=await fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(5000)});
    if(!response.ok)return;
    const data=await response.json(),session=data.session;
    if(session?.session_id!==target||!owns())return;
    const row=session?.messages?.findLast(item=>item.role==='assistant'&&item.tts_owner==='api_realtime_austin'&&item.voice_timing?.request_id===rid);
    if(!row||row.delivery_state!=='completed'){
      status('ARGUS is governed by the existing conversation. A final voice result is not yet verified.');return;
    }
    const bar=$('gptVoiceBar');let offset=0,total=null;
    const playbackOwner={target,rid};resultPlayback=playbackOwner;
    try{
      // Each server-derived segment is attempted once. Only its authenticated
      // completed receipt permits the next contiguous offset; never resend audio.
      for(let count=0;count<24;count++){
        if(!owns())return 'interrupted';
        const requestAbort=new AbortController();abortSpeech=requestAbort;
        const fetchTimer=setTimeout(()=>requestAbort.abort(),45000);
        let speech,bytes;
        try{
          speech=await fetch('/api/biggy/realtime/result-speech',{method:'POST',credentials:'same-origin',
            headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},
            body:JSON.stringify({session_id:target,request_id:rid,lease:ownership.lease,offset}),signal:requestAbort.signal});
          if(!speech.ok)return 'unknown';
          const integer=name=>{const value=speech.headers?.get?.(name);return typeof value==='string'&&/^(?:0|[1-9][0-9]*)$/.test(value)?Number(value):NaN;};
          const current=integer('X-Biggy-Audio-Offset'),next=integer('X-Biggy-Audio-Next-Offset'),length=integer('X-Biggy-Audio-Total-Chars');
          if(current!==offset||!Number.isSafeInteger(next)||!Number.isSafeInteger(length)||next<=offset||next>length||next-offset>2500||length>24000||(total!==null&&length!==total))return 'unknown';
          if(!String(speech.headers?.get?.('Content-Type')||'').toLowerCase().startsWith('audio/mpeg'))return 'unknown';
          total=length;bytes=await speech.blob();clearTimeout(fetchTimer);
          if(!bytes.size||bytes.size>5*1024*1024)return 'unknown';
          if(!owns())return 'interrupted';
          const actualSpeaker=speech.headers?.get?.('X-Biggy-Result-Speaker');
          const speaker=['argus','biggy'].includes(actualSpeaker)?actualSpeaker:row.voice_personality;
          if(bar)bar.style.display='';status((speaker==='argus'?'ARGUS':'Biggy')+' · result · Stop interrupts playback');
          const url=URL.createObjectURL(bytes);let delivered;
          try{delivered=await playAudioOnce(url,owns);}finally{URL.revokeObjectURL(url);}
          if(delivered==='completed'&&!owns())delivered='interrupted';
          const ack=await api('result-chunk-finish',{request_id:rid,offset,next_offset:next,state:delivered},ownership);
          if(ack?.ok!==true||ack.session_id!==target||ack.request_id!==rid||ack.total_chars!==total
              ||ack.completed_chars!==(delivered==='completed'?next:offset)||ack.complete!==(delivered==='completed'&&next===total))return 'unknown';
          if(delivered!=='completed')return delivered;
          offset=next;
          if(offset===total)return 'completed';
        }catch(_){return owns()?'unknown':'interrupted';}
        finally{clearTimeout(fetchTimer);requestAbort.abort();if(abortSpeech===requestAbort)abortSpeech=null;}
      }
      return 'unknown';
    }finally{
      if(resultPlayback===playbackOwner)resultPlayback=null;
      if(epoch===mine){status('Voice result playback ended');if(bar)bar.style.display='none';}
    }
  }
  function updateHandoffControl(){
    const button=$('btnBiggyVoiceHandoff');if(!button)return;
    // Optional composer shortcut, never an approval or retained-error control.
    button.hidden=!(isBiggy()&&ready&&bound()&&!turn&&!ending&&!pendingHandoff&&String($('msg')?.value||'').trim()&&!(guiState()?.pendingFiles||[]).length);
  }
  let physicalViewBusy=false;
  const physicalViews=new Map(),physicalObservations=new Map();
  async function presentPhysical(){
    if(document.hidden||!isBiggy()||turn||pendingHandoff||connecting||yielding||physicalViewBusy)return;
    const target=currentSid();if(!target)return;
    const scope=String(guiState()?.activeProfile||'')+':'+target;
    let observation=physicalObservations.get(scope);
    if(!observation){observation={missing:false,failures:0,nextAt:0};physicalObservations.set(scope,observation)}
    if(observation.missing||Date.now()<observation.nextAt)return;
    physicalViewBusy=true;
    try{
      const response=await fetch('/api/session?session_id='+encodeURIComponent(target)+'&messages=1&msg_limit=24&resolve_model=0',
        {credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(3000)});
      if(!response.ok){const error=Error('Physical turn observation unavailable');error.status=response.status;throw error;}
      const data=await response.json();
      if(data.session?.session_id!==target)throw Error('Physical turn conversation identity mismatch');
      observation.failures=0;observation.nextAt=Date.now()+2500;
      const rows=data.session?.messages||[];
      const row=rows.findLast(item=>item.role==='assistant');
      const meta=row?.biggy_realtime;
      const id=meta?.transport==='physical_pedal'?meta.turn_id:row?.biggy_physical_press_id?row?.voice_timing?.request_id:null;
      if(!id)return;
      const receipt=row?.core_result_receipt;
      const projected=receipt?.response_status==='COMPLETED'
        &&receipt.correlation_id===row?.voice_timing?.request_id
        &&receipt.idempotency_key===receipt.correlation_id&&row?._correlation_id===receipt.correlation_id
        &&typeof receipt.operation_id==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(receipt.operation_id);
      // Verified artifacts may be saved while speech is still pending and
      // content is empty. Their receipt must advance presentation separately.
      const projectionKey=projected?JSON.stringify([receipt.correlation_id,receipt.operation_id,
        !!row.map_view_model,!!row.trip_plan_view_model,!!row.calendar_evidence]):'';
      const signature=id+':'+String(meta?.state||row.delivery_state)+':'+String(row.content?.length||0)+':'+projectionKey;
      if(physicalViews.get(target)===signature)return;
      if(row?.biggy_physical_press_id && row?.request_id === id
          && root.__biggyPhysicalHandoffPresentationCurrent?.(target,id,rows) !== true){
        // The document may be saved before its physical wrapper finishes, or
        // the owning surface may be temporarily unavailable. Recheck later;
        // the exact press/selection gate still blocks foreign or stale rows.
        return;
      }
      if(currentSid()!==target||!isBiggy()||turn||pendingHandoff||connecting||yielding)return;
      if(typeof root.loadSession==='function')await root.loadSession(target,{force:true,keepStaleUntilLoaded:true,externalRefreshReason:'biggy-center-realtime'});
      if(currentSid()!==target||!isBiggy()||turn||pendingHandoff||connecting||yielding)return;
      if(root.__biggyPresentApiVoiceTurn?.(target,id))physicalViews.set(target,signature);
    }catch(error){
      observation.missing=error?.status===404||error?.status===410;
      observation.failures++;observation.nextAt=Date.now()+Math.min(30000,2000*2**Math.min(observation.failures-1,4));
      if(observation.missing&&currentSid()===target){
        root.__biggyForgetUnavailableSession?.(target,{notify:false});
        root.showToast?.('Selected conversation is unavailable. Your draft is preserved; select a saved conversation before speaking.',6000,'error');
      }
    }finally{physicalViewBusy=false;}
  }
  function install(){
    if(installed||!root.__biggyV6VoiceController||typeof root.__biggyPresentApiVoiceTurn!=='function'||typeof root.send!=='function'||typeof root.api!=='function')return;
    const old=root.__biggyV6VoiceController;
    if(old.isActive?.()||(typeof root._gptVoiceActive==='function'?root._gptVoiceActive():!!root._gptVoiceActive)||root.__biggyV6VoicePending)return;
    installed=true;audio=document.createElement('audio');audio.setAttribute('playsinline','');audio.hidden=true;document.body.appendChild(audio);
    try{coordinator();}catch{/* Voice startup reports unavailable when invoked. */}
    const showVoiceControls=()=>{const bar=$('gptVoiceBar');if(bar)bar.style.display='';};
    root.__biggyV6VoiceController={isActive:()=>voiceOutput&&(ready||connecting),start:()=>{if(ready){voiceOutput=true;root.__biggyApiVoiceActive=true;showVoiceControls();$('btnGptVoice')?.setAttribute('aria-pressed','true');}else return connect();},stop:disconnect,
      toggle:()=>ready&&!voiceOutput?(voiceOutput=true,root.__biggyApiVoiceActive=true,showVoiceControls(),$('btnGptVoice')?.setAttribute('aria-pressed','true'),status('Austin · connected · microphone off')):ready||connecting?disconnect():connect(),
      beginTalk:async()=>{voiceOutput=true;if(turn||resultPlayback)interrupt();if(inputCapture&&!mic){status('Waiting for the previous hold transcript.');return;}holdWanted=true;await microphone(true);if(!holdWanted&&mic)await microphone();},
      endTalk:()=>{holdWanted=false;if(mic)microphone();scheduleCapture();const mine=epoch,generation=captureGeneration;
        clearTimeout(captureDeadline);captureDeadline=setTimeout(()=>{if(bound(mine)&&generation===captureGeneration&&inputCapture)discardCapture('Speech capture expired. Hold to speak again; nothing was resent.');},8000);},stopResponse:interrupt};
    // Original capture-loss listener reads its private legacy STATE.talking.
    // The replacement owns its hold state and must release hardware on loss.
    for(const name of ['lostpointercapture','pointercancel'])$('btnGptVoiceTalk')?.addEventListener(name,()=>{
      if(ready&&holdWanted)root.__biggyV6VoiceController.endTalk();
    });
    root.__biggyV6VoiceSubmit=text=>begin(String(text||''));
    root.__biggySubmitOlympusRealtimeChat=submitOlympusChat;
    root.__biggyPrepareNativeText=prepareNativeText;
    // Typed sends use the existing native composer, which owns its draft,
    // request identity, and audio-custody admission without a Voice claim.
    document.body.dataset.biggyVoicePath='api-realtime-austin';
    root.addEventListener('pagehide',()=>disconnect());
    const priorMicLive=root._gptVoiceMicLive,priorTalking=root._gptVoiceTalking;
    root._gptVoiceMicLive=()=>ready?!!mic:typeof priorMicLive==='function'?priorMicLive():false;
    root._gptVoiceTalking=()=>ready?holdWanted:typeof priorTalking==='function'?priorTalking():false;
    $('btnGptVoiceStop')?.addEventListener('click',event=>{
      if(pendingRelease&&event.isTrusted===true){event.preventDefault();event.stopImmediatePropagation();void recoverPendingRelease(event);return;}
      if(ready||connecting||resultPlayback||pendingHandoff){event.preventDefault();event.stopImmediatePropagation();
        if(turn||resultPlayback||pendingHandoff)interrupt();else disconnect();}
    },true);
    root.BiggyRealtime={connect,disconnect,microphone,interrupt,preparePhysicalPress};
    setInterval(()=>{presentPhysical();updateHandoffControl();},1000);
  }
  root.api('/api/biggy/realtime/status',{retries:0}).then(capability=>{
    if(typeof capability?.enabled!=='boolean'){root.__biggyVoiceConfiguredMode='unavailable';return;}
    root.__biggyVoiceConfiguredMode=capability.enabled?'api':'local';
    if(!capability.enabled)return;
    const installTimer=setInterval(()=>{install();if(installed)clearInterval(installTimer);},250);
  }).catch(()=>{root.__biggyVoiceConfiguredMode='unavailable';});
})(typeof window==='undefined'?globalThis:window);
