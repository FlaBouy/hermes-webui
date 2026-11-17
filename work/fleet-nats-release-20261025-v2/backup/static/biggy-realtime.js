/* Biggy API Voice: native GUI session + TEXT-only Realtime + Austin only. */
(function (root) {
  'use strict';
  // Pure state seam used by offline adversarial tests as well as the GUI.
  class Delivery {
    constructor(id,userText='') { this.id=id; this.userText=userText; this.text=''; this.queued=0; this.heard=''; this.stopped=false; this.done=false; }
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
  const EXPLICIT_ARGUS_START=/^\s*(?:(?:hey\s+)?bigg(?:y|ie)\s*[,!:]?\s*)?(?:ask|have)\s+ARGUS\b/i;
  const EXPLICIT_ARGUS_NATURAL=[/\bhave\s+ARGUS\s+(?:map|pull|get|find|show|track|route|look|wake|dispatch|check|run|send|open|prepare|build|create|plot|navigate|plan|fetch)\b/i,
    /\bask\s+ARGUS\s+to\b/i,/\bwake\s+ARGUS\b.*\b(?:map|route|track|pull|find|show|get)\b/i,
    /\b(?:see(?:ing)?|try(?:ing)?)\b.*\bwake\s+ARGUS\b.*\bhave\s+ARGUS\b/i];
  const EXPLICIT_ARGUS_NEGATED=/\b(?:don'?t|do not|never|not)\s+(?:ask|have|wake|tell|get|dispatch)\s+.*\bARGUS\b/i;
  const EXPLICIT_ARGUS_OWNER_ASK=/\b(?:can|could|will|would)\s+you\s+(?:please\s+)?(?:have|ask)\s+ARGUS\b/i;
  const EXPLICIT_ARGUS_HYPOTHETICAL=/\b(?:could|would|might|maybe|perhaps)\s+have\s+ARGUS\b/i;
  function normalizeExplicitArgusAliases(candidate){
    return String(candidate||'')
      .replace(/\b(?:artis|clarkus)\b/gi,'ARGUS')
      .replace(/\b((?:ask|have|tell|need|wake|get|getting|got)\s+)august\b/gi,'$1ARGUS');
  }
  function withoutQuotedFragments(candidate){
    return candidate.replace(/"[^"]*"|'[^']*'/g,'');
  }
  function ownerImperativeArgus(candidate){
    if(EXPLICIT_ARGUS_START.test(candidate)||EXPLICIT_ARGUS_OWNER_ASK.test(candidate))return true;
    const plain=withoutQuotedFragments(candidate);
    if(!EXPLICIT_ARGUS_NATURAL.some(pattern=>pattern.test(plain)))return false;
    if(EXPLICIT_ARGUS_HYPOTHETICAL.test(plain)&&!EXPLICIT_ARGUS_OWNER_ASK.test(candidate))return false;
    return true;
  }
  function explicitArgusWork(text){
    const raw=String(text||'').trim();
    if(!raw||raw.length>8000||/^\s*["'].*["']\s*$/.test(raw))return false;
    const candidate=normalizeExplicitArgusAliases(raw);
    if(EXPLICIT_ARGUS_NEGATED.test(candidate))return false;
    if(/\bwe\s+(?:could|would|might)\s+have\s+ARGUS\b/i.test(withoutQuotedFragments(candidate)))return false;
    return ownerImperativeArgus(candidate);
  }
  const explicitWork=explicitArgusWork;
  function coreHandoffRequested(response){
    if(response?.status!=='completed')return false;
    const calls=(Array.isArray(response.output)?response.output:[]).filter(item=>item?.type==='function_call');
    if(!calls.length)return false;
    if(calls.length!==1||calls[0].name!=='handoff_to_pa_core')throw Error('Unsupported Core handoff tool call.');
    const args=JSON.parse(calls[0].arguments);
    if(!args||Array.isArray(args)||typeof args!=='object'||Object.keys(args).some(key=>!['read_plan','rea_request','rag_request'].includes(key))||Object.keys(args).length>1||Object.values(args).some(value=>value===null))throw Error('Core handoff cannot replace the owner request.');
    return args;
  }
  const ROUTE_ORIGIN_SUPPLY=/^(?:starting\s+point\s+(?:will\s+be|is)|start(?:ing)?\s+from)\s+/i;
  const ASSISTANT_ORIGIN_ASK=/\b(?:where\s+are\s+you\s+starting|what(?:'s|\s+is)\s+your\s+starting\s+point|default\s+start\s+point|name\s+the\s+starting)\b/i;
  const ROUTE_DEST=/\b(?:route|map|drive|trip)\s+to\s+(.+?)(?:\?|\.|$)/i;
  const NATIVE_MAP_USER=/\b(?:have|ask)\s+(?:argus|artis)\b.*\b(?:map|route|drive|trip)\b/i;
  const ROUTE_DEST_USER=/\b(?:map|route|drive|trip)\b.{0,60}\bto\s+(.+?)(?:\.|$)/i;
  function routeClarificationScanEnd(rows,current){
    if(!rows.length)return null;
    const last=rows[rows.length-1];
    if(!last||typeof last!=='object')return null;
    if(last.role==='user'){
      const tail=String(last.content||'').trim();
      if(tail===current)return rows.length-2;
      if(tail)return null;
      return rows.length-1;
    }
    if(last.role==='assistant')return rows.length-1;
    return null;
  }
  function composeRouteOriginHandoffFromMessages(text,messages){
    const raw=String(text||'').trim();
    if(!raw||explicitWork(raw)||!ROUTE_ORIGIN_SUPPLY.test(raw))return null;
    const rows=Array.isArray(messages)?messages.filter(item=>item&&typeof item==='object'):[];
    if(!rows.length)return null;
    const scanEnd=routeClarificationScanEnd(rows,raw);
    if(scanEnd===null)return null;
    let destination=null;
    let originAskIdx=null;
    let nativeIdx=null;
    const start=Math.max(0,scanEnd-7);
    for(let i=scanEnd;i>=start;i--){
      const row=rows[i];
      const content=String(row?.content||'');
      if(row?.role==='assistant'&&originAskIdx===null){
        if(ASSISTANT_ORIGIN_ASK.test(content)&&/\b(?:route|map|drive|trip)\b/i.test(content)){
          const m=content.match(ROUTE_DEST);
          if(m)destination=m[1].trim();
          originAskIdx=i;
        }
        continue;
      }
      if(row?.role==='user'&&originAskIdx!==null&&nativeIdx===null){
        if(row.biggy_native_request_id&&NATIVE_MAP_USER.test(content)){
          const m=content.match(ROUTE_DEST_USER);
          if(m)destination=destination||m[1].trim();
          nativeIdx=i;
          break;
        }
      }
    }
    if(originAskIdx===null||nativeIdx===null||!destination||nativeIdx>=originAskIdx)return null;
    const origin=raw.replace(/^(?:starting\s+point\s+(?:will\s+be|is)|start(?:ing)?\s+from)\s*/i,'').replace(/\.\s*$/,'').trim();
    if(!origin)return null;
    return 'Have ARGUS map a driving route from '+origin+' to '+destination+'. Owner follow-up: '+raw;
  }
  const TRIP_FOLLOWUP=/\b(?:trip|travel|route|driv(?:e|ing)|maps?|lodging|accommod?ations?|hotels?|motels?|entertainment|attractions?|activities|restaurants?|dining|meals?|food|fuel|parking|check.in|check.out|booking|book|reserve|reservations?|per.night|stay|tickets?)\b|^(?:what\s+(?:else|can\s+we\s+do)|(?:compare|prefer|choose|pick|select)\b|(?:option|selection)\s|(?:the\s+)?(?:first|second|third)\s+(?:one|option)|(?:we|there)\s+(?:are|will\s+be)\s+\d|(?:yes|no|sure|okay|ok)\b)/i;
  const TRIP_RESET=/\b(?:cancel|forget|clear|end|stop)\s+(?:the\s+|this\s+|our\s+|my\s+)?trip\b|\b(?:start|plan)\s+(?:a\s+)?(?:new|different)\s+trip\b/i;
  function composeTripFollowup(text,messages){
    const raw=String(text||'').trim();
    if(!raw||TRIP_RESET.test(raw)||!TRIP_FOLLOWUP.test(raw))return null;
    for(const row of [...(Array.isArray(messages)?messages:[])].reverse()){
      if(row?.role==='user'&&TRIP_RESET.test(String(row.content||'')))return null;
      const model=row?.map_view_model;
      if(row?.role==='assistant'&&model?.schema==='argus.map_view_model.v1'&&model.emitted_by==='A.R.G.U.S. PA Tool'&&model.available===true&&model.destination?.label&&(row.delivery_state==='completed'||row.ask_jarvis_hard_bind)){
        // The native system context supplies the trip. Keep Rick's words intact.
        return raw;
      }
    }
    return null;
  }
  const ROUTE_ORIGIN_LOOKUP_STALE=Symbol.for('biggy.routeOriginLookupStale');
  function isRouteOriginLookupStale(value){return value===ROUTE_ORIGIN_LOOKUP_STALE;}
  async function composedRouteOriginHandoffWithState(text,state){
    const raw=String(text||'').trim();
    if(!raw||explicitWork(raw)||(!ROUTE_ORIGIN_SUPPLY.test(raw)&&!TRIP_FOLLOWUP.test(raw)))return null;
    const target=String(state?.target||'').trim();
    if(!target||typeof state?.isBound!=='function'||!state.isBound())return ROUTE_ORIGIN_LOOKUP_STALE;
    try{
      const response=await state.fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store'});
      if(!state.isBound())return ROUTE_ORIGIN_LOOKUP_STALE;
      if(!response.ok)return null;
      const data=await response.json();
      if(!state.isBound())return ROUTE_ORIGIN_LOOKUP_STALE;
      if(data.session?.session_id&&data.session.session_id!==target)return ROUTE_ORIGIN_LOOKUP_STALE;
      return composeRouteOriginHandoffFromMessages(raw,data.session?.messages||[])||composeTripFollowup(raw,data.session?.messages||[]);
    }catch{return null;}
  }
  async function resolveExplicitHandoffTextWithState(text,state){
    if(explicitWork(text))return typeof text==='string'?text:null;
    return await composedRouteOriginHandoffWithState(text,state);
  }
  function resultPlaybackTimeoutMs(text,durationSeconds){
    const words=String(text||'').trim().split(/\s+/).filter(Boolean).length;
    const expected=Number.isFinite(durationSeconds)&&durationSeconds>0?durationSeconds*1000:words*850;
    return Math.max(45000,Math.min(180000,Math.ceil(expected+15000)));
  }
  const DISPLAYED_AUDIO_SUFFIX='\n[Displayed text; audio was not requested.]';
  const playbackStatusSuffix=state=>state==='interrupted'||state==='uncertain'
    ?'\n[Playback '+state+'; the current partial sentence and remainder are not established as heard.]':null;
  function stripKnownDeliverySuffix(text,meta){
    if(meta.evidence==='displayed_text_audio_not_requested'&&text.endsWith(DISPLAYED_AUDIO_SUFFIX))
      return text.slice(0,-DISPLAYED_AUDIO_SUFFIX.length);
    const suffix=playbackStatusSuffix(meta.state);
    return suffix&&text.endsWith(suffix)?text.slice(0,-suffix.length):text;
  }
  function publicAssistantText(message){
    if(!message||message.role!=='assistant')return null;
    const meta=message.biggy_realtime;if(!meta)return null;
    if(meta.state==='pending'&&typeof meta.draft_text==='string'&&meta.draft_text.trim())return meta.draft_text.trim();
    const generated=meta.generated_text;
    if(typeof generated==='string'&&generated.trim())return generated.trim();
    const raw=String(message.content||'');
    return stripKnownDeliverySuffix(raw,meta).trim();
  }
  let voiceOutput=true,voiceMutedExplicitly=false,ready=false,connecting=false,yielding=false,heartbeatBusy=false,ragReadCallable=false;
  function routeOutputMuted(){
    if(typeof root.__biggyRouteOutputMuted==='function')return !!root.__biggyRouteOutputMuted();
    const btn=typeof document!=='undefined'?document.getElementById('biggyAudioRoute'):null;
    return !!(btn&&btn.dataset.outputMuted==='true');
  }
  function austinDeliveryEnabled(){
    if(routeOutputMuted())return false;
    if(voiceMutedExplicitly)return false;
    return !!voiceOutput;
  }
  function reconcileReadySilentConnection(){
    if(!ready||connecting||routeOutputMuted()||voiceMutedExplicitly||voiceOutput)return;
    voiceOutput=true;
    root.__biggyApiVoiceActive=true;
    const btn=typeof document!=='undefined'?document.getElementById('btnGptVoice'):null;
    if(btn)btn.setAttribute('aria-pressed','true');
  }
  function syncVoiceChrome(){
    const active=austinDeliveryEnabled()&&(ready||connecting);
    root.__biggyApiVoiceActive=active;
    const btn=typeof document!=='undefined'?document.getElementById('btnGptVoice'):null;
    if(btn)btn.setAttribute('aria-pressed',active?'true':'false');
  }
  function ensureTurnRows(state,sessionId,owner,userText){
    if(!state?.session||state.session.session_id!==sessionId||!Array.isArray(state.messages))return null;
    let assistant=state.messages.find(item=>item.role==='assistant'&&item.biggy_realtime?.turn_id===owner.id);
    if(!assistant){
      const now=Math.floor(Date.now()/1000);
      if(!state.messages.some(item=>item.role==='user'&&item.biggy_realtime?.turn_id===owner.id))
        state.messages.push({role:'user',content:String(userText||'').trim(),timestamp:now,
          biggy_realtime:{turn_id:owner.id,state:'completed',transport:'browser'}});
      assistant={role:'assistant',content:'',timestamp:now,tts_owner:'api_realtime_austin',
        biggy_realtime:{turn_id:owner.id,state:'pending',transport:'browser'}};
      state.messages.push(assistant);
    }
    return assistant;
  }
  function presentDraftProjection(state,sessionId,owner,text,present){
    if(!state?.session||state.session.session_id!==sessionId||!owner||owner.stopped)return false;
    const row=ensureTurnRows(state,sessionId,owner,owner.userText);
    if(!row)return false;
    row.content=text;
    row._biggyApiVoiceDraft=true;
    if(typeof present==='function')present(sessionId,owner.id,text);
    return true;
  }
  if(typeof module!=='undefined'&&module.exports){
    module.exports={Delivery,coreHandoffRequested,resultPlaybackTimeoutMs,explicitWork,explicitArgusWork,composeTripFollowup,routeClarificationScanEnd,composeRouteOriginHandoffFromMessages,
      ROUTE_ORIGIN_LOOKUP_STALE,isRouteOriginLookupStale,composedRouteOriginHandoffWithState,resolveExplicitHandoffTextWithState,
      publicAssistantText,routeOutputMuted,austinDeliveryEnabled,
      reconcileReadySilentConnection,ensureTurnRows,presentDraftProjection,voiceMutedExplicitly:()=>voiceMutedExplicitly,
      setVoiceMutedExplicitly:v=>{voiceMutedExplicitly=!!v;},setVoiceOutput:v=>{voiceOutput=!!v;},
      setReadyState:v=>{ready=!!v;},playbackStatusSuffix,stripKnownDeliverySuffix};
    return;
  }
  const $=id=>document.getElementById(id);
  let pc=null,dc=null,sender=null,mic=null,lease='',sid='',epoch=0;
  let turn=null,chain=Promise.resolve(),write=Promise.resolve(),heartbeat=null,poll=null;
  let abortSpeech=null,stopAudio=null,audio=null,capture=null;
  let silentTrack=null,silentContext=null,silentOsc=null;
  let nativeSend=null,installed=false,ending=false,inputQueue=Promise.resolve(),pendingHandoff=null,resultPlayback=null;
  const inputIds=new Set();let holdWanted=false,inputCapture=false,captureGeneration=0,captureError='';const captureItems=new Map();let captureOrder=[],captureTexts=new Map(),captureSpeaking=false,captureFinalize=null,captureDeadline=null;const capturePending=new Set();
  const guiState=()=>typeof S!=='undefined'?S:root.S;
  const isBiggy=()=>{const state=guiState(),profile=state?.activeProfile;return String(profile||state?.session?.profile||'').toLowerCase()==='biggy';};
  const currentSid=()=>String(root.biggyWorkspaceParentSessionId?.()||guiState()?.session?.session_id||'');
  function captureRouteOriginHandoffState(){
    const target=String(currentSid()||'').trim(),mine=epoch,boundSid=sid;
    return {target,isBound:()=>mine===epoch&&boundSid===sid&&String(currentSid()||'').trim()===target,
      fetch:(url,init)=>fetch(url,init)};
  }
  async function composedRouteOriginHandoff(text){
    if(!sid)return null;
    return composedRouteOriginHandoffWithState(text,captureRouteOriginHandoffState());
  }
  async function resolveExplicitHandoffText(text){
    if(explicitWork(text))return typeof text==='string'?text:null;
    if(!sid)return null;
    return resolveExplicitHandoffTextWithState(text,captureRouteOriginHandoffState());
  }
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
    presentDraftProjection(state,sid,owner,owner.text,(sessionId,turnId,text)=>{
      if(typeof root.__biggyPresentApiVoiceDraft==='function')root.__biggyPresentApiVoiceDraft(sessionId,turnId,text);
      else root.__biggyPresentApiVoiceTurn?.(sessionId,turnId);
      root.__biggyRenderArgusConversationLaneNow?.();
    });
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
      write=api('finish',{...owner.receipt(state),...(owner.workspaceHanding?{workspace_handoff:true}:{})});await write;
      if(!bound(mine))return;
      turn=null;chain=Promise.resolve();ending=false;
      if(owner.workspace&&!owner.workspaceHanding)owner.workspace.settle(
        ['completed','displayed'].includes(state)?{reply:owner.text,backend:'gpt',execution_backend:'browser_realtime',submission_accepted:true,delivery_state:state}:
        {pending:true,reply:'',progress:'Response '+state+'. Check this exact retained request; nothing was resent.'});
      status('Austin · connected · microphone '+(mic?'on':'off'));await refresh(mine,owner.id);
    } catch {status('Delivery saving failed. Reconnect explicitly; nothing will be resent.');await disconnect(false);}
  }
  const ARGUS_NOTICE="I'm handing this to ARGUS to check the backend systems. Retrieval may take a moment.";
  function workspaceResult(workspace, result){
    return {...result,session_id:workspace.session_id,request_id:workspace.request_id,
      workspace_snapshot:workspace.snapshot,question:workspace.question};
  }
  async function prepareWorkspace(target){
    if(!isBiggy()||currentSid()!==target||turn||ending||pendingHandoff||yielding||connecting
        ||guiState()?.busy||guiState()?.activeStreamId)throw Error('Wait for this Biggy conversation to become idle. Nothing was sent.');
    if(!ready)await connect({audio:austinDeliveryEnabled(),explicitDisplayOnly:!austinDeliveryEnabled()});
    if(!ready||!bound()||sid!==target||turn||ending||pendingHandoff)throw Error('The existing Realtime conversation is unavailable. Nothing was sent.');
    return {session_id:target};
  }
  async function discussWorkspace(record,options={}){
    if(!ready||!bound()||sid!==record.session_id||!isBiggy()||turn||ending||pendingHandoff||yielding)
      throw Error('The Realtime conversation changed or is busy. Nothing was sent.');
    const workspace={...JSON.parse(JSON.stringify(record)),onProgress:options.onProgress};
    const result=new Promise(resolve=>{
      let settled=false;
      const timer=setTimeout(()=>done({pending:true,reply:'',progress:'Delivery is uncertain. Check this retained request; nothing was resent.'}),240000);
      function done(value){if(settled)return;settled=true;clearTimeout(timer);resolve(workspaceResult(workspace,value));}
      workspace.settle=done;
    });
    const accepted=await begin(record.question,'workspace_'+record.request_id,workspace);
    if(!accepted)workspace.settle({pending:true,reply:'',progress:'Submission disposition is unknown. Nothing was resent.'});
    return result;
  }
  async function begin(text,inputId,workspace=null){
    if(!ready||!bound()||ending)return;
    if(inputId&&inputIds.has(inputId))return;
    if(turn&&workspace)throw Error('The current turn is busy. Nothing was sent.');
    if(turn)await finish('interrupted');
    if(!ready||!bound()||ending)return;
    if(inputId)inputIds.add(inputId);
    const mine=epoch,id='v_'+crypto.randomUUID().replaceAll('-','').slice(0,28);
    reconcileReadySilentConnection();
    const owner=new Delivery(id,text);owner.workspace=workspace;owner.audible=austinDeliveryEnabled();turn=owner;status('Biggy is responding…');
    try {
      const saved=await api('begin',{turn_id:id,text,delivery_mode:owner.audible?'audio':'displayed',...(workspace?{request_id:workspace.request_id,workspace_discussion:workspace.snapshot}:{})});
      if(!bound(mine)||turn!==owner)return;
      ragReadCallable=(Array.isArray(saved.tools)?saved.tools:[]).some(tool=>tool?.name==='handoff_to_pa_core'&&tool.parameters?.properties?.rag_request?.properties?.operation?.enum?.join(',')==='status,source,evidence,operation_status');
      root.__biggyRevealConversationLaneForOutgoingTurn?.(sid);
      renderDraft(owner);
      void refresh(mine,owner.id);
      // Refresh tools on every turn, including an already-connected session.
      if(saved.tools)sendEvent({type:'session.update',session:{type:'realtime',tools:saved.tools,tool_choice:'auto'}});
      // Out-of-band responses have NO provider conversation context. Every turn
      // receives only the canonical durable heard transcript, including this user.
      sendEvent({type:'response.create',response:{conversation:'none',metadata:{turn_id:id},
        output_modalities:['text'],input:saved.input}});
      return true;
    } catch(error) {
      if(workspace&&[400,401,403].includes(error?.status))workspace.settle({read_terminal:true,
        read_failure_confirmed:true,submission_accepted:false,execution:'not_started',reply:'',
        message:'Realtime submission was refused before admission. '+String(error.message||'')+' Nothing was resent.'});
      if(bound(mine)){status('Question was not resubmitted. Reconnect explicitly.');await disconnect(false);}
    }
  }
  function discardCapture(message){captureError=message;inputCapture=false;capturePending.clear();captureOrder=[];captureTexts.clear();clearTimeout(captureFinalize);clearTimeout(captureDeadline);status(message);}
  function submitCapture(mine=epoch,generation=captureGeneration){
    clearTimeout(captureFinalize);
    if(!bound(mine)||generation!==captureGeneration||holdWanted||captureSpeaking||capturePending.size||!captureTexts.size)return;
    const text=captureOrder.map(id=>captureTexts.get(id)||'').join(' ').trim(),id='capture_'+generation;
    captureOrder=[];captureTexts.clear();inputCapture=false;clearTimeout(captureDeadline);
    inputQueue=inputQueue.then(async()=>{await write;if(!bound(mine))return;
      await begin(text,id);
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
      owner.text+=event.delta||'';owner.workspace?.onProgress?.({phase:'responding',text:owner.text});if(owner.audible)for(const part of owner.segments())enqueue(part,owner,mine);
      status('Austin · responding');renderDraft(owner);
    }
    if(event.type==='response.done'&&event.response?.id===owner.responseId){
      if(owner.done)return;
      owner.done=true;
      if(event.response.status!=='completed'){finish('uncertain');return;}
      let handoff=false;
      try{handoff=coreHandoffRequested(event.response);}catch{status('Core handoff was invalid; nothing was submitted.');finish('uncertain');return;}
      if(handoff){
        // Only the bound current turn can transfer custody. The model chooses
        // routing; it cannot replace Rick's words or bypass Core authorization.
        // A routing preamble is not the requested answer. Retire its audio
        // custody now rather than waiting for TTS before starting the tool.
        // finish records only completed playback as heard; no audio ACK is forged.
        (async()=>{
          if(!bound(mine)||turn!==owner||owner.stopped)return;
          if(owner.workspace){
            owner.text+=(owner.text?'\n':'')+ARGUS_NOTICE;
            owner.workspace.onProgress?.({phase:'argus_handoff',text:owner.text,voice:owner.audible?'pending':'muted'});
            renderDraft(owner);
            if(owner.audible){
              for(const part of owner.segments(true))enqueue(part,owner,mine);
              await chain;
              if(!bound(mine)||turn!==owner||owner.stopped||owner.heard!==owner.text)return;
            }
            owner.workspaceHanding=true;
            await finish(owner.audible?'completed':'displayed');
            if(!bound(mine)||turn||ending){owner.workspace.settle({pending:true,reply:'',progress:'Handoff interrupted; nothing was resent.'});return;}
            owner.workspace.onProgress?.({phase:'argus_retrieval',text:ARGUS_NOTICE,voice:owner.audible?'completed':'muted'});
            const result=await delegate(owner.userText,null,null,owner.workspace);
            owner.workspace.settle(result||{pending:true,reply:'',progress:'ARGUS result is uncertain. Nothing was resent.'});
          }else{
            owner.text+=(owner.text?'\n':'')+ARGUS_NOTICE;renderDraft(owner);
            if(owner.audible){for(const part of owner.segments(true))enqueue(part,owner,mine);await chain;
              if(!bound(mine)||turn!==owner||owner.stopped||owner.heard!==owner.text)return;}
            await finish(owner.audible?'completed':'displayed');
            if(!bound(mine)||turn||ending)return;
            await delegate(owner.userText,null,handoff.read_plan,null,handoff.rea_request,handoff.rag_request);
          }
        })().catch(()=>status('Tool handoff interrupted; nothing was resent.'));
        return;
      }
      if(!owner.audible){finish('displayed');return;}
      for(const part of owner.segments(true))enqueue(part,owner,mine);
      chain.then(()=>{if(bound(mine)&&turn===owner&&!owner.stopped)finish(owner.heard===owner.text?'completed':'uncertain');});
    }
    if(event.type==='error'){status('API error; response was not replayed.');finish('uncertain');}
  }
  async function disconnect(save=true,releaseOwner=true){
    if(save&&turn&&!turn.stopped)await finish('interrupted');
    if(turn?.workspace&&!turn.workspaceHanding)turn.workspace.settle({pending:true,reply:'',progress:'Connection ended; delivery is uncertain. Nothing was resent.'});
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
    if(options.audio===false&&options.explicitDisplayOnly)voiceMutedExplicitly=true;
    else if(options.audio!==false)voiceMutedExplicitly=false;
    if(options.audio===true||(options.audio!==false&&!voiceMutedExplicitly&&!routeOutputMuted()))voiceOutput=true;
    else if(options.explicitDisplayOnly)voiceOutput=false;
    let target=currentSid();
    if(!target){
      if(connecting)return;
      connecting=true;
      try {
        if(typeof root.newSession!=='function')throw Error('Biggy conversation startup is unavailable.');
        await root.newSession(false,{worktree:false});
        target=currentSid();
        if(!target)throw Error('Biggy conversation could not be started.');
      } finally {connecting=false;}
    }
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
      ready=true;connecting=false;syncVoiceChrome();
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
      status('Checking the saved result…');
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
  async function delegate(spoken,submittedOverride=null,readPlan=null,workspace=null,reaRequest=null,ragRequest=null){
    if(ragRequest&&(!ragReadCallable||readPlan||reaRequest||workspace)){status('Read-only RAG is unavailable in this exact loaded conversation. Nothing was submitted.');return {read_terminal:true,submission_accepted:false,reply:'',message:'RAG capability is unconfirmed; no fallback or resend.'};}
    const submitted=submittedOverride||(typeof spoken==='string'?null:composerSnapshot());
    const text=typeof spoken==='string'?spoken:submitted.raw.trim(),target=currentSid();
    if(!text||!ready||!bound()||ending||pendingHandoff)return;
    if(turn)await finish('interrupted');
    if(!ready||!bound()||ending)return;
    ending=true;
    const rid=workspace?.request_id||'h_'+crypto.randomUUID().replaceAll('-','').slice(0,28);
    pendingHandoff={rid,target,state:'pending',identity:{sid,lease}};
    root.__biggyBeginTravelRequest?.(text,rid);
    const ownership=pendingHandoff.identity;let ownerRenew=null,displayTimer=null,ackTimer=null,delivery='unknown';
    try {
      root.__biggyBindGovernedQuickAckPoll?.(target,rid);
      const pollAck=()=>{if(currentSid()===target&&pendingHandoff?.rid===rid&&austinDeliveryEnabled())root.__biggyPollSyncProgress?.(target,rid);};
      const pending=api('handoff',{request_id:rid,text,...(readPlan?{read_plan:readPlan}:{}),...(reaRequest?{rea_request:reaRequest}:{}),...(ragRequest?{rag_request:ragRequest}:{}),...(workspace?{workspace_discussion:workspace.snapshot}:{})});
      pollAck();ackTimer=setInterval(pollAck,1000);
      await disconnect(false,false);
      const pendingBar=$('gptVoiceBar');if(pendingBar)pendingBar.style.display='';status('Checking…');
      ownerRenew=setInterval(()=>api('heartbeat',{},ownership).catch(()=>stopPlayback()),10000);
      displayTimer=setInterval(()=>{if(currentSid()===target&&typeof root.loadSession==='function')root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-handoff-pending'}).then(()=>{if(currentSid()===target&&pendingHandoff?.rid===rid)root.__biggyPresentApiVoiceTurn?.(target,rid);}).catch(()=>{});},3000);
      let accepted=false,terminalFailure=null;
      await pending.then(()=>{accepted=true;}).catch(error=>{
        let result=null;try{result=JSON.parse(error.body||'null');}catch{}
        if(result?.request_id===rid&&result.accepted_request===true&&result.final_answer===false)terminalFailure=result;
        else if(error.status>=400&&error.status<500&&!(workspace&&error.status===409)&&typeof result?.error==='string')terminalFailure={error:result.error+' Nothing was resent.'};
        else status('Work disposition uncertain; checking this exact retained request. Nothing was resent.');
      });
      if(terminalFailure){
        status(terminalFailure.error||'The read finished without a verified answer.');
        if(currentSid()===target&&typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-read-failed'});
        if(submitted)clearSubmittedDraft(submitted);
        return {read_terminal:true,reply:'',read_failure_confirmed:true,message:terminalFailure.error,submission_accepted:terminalFailure.accepted_request===true};
      }
      if(accepted&&submitted)clearSubmittedDraft(submitted);
      if(reaRequest&&accepted){
        // Poll only the durable original identity; never restart an uncertain job.
        const deadline=Date.now()+420000;
        while(currentSid()===target&&pendingHandoff?.rid===rid&&Date.now()<deadline){
          const result=await api('rea-status',{request_id:rid},ownership);
          if(result.terminal&&result.notification_ready!==false){
            status(result.message||'REA finished; inspect the retained conversation.');
            if(currentSid()===target&&typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-rea-result'});
            try{delivery=await speakResult(target,rid,ownership)||'unknown';}
            catch{status('REA result is saved; completion voice delivery is uncertain. Nothing was resent.');}
            return {...result,completion_voice_delivery:delivery};
          }
          status('ARGUS · REA '+String(result.status||'pending'));
          await new Promise(resolve=>setTimeout(resolve,1500));
        }
        if(currentSid()===target)status('REA result remains unconfirmed. Nothing was resent.');
        return;
      }
      if(currentSid()!==target)return;
      const retained=await recoverResult(target,rid);
      if(!retained){status('Request '+rid+' remains uncertain. No automatic resend; inspect its retained conversation.');return;}
      if(submitted)clearSubmittedDraft(submitted);
      if(typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-api-handoff'});
      if(currentSid()===target)root.__biggyPresentApiVoiceTurn?.(target,rid);
      delivery=await speakResult(target,rid,ownership)||'unknown';
      if(workspace){
        const row=await retainedResult(target,rid);
        if(!row||row.voice_timing?.workspace_snapshot_hash!==workspace.snapshot_hash)
          return {pending:true,reply:'',progress:'Exact Workspace result is unconfirmed; nothing was resent.'};
        return {reply:String(row.content||''),backend:'governed_pa',submission_accepted:true,timing:row.voice_timing,delivery_state:delivery};
      }
    } catch {status('Request '+rid+' delivery is uncertain. Nothing was resent.');}
    finally {
      clearInterval(ownerRenew);clearInterval(displayTimer);clearInterval(ackTimer);
      root.__biggyClearGovernedQuickAckPoll?.(target,rid);
      await api('result-finish',{request_id:rid,state:delivery},ownership).catch(()=>{});
      await api('release',{},ownership).catch(()=>{});
      pendingHandoff=null;
    }
  }
  async function speakResult(target,rid,ownership){
    if(!austinDeliveryEnabled())return 'muted';
    if(currentSid()!==target||ready||connecting)return;
    const mine=epoch;
    const response=await fetch('/api/session?session_id='+encodeURIComponent(target),{credentials:'same-origin',cache:'no-store'});
    if(!response.ok)return;
    const data=await response.json(),session=data.session;
    const row=session?.messages?.findLast(item=>item.role==='assistant'&&item.tts_owner==='api_realtime_austin'&&item.voice_timing?.request_id===rid);
    if(!row||row.delivery_state!=='completed'){
      status('A verified reply is not available yet.');return;
    }
    const text=String(row.spoken_text||row.content||'');
    const requestAbort=new AbortController();abortSpeech=requestAbort;
    const speech=await fetch('/api/biggy/realtime/result-speech',{method:'POST',credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':root.__HERMES_CONFIG__?.csrfToken||''},
      body:JSON.stringify({session_id:target,request_id:rid,lease:ownership.lease}),signal:requestAbort.signal});
    if(!speech.ok){status('Reply is ready; voice delivery is unavailable.');return;}
    const bytes=await speech.blob();
    if(epoch!==mine||currentSid()!==target||ready||connecting)return;
    if(!austinDeliveryEnabled())return 'muted';
    const url=URL.createObjectURL(bytes);
    const bar=$('gptVoiceBar');if(bar)bar.style.display='';status((row.voice_personality==='argus'?'ARGUS':'Biggy')+' · speaking');
    let delivered='unknown';
    try {
      await new Promise(resolve=>{
        let settled=false;const done=()=>{if(settled)return;settled=true;clearTimeout(timer);audio.onended=null;audio.onerror=null;audio.onloadedmetadata=null;audio.ondurationchange=null;stopAudio=null;resolve();};
        const timeout=()=>{audio.pause();done();};
        let timer=setTimeout(timeout,resultPlaybackTimeoutMs(text));
        const resizeDeadline=()=>{if(settled)return;clearTimeout(timer);timer=setTimeout(timeout,resultPlaybackTimeoutMs(text,audio.duration));};
        audio.onloadedmetadata=resizeDeadline;audio.ondurationchange=resizeDeadline;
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
      const draft=typeof meta?.draft_text==='string'?meta.draft_text:'';
      const signature=id+':'+String(meta?.state||row.delivery_state)+':'+String(draft.length||row.content?.length||0);
      if(physicalViews.get(target)===signature)return;
      if(currentSid()!==target||!isBiggy()||turn||pendingHandoff||connecting||yielding)return;
      if(typeof root.loadSession==='function')await root.loadSession(target,{force:true,externalRefreshReason:'biggy-center-realtime'});
      if(currentSid()!==target||!isBiggy()||turn||pendingHandoff||connecting||yielding)return;
      let presented=false;
      if(meta?.state==='pending'&&draft&&typeof root.__biggyPresentApiVoiceDraft==='function')
        presented=!!root.__biggyPresentApiVoiceDraft(target,id,draft);
      else
        presented=!!root.__biggyPresentApiVoiceTurn?.(target,id);
      if(presented)physicalViews.set(target,signature);
    }catch{}finally{physicalViewBusy=false;}
  }
  function install(){
    if(installed||!root.__biggyV6VoiceController||typeof root.__biggyPresentApiVoiceTurn!=='function'||typeof root.send!=='function'||typeof root.api!=='function')return;
    const old=root.__biggyV6VoiceController;
    if(old.isActive?.()||(typeof root._gptVoiceActive==='function'?root._gptVoiceActive():!!root._gptVoiceActive)||root.__biggyV6VoicePending)return;
    installed=true;nativeSend=root.send;audio=document.createElement('audio');audio.setAttribute('playsinline','');audio.hidden=true;document.body.appendChild(audio);
    root.__biggyV6VoiceController={isActive:()=>austinDeliveryEnabled()&&(ready||connecting),start:()=>{if(ready){voiceMutedExplicitly=false;voiceOutput=true;syncVoiceChrome();}else return connect();},stop:disconnect,
      toggle:()=>ready&&!voiceOutput?(voiceMutedExplicitly=false,voiceOutput=true,syncVoiceChrome(),status('Austin · connected · microphone off')):ready||connecting?disconnect():connect(),
      muteDelivery:()=>{voiceMutedExplicitly=true;voiceOutput=false;syncVoiceChrome();status('Austin · connected · replies display-only');},
      beginTalk:async()=>{voiceMutedExplicitly=false;voiceOutput=true;if(turn||resultPlayback)interrupt();if(inputCapture&&!mic){status('Waiting for the previous hold transcript.');return;}holdWanted=true;await microphone(true);if(!holdWanted&&mic)await microphone();},
      endTalk:()=>{holdWanted=false;if(mic)microphone();scheduleCapture();const mine=epoch,generation=captureGeneration;
        clearTimeout(captureDeadline);captureDeadline=setTimeout(()=>{if(bound(mine)&&generation===captureGeneration&&inputCapture)discardCapture('Speech capture expired. Hold to speak again; nothing was resent.');},8000);},stopResponse:interrupt};
    // Original capture-loss listener reads its private legacy STATE.talking.
    // The replacement owns its hold state and must release hardware on loss.
    for(const name of ['lostpointercapture','pointercancel'])$('btnGptVoiceTalk')?.addEventListener(name,()=>{
      if(ready&&holdWanted)root.__biggyV6VoiceController.endTalk();
    });
    root.__biggyV6VoiceSubmit=text=>begin(String(text||''));
    root.send=async function(){if(pendingHandoff){status('Your request is still running. Nothing was resent.');return;}if(!isBiggy())return nativeSend.apply(this,arguments);
      if(!currentSid()){
        const draft=$('msg')?.value||'';
        if(typeof root.newSession!=='function'){status('Create a Biggy conversation before sending.');return;}
        await root.newSession(false);
        if(!currentSid()||$('msg')?.value!==draft){status('Conversation changed; review this draft before sending.');return;}
      }
      const submitted=composerSnapshot(),text=submitted.raw.trim();if(!text)return;
      if(submitted.files.length){status('Attachments need a supported explicit work path; this text was not submitted.');return;}
      reconcileReadySilentConnection();
      const deliver=austinDeliveryEnabled();
      if(!ready&&!connecting)await connect({audio:deliver});
      if(!ready||ending||yielding){status('Wait for exclusive Biggy context; this draft was not submitted.');return;}
      if(await begin(text))clearSubmittedDraft(submitted);};
    document.body.dataset.biggyVoicePath='api-realtime-austin';
    const actions=document.querySelector('#gptVoiceBar .gpt-voice-actions');
    // Capture original listener paths so cached references cannot double-submit.
    $('btnSend')?.addEventListener('click',event=>{if(isBiggy()){event.preventDefault();event.stopImmediatePropagation();root.send();}},true);
    $('msg')?.addEventListener('keydown',event=>{if((isBiggy())&&event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();event.stopImmediatePropagation();root.send();}},true);
    root.addEventListener('pagehide',()=>disconnect());
    const priorMicLive=root._gptVoiceMicLive,priorTalking=root._gptVoiceTalking;
    root._gptVoiceMicLive=()=>ready?!!mic:typeof priorMicLive==='function'?priorMicLive():false;
    root._gptVoiceTalking=()=>ready?holdWanted:typeof priorTalking==='function'?priorTalking():false;
    $('btnGptVoiceStop')?.addEventListener('click',event=>{
      if(ready||connecting||resultPlayback){event.preventDefault();event.stopImmediatePropagation();
        if(turn||resultPlayback)interrupt();else disconnect();}
    },true);
    root.__biggyPublicRealtimeAssistantText=publicAssistantText;
    root.BiggyRealtime={connect,disconnect,microphone,interrupt,delegate,prepareWorkspace,discussWorkspace};
    setInterval(presentPhysical,1000);
  }
  root.api('/api/biggy/realtime/status',{retries:0}).then(capability=>{
    if(!capability?.enabled)return;
    const installTimer=setInterval(()=>{install();if(installed)clearInterval(installTimer);},250);
  }).catch(()=>{});
})(typeof window==='undefined'?globalThis:window);
