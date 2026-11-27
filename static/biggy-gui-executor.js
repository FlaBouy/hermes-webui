/* Staged actual frontend executor. No receiver auto-registration or production activation. */
(() => {
  'use strict';
  const ACTIONS = Object.freeze(["reolink_find","reolink_open","reolink_still","synology_find","synology_login","cockpit_home", "olympus_open", "olympus_close", "workspace_open", "resources_open", "object_controls_open", "workspace_comms", "workspace_content", "workspace_workshop", "workspace_library", "workspace_whiteboard", "sentinel_open", "rag_open", "workspace_notes", "galaxy_filter_open", "galaxy_focus_selected_document", "audio_open", "audio_close", "audio_youtube", "audio_podcast", "phone_open", "phone_close", "phone_app", "phone_read", "phone_scroll", "phone_find", "phone_tap", "phaseworks_open", "phaseworks_close", "luminous_open", "luminous_close", "visual_ies_open", "visual_ies_close", "vision_open", "vision_close", "rea_open", "rea_close", "workspace_close", "resources_close", "object_controls_close", "sentinel_close", "rag_close", "galaxy_filter_close", "paperclip_open", "paperclip_close", "phaseworks_read", "phaseworks_set_inputs", "phaseworks_set_settings", "phaseworks_calculate", "uglys_open", "uglys_close", "settings_open", "settings_close", "model_selector_open", "model_selector_close", "model_effort_open", "model_effort_close", "nats_open", "nats_close", "temporal_open", "temporal_close", "webui_open", "webui_close", "daily_brief_open", "daily_brief_close", "daily_planner_open", "daily_planner_close", "planner_reviews_open", "planner_reviews_close", "project_reviews_open", "project_reviews_close", "project_reviews_navigate", "weather_open", "weather_close", "travel_open", "travel_close", "pa_phone_open", "pa_phone_close", "pa_planner_open", "pa_planner_close", "pa_calendar_open", "pa_calendar_close", "pa_mail_open", "pa_mail_close", "pa_tasks_open", "pa_tasks_close", "pa_notes_open", "pa_notes_close", "pa_alerts_open", "pa_alerts_close", "pa_lodging_open", "pa_lodging_close", "pa_meals_open", "pa_meals_close", "pa_entertainment_open", "pa_entertainment_close", "pa_fuel_open", "pa_fuel_close", "ani_open", "ani_close", "workspace_dialog_close", "sentinel_view", "email_filters_open", "email_filters_close", "subscriptions_open", "subscriptions_close", "armory_open", "armory_close"]);
  // Audio pane and Visual Phone: the server names what to show in job.detail; nothing central is replaced.
  const SYNOLOGY=/^synology_(?:find|login)$/;
  const OLYMPUS = /^olympus_(?:open|close)$/;
  const PHASEWORKS = new Set(['phaseworks_read','phaseworks_set_inputs','phaseworks_set_settings','phaseworks_calculate']);
  const MODULE = /^(?:phaseworks|luminous|visual_ies|vision|rea|uglys|armory)_(?:open|close)$/;
  const PANE_CLOSE = /^(?:workspace|resources|object_controls|sentinel|rag|galaxy_filter)_close$/;
  const SETTINGS = /^(?:settings|model_selector|model_effort)_(?:open|close)$/;
  const OPERATIONS = /^(?:nats|temporal)_(?:open|close)$/;
  const CATEGORY = /^(?:weather|travel|pa_phone|pa_planner|pa_calendar|pa_mail|pa_tasks|pa_notes|pa_alerts|pa_lodging|pa_meals|pa_entertainment|pa_fuel)_(?:open|close)$/;
  const ANI = /^ani_(?:open|close)$/;
  const PROJECT_REVIEWS = /^project_reviews_(?:open|close)$/;
  const PERSONAL = /^(?:daily_brief|daily_planner|planner_reviews)_(?:open|close)$/;
  const MAIL_LISTS = /^(?:email_filters|subscriptions)_(?:open|close)$/;
  const SCREEN = /^(?:(?:audio|phone|phaseworks|luminous|visual_ies|vision|rea|uglys|settings|model_selector|model_effort|nats|temporal|webui|daily_brief|daily_planner|planner_reviews|project_reviews|weather|travel|pa_phone|pa_planner|pa_calendar|pa_mail|pa_tasks|pa_notes|pa_alerts|pa_lodging|pa_meals|pa_entertainment|pa_fuel|ani|email_filters|subscriptions|armory)_|sentinel_view$)/;
  const visible = node => !!node && !!(node.offsetWidth || node.offsetHeight || node.getClientRects().length);
  function create({scope, confirm, ack, state, onSynologyTab=()=>{}, olympusVoiceOpening=()=>false}) {
    if (![scope,confirm,ack,state].every(value => typeof value === 'function')) throw Error('explicit_scope_and_safety_probes_required');
    const seen = new Set();
    const same = (left, right) => left && right && ['session_id','generation','request_id'].every(key => left[key] === right[key]);
    function refusal(owner, action) {
      let live, flags;
      try { live = scope(); flags = state(action); } catch (_) { return 'safety_state_unavailable'; }
      if (!same(owner, live) || live.profile !== 'biggy' || document.hidden) return 'stale_scope';
      if (!flags || !['dirty','pending','voice','capture'].every(key => typeof flags[key] === 'boolean')) return 'safety_state_unavailable';
      if (flags.dirty || flags.pending || flags.voice || flags.capture) return typeof flags.reason==='string'&&/^workspace_[a-z_]+$/.test(flags.reason)?flags.reason:'active_or_unsaved_work';
      return '';
    }
    // Layout boxes alone survive a collapsed/covered dock. Check its owner and
    // painted content; keep RAG's intentional galaxy context behind the card.
    const painted = node => {
      if (!visible(node)) return false;
      for (let parent = node; parent; parent = parent.parentElement) {
        const style = getComputedStyle(parent);
        if (parent.hidden || style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
      }
      const box = node.getBoundingClientRect();
      const x = Math.max(0, box.left), y = Math.max(0, box.top);
      const right = Math.min(innerWidth, box.right), bottom = Math.min(innerHeight, box.bottom);
      if (right <= x || bottom <= y) return false;
      const hit = document.elementFromPoint((x + right) / 2, (y + bottom) / 2);
      return !!hit && (node === hit || node.contains(hit));
    };
    const filterOpen = () => {
      const dock = document.getElementById('biggyTravelMapDialog');
      const panel = document.getElementById('biggyGalaxyFilterState');
      return !!dock && dock.dataset.activeCategory === 'filter' && !dock.hidden
        && !dock.classList.contains('is-collapsed') && dock.contains(panel) && painted(panel);
    };
    const filterReady = () => {
      const panel = document.getElementById('biggyGalaxyFilterState');
      const status = document.getElementById('biggyGalaxyFilterStatus');
      const tree = document.getElementById('biggyGalaxyFilterTree');
      return filterOpen() && panel.contains(status) && panel.contains(tree)
        && painted(status) && painted(tree)
        && document.getElementById('biggyTravelMapDialog').dataset.galaxyDirectoryState === 'ready';
    };
    async function execute(job) {
      const screenAction = !!job && typeof job.action === 'string' && (SCREEN.test(job.action)||SYNOLOGY.test(job.action)||/^reolink_(?:find|open|still)$/.test(job.action));
      if (!job || Object.keys(job).sort().join(',') !== (job.action==='galaxy_focus_selected_document'?'action,command_id,expires_at,owner,selection':screenAction?'action,command_id,detail,expires_at,owner':'action,command_id,expires_at,owner')
          || screenAction && (!job.detail || typeof job.detail !== 'object')
          || OPERATIONS.test(job.action) && (!job.detail || Object.keys(job.detail).join(',')!=='operations' || job.detail.operations!==job.action.replace(/_(?:open|close)$/, ''))
          || !ACTIONS.includes(job.action) || !/^[a-f0-9]{32}$/.test(job.command_id || '')
          || !Number.isFinite(job.expires_at) || job.expires_at <= Date.now()) return {state:'rejected', reason:'invalid_or_expired_command'};
      if (seen.has(job.command_id)) return {state:'rejected', reason:'duplicate_command'};
      const denied = refusal(job.owner,job.action);
      if (denied) return {state:'rejected', reason:denied};
      seen.add(job.command_id); // Reserve before confirmation or any local effect.
      let permit;
      try { permit = await confirm(job.command_id); }
      catch (_) { return {state:'outcome_unknown', reason:'confirmation_transport_unconfirmed'}; }
      if (!permit?.ok) return {state:'rejected', reason:'confirmation_denied'};
      if (refusal(job.owner,job.action) || job.expires_at <= Date.now()) {
        try { await ack(job.command_id, false); }
        catch (_) { return {state:'outcome_unknown', reason:'refusal_ack_transport_unconfirmed'}; }
        return {state:'rejected', reason:'confirmation_or_scope_changed'};
      }
      const observe = async check => {
        const until = Math.min(job.expires_at, Date.now() + 1200);
        while (Date.now() < until) {
          if (refusal(job.owner,job.action)) return false;
          if (check()) return true;
          await new Promise(resolve => setTimeout(resolve, 30));
        }
        return false;
      };
      let ok = false, reason = '', phaseworksReceipt, projectReviewReceipt, olympusPhase;
      const paneClose=PANE_CLOSE.test(job.action)||/^paperclip_(?:open|close)$/.test(job.action);
      const workspaceAction=job.action.startsWith('workspace_')&&!paneClose;
      const existing=document.getElementById('biggyPlannerWorkspace');
      if(job.action!=='cockpit_home'&&!workspaceAction&&!screenAction&&!paneClose&&!/^(?:resources|object_controls)_open$/.test(job.action)&&existing&&existing.dataset.surfaceKind!=='workspace'){
        try{await ack(job.command_id,false);}catch(_){return {state:'outcome_unknown',reason:'refusal_ack_transport_unconfirmed'};}
        return {state:'rejected',reason:'existing_central_editor_preserved'};
      }
      const workspaceFrame=()=>{
        const panel=document.querySelector('#biggyPlannerWorkspace[data-surface-kind="workspace"]');
        if(!visible(panel))return null;
        const frames=[...panel.querySelectorAll('iframe')].filter(f=>{try{return new URL(f.src,location.href).origin===location.origin&&new URL(f.src,location.href).pathname==='/biggy-workspace/';}catch(_){return false;}});
        return frames.length===1?frames[0]:null;
      };
      const workspaceReady=async()=>{
        const until=Math.min(job.expires_at-500,Date.now()+12000);
        while(Date.now()<until){
          if(refusal(job.owner,job.action))throw Error('workspace_scope_or_safety_changed');
          const frame=workspaceFrame();
          try{
            const doc=frame?.contentDocument;
            if(doc&&doc.location.origin===location.origin&&doc.location.pathname==='/biggy-workspace/'){
              const app=doc.getElementById('app'),entry=doc.getElementById('workspace-entry');
              if(app&&entry&&!app.hidden&&entry.hidden&&visible(app))return {frame,doc};
              if(entry&&!entry.hidden&&/could not open|session expired/i.test(doc.getElementById('workspace-entry-message')?.textContent||''))throw Error('workspace_bootstrap_refused');
            }
          }catch(error){if(error.message==='workspace_bootstrap_refused')throw error;}
          await new Promise(r=>setTimeout(r,50));
        }
        return null; // Unknown readiness must not send a false committed/failed ack.
      };
      const notesReady=async dialog=>{
        const until=Math.min(job.expires_at-500,Date.now()+8000);
        while(Date.now()<until){
          // 2026-11-27: Notes counts itself busy while it loads, so a safety check inside this wait refused the open
          // it was waiting for. Wait for "Notes loaded.", then check once before reporting it open.
          const statuses=[...dialog.querySelectorAll('.notes-workspace [role="status"]')].map(n=>n.textContent);
          if(dialog.open&&visible(dialog)&&statuses.includes('Notes loaded.')){
            if(refusal(job.owner,job.action))throw Error('notes_scope_or_safety_changed');
            return true;
          }
          if(statuses.some(t=>/unavailable|unauthorized|error|failed/i.test(t)))throw Error('notes_read_unavailable');
          await new Promise(r=>setTimeout(r,50));
        }
        return null;
      };
      const cleanWorkspace=doc=>{
        if(window.BiggyWorkspaceSafety){const state=window.BiggyWorkspaceSafety.inspect();return state.known&&!state.dirty&&!state.pending;}
        if([...doc.querySelectorAll('dialog[open],[aria-modal="true"]')].some(visible))return false;
        return ![...doc.querySelectorAll('textarea,input:not([type]),input[type="text"],input[type="file"],[contenteditable="true"]')].some(n=>visible(n)&&!n.readOnly&&(n.files?.length||String(n.value??n.textContent??'').trim()));
      };
      try {
        if(SYNOLOGY.test(job.action)){
          if(!['mode,target','mode,request_id,target','mode,request_id,target,typed_request_id'].includes(Object.keys(job.detail||{}).sort().join(',')))throw Error('synology_invalid_detail');
          if(job.detail.target!=='net-ds1618'||job.detail.mode!==job.action.slice(9)||typeof window.BiggySynologyAction?.run!=='function')throw Error('synology_actor_unavailable');
          const view=await window.BiggySynologyAction.run({mode:job.detail.mode,command_id:job.command_id,expires_at:job.expires_at,request_id:job.detail.typed_request_id||job.detail.request_id||job.owner.request_id,client_id:job.owner.client_id||'',session_id:job.owner.session_id,reservation_required:!!job.detail.typed_request_id,admitted:()=>!refusal(job.owner,job.action),onTabCreated:onSynologyTab});
          const accepted=await ack(job.command_id,true,view);
          return {state:accepted?.ok?'committed':'outcome_unknown',action:job.action,command_id:job.command_id,view};
        } else if (/^reolink_(?:find|open|still)$/.test(job.action)) {
          const d=job.detail;
          if(job.action==='reolink_find')ok=!!d&&d.mode==='find'&&Array.isArray(d.inventory)&&d.inventory.length>0;
          else {const m=await import('/static/biggy-private-camera.js');const r=await m.runPrivateCamera(window,document,d);ok=r.ok&&r.detail==='reolink:'+d.camera_id+':'+d.mode;}
        } else if (job.action === 'cockpit_home') {
          const buttons = [...document.querySelectorAll('button.biggy-fleet-home[data-machine="HOME"]')].filter(visible);
          if (buttons.length !== 1 || buttons[0].disabled) throw Error('home_control_unavailable');
          const button = buttons[0];
          button.click();
          const receipt = await button.__biggyHomeRun;
          const live = scope(), flags = state(job.action);
          const previousMatches = receipt?.previousSid === job.owner.session_id
            || receipt?.previousSid === '' && job.owner.session_id === 'voicemodule-page-' + job.owner.generation;
          ok = receipt?.ok === true && previousMatches && receipt.sid === live.session_id
            && live.generation === job.owner.generation && live.profile === 'biggy' && !document.hidden
            && Date.now() < job.expires_at && !document.getElementById('biggyPhantomDialog')
            && !document.getElementById('biggyPlannerWorkspace') && flags && ['dirty','pending','voice','capture'].every(key => flags[key] === false);
          if (!ok) throw Error('home_result_unconfirmed');
          // The existing HOME action intentionally creates a new conversation; all other scope changes still refuse.
          const accepted = await ack(job.command_id, true);
          return {state: accepted?.ok ? 'committed' : 'outcome_unknown', action: job.action, command_id: job.command_id};
        } else if (OLYMPUS.test(job.action)) {
          const native=window.biggyNativeInstrument;
          if(typeof native?.inspect!=='function'||typeof native.open!=='function'||typeof native.close!=='function')throw Error('olympus_native_unavailable');
          const admitted=()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at;
          let target=native.inspect();
          if(!target||target.busy)throw Error('olympus_native_busy');
          if(job.action==='olympus_close'){
            if(target.panel){
              const original=target;
              const closed=await native.close(()=>{const live=native.inspect();return admitted()&&live.panel===original.panel&&live.frame===original.frame&&live.epoch===original.epoch;});
              ok=closed===true&&admitted()&&!native.inspect().panel&&!document.getElementById('biggyNativePanel');
            }else ok=admitted()&&!document.getElementById('biggyNativePanel');
          }else{
            // Already-open is observed; never reset its view or refresh its iframe.
            if(!target.panel){native.open();target=native.inspect();}
            if(!target?.panel||!target.frame)throw Error('olympus_native_unavailable');
            const sameTarget=live=>live.panel===target.panel&&live.frame===target.frame&&live.epoch===target.epoch
              &&!live.busy&&visible(target.panel)&&document.getElementById('biggyNativePanel')===target.panel&&target.panel.contains(target.frame);
            // Only an explicit direct Voice open can acknowledge observed loading.
            // Other callers retain the existing native-ready contract and bound.
            const loadingAllowed=olympusVoiceOpening(job)===true;
            if(loadingAllowed&&admitted()&&sameTarget(native.inspect())){
              ok=true;olympusPhase=native.inspect().ready===true?'ready':'opening';
            }else{
              const until=Math.min(job.expires_at-100,Date.now()+8000);
              while(admitted()&&Date.now()<until){
                const live=native.inspect();
                if(!sameTarget(live))break;
                if(live.ready===true){ok=true;break;}
                await new Promise(resolve=>setTimeout(resolve,30));
              }
            }
            const live=native.inspect();
            ok=ok&&admitted()&&sameTarget(live)&&(live.ready===true||loadingAllowed&&olympusPhase==='opening');
            if(ok&&live.ready===true&&loadingAllowed)olympusPhase='ready';
          }
          if(!ok)reason='olympus_native_unconfirmed';
        } else if (CATEGORY.test(job.action)) {
          const panel=job.action.replace(/_(?:open|close)$/,''),d=job.detail,views=window.BiggyCategoryViews;
          if(!d||Object.keys(d).sort().join(',')!=='module,panel'||d.module!=='category'||d.panel!==panel
              ||typeof views?.navigate!=='function')throw Error('category_detail_invalid');
          const closing=job.action.endsWith('_close');
          await views.navigate(panel,closing,()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          ok=await observe(()=>views.shown(panel)===!closing);
        } else if (job.action==='sentinel_view') {
          // 2026-11-27: open Sentinel if needed, then ask Sentinel for the view; ok only on Sentinel's own confirmation.
          const d=job.detail,views=['property','network','earth','solar','galaxy'];
          const control=/^(?:panel:(?:explore|layers|library|knowledge|workspace|sources|settings):(?:on|off)|(?:terrain|clean):(?:on|off)|goto:(?:earth|moon|mars|sun|mercury|venus|jupiter|saturn|uranus|neptune))$/;
          if(!d||d.module!=='sentinel'||!(views.includes(d.view)||control.test(d.view)))throw Error('sentinel_view_detail_invalid');
          if(document.body.classList.contains('argus-property-editing'))throw Error('sentinel_editor_preserved');
          if(!visible(document.getElementById('argusSentinelPanel'))){
            const b=document.getElementById('biggyCockpitSentinel');if(!visible(b)||b.disabled)throw Error('sentinel_unavailable');b.click();
          }
          let frame=null;
          while(Date.now()<job.expires_at-1500){
            const f=document.getElementById('argusSentinelPanel')?.querySelector('iframe');
            try{const br=f?.contentWindow?.BiggySentinelViewBridge;if(br?.protocol===1&&(views.includes(d.view)||br.controls===1)){frame=f;break;}}catch(_){}
            await new Promise(r=>setTimeout(r,50));
          }
          if(!frame)throw Error('sentinel_view_bridge_unavailable');
          const done=await new Promise(resolve=>{
            const t=setTimeout(()=>{removeEventListener('message',m);resolve(null);},Math.max(500,job.expires_at-Date.now()-300));
            const m=ev=>{const r=ev.data;if(ev.source!==frame.contentWindow||ev.origin!==location.origin||r?.type!=='biggy.sentinel.view.done.v1'||r.command_id!==job.command_id)return;
              clearTimeout(t);removeEventListener('message',m);resolve(r);};
            addEventListener('message',m);
            frame.contentWindow.postMessage({type:'biggy.sentinel.view.v1',command_id:job.command_id,view:d.view},location.origin);
          });
          if(!done)return {state:'outcome_unknown',reason:'sentinel_view_unconfirmed',action:job.action,command_id:job.command_id};
          if(!done.ok)throw Error(done.reason||'sentinel_view_failed');
          ok=true;
        } else if (job.action==='workspace_dialog_close') {
          // 2026-11-27: close the Workspace tab dialog that is open (Notes, Content, Library, Comms panel) with its own
          // Close control. Unsaved or busy work refuses; nothing is closed behind Rick's back.
          // Whiteboard and Workshop are surfaces over the Workspace with their own Close buttons.
          const surface=['biggyWorkshopSurface','biggyPlannerDockedWhiteboard'].map(id=>document.getElementById(id)).find(visible);
          if(surface){
            const own=[...document.querySelectorAll('button')].find(b=>visible(b)&&/^close (workshop|whiteboard)$/i.test((b.textContent||'').trim()));
            if(!own)throw Error('workspace_close_control_unavailable');
            own.click();
            ok=await observe(()=>!['biggyWorkshopSurface','biggyPlannerDockedWhiteboard'].some(id=>visible(document.getElementById(id))));
          } else {
          const frame=workspaceFrame(),doc=frame?.contentDocument;
          if(!doc)throw Error('workspace_unavailable');
          if(doc.querySelector('[data-dirty="true"],[aria-busy="true"]'))throw Error('workspace_editor_or_modal_preserved');
          const shown=n=>!!n&&(n.open===true||visible(n));
          const dialogs=['biggy-workspace-notes-dialog','biggy-workspace-content-dialog','library-search-dialog'].map(id=>doc.getElementById(id)).filter(shown);
          for(const d of dialogs){
            const own=[...d.querySelectorAll('button')].find(b=>/^\s*close\s*$/i.test(b.textContent||'')||/close/i.test(b.getAttribute('aria-label')||''));
            if(own&&visible(own))own.click();else if(typeof d.close==='function')d.close();
          }
          const trigger=doc.querySelector('button[aria-controls="tb-comms"]');
          if(trigger?.getAttribute('aria-expanded')==='true'&&visible(trigger))trigger.click();
          ok=await observe(()=>!['biggy-workspace-notes-dialog','biggy-workspace-content-dialog','library-search-dialog'].some(id=>shown(doc.getElementById(id)))
            &&doc.querySelector('button[aria-controls="tb-comms"]')?.getAttribute('aria-expanded')!=='true');
          }
        } else if (ANI.test(job.action)) {
          // ANI (the Animator panel at the foot of the right rail), 2026-11-27.
          const pets=window.BiggyPets,closing=job.action==='ani_close';
          if(typeof pets?.setOpen!=='function'||typeof pets?.shown!=='function')throw Error('ani_unavailable');
          if(pets.shown()!==!closing)pets.setOpen(!closing);
          ok=await observe(()=>pets.shown()===!closing);
        } else if (job.action==='project_reviews_navigate') {
          const d=job.detail,views=window.BiggyProjectReviewViews;
          if(!d||Object.keys(d).sort().join(',')!=='module,operation_id,project_rel,view'||d.module!=='project_reviews'
             ||!['list','system','project','context','memory'].includes(d.view)||typeof d.project_rel!=='string'
             ||!(/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(d.operation_id||''))
             ||(['list','system'].includes(d.view)?d.project_rel!=='':!d.project_rel)
             ||typeof views?.project_reviews_navigate!=='function')throw Error('project_reviews_detail_invalid');
          const observed=await views.project_reviews_navigate(d,()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          ok=!!observed?.ready && observed.view===d.view && observed.project_rel===d.project_rel;
          if(ok)projectReviewReceipt={schema:'biggy.project-reviews.view.v1',...d,
            session_id:job.owner.session_id,generation:job.owner.generation,request_id:job.owner.request_id,client_id:job.owner.client_id};
        } else if (PROJECT_REVIEWS.test(job.action)) {
          const d=job.detail,views=window.BiggyProjectReviewViews;
          if(!d||Object.keys(d).sort().join(',')!=='module,panel'||d.module!=='project_reviews'||d.panel!=='projects'
              ||typeof views?.[job.action]!=='function')throw Error('project_reviews_detail_invalid');
          await views[job.action](()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          ok=await observe(()=>job.action.endsWith('_close')?!views.shown():views.shown()&&views.ready());
          if(!ok)reason='project_reviews_not_ready';
        } else if (PERSONAL.test(job.action)) {
          const panel={daily_brief:'brief',daily_planner:'daily',planner_reviews:'reviews'}[job.action.replace(/_(?:open|close)$/,'')];
          const d=job.detail,views=window.BiggyPersonalViews;
          if(!d||Object.keys(d).sort().join(',')!=='module,panel'||d.module!=='personal'||d.panel!==panel
              ||typeof views?.[job.action]!=='function')throw Error('personal_detail_invalid');
          if(existing&&existing.dataset.surfaceKind!=='workspace')throw Error('existing_central_editor_preserved');
          const admitted=()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at;
          await views[job.action](admitted);
          ok=await observe(()=>views.shown(panel)===!job.action.endsWith('_close'));
        } else if (MAIL_LISTS.test(job.action)) {
          const panel=job.action.startsWith('email_filters_')?'rules':'subscriptions',d=job.detail,views=window.BiggyMailListViews;
          if(!d||Object.keys(d).sort().join(',')!=='module,panel'||d.module!=='mail_lists'||d.panel!==panel
             ||typeof views?.[job.action]!=='function')throw Error('mail_list_detail_invalid');
          if(existing&&existing.dataset.surfaceKind!=='workspace')throw Error('existing_central_editor_preserved');
          await views[job.action](()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          ok=await observe(()=>views.shown(panel)===!job.action.endsWith('_close'));
        } else if (paneClose) {

          // pane-close01: the pane's own close control, then observe it gone. Already closed counts as closed.
          const pane=job.action.replace(/_close$/, '');
          const gone=async check=>{
            const until=Math.min(job.expires_at-200,Date.now()+4000);
            while(Date.now()<until){
              if(refusal(job.owner,job.action))return false;
              if(check())return true;
              await new Promise(resolve=>setTimeout(resolve,40));
            }
            return false;
          };
          const byId=id=>()=>document.getElementById(id);
          if(/^paperclip_/.test(job.action)){
            // paperclip01 + pc-home01: ask the Paperclip monitor for its Home page; the pane's own close button.
            const panel=byId('biggyPaperclipWorkspace');
            if(job.action==='paperclip_open'){
              // pc-home02: always ask for Home, so a pane already showing history or an issue is brought back to Home.
              const ask=new CustomEvent('biggy:paperclip-issue-request',{cancelable:true,detail:{mode:'home'}});
              if(document.dispatchEvent(ask)&&!visible(panel()))throw Error('paperclip_pane_unavailable');
              ok=await gone(()=>visible(panel()));
            }else{
              if(visible(panel())){
                const exit=panel().querySelector('button.biggy-planner-close-workspace');
                if(!visible(exit))throw Error('paperclip_close_control_unavailable');
                exit.click();
              }
              ok=await gone(()=>!visible(panel()));
            }
          }else if(pane==='workspace'){
            const shown=()=>visible(document.querySelector('#biggyPlannerWorkspace[data-surface-kind="workspace"]'));
            if(shown()){
              const exit=document.getElementById('biggyPlannerCloseWorkspace');
              if(!visible(exit)||exit.getAttribute('aria-label')!=='Close Workspace')throw Error('workspace_close_control_unavailable');
              // 2026-11-27: with the Workshop or Whiteboard up, the first click steps back to the Workspace; a
              // second click closes it. Clicking once left the Workspace up and timed out as outcome_unknown.
              const layered=visible(document.getElementById('biggyWorkshopSurface'))||visible(document.getElementById('biggyPlannerDockedWhiteboard'));
              exit.click();
              if(layered){
                const until=Date.now()+2000;
                while(Date.now()<until&&(visible(document.getElementById('biggyWorkshopSurface'))||visible(document.getElementById('biggyPlannerDockedWhiteboard'))))await new Promise(r=>setTimeout(r,50));
                const again=document.getElementById('biggyPlannerCloseWorkspace');
                if(shown()&&visible(again)&&again.getAttribute('aria-label')==='Close Workspace'&&!refusal(job.owner,job.action))again.click();
              }
            }
            ok=await gone(()=>!shown());
          }else if(pane==='sentinel'){
            const panel=byId('argusSentinelPanel');
            if(visible(panel())){
              const exit=[...panel().querySelectorAll('button')].find(b=>b.textContent==='Close SENTINEL');
              if(!visible(exit))throw Error('sentinel_close_control_unavailable');
              exit.click();
            }
            ok=await gone(()=>!visible(panel()));
          }else if(pane==='rag'){
            const panel=byId('biggyArgusRagOverview');
            if(visible(panel())){
              const button=document.getElementById('biggyCockpitRag');
              if(!visible(button)||button.disabled)throw Error('rag_close_control_unavailable');
              button.click();
            }
            ok=await gone(()=>!visible(panel()));
          }else if(pane==='resources'){
            const panel=byId('biggySmedleyResources');
            if(visible(panel())){
              const exit=panel().querySelector('button.biggy-planner-close-workspace');
              if(!visible(exit))throw Error('resources_close_control_unavailable');
              exit.click();
            }
            ok=await gone(()=>!visible(panel()));
            // Settings was opened only to reach Resources: put it away again. Settings the owner opened himself stays.
            if(ok&&window.__biggyResourcesOpenedSettings){
              window.__biggyResourcesOpenedSettings=false;
              const chat=document.querySelectorAll('button.biggy-hermes-panel[data-panel="chat"]');
              if(chat.length===1&&visible(chat[0])&&!chat[0].disabled&&visible(document.getElementById('biggySettingsSessionControls')))chat[0].click();
            }
          }else if(pane==='object_controls'){
            const panel=byId('biggyPetPanel');
            if(visible(panel())){
              const button=document.querySelector('#biggyPets > button');
              if(!visible(button)||button.disabled)throw Error('object_controls_close_control_unavailable');
              button.click();
            }
            ok=await gone(()=>!visible(panel()));
          }else{
            if(filterOpen()){
              const dock=document.getElementById('biggyTravelMapDialog');
              if(typeof dock?.__biggySetCollapsed!=='function')throw Error('galaxy_filter_close_control_unavailable');
              dock.__biggySetCollapsed(true);
            }
            ok=await gone(()=>!filterOpen());
            // RAG was shown only because the filter needs it: put it away too. RAG the owner opened himself stays.
            if(ok&&window.__biggyFilterOpenedRag){
              window.__biggyFilterOpenedRag=false;
              const rag=document.getElementById('biggyCockpitRag'),overview=()=>document.getElementById('biggyArgusRagOverview');
              if(visible(overview())&&visible(rag)&&!rag.disabled){rag.click();ok=await gone(()=>!visible(overview()));}
            }
          }
        } else if (workspaceAction) {
          const panel = document.getElementById('biggyPlannerWorkspace');
          if (panel && panel.dataset.surfaceKind !== 'workspace') throw Error('another_editor_surface_open');
          if (!panel) {
            const button = document.getElementById('biggyCockpitWorkspace');
            if (!visible(button) || button.disabled) throw Error('workspace_unavailable');
            button.click();window.BiggyWorkspaceSafety?.beginOpen(job.action);
          }
          const retainedTarget=job.action==='workspace_workshop'?document.getElementById('biggyWorkshopSurface'):job.action==='workspace_whiteboard'?document.getElementById('biggyPlannerDockedWhiteboard'):null;
          if(visible(retainedTarget)){ok=true;}else{
          const ready=await workspaceReady();
          if(!ready)return {state:'outcome_unknown',reason:'workspace_readiness_timeout',action:job.action,command_id:job.command_id};
          window.BiggyWorkspaceSafety?.finishOpen();
          if(job.action==='workspace_open'){window.BiggyWorkspaceSafety?.claimOwner();ok=true;}
          else {
            const {frame,doc}=ready;
            const ownDialog=job.action==='workspace_notes'?doc.getElementById('biggy-workspace-notes-dialog'):job.action==='workspace_content'?doc.getElementById('biggy-workspace-content-dialog'):job.action==='workspace_library'?doc.getElementById('library-search-dialog'):null;
            if(visible(ownDialog)){
              if(job.action==='workspace_notes'){const ready=await notesReady(ownDialog);if(!ready)return {state:'outcome_unknown',reason:'notes_readiness_unconfirmed',action:job.action,command_id:job.command_id};}
              ok=true;
            }else{
            if(!cleanWorkspace(doc))throw Error('workspace_editor_or_modal_preserved');
            const click=node=>{if(!visible(node)||node.disabled)throw Error('workspace_control_unavailable');if(frame!==workspaceFrame()||doc!==frame.contentDocument||refusal(job.owner,job.action))throw Error('workspace_scope_changed');node.click();};
            if(['workspace_comms','workspace_notes','workspace_content','workspace_workshop'].includes(job.action)){
              const trigger=doc.querySelector('button[aria-controls="tb-comms"]');
              if(trigger?.getAttribute('aria-expanded')!=='true')click(trigger);
            }
            if(job.action==='workspace_comms')ok=visible(doc.getElementById('tb-comms'));
            else if(job.action==='workspace_notes'){
              const dialog=doc.getElementById('biggy-workspace-notes-dialog');
              if(!dialog?.open)click(doc.querySelector('#biggy-workspace-notes-entry button[aria-controls="biggy-workspace-notes-dialog"]'));
              const ready=await notesReady(dialog);
              if(!ready)return {state:'outcome_unknown',reason:'notes_readiness_unconfirmed',action:job.action,command_id:job.command_id};ok=true;
            }else if(job.action==='workspace_content'){
              const dialog=doc.getElementById('biggy-workspace-content-dialog');
              if(!dialog?.open)click(doc.querySelector('#biggy-workspace-content-entry button[aria-controls="biggy-workspace-content-dialog"]'));
              ok=await observe(()=>dialog?.open&&visible(dialog));
            }else if(job.action==='workspace_library'){
              const dialog=doc.getElementById('library-search-dialog');
              if(!visible(dialog))click(doc.getElementById('open-library-search'));
              ok=await observe(()=>visible(dialog));
            }else if(job.action==='workspace_whiteboard'){
              if(!visible(document.getElementById('biggyPlannerDockedWhiteboard')))click(doc.getElementById('open-planner-whiteboard'));
              ok=await observe(()=>visible(document.getElementById('biggyPlannerDockedWhiteboard')));
            }else if(job.action==='workspace_workshop'){
              if(!visible(document.getElementById('biggyWorkshopSurface')))click(doc.getElementById('biggy-workshop-open'));
              ok=await observe(()=>visible(document.getElementById('biggyWorkshopSurface')));
            }
          }
          }
          }
        } else if (PHASEWORKS.has(job.action)) {
          const pane=document.querySelector('#biggyPlannerWorkspace[data-surface-kind="biggycalc"]');
          const bridge=pane?.__biggyCalc;
          const admitted=()=>!refusal(job.owner,job.action)&&job.expires_at>Date.now()&&visible(pane)
            &&document.querySelector('#biggyPlannerWorkspace[data-surface-kind="biggycalc"]')===pane;
          if(!admitted()||typeof bridge?.governed!=='function'||job.detail.action!==job.action)throw Error('phaseworks_pane_unavailable');
          phaseworksReceipt=bridge.governed(job.detail,job.owner,admitted);
          ok=admitted()&&phaseworksReceipt?.operation_id===job.detail.operation_id;
        } else if(SETTINGS.test(job.action)){
          const d=job.detail, views=window.BiggySettingsViews, closing=job.action.endsWith('_close');
          const sections=['conversation','appearance','preferences','providers','plugins','extensions','system','help'];
          const expected=job.action==='settings_open'?d?.panel:job.action==='settings_close'?'settings':job.action.startsWith('model_selector_')?'model':'effort';
          if(!d||Object.keys(d).sort().join(',')!=='module,panel'||d.module!=='settings'||d.panel!==expected
             ||job.action==='settings_open'&&!sections.includes(d.panel)||typeof views?.[job.action]!=='function')throw Error('settings_detail_invalid');
          if(existing)throw Error('existing_central_editor_preserved');
          const admitted=()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at;
          await views[job.action](d.panel,admitted);
          ok=await observe(()=>views.shown(job.action,d.panel)===!closing);
        } else if(OPERATIONS.test(job.action)){
          const family=job.action.replace(/_(?:open|close)$/,''), closing=job.action.endsWith('_close');
          const d=job.detail, views=window.BiggyOperationsViews?.[family];
          if(!d||Object.keys(d).join(',')!=='operations'||d.operations!==family
              ||typeof views?.[closing?'close':'open']!=='function')throw Error('operations_detail_invalid');
          const id={nats:'fleetNatsStatusPanel',temporal:'biggyTemporalWorkspace'}[family];
          const shown=()=>{const node=document.getElementById(id);return visible(node)&&!node.hidden&&!node.inert;};
          if(closing||!shown())await views[closing?'close':'open'](()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          ok=await observe(()=>closing?!shown():shown());
        } else if(/^webui_(?:open|close)$/.test(job.action)){
          const d=job.detail, closing=job.action.endsWith('_close');
          if(!d || Object.keys(d).sort().join(',')!=='module,panel' || d.module!=='webui'
              || !['profiles','tasks','skills','memory','chat','kanban','workspaces','todos','insights','logs'].includes(d.panel)
              || typeof window.BiggyModuleViews?.[job.action]!=='function')throw Error('webui_detail_invalid');
          if(existing)throw Error('existing_central_editor_preserved');
          // 2026-11-27: chat is the default view (no showing- class, no sidebar); Todos lives in the sidebar only.
          const cap=d.panel[0].toUpperCase()+d.panel.slice(1), mainEl=document.querySelector('main.main');
          const shown=()=>d.panel==='chat'
            ?typeof _currentPanel==='string'&&_currentPanel==='chat'&&!Array.from(mainEl?.classList||[]).some(c=>c.startsWith('showing-'))
            :typeof _isDesktopWidth==='function'
            &&(_isDesktopWidth()?!document.querySelector('.layout')?.classList.contains('sidebar-collapsed')
              :document.querySelector('.sidebar')?.classList.contains('mobile-open'))
            &&(d.panel==='todos'||mainEl?.classList.contains('showing-'+d.panel))
            &&document.getElementById('panel'+cap)?.classList.contains('active')
            &&(d.panel==='todos'||visible(document.getElementById('main'+cap)));
          if(closing || !shown())await window.BiggyModuleViews[job.action](d.panel,()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          ok=await observe(()=>closing?!shown():shown());
        } else if(MODULE.test(job.action)){
          const d=job.detail, module=job.action.replace(/_(?:open|close)$/, '');
          const views=window.BiggyModuleViews, closing=job.action.endsWith('_close');
          if(!d || Object.keys(d).sort().join(',')!=='module,panel' || d.module!==module
              || typeof views?.[job.action]!=='function')throw Error('module_detail_invalid');
          const central={phaseworks:'biggycalc',luminous:'photometrics-quick',visual_ies:'photometrics-studio',uglys:'uglys-reference',armory:'armory'};
          const rea={website:'rea',software:'rea-software',workspace:'rea-workspace'};
          const vision=['overview','vision','focus','gestures','guidance','control','camera','presentation'];
          let kind=null, target;
          if(module==='vision'){
            if(!vision.includes(d.panel)&&!(closing&&d.panel==='surface'))throw Error('module_panel_invalid');
            target=()=>document.getElementById(d.panel==='camera'?'biggyTdCameraSettings':d.panel==='presentation'?'biggyPresentationPanel':'biggyVisionSurface');
          }else{
            kind=module==='rea'?rea[d.panel]:module==='phaseworks'&&(d.panel==='phaseworks'||!closing&&['power','dc','wire','conduit','motor','ground'].includes(d.panel))?central.phaseworks:d.panel===module?central[module]:null;
            if(!kind)throw Error('module_panel_invalid');
            target=()=>document.querySelector('#biggyPlannerWorkspace[data-surface-kind="'+kind+'"]');
          }
          // Central owner openers replace the current editor. Preserve a different editor;
          // only an explicit close of its own target may remove a central pane.
          const overlay=module==='vision'&&['camera','presentation'].includes(d.panel);
          if(!closing&&!overlay&&existing&&existing.dataset.surfaceKind!==kind
              && !(existing.dataset.surfaceKind==='workspace'&&cleanWorkspace(existing.querySelector('iframe')?.contentDocument)))throw Error('existing_central_editor_preserved');
          const shown=()=>visible(target())&&(module!=='phaseworks'||d.panel==='phaseworks'||!!target()?.querySelector('.biggycalc-tabs button[data-mode="'+d.panel+'"][aria-pressed="true"]'))&&(module!=='vision'||['camera','presentation','surface'].includes(d.panel)
            ||target()?.querySelector('[data-vision-panel="'+d.panel+'"][aria-pressed="true"]'));
          if(closing || !shown())await views[job.action](d.panel,()=>!refusal(job.owner,job.action)&&Date.now()<job.expires_at);
          const until=Math.min(job.expires_at-100,Date.now()+6000);
          while(Date.now()<until){
            if(refusal(job.owner,job.action))break;
            if(closing?!shown():shown()){ok=true;break;}
            await new Promise(resolve=>setTimeout(resolve,40));
          }
        } else if(screenAction){
          const d=job.detail,view=window.BiggyPhoneView;
          if(!view||typeof view.audio!=='function'||typeof view.open!=='function')throw Error('screen_view_unavailable');
          const longer=async check=>{
            const until=Math.min(job.expires_at-500,Date.now()+6000);
            while(Date.now()<until){
              if(refusal(job.owner,job.action))return false;
              if(check())return true;
              await new Promise(r=>setTimeout(r,60));
            }
            return false;
          };
          if(job.action.startsWith('audio_')){
            if(typeof d.view!=='string')throw Error('audio_detail_invalid');
            const dialog=()=>document.getElementById('biggyMediaDialog');
            await view.audio(d);
            ok=d.view==='close'?await longer(()=>!visible(dialog()))
              :await longer(()=>visible(dialog())&&dialog().querySelector('button[data-audio-view="'+CSS.escape(d.view)+'"]')?.getAttribute('aria-pressed')==='true');
          }else if(d.phone==='close'){
            // Rick 2026-11-21: the phone view is the Phantom pane (live mirror); the old dock only if Phantom is absent.
            window.closePhantomPane?.();
            const phantom=document.getElementById('biggyPhantomDialog');
            if(phantom){phantom.querySelector('.biggy-vision-close-surface')?.click();ok=await longer(()=>!document.getElementById('biggyPhantomDialog'));}
            else{
            document.getElementById('argus-phone-screen')?.dispatchEvent(new Event('phone-close'));
            ok=await longer(()=>!visible(document.getElementById('argus-phone-screen')));
            }
          }else if(typeof window.openPhantomPane==='function'){
            if(d.phone!=='open')throw Error('phone_detail_invalid');
            if (d.requested_at && d.requested_at <= (window.BiggyPhoneDismissedAt || 0)) throw Error('phone_view_superseded');
            window.openPhantomPane('activity');
            ok=await longer(()=>{const p=document.getElementById('biggyPhantomDialog'),s=p?.__phoneMirror?.();return visible(p)&&s?.view==='activity'&&s.frame_at>=(d.after||0)&&s.live===true&&s.connected===true&&typeof s.device==='string'&&!!s.device;});
          }else{
            if(d.phone!=='open'||typeof d.device!=='string'||!d.device)throw Error('phone_detail_invalid');
            const box=document.getElementById('argus-phone-screen');
            if(box)box.dispatchEvent(new Event('phone-refresh'));else await view.open(d.device);
            ok=await longer(()=>visible(document.getElementById('argus-phone-screen')));
            // An app that was just opened is still drawing (2026-11-12: DoorDash showed its blank splash).
            // Take the picture again shortly after, without holding up the reply.
            if(ok)for(const ms of [2500,6000])setTimeout(()=>{const again=document.getElementById('argus-phone-screen');if(visible(again))again.dispatchEvent(new Event('phone-refresh'));},ms);
          }
        } else if(job.action==='galaxy_filter_open'){
          if(!filterOpen()){
            if(!visible(document.getElementById('biggyArgusRagOverview')))window.__biggyFilterOpenedRag=true;
            const buttons=document.querySelectorAll('button.biggy-cockpit-filter');
            if(buttons.length!==1||!visible(buttons[0])||buttons[0].disabled)throw Error('galaxy_filter_control_unavailable');buttons[0].click();
          }
          const until=Math.min(job.expires_at-500,Date.now()+8000);
          let readySince=0;
          while(Date.now()<until){
            if(refusal(job.owner,job.action))throw Error('galaxy_scope_or_safety_changed');
            const panel=document.getElementById('biggyGalaxyFilterState'),status=document.getElementById('biggyGalaxyFilterStatus');
            if(document.getElementById('biggyTravelMapDialog')?.dataset.galaxyDirectoryState==='error')throw Error('galaxy_directory_unavailable');
            if(filterReady()){
              if(!readySince)readySince=Date.now();
              if(Date.now()-readySince>=100){ok=true;break;}
            }else readySince=0;
            await new Promise(r=>setTimeout(r,50));
          }
          if(!ok)return {state:'outcome_unknown',reason:'galaxy_directory_unconfirmed',action:job.action,command_id:job.command_id};
        } else if(job.action==='galaxy_focus_selected_document'){
          const selected=job.selection,hex=/^[a-f0-9]{64}$/;
          const selectedCurrent=()=>{
            const active=typeof S==='object'&&S.session?.active_document;
            return selected&&Object.keys(selected).sort().join(',')==='content_sha256,selection_hash,source,tree_revision'
              &&typeof selected.source==='string'&&hex.test(selected.content_sha256)&&hex.test(selected.selection_hash)&&hex.test(selected.tree_revision)
              &&active?.source===selected.source&&active?.content_sha256===selected.content_sha256&&!refusal(job.owner,job.action);
          };
          if(!selectedCurrent()||typeof job.owner.client_id!=='string')throw Error('selected_source_changed');
          let panel=document.getElementById('biggyGalaxyFilterState');
          if(!filterOpen()){
            const buttons=[...document.querySelectorAll('button.biggy-cockpit-filter')].filter(visible);
            if(buttons.length!==1||buttons[0].disabled)throw Error('galaxy_filter_unavailable');buttons[0].click();
          }
          const until=Math.min(job.expires_at-500,Date.now()+10000);let frame;
          while(Date.now()<until){
            if(!selectedCurrent())throw Error('selected_source_changed');
            frame=document.getElementById('biggyV6World');
            try{if(frame?.contentWindow?.__os?.data&&frame.contentWindow.__biggyGalaxyDirectoryRevision)break;}catch(_){}
            await new Promise(r=>setTimeout(r,50));
          }
          if(!frame?.contentWindow)return {state:'outcome_unknown',reason:'galaxy_world_unconfirmed',action:job.action,command_id:job.command_id};
          const target=frame.contentWindow,owner={session_id:job.owner.session_id,generation:job.owner.generation,request_id:job.owner.request_id,client_id:job.owner.client_id};
          const exchange=(type,expected,extra={})=>new Promise(resolve=>{
            let timer,watch;const finish=value=>{clearTimeout(timer);clearInterval(watch);window.removeEventListener('message',receive);resolve(value);};
            const receive=event=>{
              const d=event.data||{};
              if(event.origin!==location.origin||event.source!==target||d.type!==expected||d.command_id!==job.command_id)return;
              if(JSON.stringify(d.scope)!==JSON.stringify(owner)||JSON.stringify(d.selection)!==JSON.stringify(selected)||d.tree_revision!==selected.tree_revision)return;
              finish(d);
            };
            window.addEventListener('message',receive);
            timer=setTimeout(()=>finish(null),Math.max(1,Math.min(4000,job.expires_at-Date.now()-250)));
            watch=setInterval(()=>{if(!selectedCurrent()||document.getElementById('biggyV6World')?.contentWindow!==target)finish(null);},40);
            target.postMessage({type,command_id:job.command_id,scope:owner,selection:selected,...extra},location.origin);
          });
          const probe=await exchange('biggy-galaxy-bound-probe','biggy-galaxy-bound-state');
          if(!probe)return {state:'outcome_unknown',reason:'galaxy_probe_unconfirmed',action:job.action,command_id:job.command_id};
          if(!probe.ok||!selectedCurrent())throw Error('galaxy_tree_or_selection_changed');
          const focused=await exchange('biggy-galaxy-bound-focus','biggy-galaxy-bound-focused',{world_generation:probe.world_generation});
          if(!focused)return {state:'outcome_unknown',reason:'galaxy_focus_ack_unconfirmed',action:job.action,command_id:job.command_id};
          if(!focused.ok||focused.world_generation!==probe.world_generation||!selectedCurrent())throw Error('galaxy_focus_refused');
          ok=true;
        } else if(job.action==='sentinel_open'||job.action==='rag_open'){
          const sentinel=job.action==='sentinel_open',panel=document.getElementById(sentinel?'argusSentinelPanel':'biggyArgusRagOverview');
          if(!visible(panel)){
            const button=document.getElementById(sentinel?'biggyCockpitSentinel':'biggyCockpitRag');
            if(!visible(button)||button.disabled)throw Error('navigation_control_unavailable');button.click();
          }
          ok=await observe(()=>visible(document.getElementById(sentinel?'argusSentinelPanel':'biggyArgusRagOverview')));
        } else if (job.action === 'resources_open') {
          if (!visible(document.getElementById('biggySmedleyResources'))) {
            const views=window.BiggySmedleyResourcesView;
            if(typeof views?.open!=='function')throw Error('resources_owner_adapter_unavailable');
            // Same function as the existing Settings launcher; no Settings navigation or extra host.
            if(refusal(job.owner,job.action))throw Error('resources_scope_or_safety_changed');
            views.open();
          }
          ok = await observe(() => visible(document.getElementById('biggySmedleyResources')));
        } else {
          if (!visible(document.getElementById('biggyPetPanel'))) {
            let button = document.querySelector('#biggyPets > button');
            if(!visible(button)){
              const pa=document.getElementById('biggyPaToggle');
              if(!visible(pa)||pa.disabled)throw Error('object_controls_prerequisite_unavailable');pa.click();
              const mounted=await observe(()=>visible(document.querySelector('#biggyPets > button')));
              if(!mounted)throw Error('object_controls_prerequisite_unavailable');button=document.querySelector('#biggyPets > button');
            }
            if (!visible(button) || button.disabled) throw Error('object_controls_unavailable');
            button.click();
          }
          ok = await observe(() => visible(document.getElementById('biggyPetPanel')));
        }
      } catch (error) { ok = false; reason = String(error.message || 'view_not_observed'); }
      if (OLYMPUS.test(job.action) && job.expires_at <= Date.now()) ok=false;
      if (refusal(job.owner,job.action)
          || job.action === 'galaxy_filter_open' && (job.expires_at <= Date.now() || !filterReady())) ok = false;
      if (job.action === 'galaxy_filter_open' && ok) {
        document.getElementById('biggyTravelMapDialog').__biggyFilterOwner = { ...job.owner, at: Date.now() };
      }
      let accepted;
      try { accepted = await ack(job.command_id, ok, ok?(projectReviewReceipt||phaseworksReceipt):undefined); }
      catch (_) { return {state:'outcome_unknown', reason:'ack_transport_unconfirmed', action:job.action, command_id:job.command_id}; }
      return {state: ok && accepted?.ok ? (olympusPhase==='opening'?'opening':'committed') : 'outcome_unknown', action:job.action, command_id:job.command_id, ...(olympusPhase?{olympus_phase:olympusPhase}:{}), ...(projectReviewReceipt?{view:projectReviewReceipt}:{}), ...(reason ? {reason} : {})};
    }
    return Object.freeze({execute});
  }
  window.BiggyGuiExecutor = Object.freeze({ACTIONS, create, phoneMirrorProtocol:1});
})();
