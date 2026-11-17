/* Prompt admission and explicit audio recovery. Never resend work or invent media-stop receipts. */
(function(root){
  'use strict';
  function notify(text){root.showToast?.(text,6500,'error');}
  function dismiss(){root.document?.getElementById('biggyPromptAudioRecovery')?.remove();}
  function offerAudioStop(){
    if(!root.document||root.document.getElementById('biggyPromptAudioRecovery'))return;
    const host=root.document.getElementById('composerWrap');if(!host)return;
    const box=root.document.createElement('section');box.id='biggyPromptAudioRecovery';box.setAttribute('role','status');
    const output=root.BiggyRetainedOutput,state=output?.state();
    if(state?.phase==='playing'&&!output?.current){
      const label=root.document.createElement('span');label.textContent='Previous audio is unresolved. Its original playback context is unavailable; sending remains paused and your draft is preserved. Recovery requires the original receipt and a verified stop.';box.append(label);host.prepend(box);return;
    }
    const label=root.document.createElement('span');label.textContent='Previous audio needs to be stopped before sending. ';
    const stop=root.document.createElement('button');stop.type='button';stop.textContent='Stop previous audio';
    stop.addEventListener('click',async event=>{
      if(event.isTrusted!==true)return;
      stop.disabled=true;
      try{
        const output=root.BiggyRetainedOutput;
        if(!output?.state().pending){notify('This browser has no matching audio cleanup receipt. Use the original browser to stop it.');return;}
        const cleared=await output.revokePermission(event);
        if(cleared===true){dismiss();root.showToast?.('Previous audio permission cleared. Your draft remains; send when ready.',6000);}
        else notify('Audio is still stopping. Your draft is preserved.');
      }catch(_){notify('Audio cleanup is unconfirmed. Your draft is preserved; nothing was resent.');}
      finally{stop.disabled=false;}
    });
    box.append(label,stop);host.prepend(box);
  }
  function showUnavailableReceipt(){
    if(!root.document||root.document.getElementById('biggyPromptAudioRecovery'))return;
    const host=root.document.getElementById('composerWrap');if(!host)return;
    const box=root.document.createElement('section');box.id='biggyPromptAudioRecovery';box.setAttribute('role','status');
    box.textContent='Previous audio is unresolved. Its cleanup receipt is unavailable in this browser; sending remains paused and your draft is preserved. Recovery requires the original receipt and a verified stop.';
    host.prepend(box);
  }
  function offerManagedStop(sessionId,operationId){
    if(!root.document||root.document.getElementById('biggyManagedAudioRecovery'))return;
    const host=root.document.getElementById('composerWrap');if(!host)return;
    const box=root.document.createElement('section');box.id='biggyManagedAudioRecovery';box.setAttribute('role','status');
    const label=root.document.createElement('span');label.textContent='Previous audio needs recovery before new work. ';
    const stop=root.document.createElement('button');stop.type='button';stop.textContent='Stop previous audio';
    stop.addEventListener('click',async event=>{
      if(event.isTrusted!==true)return;
      stop.disabled=true;
      try{
        const result=await root.api('/api/biggy/managed-audio/stop',{method:'POST',retries:0,body:JSON.stringify({session_id:sessionId,operation_id:operationId})});
        if(result?.status==='terminal'&&result.replayed===false){box.remove();root.showToast?.('Previous audio stopped. Your draft remains; send when ready.',6000);}
        else notify('Audio is still stopping or unconfirmed. Your draft is preserved.');
      }catch(_){notify('Exact audio stop is unconfirmed. Your draft is preserved.');}
      finally{stop.disabled=false;}
    });
    box.append(label,stop);host.prepend(box);
  }
  function offerCoordinatedStop(sessionId,clientId,playbackId){
    if(!root.document||root.document.getElementById('biggyCoordinatedAudioRecovery'))return;
    const host=root.document.getElementById('composerWrap');if(!host)return;
    const box=root.document.createElement('section');box.id='biggyCoordinatedAudioRecovery';box.setAttribute('role','status');
    const local=root.BiggyCoordinatedVoice?.state(),same=local?.pending&&local.session_id===sessionId&&local.client_id===clientId&&local.playback_id===playbackId;
    const actionable=same&&(local.live||local.phase==='stopped_pending_cleanup');
    const label=root.document.createElement('span');label.textContent=actionable?'Previous browser audio needs cleanup before sending. ':'Stop this audio in its original browser; your draft is preserved. ';box.append(label);
    if(actionable){
      const stop=root.document.createElement('button');stop.type='button';stop.textContent='Stop previous audio';
      stop.addEventListener('click',async event=>{
        if(event.isTrusted!==true)return;stop.disabled=true;
        try{
          const voice=root.BiggyCoordinatedVoice,cleared=voice.state().live?await voice.stop():await voice.cleanupStopped(event);
          if(cleared){box.remove();root.showToast?.('Previous audio stopped. Your draft remains; send when ready.',6000);}
          else notify('Audio cleanup remains pending. Your draft is preserved.');
        }catch(_){notify('Audio cleanup is unconfirmed. Your draft is preserved.');}finally{stop.disabled=false;}
      });box.append(stop);
    }
    host.prepend(box);
  }
  async function prepare({readOnly=false,current=()=>true}={}){
    // These receipt and custody endpoints belong to the Biggy profile. Other
    // profiles retain their own server admission and must not be blocked by a
    // Biggy-only authorization failure.
    const profile=typeof S!=='undefined'?String(S.session?.profile||S.activeProfile||'').toLowerCase():'';
    if(profile&&profile!=='biggy')return true;
    if(!current())return false;
    const input=root.BiggyInputCapture,output=root.BiggyRetainedOutput;
    const browserPending=()=>Boolean(input?.state()?.pending||output?.state()?.pending||root.BiggyCoordinatedVoice?.state()?.pending);
    try{
      const i=input?.state();
      if(readOnly&&browserPending())return false;
      if(i?.pending){
        if(!input.current&&!input.starting&&['reserve_pending','stopped_pending_cleanup'].includes(i.phase))await input.settleStopped();
        else {notify('Stop the previous microphone input before sending. Your draft is preserved.');return false;}
      }
      const o=output?.state();
      if(o?.pending){
        if(!output.current&&!output.starting&&o.phase==='stopped_pending_cleanup')await output.stop();
        else if(o.live||output.current||output.starting){offerAudioStop();notify('Stop the current audio before sending. Your draft is preserved.');return false;}
        else {offerAudioStop();notify('Previous audio remains unresolved. Sending is paused; your draft is preserved.');return false;}
      }
    }catch(_){notify('Input or audio cleanup is unconfirmed. Your draft is preserved.');return false;}
    const sid=typeof S!=='undefined'?S.session?.session_id:null;
    if(sid){
      try{
        const managed=await root.api('/api/biggy/managed-audio/status?session_id='+encodeURIComponent(sid),{retries:0,timeoutMs:2500,timeoutToast:false});
        if(!current())return false;
        if(readOnly&&managed?.state!=='idle')return false;
        if(managed?.read_only!==true||!['idle','unsettled','cleanup_pending','other_conversation','browser_unsettled'].includes(managed.state)){notify('Audio state is unavailable. Your draft is preserved.');return false;}
        if(managed.state==='browser_unsettled'){offerCoordinatedStop(sid,managed.client_id,managed.playback_id);notify('Previous browser audio needs recovery. Your draft is preserved.');return false;}
        if(managed.state==='unsettled'||managed.state==='cleanup_pending'){offerManagedStop(sid,managed.operation_id);notify('Previous audio needs recovery. Your draft is preserved.');return false;}
        if(managed.state==='other_conversation'){notify('Audio is held by another conversation. Your draft is preserved.');return false;}
      }catch(_){notify('Audio state is unavailable. Your draft is preserved.');return false;}
    }
    // A different browser or a missing receipt must not be cleared here.
    try{
      const status=await root.api('/api/biggy/realtime/custody',{retries:0,timeoutMs:2500,timeoutToast:false});
      if(!current()||(readOnly&&browserPending()))return false;
      const lease=status?.owner?.lease;
      if(status?.read_only!==true||status?.owner?.state!=='observed'||!lease||typeof lease.present!=='boolean'){
        notify('Audio custody could not be verified. Sending is paused; your draft is preserved.');return false;
      }
      if(lease.present&&['input_only','retained_output'].includes(lease.transport)){
        if(readOnly)return false;
        if(lease.transport==='retained_output'){
          if(!output?.state().pending)showUnavailableReceipt();
          notify('Previous audio remains unresolved. Sending is paused; your draft is preserved.');
        }else notify('Previous microphone input is still held. Stop it in its original browser.');
        return false;
      }
    }catch(_){notify('Audio custody is unavailable. Sending is paused; your draft is preserved.');return false;}
    if(!readOnly)dismiss();
    return true;
  }
  root.__biggyPreparePrompt=prepare;
  if(typeof module!=='undefined'&&module.exports)module.exports={prepare,offerAudioStop};
})(typeof window!=='undefined'?window:globalThis);
