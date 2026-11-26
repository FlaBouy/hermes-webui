(() => {
  'use strict';
  const ROOM = '212320ea54408196a7cdc61cb03f148a';
  const SCHEMA = 'chief.gui-relay.v1';
  const monotonicNow=()=>typeof performance!=='undefined'?performance.now():Date.now();
  function receiptNow(receipt,fallback){
    const transport=typeof window!=='undefined'?window.__chiefGuiRelayProvider:null;
    if(typeof transport?.timeBounds==='function'){
      try{return transport.timeBounds(receipt).upper;}catch(_){return NaN;}
    }
    // Pure legacy fixture compatibility; production provider always qualifies
    // a nonce-bound monotonic response clock before the adapter loads.
    return fallback===undefined?Date.now():fallback;
  }
  function timedCopy(transport,source,changes){
    const destination={...source,...changes};
    return typeof transport?.copyTiming==='function'?transport.copyTiming(source,destination):destination;
  }
  function validate(value) {
    if (!value || value.schema !== SCHEMA || value.room !== ROOM || !['ready','busy','disconnected','sign_in_required','unknown'].includes(value.connection)
        || !Number.isSafeInteger(value.observed_at_ms) || !Number.isFinite(receiptNow(value)) || Math.abs(receiptNow(value) - value.observed_at_ms) > 5000
        || !Array.isArray(value.messages) || value.messages.length > 64
        || value.messages.some(m => !m || typeof m.id !== 'string' || !m.id.startsWith(ROOM+'~') || !['Rick','Chief'].includes(m.speaker) || typeof m.text !== 'string')) throw Error('Unqualified Chief connection receipt');
    return value;
  }
  function connectionStatus(receipt,now) {
    now=now===undefined?receiptNow(receipt):now;
    const value=receipt?.call_readiness;
    const fresh=value?.schema==='chief.call-readiness.v2'&&typeof value.ready==='boolean'&&Number.isSafeInteger(value.revision)
      &&Number.isSafeInteger(value.observed_at_ms)&&Number.isSafeInteger(value.expires_at_ms)
      &&now>=value.observed_at_ms-1000&&now<value.expires_at_ms&&value.expires_at_ms-value.observed_at_ms<=5000;
    const connect=receipt?.connect_status;
    const ready=!!fresh&&value.ready===true&&value.phase==='idle'&&(!connect||connect.phase==='connected');
    const phase=fresh?value.phase:'unavailable';
    const connectionReason=connect&&connect.phase!=='connected'?connectStatusText(connect):null;
    const callLabel=connectionReason|| (ready?'Chief ready — LEFT starts':fresh&&phase==='active'?'Chief on call — RIGHT hangs up':fresh&&['starting','ending','restoring'].includes(phase)?'Chief '+phase+' — wait':value?.reason||'Chief readiness not recently verified');
    const elapsed=now-receipt?.observed_at_ms;
    const observerAge=receipt?.snapshot_age_ms+elapsed;
    const observerAttached=receipt?.connection_verified===true&&receipt.snapshot_fresh===true
      &&(!connect||connect.phase==='connected')&&Number.isFinite(elapsed)&&elapsed>=-1000
      &&Number.isFinite(observerAge)&&observerAge>=0&&observerAge<5000;
    const sendReady=observerAttached&&receipt.connection==='ready'&&receipt.capabilities?.normal_submit===true;
    const label=observerAttached?'Chief Observer connected. '+callLabel+' '+(sendReady?'Send ready.':'Send unavailable; draft and delivery restrictions remain in effect.'):callLabel;
    return {observerAttached,sendReady,connected:ready,observerExpiresAt:observerAttached?monotonicNow()+5000-observerAge:null,expiresAt:fresh?value.expires_at_ms:null,localExpiresAt:fresh?monotonicNow()+Math.max(0,value.expires_at_ms-now):null,label,delivery:'observer-and-call-readiness',phase,readiness:value||null};
  }
  function connectStatusText(state){
    if(state?.phase==='connected')return 'Chief Observer connected. Reconnect did not send a message or start a call; Call and Send have separate readiness checks.';
    if(state?.qualification_diagnostic?.draft_present===true)return 'Chief reconnect cannot attach while its unsent draft is present. The draft is preserved; reconnect does not clear or send it.';
    if(state?.phase==='connecting')return 'Connecting Chief Observer. No call or message is being sent.';
    const reasons={native_or_text_custody_held:'A Chief call or text delivery still holds this connection. Reconnect cannot clear that restriction.',target_ambiguous:'More than one Chief target is open. Keep the intended Chief page; reconnect cannot choose for you.',target_unqualified:'The existing Chief page does not qualify. Check its ordinary sign-in and exact Chief profile.',observer_owned:'The Chief observer is already owned. No observer was replaced.',attach_unavailable:'The installed Chief extension could not attach. Check that it is enabled in the existing browser profile.',paired_extension_or_login_unavailable:'The paired Chief extension or ordinary sign-in did not respond before the connection deadline.',observer_stale:'Chief Observer updates are stale. Reconnect checks the existing paired page.',connect_request_failed:'The reconnect request failed. Connection is unconfirmed; no message or call was sent.'};
    return reasons[state?.reason]||'Chief Observer connection is unavailable. Reconnect checks the existing paired page without sending or calling.';
  }
  function deliveredJob(job,messages) {
    const proof=job?.delivery_receipt;
    return proof?.schema==='chief.owner-echo-delivery.v1'&&proof.validated===true&&proof.request_id===job.request_id
      &&typeof proof.owner_message_id==='string'&&proof.owner_message_id.startsWith(ROOM+'~')
      ; // Authenticated durable server proof survives the rolling transcript window.
  }
  function createController({provider,dialog,uuid,restoreFocus,parentSessionId=()=>null,prepareParent=()=>Promise.resolve(parentSessionId()),onConnectionStatus=()=>{}}) {
    const owner={};let opening=null,parentError=''; let boundSession=null,callState=null,callBusy=false,recoveryState=null,recoveryBusy=false,recoveryError='',callVersion=0,recoveryVersion=0;
    let resetNotice='',resetBusy=false;
    let connecting=null,connectState=null,connectBootDone=false,connectId=null,connectRetryAt=0,connectVersion=0,rearmedLossGeneration=null,explicitReconnect=false;
    const recoveryPending=()=>recoveryState?.pending===true;
    const connectNotice=()=>connectState&&(explicitReconnect||connectState.phase!=='connected')?connectStatusText(connectState):'';
    const recoveryNotice=()=>recoveryError || [connectNotice(),explicitReconnect&&connectState?.phase==='connected'?callNotice():''].filter(Boolean).join(' ');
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
    const copyReceipt=(receipt,changes)=>receipt.schema===SCHEMA?timedCopy(typeof provider==='function'?provider():provider,receipt,changes):({...receipt,...changes});
    function paint(receipt) {
      onConnectionStatus(callBusy||connecting?null:receipt);
      if (!shown || closed) return;
      clearTimeout(readinessTimer);readinessTimer=null;
      lastReceipt=receipt;lastMessages = receipt.messages;
      const status=connectionStatus(receipt);
      if(status.expiresAt)readinessTimer=setTimeout(()=>{if(!closed&&lastReceipt===receipt)paint(copyReceipt(receipt,{call_readiness:null}));},Math.max(1,status.localExpiresAt-monotonicNow()+1));
      lastJob = receipt.job || null;
      dialog.showChiefConversation({room:ROOM,contextBinding:'biggy:'+(boundSession||'no-session'),messages:receipt.messages,canReconnect:!callBusy&&!connecting,canReloadExtension:false,canCall:!connecting&&!recoveryBusy&&!recoveryPending()&&!callBusy&&connectionStatus(receipt).connected,canEndCall:!callBusy&&!!connectionStatus(receipt).expiresAt&&receipt.call_readiness?.request_id===callState?.request_id&&['starting','active','ending'].includes(connectionStatus(receipt).phase),callPhase:receipt.call_readiness?.phase,canResetAudio:!resetBusy&&!callBusy&&!connecting,canReturnAudio:!callBusy&&callState?.phase==='uncertain',notice:resetNotice || recoveryNotice() || callNotice() || parentError || (!bound() ? 'This dialog belongs to its original Biggy conversation. Reopen Chief from the intended conversation before sending.' : deliveredJob(receipt.job,receipt.messages) ? readOnlyNotice(receipt) : receipt.capabilities?.normal_submit!==true ? readOnlyNotice(receipt) : notice[receipt.connection]+(receipt.capabilities?.native_call_reason?' '+receipt.capabilities.native_call_reason:'')),canSubmit:!parentError&&!recoveryBusy&&!recoveryPending()&&!callBusy && !audioHeld() &&bound() && receipt.connection==='ready' && !pending && receipt.capabilities?.normal_submit===true}, {owner,reveal,submit,reconnect:()=>connect('reconnect'),call:()=>nativeCall(false),endCall:()=>nativeEnd(),returnAudio:()=>nativeCall(true),resetAudio,restoreFocus,close(){clearTimeout(readinessTimer);readinessTimer=null;closed=true;epoch++;}}); reveal=false;
    }
    async function readConnection() {
      if(connectionReading)return;connectionReading=true;const own=epoch,connectAtRead=connectVersion;
      try{const transport=typeof provider==='function'?provider():provider;
        if(typeof transport?.read!=='function')throw Error('Chief adapter unavailable');
        const observedConnect=typeof transport.connectStatus==='function'?await transport.connectStatus():connectState;
        if(connectAtRead!==connectVersion||own!==epoch)return;
        const original=validate(await transport.read({schema:SCHEMA,room:ROOM}));
        const receipt=timedCopy(transport,original,{connect_status:observedConnect});
        if(connectAtRead!==connectVersion||own!==epoch)return;
        connectState=observedConnect;
        // A server restart loses the in-memory relay, while this tab retains
        // its completed boot flag. Re-establish only the existing connection;
        // this does not start a Call or replay a message.
        const lost=receipt.snapshot_fresh!==true&&receipt.connection_verified!==true
          &&observedConnect?.phase==='unavailable'
          &&observedConnect.reason==='observer_stale';
        const lossGeneration=observedConnect?.request_id||'initial-observer-loss';
        if(lost&&!callBusy&&!connecting&&rearmedLossGeneration!==lossGeneration){
          // One bounded connection attempt per lost generation, using the
          // existing poller/admission. No text/Call replay and no retry loop.
          rearmedLossGeneration=lossGeneration;connectBootDone=false;connectId=null;
        }
        if(own===epoch)onConnectionStatus(callBusy||connecting?null:receipt); // Passive read only: never ensure, paint, reveal or change drafts.
      }catch(_){if(own===epoch)onConnectionStatus(null);}
      finally{connectionReading=false;}
    }
    function read(ensure=false) {
      if (closed) return Promise.resolve();
      if (reading) return reading;
      const own=epoch,callAtRead=callVersion,recoveryAtRead=recoveryVersion;let connectAtRead=connectVersion;
      const task=(async()=>{
      try {
        const transport = typeof provider === 'function' ? provider() : provider;
        if (!transport || typeof transport.ensure !== 'function' || typeof transport.read !== 'function' || typeof transport.submit !== 'function') throw Error('Chief adapter unavailable');
        if (ensure) await transport.ensure({schema:SCHEMA,room:ROOM});
        if(typeof transport.callStatus==='function'){const value=await transport.callStatus();if(callAtRead===callVersion)acceptCall(value);}
        const observedConnect=typeof transport.connectStatus==='function'?await transport.connectStatus():connectState;
        if(connectAtRead!==connectVersion)return;
        const original=validate(await transport.read({schema:SCHEMA,room:ROOM}));
        const receipt=timedCopy(transport,original,{connect_status:observedConnect});
        if (own!==epoch || closed || connectAtRead!==connectVersion) return;
        connectState=observedConnect;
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
    function connect(trigger='boot'){
      if(connecting)return connecting;
      if(trigger==='boot'&&(connectBootDone||monotonicNow()<connectRetryAt))return Promise.resolve(connectState);
      const transport=typeof provider==='function'?provider():provider;
      if(typeof transport?.connect!=='function')return Promise.resolve();
      if(!connectId||trigger==='reconnect')connectId=uuid();
      const ownConnect=++connectVersion;
      if(trigger==='reconnect')explicitReconnect=true;
      connectState={schema:'chief.connect-status.v1',phase:'connecting',reason:'waiting_for_paired_extension',pending:true};
      recoveryError='';onConnectionStatus(null);
      const task=(async()=>{
        try{
          const value=await transport.connect(connectId,trigger);
          if(value?.schema!=='chief.connect-status.v1'||!['connecting','connected','unavailable'].includes(value.phase))throw Error('Invalid connection status');
          if(ownConnect!==connectVersion)return;
          connectState=value;connectBootDone=true;return value;
        }catch(_){if(ownConnect!==connectVersion)return;if(trigger==='boot')connectBootDone=true;connectRetryAt=monotonicNow()+10000;connectState={schema:'chief.connect-status.v1',phase:'unavailable',pending:false,reason:'connect_request_failed'};recoveryError=connectStatusText(connectState);return connectState;}
      })();
      connecting=task;
      const clear=()=>{if(connecting===task)connecting=null;if(lastReceipt&&!closed)paint(copyReceipt(lastReceipt,{connect_status:connectState}));};
      task.then(clear,clear);return task;
    }
    async function resetAudio(){
      if(closed||resetBusy||callBusy||connecting)return;
      resetBusy=true;callBusy=true;callVersion++;resetNotice='Checking Chief connection and audio ownership…';
      if(lastReceipt)paint(lastReceipt);
      const transport=typeof provider==='function'?provider():provider,own=epoch;
      const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
      const check=()=>{if(closed||epoch!==own)throw Error('Reset stopped because this dialog changed.');};
      try{
        if(typeof transport?.callRecover!=='function')throw Error('Audio reset is unavailable.');
        await connect('reconnect');check();
        const connectDeadline=monotonicNow()+20000;
        for(;;){
          connectState=await transport.connectStatus();check();
          if(connectState?.phase==='connected')break;
          if(connectState?.phase==='unavailable'||monotonicNow()>connectDeadline)throw Error('Could not reconnect Chief. Audio remains held.');
          await wait(500);check();
        }
        resetNotice='Verifying current call state. No call or message is being sent.';if(lastReceipt)paint(lastReceipt);
        await wait(1600);check();acceptCall(await transport.callStatus());check();
        if(callState.current_native?.state==='active')throw Error('Chief has an active call. End it before resetting audio.');
        if(callState.current_native?.state!=='idle'||!Number.isFinite(receiptNow(callState))||receiptNow(callState)>=callState.current_native.expires_at_ms)throw Error('Could not verify Chief is idle. Audio remains held.');
        if(!['idle','refused','return_requested','reacquiring','restoring'].includes(callState.phase)){
          acceptCall(await transport.callRecover(callState.request_id,uuid()));check();
        }
        resetNotice='Verifying microphone and speaker recovery…';if(lastReceipt)paint(lastReceipt);
        const deadline=monotonicNow()+6000;
        for(;;){
          acceptCall(await transport.callStatus());check();
          const report=callState.pedal_report,now=receiptNow(callState);
          const physical=['input','output'].every(k=>report?.[k+'_open']===true&&Number.isSafeInteger(report[k+'_at_ms'])&&now>=report[k+'_at_ms']&&now-report[k+'_at_ms']<=1500);
          if(['idle','refused'].includes(callState.phase)&&physical&&report.busy===false&&callState.current_native?.schema==='chief.current-native-state.v1'&&callState.current_native.state==='idle'&&now<callState.current_native.expires_at_ms){resetNotice='Biggy microphone and speaker are ready.';break;}
          if(monotonicNow()>deadline)throw Error('Microphone and speaker recovery could not be verified. Audio remains held.');
          await wait(400);check();
        }
      }catch(error){resetNotice=typeof error?.message==='string'?error.message.slice(0,200):'Could not verify Chief is idle. Audio remains held.';}
      finally{resetBusy=false;callBusy=false;if(!closed&&epoch===own)await read(false);}
    }
    async function nativeEnd(){
      if(closed||callBusy||!callState?.request_id)return;callBusy=true;callVersion++;if(lastReceipt)paint(lastReceipt);
      try{const transport=typeof provider==='function'?provider():provider;acceptCall(await transport.callEnd(callState.request_id));}
      catch(_){/* No retry: authenticated status reports the actual transaction. */}
      finally{callBusy=false;await read(false);}
    }
    async function nativeCall(returning){
      if(closed||callBusy||connecting||recoveryBusy||recoveryPending()||connectState&&connectState.phase!=='connected')return;callBusy=true;callVersion++;onConnectionStatus(null);if(lastReceipt)paint(lastReceipt);
      try{const transport=typeof provider==='function'?provider():provider;acceptCall(await (returning?transport.callReturn(callState.request_id):transport.callRequest()));}
      catch(_){callState={schema:'biggy.chief-call-handoff.v1',phase:'uncertain',request_id:callState?.request_id};}
      finally{callBusy=false;await read(false);}
    }
    async function submit(text) {
      if (parentError || recoveryBusy || recoveryPending() || callBusy || audioHeld() || !bound() || closed || pending || typeof text!=='string' || !text.trim() || text.length>8000) return {accepted:false};
      const receipt=await read();
      if (!receipt || receipt.connection!=='ready' || receipt.capabilities?.normal_submit!==true || parentError || recoveryBusy || recoveryPending() || callBusy || audioHeld() || !bound() || pending || closed) return {accepted:false};
      pending=uuid(); const own=epoch, id=pending;
      paint(copyReceipt(receipt,{connection:'busy'}));
      try {
        const transport = typeof provider === 'function' ? provider() : provider;
        const result=await transport.submit({schema:SCHEMA,room:ROOM,request_id:id,text,session_id:boundSession});
        if (own!==epoch || closed) return {accepted:false};
        if (!result || result.schema!==SCHEMA || result.room!==ROOM || result.request_id!==id || typeof result.accepted!=='boolean') throw Error('Unqualified acceptance');
        if (result.accepted===false && result.outcome==='rejected_before_queue') {pending=null;await read();return {accepted:false};}
        if (result.accepted!==true || result.outcome!=='accepted') throw Error('Unknown acceptance');
        return {accepted:true,request_id:id};
      } catch (_) {if (own===epoch && !closed) paint(copyReceipt(receipt,{connection:'unknown'})); return {accepted:false,unknown:true};}
    }
    return {read,submit,connect,open(){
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
    },async active(){await connect('boot');return shown&&!closed?read(false):readConnection();},suspend(){paint(unavailableReceipt());closed=true;epoch++;},resume(){if (shown && dialog.isChiefConversation?.()) {closed=false;epoch++;reveal=false;return read(false);}return this.active();},close(){clearTimeout(readinessTimer);readinessTimer=null;closed=true;epoch++;},pending(){return pending;}};
  }
  if (typeof module!=='undefined') module.exports={ROOM,SCHEMA,validate,connectionStatus,connectStatusText,deliveredJob,createController};
  if (typeof document==='undefined') return;
  let controller,connectionTimer,lastConnection=connectionStatus(null),latestReadiness=null,indicatorReceipt=null;
  function applyConnectionIndicator(button=document.getElementById('biggyFleetChief')) {
    const duet=window.biggyChiefDuetState?.();
    if(duet){if(button){const label=duet.connected?'Chief connected':'Chief';button.classList.toggle('is-online',duet.connected);button.dataset.chiefConnection=duet.connected?'verified':'unverified';button.title=label;button.setAttribute('aria-label',label);}return;}
    const state=connectionStatus(indicatorReceipt);
    if(button){button.classList.toggle('is-online',state.observerAttached);button.dataset.chiefConnection=state.observerAttached?'verified':'unverified';button.dataset.chiefCallReady=String(state.connected);button.dataset.chiefSendReady=String(state.sendReady);button.dataset.chiefDelivery=state.delivery;button.dataset.chiefCallPhase=state.phase;button.title=state.label;button.setAttribute('aria-label',state.label);}
  }
  window.biggyApplyChiefConnectionIndicator=applyConnectionIndicator;
  function updateConnectionIndicator(receipt) {
    const next=connectionStatus(receipt);
    if(receipt&&latestReadiness&&next.readiness&&(next.readiness.observed_at_ms<latestReadiness.observed_at_ms||next.readiness.revision<latestReadiness.revision))return;
    if(next.readiness)latestReadiness=next.readiness;
    clearTimeout(connectionTimer);connectionTimer=null;
    indicatorReceipt=receipt;lastConnection=next;applyConnectionIndicator();
    if(next.expiresAt&&running&&!polling)schedulePoll();
    const deadlines=[next.localExpiresAt,next.observerExpiresAt].filter(value=>value&&value>monotonicNow());
    if(deadlines.length)connectionTimer=setTimeout(()=>updateConnectionIndicator(receipt),Math.max(1,Math.min(...deadlines)-monotonicNow()+1));
  }
  const get=()=>controller || (controller=createController({provider:()=>window.__chiefGuiRelayProvider,dialog:window.__biggyLiveDialogue,uuid:()=>crypto.randomUUID(),parentSessionId:()=>window.biggyWorkspaceParentSessionId?.(),prepareParent:()=>{if(typeof window.biggyPrepareChiefParent!=='function')throw Error('Biggy conversation preparation is unavailable.');return window.biggyPrepareChiefParent();},onConnectionStatus:updateConnectionIndicator,restoreFocus:()=>document.getElementById('biggyFleetChief')?.focus()}));
  document.addEventListener('click',event=>{
    const trigger=event.target.closest?.('#biggyFleetChief[data-fleet-chief-static="true"]');
    if (!trigger || !window.__biggyLiveDialogue?.showChiefConversation) return;
    event.preventDefault();
    // Rick 2026-11-26: Chief is Claude Duet (static/chief-duet-adapter.js). The GPT Dot path stays as the fallback.
    if(typeof window.biggyChiefDuetOpen==='function')window.biggyChiefDuetOpen();else get().open();
  });
  // Provider owns platform launch/duplicate suppression; no navigation or credentials here.
  // Renew from the qualified receipt's remaining lease, not a fixed cadence.
  // Expiry still clears green independently, including during a stalled read.
  let pollTimer=null,polling=null,running=false,resumePending=false;
  function schedulePoll(){
    clearTimeout(pollTimer);pollTimer=null;
    if(!running||document.hidden||polling)return;
    const remaining=lastConnection.localExpiresAt-monotonicNow();
    const delay=remaining>0?Math.max(50,Math.min(750,remaining/2)):750;
    pollTimer=setTimeout(()=>active(),delay);
  }
  function active(resume=false){
    if(window.__biggyChiefDuet){applyConnectionIndicator();return;}   // Chief is Duet: the Dot connection is not polled
    if(resume)resumePending=true;
    if(polling)return polling;
    if(!running||document.hidden)return;
    if(document.body.dataset.biggyShellReady!=='true'||!window.__chiefGuiRelayProvider){schedulePoll();return;}
    const resumeThisPoll=resumePending;resumePending=false;
    const task=Promise.resolve().then(()=>resumeThisPoll&&controller?controller.resume():get().active());
    polling=task;
    const done=()=>{if(polling===task)polling=null;if(running&&!document.hidden&&resumePending)active();else schedulePoll();};
    task.then(done,done);return task;
  }
  const start=(resume=false)=>{running=true;clearTimeout(pollTimer);pollTimer=null;return active(resume);}; start();
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){updateConnectionIndicator(null);start();}else{clearTimeout(pollTimer);pollTimer=null;}});
  window.addEventListener('pageshow',()=>start(true));
  window.addEventListener('pagehide',()=>{running=false;resumePending=false;clearTimeout(pollTimer);pollTimer=null;updateConnectionIndicator(null);controller?.suspend();});
})();
