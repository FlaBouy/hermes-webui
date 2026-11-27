/* Finite GUI receipt receiver. No history hydration, queue persistence or enqueue API. */
(() => {
  'use strict';
  let owner=null, request=null, stopped=false, timer=null, polling=false, preparing=false, pollPromise=null, preparationEpoch=0;
  const moduleActions=new Set(['phaseworks_open','phaseworks_close','luminous_open','luminous_close','visual_ies_open','visual_ies_close','vision_open','vision_close','rea_open','rea_close','uglys_open','uglys_close','armory_open','armory_close']);
  const awarenessActions=new Set(['synology_find','synology_login','sentinel_view','pa_phone_open','pa_phone_close','pa_planner_open','pa_planner_close','pa_calendar_open','pa_calendar_close','pa_mail_open','pa_mail_close','pa_tasks_open','pa_tasks_close','pa_notes_open','pa_notes_close','pa_alerts_open','pa_alerts_close','pa_lodging_open','pa_lodging_close','pa_meals_open','pa_meals_close','pa_entertainment_open','pa_entertainment_close','pa_fuel_open','pa_fuel_close','ani_open','ani_close',"uglys_open", "uglys_close", "settings_open", "settings_close", "model_selector_open", "model_selector_close", "model_effort_open", "model_effort_close", "nats_open", "nats_close", "temporal_open", "temporal_close", "webui_open", "webui_close", "daily_brief_open", "daily_brief_close", "daily_planner_open", "daily_planner_close", "planner_reviews_open", "planner_reviews_close", "project_reviews_open", "project_reviews_close", "project_reviews_navigate", "weather_open", "weather_close", "travel_open", "travel_close", "email_filters_open", "email_filters_close", "subscriptions_open", "subscriptions_close", "armory_open", "armory_close"]);
  const phaseworksActions=new Set(['phaseworks_read','phaseworks_set_inputs','phaseworks_set_settings','phaseworks_calculate']);
  const key=/^[A-Za-z0-9_.:-]{1,160}$/;
  const current=()=>typeof S!=='undefined'&&S.activeProfile==='biggy'&&S.session?.profile==='biggy'?S.session.session_id:'';
  function abortable(value,signal){
    if(signal?.aborted)return Promise.reject(new DOMException('GUI preparation aborted','AbortError'));
    return new Promise((resolve,reject)=>{
      const stop=()=>finish(reject,new DOMException('GUI preparation aborted','AbortError'));
      const finish=(done,result)=>{signal?.removeEventListener('abort',stop);done(result);};
      signal?.addEventListener('abort',stop,{once:true});
      Promise.resolve(value).then(result=>finish(resolve,result),error=>finish(reject,error));
    });
  }
  async function post(o,verb,fields={},keepalive=false,options={}){
    const controller=keepalive?null:new AbortController();
    const stop=()=>controller?.abort();
    const remaining=Math.min(2800,options.deadline===undefined?2800:Math.max(0,options.deadline-Date.now()));
    const timer=controller?setTimeout(stop,remaining):null;
    options.signal?.addEventListener('abort',stop,{once:true});
    if(options.signal?.aborted||remaining<=0)stop();
    try{
      if(controller?.signal.aborted)throw new DOMException('GUI preparation aborted','AbortError');
      const response=await abortable(fetch('/api/biggy/gui/browser',{method:'POST',credentials:'same-origin',cache:'no-store',keepalive,
        headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.__HERMES_CONFIG__?.csrfToken||''},
        body:JSON.stringify({session_id:o.sid,generation:o.generation,client_id:o.client,verb,...fields}),
        signal:controller?.signal}),controller?.signal);
      if(!response.ok)throw Error('gui_receipt_unconfirmed');
      return await abortable(response.json(),controller?.signal);
    }finally{clearTimeout(timer);options.signal?.removeEventListener('abort',stop);}
  }
  function reset(invalidate=true){if(invalidate)preparationEpoch++;const prior=owner;if(request?.nas)window.BiggySynologyAction?.release(request.id);owner=null;request=null;pollPromise=null;if(prior)post(prior,'revoke',{},true).catch(()=>{});}
  function safety(action,external=false){
    // These are existing canonical state owners. Missing instrumentation is unknown.
    if(typeof _previewDirty!=='boolean'||typeof S?.busy!=='boolean'||!Array.isArray(S.pendingFiles)
       ||typeof SESSION_QUEUES!=='object'||typeof INFLIGHT!=='object'
       ||typeof window.BiggyCapture?.busy!=='function'||typeof window.BiggyCapture?.kind!=='function'
       ||typeof window.__hermesNativeTtsBusy!=='function')return {};
    const settings=/^(?:settings|model_selector|model_effort)_(?:open|close)$/.test(action||'');
    if(settings&&typeof _settingsDirty!=='boolean')return {};
    const nas=/^synology_(?:find|login)$/.test(action||'');
    const sid=current(), own=!external&&!!request&&request.sid===sid&&request.expires>Date.now()
      &&(request.voice===true||request.inflight===INFLIGHT[sid]&&request.inflight!==undefined);
    // Never replace an existing central surface: its embedded editor state is
    // not exposed to the parent. Already-open Workspace is observed idempotently.
    const webui=/^webui_(?:open|close)$/.test(action||'');
    if(webui && (typeof _currentPanel!=='string' || typeof _settingsDirty!=='boolean'
       || typeof _cronMode!=='string' || typeof _skillMode!=='string'
       || typeof _memoryMode!=='string' || typeof _profileMode!=='string'))return {};
    const webuiDirty=webui && (_settingsDirty || [_cronMode,_skillMode,_memoryMode,_profileMode]
      .some(mode=>!['empty','read'].includes(mode)) || Array.from(document.querySelectorAll(
        '#mainProfiles form, #mainTasks form, #mainSkills form, #mainMemory form, #settingsUnsavedBar'))
      .some(n=>!!(n.offsetWidth||n.offsetHeight||n.getClientRects().length)));
    const panel=document.getElementById('biggyPlannerWorkspace');
    // Audio pane and Visual Phone open beside whatever is on screen; only truly unsaved work blocks them.
    const screen=/^(?:audio|phone|project_reviews|weather|travel|pa_phone|pa_planner|pa_calendar|pa_mail|pa_tasks|pa_notes|pa_alerts|pa_lodging|pa_meals|pa_entertainment|pa_fuel|ani)_/.test(action||'')||action==='workspace_dialog_close'||action==='sentinel_view'||/^(?:workspace|resources|object_controls|sentinel|rag|galaxy_filter)_close$/.test(action||'')||/^paperclip_(?:open|close)$/.test(action||'');
    const module=moduleActions.has(action)||phaseworksActions.has(action);
    const family=phaseworksActions.has(action)?'phaseworks':module?action.replace(/_(?:open|close)$/, ''):'';
    const kinds={phaseworks:['biggycalc'],luminous:['photometrics-quick'],visual_ies:['photometrics-studio'],uglys:['uglys-reference'],
      rea:['rea','rea-software','rea-workspace'],vision:[],armory:['armory']};
    const ownModule=module&&!!panel&&kinds[family].includes(panel.dataset.surfaceKind);
    const workspace=panel?.dataset.surfaceKind==='workspace';
    const workspaceState=workspace ? window.BiggyWorkspaceSafety?.inspect() : null;
    const workspaceWaiting=workspace&&!workspaceState?.known&&workspaceState?.waiting===true&&workspaceState.waitingAction===action;
    const workspaceBlocked=workspace&&!workspaceWaiting&&(!workspaceState?.known||workspaceState.dirty||workspaceState.pending);
    const sidecar=/^(?:resources|object_controls)_open$/.test(action||'');
    const otherSurface=!screen&&!sidecar&&!!panel&&!workspace&&(module?!ownModule:true);
    const dirty=_previewDirty||webuiDirty||(settings&&_settingsDirty)||otherSurface||workspaceBlocked||document.body.classList.contains('argus-property-editing')
      ||Array.from(document.querySelectorAll(screen?'[data-dirty="true"], dialog[open]':'[data-dirty="true"], [aria-modal="true"], dialog[open]')).some(n=>{
        const target={workspace_notes:'biggyPlannerWorkspace',workspace_comms:'biggyPlannerWorkspace',workspace_content:'biggyPlannerWorkspace',workspace_workshop:'biggyPlannerWorkspace',workspace_library:'biggyPlannerWorkspace',workspace_whiteboard:'biggyPlannerWorkspace',workspace_open:'biggyPlannerWorkspace',email_filters_open:'biggyPlannerWorkspace',email_filters_close:'biggyPlannerWorkspace',subscriptions_open:'biggyPlannerWorkspace',subscriptions_close:'biggyPlannerWorkspace',daily_brief_open:'biggyPlannerWorkspace',daily_brief_close:'biggyPlannerWorkspace',daily_planner_open:'biggyPlannerWorkspace',daily_planner_close:'biggyPlannerWorkspace',planner_reviews_open:'biggyPlannerWorkspace',planner_reviews_close:'biggyPlannerWorkspace',resources_open:'biggySmedleyResources',object_controls_open:'biggyPetPanel'}[action];
        const moduleTarget=ownModule&&n===panel || family==='vision'&&['biggyVisionSurface','biggyTdCameraSettings','biggyPresentationPanel'].includes(n.id);
        if((n.id===target||moduleTarget||workspace&&n===panel&&!workspaceBlocked)&&n.getAttribute('data-dirty')!=='true')return false;
        return !!(n.offsetWidth||n.offsetHeight||n.getClientRects().length);});
    const otherInflight=Object.keys(INFLIGHT).some(id=>id!==sid);
    const capture=window.BiggyCapture.busy(),voice=window.__hermesNativeTtsBusy();
    if(typeof capture!=='boolean'||typeof voice!=='boolean')return {};
    return {dirty,...(workspaceBlocked?{reason:workspaceState?.reason||'workspace_state_unavailable'}:{}),pending:S.pendingFiles.length>0||otherInflight||(SESSION_QUEUES[sid]?.length||0)>0
      ||(S.busy&&!own)||(!!S.activeStreamId&&!(nas&&own&&request?.nas===true&&(!request.streamId||request.streamId===S.activeStreamId))),
      voice,capture};
  }
  // Voice gate pane commands: same probes, never the pedal/native own-request exemption.
  window.__biggyGuiSafetyExternal=action=>safety(action,true);
  window.__biggyGuiBeginRequest=async(path,body,options={})=>{
    const epoch=++preparationEpoch;
    if(preparing)return null; // A concurrent attempt also invalidates the older waiter.
    if(request?.nas&&request.inflight!==INFLIGHT[request.sid]&&!S.activeStreamId)request=null;
    if(request){reset();return null;}
    if(!['/api/chat/start','/api/chat'].includes(path)||!key.test(body?.request_id||''))return null;
    const sid=body?.session_id,deadline=Math.min(Date.now()+3000,options.deadline??Infinity);
    const valid=()=>epoch===preparationEpoch&&sid===current()&&!document.hidden&&!stopped
      &&Date.now()<deadline&&!options.signal?.aborted;
    if(!sid||!valid())return null;
    // Reserve only while the originating explicit Send still has native activation and a live receiver.
    const reservationFlags=safety('synology_login');
    const reservation=owner?.sid===sid&&owner.active&&reservationFlags.dirty===false&&reservationFlags.voice===false&&reservationFlags.capture===false&&S.pendingFiles.length===0&&!Object.keys(INFLIGHT).some(id=>id!==sid)&&!(SESSION_QUEUES[sid]?.length)&&window.BiggySynologyAction?.reserveTyped({text:body.message,request_id:body.request_id,client_id:owner.client,session_id:sid});
    const controller=new AbortController(),stop=()=>{controller.abort();if(reservation)window.BiggySynologyAction?.release(body.request_id);};
    const timeout=setTimeout(stop,Math.max(0,deadline-Date.now()));
    options.signal?.addEventListener('abort',stop,{once:true});
    preparing=true;
    try{
      // Join the existing startup poll once; never stack a second poll after it fails.
      const pending=polling?pollPromise:(!owner||owner.sid!==sid||!owner.active?(owner?.sid===sid&&pollPromise?pollPromise:poll({deadline,signal:controller.signal})):null);
      if(pending)await abortable(pending,controller.signal);
      if(!valid()||controller.signal.aborted||request||!owner||owner.sid!==sid||!owner.active)return null;
      request={id:body.request_id,sid:owner.sid,inflight:INFLIGHT[owner.sid],nas:window.BiggySynologyAction?.isActionRequest(body.message||'')===true,expires:Date.now()+180000};
      if(request.nas)window.BiggySynologyAction?.markTypedTurn(body.message,owner.sid);
      return {generation:owner.generation,client:owner.client,request:request.id};
    }catch(_){if(reservation)window.BiggySynologyAction?.release(body.request_id);return null;}
    finally{if(reservation&&request?.id!==body.request_id)window.BiggySynologyAction?.release(body.request_id);preparing=false;clearTimeout(timeout);options.signal?.removeEventListener('abort',stop);controller.abort();}
  };
  window.__biggyGuiEndRequest=(bound,result)=>{if(request?.id===bound.request&&owner?.generation===bound.generation){if(request.nas&&result?.stream_id){request.streamId=result.stream_id;return;}window.BiggySynologyAction?.release(request.id);request=null;}};
  function poll(options={}){
    if(polling||stopped)return pollPromise;
    const pending=runPoll(options);pollPromise=pending;
    // Retain the last startup result until the next periodic poll or scope reset.
    // A just-completed failed startup must not trigger an immediate second poll.
    pending.catch(()=>{});
    return pending;
  }
  async function runPoll(options={}){
    if(polling||stopped)return;clearTimeout(timer);polling=true;
    let voiceRequest=null;
    try{
      const sid=current();
      if(!sid||document.hidden){reset();return;}
      if(!owner||owner.sid!==sid){reset(false);owner={sid,generation:crypto.randomUUID(),client:crypto.randomUUID(),active:false};}
      const o=owner,data=await post(o,'poll',{},false,options);
      if(owner!==o||sid!==current()||document.hidden)return;
      o.active=data.active===true;
      if(request&&request.expires<=Date.now()){reset();return;}
      if(!data.command_id)return;
      const rid=data.command?.request_id;
      // A pedal turn is not sent by this page. The server marks its command; accept
      // it only for this visible session and only while no own request is in flight.
      if(data.command?.origin==='voice'&&!request&&key.test(rid||''))
        request=voiceRequest={id:rid,sid,voice:true,expires:Date.now()+30000};
      if(!request||rid!==request.id||request.sid!==sid||request.expires<=Date.now()){
        const permit=await post(o,'confirm',{command_id:data.command_id});
        if(permit.ok)await post(o,'ack',{command_id:data.command_id,ok:false});
        return;
      }
      const scope=()=>({session_id:current(),generation:owner===o?o.generation:'',request_id:request?.id||'',profile:typeof S!=='undefined'?S.activeProfile:''});
      if(!o.executor)o.executor=BiggyGuiExecutor.create({scope,state:safety,
        confirm:id=>post(o,'confirm',{command_id:id}),onSynologyTab:id=>{if(o.synologyCommand===id)o.synologyTerminalUntil=Date.now()+1500;},ack:(id,ok,view)=>post(o,'ack',{command_id:id,ok,...(view===undefined?{}:{view})})});
      const renew=setInterval(()=>{if(owner===o&&current()===sid&&!document.hidden)post(o,'poll').catch(()=>{o.active=false;});},1000);
      let result;if(/^synology_(?:find|login)$/.test(data.command.action))o.synologyCommand=data.command_id;
      try{result=await o.executor.execute({action:data.command.action,command_id:data.command_id,
        expires_at:Date.now()+Math.min(data.ttl_ms,22000),owner:{session_id:sid,generation:o.generation,request_id:rid,client_id:o.client,profile:'biggy'},...(data.command.action==='galaxy_focus_selected_document'?{selection:data.command.selection}:{}),
        ...((/^(?:audio|phone)_/.test(data.command.action||'')||moduleActions.has(data.command.action)||phaseworksActions.has(data.command.action)||awarenessActions.has(data.command.action))?{detail:data.command.detail}:{})});}finally{clearInterval(renew);o.synologyCommand=null;o.synologyTerminalUntil=0;if(request?.nas&&request.id===rid){window.BiggySynologyAction?.release(rid);request=null;}if(document.hidden)reset();}
      // Early safety rejection has not confirmed: terminally acknowledge false,
      // never click again or replay after transport uncertainty.
      if(result.state==='rejected'&&(['active_or_unsaved_work','safety_state_unavailable','stale_scope'].includes(result.reason)||/^workspace_[a-z_]+$/.test(result.reason||''))){
        const permit=await post(o,'confirm',{command_id:data.command_id});
        if(permit.ok)await post(o,'ack',{command_id:data.command_id,ok:false});
      }
    }catch(_){if(owner)owner.active=false;}
    finally{if(voiceRequest&&request===voiceRequest)request=null;polling=false;if(!stopped)timer=setTimeout(poll,650);}
  }
  window.addEventListener('biggy:session-adopted',reset);
  // Existing explicit Stop/interrupt event; scoped to this pending NAS action.
  window.addEventListener('biggy:cancel-olympus',()=>{if(request?.nas)reset();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&!(owner?.synologyTerminalUntil>Date.now()))reset();});
  window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(timer);reset();});
  poll();
})();
