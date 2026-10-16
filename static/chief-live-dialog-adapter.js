(() => {
  'use strict';
  const ROOM = '212320ea54408196a7cdc61cb03f148a';
  const SCHEMA = 'chief.gui-relay.v1';
  function validate(value) {
    if (!value || value.schema !== SCHEMA || value.room !== ROOM || !['ready','busy','disconnected','sign_in_required','unknown'].includes(value.connection)
        || !Number.isSafeInteger(value.observed_at_ms) || Math.abs(Date.now() - value.observed_at_ms) > 5000
        || !Array.isArray(value.messages) || value.messages.length > 64
        || value.messages.some(m => !m || typeof m.id !== 'string' || !m.id.startsWith(ROOM+'~') || !['Rick','Chief'].includes(m.speaker) || typeof m.text !== 'string')) throw Error('Unqualified Chief connection receipt');
    return value;
  }
  function connectionStatus(receipt,now=Date.now()) {
    const value=receipt?.call_readiness;
    const fresh=value?.schema==='chief.call-readiness.v2'&&typeof value.ready==='boolean'&&Number.isSafeInteger(value.revision)
      &&Number.isSafeInteger(value.observed_at_ms)&&Number.isSafeInteger(value.expires_at_ms)
      &&now>=value.observed_at_ms-1000&&now<value.expires_at_ms&&value.expires_at_ms-value.observed_at_ms<=5000;
    const ready=!!fresh&&value.ready===true&&value.phase==='idle';
    const phase=fresh?value.phase:'unavailable';
    const label=ready?'Chief ready — LEFT starts':fresh&&phase==='active'?'Chief on call — RIGHT hangs up':fresh&&['starting','ending','restoring'].includes(phase)?'Chief '+phase+' — wait':value?.reason||'Chief readiness not recently verified';
    return {connected:ready,expiresAt:fresh?value.expires_at_ms:null,label,delivery:'call-readiness',phase,readiness:value||null};
  }
  function deliveredJob(job,messages) {
    const proof=job?.delivery_receipt;
    return proof?.schema==='chief.owner-echo-delivery.v1'&&proof.validated===true&&proof.request_id===job.request_id
      &&typeof proof.owner_message_id==='string'&&proof.owner_message_id.startsWith(ROOM+'~')
      ; // Authenticated durable server proof survives the rolling transcript window.
  }
  function createController({provider,dialog,uuid,restoreFocus,parentSessionId=()=>null,prepareParent=()=>Promise.resolve(parentSessionId()),onConnectionStatus=()=>{}}) {
    const owner={};let opening=null,parentError=''; let boundSession=null,callState=null,callBusy=false,recoveryState=null,recoveryBusy=false,recoveryError='',callVersion=0,recoveryVersion=0;
    const recoveryPending=()=>recoveryState?.pending===true;
    const recoveryNotice=()=>recoveryError || (recoveryPending()?'Chief recovery is pending; nothing was sent or called.':recoveryState?.latest?.phase==='blocked'?'Recovery was blocked. Keep Chief idle with no native draft; refresh its page normally if its observer is detached.':recoveryState?.latest?.outcome==='reload_requested'?'Extension worker restart acknowledged. Chief may need an ordinary page refresh; green requires fresh room verification.':'');
    const audioHeld=()=>callState&&!['idle','refused'].includes(callState.phase);
    const callNotice=()=>callState?.readiness?.reason||'';
    function acceptCall(value){if(!value||value.schema!=='biggy.chief-call-handoff.v1'||typeof value.phase!=='string')throw Error('Unqualified audio handoff');callState=value;}
    const currentSession=()=>{const value=parentSessionId();return typeof value==='string' && value ? value : null;};
    const bound=()=>!!boundSession && currentSession()===boundSession;
    let readinessTimer=null;let closed = false, epoch = 0, pending = null, reading = null, connectionReading=false, shown = false, reveal = false, lastMessages = [], lastJob = null, lastReceipt=null;
    const notice = {ready:'Connected to the existing Chief room.',busy:'A Chief request is pending. Nothing was resent.',disconnected:'Chief connection unavailable.',sign_in_required:'Chrome needs an ordinary sign-in to the existing Chief account.',unknown:'Delivery is unconfirmed. Nothing was resent.'};
    function unavailableReceipt() {
      return {messages:lastMessages,job:lastJob,connection:pending || lastJob && !deliveredJob(lastJob,lastMessages)&&!['replied','failed'].includes(lastJob.phase) ? 'unknown' : 'disconnected',snapshot_fresh:false,capabilities:{normal_submit:false}};
    }
    function readOnlyNotice(receipt) {
      if(deliveredJob(receipt.job,receipt.messages))return 'Delivered to Chief. Incoming Chief messages appear here; work completion is unconfirmed.'+(receipt.snapshot_fresh===true?'':' Live observations are unavailable; retained transcript.');
      const unresolved = pending || receipt.connection === 'unknown' || receipt.job && !['replied','failed'].includes(receipt.job.phase);
      const stale = receipt.messages.length && receipt.snapshot_fresh !== true;
      if (unresolved && receipt.job?.browser_observation?.phase==='browser_finish_candidate') return 'A Chief reply was observed. Completion is unconfirmed; the request remains locked. Nothing was resent.';
      if (unresolved) return 'Chief delivery is unresolved. The request remains locked; nothing was resent.' + (stale ? ' Retained transcript; live observations are stale or unavailable.' : '');
      if (stale) return 'Read-only retained Chief transcript; live observations are stale or unavailable. Sending is disabled.';
      if (receipt.job?.phase==='replied' && receipt.job.completion_receipt?.validated===true) return 'Chief reply complete. This connection permits one submission; nothing was resent.';
      if (receipt.messages.length) return 'Chief writer is not ready. This transcript is read-only; nothing will be sent.';
      return 'No Chief transcript has arrived. Sending is disabled.';
    }
    function paint(receipt) {
      onConnectionStatus(callBusy?null:receipt);
      if (!shown || closed) return;
      clearTimeout(readinessTimer);readinessTimer=null;
      lastReceipt=receipt;lastMessages = receipt.messages;
      const status=connectionStatus(receipt);
      if(status.expiresAt)readinessTimer=setTimeout(()=>{if(!closed&&lastReceipt===receipt)paint({...receipt,call_readiness:null});},Math.max(1,status.expiresAt-Date.now()+1));
      lastJob = receipt.job || null;
      dialog.showChiefConversation({room:ROOM,contextBinding:'biggy:'+(boundSession||'no-session'),messages:receipt.messages,canReconnect:!callBusy&&!recoveryBusy&&!recoveryPending()&&!pending&&!audioHeld(),canReloadExtension:!callBusy&&!recoveryBusy&&!recoveryPending()&&!pending&&!audioHeld(),canCall:!recoveryBusy&&!recoveryPending()&&!callBusy&&connectionStatus(receipt).connected,canEndCall:!callBusy&&!!connectionStatus(receipt).expiresAt&&receipt.call_readiness?.request_id===callState?.request_id&&['starting','active','ending'].includes(connectionStatus(receipt).phase),callPhase:receipt.call_readiness?.phase,canReturnAudio:!callBusy&&callState?.phase==='uncertain',notice:callNotice() || parentError || recoveryNotice() || (!bound() ? 'This dialog belongs to its original Biggy conversation. Reopen Chief from the intended conversation before sending.' : deliveredJob(receipt.job,receipt.messages) ? readOnlyNotice(receipt) : receipt.capabilities?.normal_submit!==true ? readOnlyNotice(receipt) : notice[receipt.connection]+(receipt.capabilities?.native_call_reason?' '+receipt.capabilities.native_call_reason:'')),canSubmit:!parentError&&!recoveryBusy&&!recoveryPending()&&!callBusy && !audioHeld() &&bound() && receipt.connection==='ready' && !pending && receipt.capabilities?.normal_submit===true}, {owner,reveal,submit,reconnect:()=>recover('reconnect'),reloadExtension:()=>recover('reload_extension'),call:()=>nativeCall(false),endCall:()=>nativeEnd(),returnAudio:()=>nativeCall(true),restoreFocus,close(){clearTimeout(readinessTimer);readinessTimer=null;closed=true;epoch++;}}); reveal=false;
    }
    async function readConnection() {
      if(connectionReading)return;connectionReading=true;const own=epoch;
      try{const transport=typeof provider==='function'?provider():provider;
        if(typeof transport?.read!=='function')throw Error('Chief adapter unavailable');
        const receipt=validate(await transport.read({schema:SCHEMA,room:ROOM}));
        if(own===epoch)onConnectionStatus(callBusy?null:receipt); // Passive read only: never ensure, paint, reveal or change drafts.
      }catch(_){if(own===epoch)onConnectionStatus(null);}
      finally{connectionReading=false;}
    }
    function read(ensure=false) {
      if (closed) return Promise.resolve();
      if (reading) return reading;
      const own=epoch,callAtRead=callVersion,recoveryAtRead=recoveryVersion;
      const task=(async()=>{
      try {
        const transport = typeof provider === 'function' ? provider() : provider;
        if (!transport || typeof transport.ensure !== 'function' || typeof transport.read !== 'function' || typeof transport.submit !== 'function') throw Error('Chief adapter unavailable');
        if (ensure) await transport.ensure({schema:SCHEMA,room:ROOM});
        if(typeof transport.callStatus==='function'){const value=await transport.callStatus();if(callAtRead===callVersion)acceptCall(value);}
        if(typeof transport.recoveryStatus==='function'){try{const value=await transport.recoveryStatus();if(value?.schema==='chief.control-status.v1'&&recoveryAtRead===recoveryVersion)recoveryState=value;}catch(_){recoveryError='Extension recovery status is unavailable; nothing was retried.';}}
        const receipt=validate(await transport.read({schema:SCHEMA,room:ROOM}));
        if (own!==epoch || closed) return;
        if(pending&&receipt.job?.request_id===pending&&deliveredJob(receipt.job,receipt.messages))pending=null;
        if (pending && receipt.job?.request_id===pending && ['replied','failed'].includes(receipt.job.phase)) {
          if (receipt.job.phase==='replied' && (!((receipt.job.correlation==='chief.public-generation.v1' && receipt.capabilities?.completion_mode==='per_request_observed_edge' && receipt.job.completion_receipt?.validated===true && receipt.job.completion_receipt?.request_id===pending && receipt.job.completion_receipt?.reply_id===receipt.job.reply_id) || receipt.job.correlation==='exact_reply_link') || !receipt.messages.some(m=>m.speaker==='Chief' && m.id===receipt.job.reply_id))) receipt.connection='unknown';
          else pending=null;
        }
        paint(receipt); return receipt;
      } catch (_) { if (own===epoch && !closed) paint(unavailableReceipt()); }
      })();
      reading=task;
      const clear=()=>{if(reading===task)reading=null;};
      task.then(clear,clear);
      return task;
    }
    async function recover(action){
      if(closed||recoveryBusy||recoveryPending()||callBusy||audioHeld()||pending)return;
      recoveryBusy=true;recoveryVersion++;recoveryError='';if(lastReceipt)paint(lastReceipt);
      try{
        const transport=typeof provider==='function'?provider():provider;
        const value=await transport.recoveryRequest(uuid(),action);
        if(value?.schema!=='chief.control-command.v1'||value.action!==action)throw Error('Unqualified recovery');
        recoveryState={schema:'chief.control-status.v1',pending:['queued','claimed','uncertain'].includes(value.phase),latest:value};
      }catch(_){recoveryError='Recovery outcome is unconfirmed. Nothing was resent or called.';}
      finally{recoveryBusy=false;await read(false);}
    }
    async function nativeEnd(){
      if(closed||callBusy||!callState?.request_id)return;callBusy=true;callVersion++;if(lastReceipt)paint(lastReceipt);
      try{const transport=typeof provider==='function'?provider():provider;acceptCall(await transport.callEnd(callState.request_id));}
      catch(_){/* No retry: authenticated status reports the actual transaction. */}
      finally{callBusy=false;await read(false);}
    }
    async function nativeCall(returning){
      if(closed||callBusy||recoveryBusy||recoveryPending())return;callBusy=true;callVersion++;onConnectionStatus(null);if(lastReceipt)paint(lastReceipt);
      try{const transport=typeof provider==='function'?provider():provider;acceptCall(await (returning?transport.callReturn(callState.request_id):transport.callRequest()));}
      catch(_){callState={schema:'biggy.chief-call-handoff.v1',phase:'uncertain',request_id:callState?.request_id};}
      finally{callBusy=false;await read(false);}
    }
    async function submit(text) {
      if (parentError || recoveryBusy || recoveryPending() || callBusy || audioHeld() || !bound() || closed || pending || typeof text!=='string' || !text.trim() || text.length>8000) return {accepted:false};
      const receipt=await read();
      if (!receipt || receipt.connection!=='ready' || receipt.capabilities?.normal_submit!==true || parentError || recoveryBusy || recoveryPending() || callBusy || audioHeld() || !bound() || pending || closed) return {accepted:false};
      pending=uuid(); const own=epoch, id=pending;
      paint({...receipt,connection:'busy'});
      try {
        const transport = typeof provider === 'function' ? provider() : provider;
        const result=await transport.submit({schema:SCHEMA,room:ROOM,request_id:id,text,session_id:boundSession});
        if (own!==epoch || closed) return {accepted:false};
        if (!result || result.schema!==SCHEMA || result.room!==ROOM || result.request_id!==id || typeof result.accepted!=='boolean') throw Error('Unqualified acceptance');
        if (result.accepted===false && result.outcome==='rejected_before_queue') {pending=null;await read();return {accepted:false};}
        if (result.accepted!==true || result.outcome!=='accepted') throw Error('Unknown acceptance');
        return {accepted:true,request_id:id};
      } catch (_) {if (own===epoch && !closed) paint({...receipt,connection:'unknown'}); return {accepted:false,unknown:true};}
    }
    return {read,submit,open(){
      if(opening)return opening;
      const openEpoch=epoch;
      const task=(async()=>{
        if(!pending&&(!lastJob||deliveredJob(lastJob,lastMessages)||['replied','failed'].includes(lastJob.phase))){
          parentError='';
          try{const sid=await prepareParent();if(epoch!==openEpoch)return;if(typeof sid!=='string'||!sid||sid!==currentSession())throw Error('Biggy parent preparation did not match the current conversation.');boundSession=sid;}
          catch(error){if(epoch!==openEpoch)return;boundSession=currentSession();parentError=typeof error?.message==='string'?error.message.slice(0,200):'Biggy conversation preparation is unavailable. Nothing was sent.';}
        }
        if(reading)await reading;
        if(epoch!==openEpoch)return;
        closed=false;shown=true;reveal=true;epoch++;return read(true);
      })();
      opening=task;const clear=()=>{if(opening===task)opening=null;};task.then(clear,clear);return task;
    },async active(){return shown&&!closed?read(false):readConnection();},suspend(){paint(unavailableReceipt());closed=true;epoch++;},resume(){if (shown && dialog.isChiefConversation?.()) {closed=false;epoch++;reveal=false;return read(false);}return this.active();},close(){clearTimeout(readinessTimer);readinessTimer=null;closed=true;epoch++;},pending(){return pending;}};
  }
  if (typeof module!=='undefined') module.exports={ROOM,SCHEMA,validate,connectionStatus,deliveredJob,createController};
  if (typeof document==='undefined') return;
  let controller,connectionTimer,lastConnection=connectionStatus(null),latestReadiness=null;
  function applyConnectionIndicator(button=document.getElementById('biggyFleetChief')) {
    const state=lastConnection.expiresAt&&Date.now()<lastConnection.expiresAt?lastConnection:connectionStatus(null);
    if(button){button.classList.toggle('is-online',state.connected);button.dataset.chiefConnection=state.connected?'verified':'unverified';button.dataset.chiefDelivery=state.delivery;button.dataset.chiefCallPhase=state.phase;button.title=state.label;button.setAttribute('aria-label',state.label);}
  }
  window.biggyApplyChiefConnectionIndicator=applyConnectionIndicator;
  function updateConnectionIndicator(receipt) {
    const next=connectionStatus(receipt);
    if(receipt&&latestReadiness&&next.readiness&&(next.readiness.observed_at_ms<latestReadiness.observed_at_ms||next.readiness.revision<latestReadiness.revision))return;
    if(next.readiness)latestReadiness=next.readiness;
    clearTimeout(connectionTimer);connectionTimer=null;
    const state=lastConnection=next;applyConnectionIndicator();
    if(state.expiresAt)connectionTimer=setTimeout(()=>updateConnectionIndicator(null),Math.max(1,state.expiresAt-Date.now()+1));
  }
  const get=()=>controller || (controller=createController({provider:()=>window.__chiefGuiRelayProvider,dialog:window.__biggyLiveDialogue,uuid:()=>crypto.randomUUID(),parentSessionId:()=>window.biggyWorkspaceParentSessionId?.(),prepareParent:()=>{if(typeof window.biggyPrepareChiefParent!=='function')throw Error('Biggy conversation preparation is unavailable.');return window.biggyPrepareChiefParent();},onConnectionStatus:updateConnectionIndicator,restoreFocus:()=>document.getElementById('biggyFleetChief')?.focus()}));
  document.addEventListener('click',event=>{
    const trigger=event.target.closest?.('#biggyFleetChief[data-fleet-chief-static="true"]');
    if (!trigger || !window.__biggyLiveDialogue?.showChiefConversation) return;
    event.preventDefault();get().open();
  });
  // Provider owns platform launch/duplicate suppression; no navigation or credentials here.
  const active=()=>{if (!document.hidden && document.body.dataset.biggyShellReady==='true' && window.__chiefGuiRelayProvider) get().active();};
  let timer; const start=()=>{if (!timer) timer=setInterval(active,750);active();}; start();
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)updateConnectionIndicator(null);active();});window.addEventListener('pageshow',()=>{start();controller?.resume();});
  window.addEventListener('pagehide',()=>{updateConnectionIndicator(null);clearInterval(timer);timer=null;controller?.suspend();});
})();
