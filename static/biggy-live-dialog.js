(() => {
  'use strict';
  function identity(content, fallback = 'Coordinator') {
    const match = /^\[([A-Za-z][A-Za-z0-9 ._/-]{0,39}) coordinator\]\s*/i.exec(content);
    const safeFallback = /^[A-Za-z][A-Za-z0-9 ._/-]{0,39}$/.test(fallback) ? fallback : 'Coordinator';
    return {name: (match ? match[1] : safeFallback).toUpperCase(), text: match ? content.slice(match[0].length) : content};
  }
  function transcript(messages, legacyName = 'Coordinator') {
    return (messages || []).filter(m => m && ['user', 'assistant'].includes(m.role)
      && !m._hidden && !m._thinking && !m.tool_only && typeof m.content === 'string' && m.content.trim())
      .map(m => {
        const sender = identity(m.content, legacyName);
        return {speaker: m.role === 'user' ? sender.name : 'BIGGY',
          text: m.role === 'user' ? sender.text : m.content, time: m.timestamp};
      });
  }
  function createContractorStore(limit=64) {
    const rows=new Map();let current=null;
    const keyFor=context=>{
      if(!context||!['chief','claude','gpt'].includes(context.provider)||typeof context.conversationId!=='string'||!context.conversationId||context.conversationId.length>256||typeof context.contextBinding!=='string'||!context.contextBinding||context.contextBinding.length>256)throw Error('Qualified contractor context required');
      return JSON.stringify([context.provider,context.conversationId,context.contextBinding]);
    };
    const updateDraft=(key,value)=>{const row=rows.get(key);if(row&&typeof value==='string'&&row.draft!==value){row.draft=value;row.revision++;}};
    return {keyFor,updateDraft,
      activate(context,messages,departingDraft){
        if(current)updateDraft(current,departingDraft);
        const key=keyFor(context);if(!rows.has(key)){if(rows.size>=limit)throw Error('Contractor context capacity');rows.set(key,{draft:'',revision:0,messages:[]});}
        current=key;const row=rows.get(key);row.messages=messages.map(m=>({...m}));return {key,draft:row.draft};
      },
      retain(value){if(current)updateDraft(current,value);},
      beginSubmit(value){if(!current)throw Error('No contractor context');updateDraft(current,value);const row=rows.get(current);return Object.freeze({key:current,text:value,revision:row.revision});},
      accept(ticket){const row=rows.get(ticket.key);const cleared=!!row&&row.revision===ticket.revision&&row.draft===ticket.text;if(cleared){row.draft='';row.revision++;}return {cleared,current:current===ticket.key};},
      snapshot(context){const row=rows.get(keyFor(context));return row?{draft:row.draft,messages:row.messages.map(m=>({...m}))}:null;},
    };
  }
  if (typeof module !== 'undefined') module.exports = {transcript,createContractorStore};
  if (typeof document === 'undefined' || window.__biggyLiveDialog) return;
  window.__biggyLiveDialog = true;
  const DIALOGUE_KEY = 'biggy:live-dialogue:v1';
  const version = '95deb59ffa19ab36';
  const css = document.createElement('link');
  css.rel = 'stylesheet'; css.href = `/static/biggy-live-dialog.css?v=${version}`;
  document.head.append(css);
  let panel, body, status, followButton, title, source, streamId = '', sessionId = '', signature = '';
  let workspaceView = null, workspaceActions = null, workspaceRefresh, workspaceKeep, workspaceClose;
  let workspaceReturnFocus = null;
  let chiefView = null, chiefActions = null, chiefComposer = null;
  let voiceView=null,voiceDismissed='';   // VoiceModule turns shown in this dialog (see showVoiceConversation)
  const contractorStore=createContractorStore();
  const retainContractorDraft=()=>contractorStore.retain(chiefComposer?.value);
  const CHIEF_ROOM = '212320ea54408196a7cdc61cb03f148a';
  let following = true, busy = false, timer, mountTimer, liveText = '', toolText = '', rows = [], seen = new Set();
  function readDialoguePreference() {
    try {
      const stored = localStorage.getItem(DIALOGUE_KEY);
      return stored === null ? false : stored !== '0';
    } catch (_) { return false; }
  }
  let visible = false;
  const button = (label, action) => {
    const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
    b.addEventListener('click', action); return b;
  };
  function disconnect() { if (source) source.close(); source = null; streamId = ''; }
  function stopPolling() {
    if (timer) { clearInterval(timer); timer = null; }
    if (mountTimer) { clearTimeout(mountTimer); mountTimer = null; }
  }
  function syncSettingsToggle() {
    const toggle = document.getElementById('biggySettingsDialogueToggle');
    if (!toggle) return;
    const on = !!(panel && visible);
    toggle.textContent = `Dialogue: ${on ? 'On' : 'Off'}`;
    toggle.setAttribute('aria-pressed', on ? 'true' : 'false');
    toggle.title = on ? 'Hide the live dialogue pane' : 'Show the live dialogue pane';
    toggle.setAttribute('aria-label', toggle.title);
  }
  function unmount() {
    disconnect();
    stopPolling();
    retainContractorDraft();
    chiefActions?.close?.(); chiefView = chiefActions = chiefComposer = null;
    workspaceView = workspaceActions = null;
    voiceView=null;
    workspaceClose = workspaceReturnFocus = null;
    const host = document.querySelector('#mainChat.biggy-brand-iwo');
    if (panel) { panel.remove(); panel = null; }
    body = status = followButton = title = null;
    liveText = ''; toolText = ''; rows = []; signature = ''; sessionId = '';
    host?.classList.remove('biggy-live-dialog-open');
  }
  function syncFollowLabel() {
    if (!followButton) return;
    followButton.textContent = chiefView
      ? (following ? 'Following loaded transcript' : 'Follow loaded transcript')
      : (following ? 'Following latest' : 'Follow latest');
  }
  function render() {
    if (!body) return;
    syncFollowLabel();
    if (workspaceClose) workspaceClose.hidden = !!chiefView;
    if (panel) panel.classList.toggle('is-voice-conversation', !!voiceView);
    if(voiceView){
      body.replaceChildren();
      for(const turn of voiceView.turns){
        for(const [speaker,text]of [['YOU · '+turn.via,turn.heard],[turn.speaker||(turn.core?'BIGGY · CORE':'BIGGY'),turn.reply]]){
          if(!text)continue;const article=document.createElement('article'),head=document.createElement('header'),copy=document.createElement('p');
          head.textContent=speaker;copy.textContent=text;article.append(head,copy);body.append(article);
        }
      }
      status.textContent=voiceView.status;
      body.scrollTop=following?body.scrollHeight:body.scrollTop;
      return;
    }
    if (chiefView) {
      const previous = body.scrollTop;
      body.replaceChildren();
      for (const message of chiefView.messages) {
        const article = document.createElement('article');
        const header = document.createElement('header'); header.textContent = message.speaker === 'Rick' ? 'YOU' : chiefView.providerLabel.toUpperCase();
        const text = document.createElement('p'); text.textContent = message.text;
        article.append(header, text); body.append(article);
      }
      body.scrollTop = following ? body.scrollHeight : previous;
      status.textContent = chiefView.notice;
      // Draft editing stays available while the qualified Send gate is closed.
      if (chiefComposer) chiefComposer.disabled = false;
      const send = panel.querySelector('#chief-live-dialog-send');
      if (send) send.disabled = !chiefView.canSubmit;
      return;
    }
    if (workspaceView) {
      const view = workspaceView;
      body.replaceChildren();
      const question = document.createElement('article');
      const label = document.createElement('header'); label.textContent = 'YOU';
      const text = document.createElement('p'); text.textContent = view.question || '';
      question.append(label, text); body.append(question);
      const answer = document.createElement('article');
      const speaker = document.createElement('header'); speaker.textContent = view.failed && !view.reply ? 'READ STATUS' : 'BIGGY';
      const content = document.createElement('div');
      if (view.loading) content.textContent = view.pending ? 'Waiting for Biggy in the current conversation…' : 'Loading…';
      else if (view.failed && !view.reply) content.textContent = view.statusText || 'No verified answer is available for this request.';
      else if (workspaceActions?.renderReply) workspaceActions.renderReply(content, view.reply || '');
      else content.textContent = view.reply || 'No answer text yet.';
      answer.append(speaker, content); body.append(answer);
      const timingText = workspaceActions?.formatTiming?.(view.timing) || '';
      if (timingText) {
        const details = document.createElement('details');
        const summary = document.createElement('summary'); summary.textContent = 'Delivery timing (technical)';
        const timing = document.createElement('pre'); timing.textContent = timingText;
        details.append(summary, timing); body.append(details);
      }
      status.textContent = view.statusText || view.laneText || '';
      workspaceRefresh.disabled = !!view.loading;
      workspaceKeep.hidden = (!view.pending && !view.failed) || !!view.loading;
      body.scrollTop = following ? body.scrollHeight : body.scrollTop;
      return;
    }
    const items = [...rows];
    if (toolText) items.push({speaker: 'ACTIVITY', text: toolText});
    if (liveText) items.push({speaker: 'BIGGY · LIVE', text: liveText});
    const next = JSON.stringify(items);
    if (next === signature) return;
    signature = next;
    const previous = body.scrollTop;
    const fragment = document.createDocumentFragment();
    for (const item of items) {
      const article = document.createElement('article');
      const heading = document.createElement('header');
      const label = document.createElement('strong'); label.textContent = item.speaker; heading.append(label);
      if (Number.isFinite(item.time)) {
        const stamp = document.createElement('time');
        stamp.textContent = new Date(item.time * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
        heading.append(stamp);
      }
      const text = document.createElement('p'); text.textContent = item.text;
      article.append(heading, text); fragment.append(article);
    }
    if (!items.length) { const empty = document.createElement('p'); empty.textContent = 'Waiting for dialogue…'; fragment.append(empty); }
    body.replaceChildren(fragment);
    body.scrollTop = following ? body.scrollHeight : previous;
  }
  function connect(id) {
    if (streamId === id) return;
    disconnect(); liveText = ''; toolText = ''; seen = new Set();
    if (!id) return;
    streamId = id;
    const connection = new EventSource(`/api/chat/stream?stream_id=${encodeURIComponent(id)}`);
    source = connection;
    function on(kind, handler) {
      connection.addEventListener(kind, event => {
        if (source !== connection) return;
        if (event.lastEventId && seen.has(event.lastEventId)) return;
        if (event.lastEventId) seen.add(event.lastEventId);
        try { handler(JSON.parse(event.data)); } catch (_) { /* A malformed event cannot execute page content. */ }
      });
    }
    on('token', data => { liveText += typeof data.text === 'string' ? data.text : ''; render(); });
    on('tool', data => { toolText = `Running: ${data.name || 'tool'}`; render(); });
    on('tool_complete', data => { toolText = `${data.is_error ? 'Failed' : 'Completed'}: ${data.name || 'tool'}`; render(); });
    on('done', () => { disconnect(); liveText = ''; toolText = ''; signature = ''; refresh(); });
    connection.onerror = () => { if (source === connection) status.textContent = 'Reconnecting…'; };
    // Reasoning events and raw tool arguments/results are deliberately not displayed.
  }
  async function get(path) {
    const response = await fetch(path, {credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(8000)});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }
  async function refresh() {
    if (voiceView || chiefView || workspaceView || !visible || busy || !panel || panel.classList.contains('is-collapsed') || document.hidden) return;
    busy = true;
    try {
      const mounted = panel;
      const channel = await get('/static/biggy-dialogue-channel.json');
      if (voiceView || chiefView || workspaceView || panel !== mounted) return;
      const id = String(channel.session_id || '');
      if (!/^[a-zA-Z0-9_-]{6,128}$/.test(id)) throw new Error('No dialogue selected');
      if (sessionId !== id) { disconnect(); rows = []; liveText = ''; toolText = ''; signature = ''; sessionId = id; }
      const data = await get(`/api/session?session_id=${encodeURIComponent(id)}`);
      if (voiceView || chiefView || workspaceView || panel !== mounted) return;
      const session = data.session;
      if (!session || session.profile !== 'biggy' || session.session_id !== id) throw new Error('Dialogue unavailable');
      rows = transcript(session.messages, channel.legacy_coordinator_name);
      const publicUserMessages = (session.messages || []).filter(m => m && m.role === 'user'
        && !m._hidden && !m._thinking && !m.tool_only && typeof m.content === 'string' && m.content.trim());
      const latest = publicUserMessages[publicUserMessages.length - 1];
      const coordinator = identity(latest ? latest.content : '', channel.legacy_coordinator_name).name;
      title.textContent = `${coordinator} ↔ BIGGY`;
      panel.setAttribute('aria-label', `Live ${coordinator} and Biggy dialogue`);
      if (!session.is_streaming) { disconnect(); liveText = ''; toolText = ''; }
      else connect(session.active_stream_id || '');
      status.textContent = session.is_streaming ? 'Working · live' : 'Connected · waiting';
      render();
    } catch (error) {
      if (!voiceView && !chiefView && !workspaceView) {
        if (status) status.textContent = `Unavailable · ${error.message}`;
        disconnect();
      }
    } finally { busy = false; }
  }
  function startPolling() {
    if (timer) clearInterval(timer);
    refresh();
    timer = setInterval(refresh, 2000);
  }
  function mount() {
    if (!visible) return;
    const host = document.querySelector('#mainChat.biggy-brand-iwo');
    if (!host || document.body.dataset.biggyShellReady !== 'true') {
      mountTimer = setTimeout(mount, 300);
      return;
    }
    if (panel) {
      if (!timer) startPolling();
      return;
    }
    panel = document.createElement('section'); panel.id = 'biggyLiveDialog';
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'false');
    panel.setAttribute('aria-label', 'Live coordinator and Biggy dialogue');
    const head = document.createElement('header'); head.className = 'live-dialog-heading';
    title = document.createElement('strong'); title.textContent = 'COORDINATOR ↔ BIGGY';
    status = document.createElement('span'); status.className = 'live-dialog-status'; status.textContent = 'Connecting…';
    const toggle = button('Hide', () => {
      if(voiceView){voiceDismissed=voiceView.key;setVisible(false,{ephemeral:true});return;}
      if (chiefView) {
        const restore = chiefActions?.restoreFocus;
        setVisible(false); restore?.();
        return;
      }
      const closed = panel.classList.toggle('is-collapsed'); toggle.textContent = closed ? 'Show' : 'Hide';
      toggle.setAttribute('aria-expanded', String(!closed)); host.classList.toggle('biggy-live-dialog-open', !closed);
      if (closed) { disconnect(); if (chiefView) chiefActions?.restoreFocus?.(); else if (workspaceView) workspaceActions?.restoreFocus?.(); }
      else if (chiefView || workspaceView) body.focus(); else refresh();
    });
    toggle.setAttribute('aria-label','Show or hide live dialogue'); toggle.setAttribute('aria-expanded','true');
    workspaceClose = button('Close', closeWorkspaceDiscussion);
    workspaceClose.setAttribute('aria-label', 'Close dialogue pane');
    workspaceClose.hidden = true;
    head.append(title, toggle, workspaceClose);
    body = document.createElement('div'); body.className = 'live-dialog-scroll'; body.tabIndex = 0;
    body.setAttribute('role','log'); body.setAttribute('aria-label','Coordination messages'); body.setAttribute('aria-live','off');
    followButton = button('Following latest', () => { following = true; body.scrollTop = body.scrollHeight; syncFollowLabel(); });
    body.addEventListener('scroll', () => {
      following = body.scrollHeight - body.scrollTop - body.clientHeight < 35;
      syncFollowLabel();
    });
    workspaceRefresh = button('Refresh', async () => {
      if (!workspaceActions?.refresh || workspaceRefresh.disabled) return;
      workspaceRefresh.disabled = true;
      try { await workspaceActions.refresh(); }
      finally { if (workspaceRefresh) workspaceRefresh.disabled = !!workspaceView?.loading; }
    });
    workspaceRefresh.hidden = true;
    workspaceKeep = button('Keep unanswered; ask a different question', async () => {
      if (workspaceKeep.disabled) return;
      const activeView = workspaceView;
      const expectation = Object.freeze({session_id:String(activeView?.conversationSessionId || ''), request_id:String(activeView?.requestId || '')});
      if (!expectation.session_id || expectation.session_id !== window.biggyWorkspaceParentSessionId?.()
          || !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(expectation.request_id)) {
        if (status) status.textContent = 'Request identity is unavailable or the conversation changed. Nothing was released.';
        return;
      }
      workspaceKeep.disabled = true;
      try {
        const result = await window.biggyWorkspaceKeepUnansweredDiscussion(expectation);
        if (workspaceView !== activeView || !status) return;
        status.textContent = result.retained ? 'Kept unanswered. Your input is unchanged; ask a different question.' : 'Prior request reconciled. You can ask another question.';
        if (result.retained) workspaceKeep.hidden = true;
      } catch (error) { if (workspaceView === activeView && status) status.textContent = error.message; }
      finally { if (workspaceKeep) workspaceKeep.disabled = false; }
    });
    workspaceKeep.hidden = true;
    const footer = document.createElement('footer'); footer.append(status, followButton, workspaceRefresh, workspaceKeep);
    panel.append(head,body,footer); host.append(panel); host.classList.add('biggy-live-dialog-open');
    startPolling();
  }
  function closeWorkspaceDiscussion() {
      if(voiceView){voiceDismissed=voiceView.key;setVisible(false,{ephemeral:true});return;}
    if (!panel) return;
    if (!workspaceView) { setVisible(false); return; }
    const returnFocus = workspaceReturnFocus;
    // Dismiss this view only; the parent owns the draft and retained request.
    setVisible(false);
    if (returnFocus?.isConnected) returnFocus.focus({preventScroll:true});
  }
  function showWorkspaceDiscussion(view, actions = {}) {
    const sid = String(view?.conversationSessionId || '');
    const current = window.biggyWorkspaceParentSessionId?.();
    if (sid && sid !== current) return;
    if (!panel && !actions.reveal) return;
    if (actions.reveal) {
      if (!panel?.contains(document.activeElement)) workspaceReturnFocus = document.activeElement;
      setVisible(true, {userInitiated:true});
    }
    if (!panel) return;
    disconnect(); stopPolling();
    if (chiefView) { retainContractorDraft(); chiefActions?.close?.(); panel.querySelector('#chief-live-dialog-input')?.remove(); chiefView = chiefActions = chiefComposer = null; }
    voiceView=null;
    workspaceView = {...view}; workspaceActions = actions;
    // Workspace is portaled to body; use that same stacking context.
    document.body.append(panel);
    panel.classList.add('is-workspace-discussion');
    title.textContent = 'YOU ↔ BIGGY';
    panel.setAttribute('aria-label', 'Workspace discussion with Biggy');
    workspaceRefresh.hidden = false;
    if (actions.reveal) {
      panel.classList.remove('is-collapsed');
      const toggle = panel.querySelector('.live-dialog-heading button');
      toggle.textContent = 'Hide'; toggle.setAttribute('aria-expanded', 'true');
      document.querySelector('#mainChat.biggy-brand-iwo')?.classList.add('biggy-live-dialog-open');
    }
    render();
    if (actions.reveal && view?.loading && view?.pending) body.focus();
  }
  function showContractorConversation(view, actions = {}) {
    const labels={chief:'Chief',claude:'Claude',gpt:'GPT'},providerLabel=labels[view?.provider];
    if(!providerLabel||typeof view.canSubmit!=='boolean'||typeof view.notice!=='string'||!Array.isArray(view.messages)||view.messages.length>64
      ||view.messages.some(m=>!m||typeof m.id!=='string'||!m.id||m.id.length>512||!['Rick',providerLabel].includes(m.speaker)||typeof m.text!=='string'))return false;
    try{contractorStore.keyFor(view);}catch(_){return false;}
    if (!panel && !actions.reveal) return false;
    if (actions.reveal) setVisible(true, {userInitiated:true});
    if (!panel) return false;
    let selected;try{selected=contractorStore.activate(view,view.messages,chiefComposer?.value);}catch(_){return false;}
    const changed=chiefView&&chiefView.dialogKey!==selected.key;
    if(changed){
      if(!actions.owner||chiefActions?.owner!==actions.owner)chiefActions?.close?.();
      panel.querySelector('#chief-live-dialog-input')?.remove();chiefComposer=null;
    }
    disconnect(); stopPolling(); workspaceView = workspaceActions = null;
    voiceView=null;
    chiefView = {...view,providerLabel,dialogKey:selected.key}; chiefActions = actions;
    if (panel.parentNode !== document.body) document.body.append(panel);
    panel.classList.add('is-workspace-discussion');
    title.textContent = 'YOU ↔ '+providerLabel.toUpperCase();panel.setAttribute('aria-label','Conversation with existing '+providerLabel);
    workspaceRefresh.hidden = workspaceKeep.hidden = true;
    if (!chiefComposer) {
      const input = document.createElement('form'); input.id = 'chief-live-dialog-input';
      chiefComposer = document.createElement('textarea');chiefComposer.setAttribute('aria-label','Message existing '+providerLabel);
      chiefComposer.maxLength=8000;chiefComposer.value=selected.draft;
      const composer=chiefComposer,formKey=selected.key;
      composer.addEventListener('input',()=>contractorStore.updateDraft(formKey,composer.value));
      const send=button('Send to '+providerLabel,()=>{});send.id='chief-live-dialog-send';send.type='submit';
      input.addEventListener('submit',async event=>{
        event.preventDefault();
        if(chiefView?.dialogKey!==formKey||!chiefView.canSubmit||typeof chiefActions?.submit!=='function')return;
        const draft=composer.value;if(!draft.trim()||draft.length>8000)return;
        const ticket=contractorStore.beginSubmit(draft),actionsAtSubmit=chiefActions;
        chiefView.canSubmit=false;render();
        try{const result=await actionsAtSubmit.submit(draft);
          if(result?.accepted===true){const accepted=contractorStore.accept(ticket);if(accepted.cleared&&accepted.current&&chiefComposer===composer)composer.value='';}
        }catch(_){if(chiefView?.dialogKey===formKey&&status)status.textContent='Delivery could not be confirmed. Nothing was resent.';}
      });
      input.append(composer,send);
      if(view.provider==='chief'){
        if(window.__biggyChiefDuet){   // Chief is Duet: the pane connects itself, so the row is Send and PTT only (Rick 2026-11-26)
        // While lit, pedal, PTT and Biggy Voice go to Chief and Chief answers by voice and in this pane.
        const ptt=button('PTT',()=>{const on=window.__biggyChiefVoice?.toggle?.()===true;ptt.classList.toggle('is-on',on);ptt.setAttribute('aria-pressed',String(on));ptt.blur();});ptt.id='chief-live-dialog-ptt';
        // The space bar is his talk key: it must never land on this button and switch it back off.
        for(const name of ['keydown','keyup'])ptt.addEventListener(name,event=>{if(event.key===' '||event.key==='Enter')event.preventDefault();});ptt.setAttribute('aria-pressed','false');ptt.title='While lit, pedal, PTT and Biggy Voice go to Chief';input.append(ptt);
        }else{   // GPT Dot controls, only when the Duet adapter did not load
        const call=button('Call Chief',()=>chiefView?.canEndCall?chiefActions?.endCall?.():chiefActions?.call?.());call.id='chief-live-dialog-call';input.append(call);
        const reset=button('Reset audio',()=>chiefActions?.resetAudio?.());reset.id='chief-live-dialog-reset-audio';input.append(reset);
        const giveBack=button('Chief call has ended — restore Biggy audio',()=>chiefActions?.returnAudio?.());giveBack.id='chief-live-dialog-return-audio';input.append(giveBack);
        const reconnect=button('Reconnect Chief',()=>chiefActions?.reconnect?.());reconnect.id='chief-live-dialog-reconnect';input.append(reconnect);
        const reload=button('Reload Chief extension',()=>chiefActions?.reloadExtension?.());reload.id='chief-live-dialog-reload-extension';input.append(reload);
        }
      }
      panel.append(input);
    }
    if(actions.reveal){panel.classList.remove('is-collapsed');const toggle=panel.querySelector('.live-dialog-heading button');toggle.textContent='Hide';toggle.setAttribute('aria-expanded','true');}
    {const toggle=panel.querySelector('.live-dialog-heading button');if(toggle&&window.__biggyChiefDuet&&view.provider==='chief')toggle.textContent='Close';}   // in this view it closes the pane and switches PTT off
    const callButton=panel.querySelector('#chief-live-dialog-call'),returnButton=panel.querySelector('#chief-live-dialog-return-audio');
    if(callButton){callButton.textContent=view.canEndCall?'Hang up Chief':'Call Chief';callButton.disabled=view.canCall!==true&&view.canEndCall!==true;}
    const resetButton=panel.querySelector('#chief-live-dialog-reset-audio');
    if(resetButton){resetButton.hidden=false;resetButton.disabled=view.canResetAudio!==true;}
    if(returnButton){returnButton.hidden=view.canReturnAudio!==true;returnButton.disabled=view.canReturnAudio!==true;}
    const reconnect=panel.querySelector('#chief-live-dialog-reconnect'),reload=panel.querySelector('#chief-live-dialog-reload-extension');
    if(reconnect)reconnect.disabled=view.canReconnect!==true;
    if(reload){reload.hidden=true;reload.disabled=true;} // Version activation is not a normal connection control.
    render();if(actions.reveal)body.focus();return true;
  }
  function showChiefConversation(view, actions = {}) {
    if(!view||view.room!==CHIEF_ROOM||!Array.isArray(view.messages)||view.messages.some(m=>typeof m.id!=='string'||!m.id.startsWith(CHIEF_ROOM+'~')))return false;
    return showContractorConversation({...view,provider:'chief',conversationId:CHIEF_ROOM},actions);
  }
  // Capture Escape before the Workspace bubble listener, dismissing only the top pane.
  document.addEventListener('keydown', event => {
    if(event.key==='Escape'&&panel&&voiceView){event.preventDefault();event.stopImmediatePropagation();closeWorkspaceDiscussion();return;}
    if (event.key !== 'Escape' || !panel || (!chiefView && !workspaceView)) return;
    if (workspaceView) {
      event.preventDefault(); event.stopImmediatePropagation();
      closeWorkspaceDiscussion();
      return;
    }
    if (panel.classList.contains('is-collapsed')) return;
    event.preventDefault(); event.stopImmediatePropagation();
    const restore = chiefView ? chiefActions?.restoreFocus : workspaceActions?.restoreFocus;
    setVisible(false); restore?.();
  }, true);
  function setVisible(on, options = {}) {
    if (options.cleanHome) {
      visible = false;
      unmount();
      syncSettingsToggle();
      return;
    }
    visible = on !== false;
    if(!options.ephemeral)try { localStorage.setItem(DIALOGUE_KEY, visible ? '1' : '0'); } catch (_) {}
    if (!visible) unmount();
    else if (window.__biggyBootHydrationPhase && !options.userInitiated && !voiceView) unmount();
    else mount();
    syncSettingsToggle();
  }
  function hideForCleanHome() {
    setVisible(false, { cleanHome: true });
  }
  const activeDialogProfile=()=>typeof S==='undefined'?'':String(S.activeProfile||'');
  // VoiceModule turns (typed, PTT, Biggy Voice, pedal, watch) are shown in this dialog. Display only.
  // Contractor and Workspace panes keep the pane. (The old watch pipe's own view was removed 2026-11-17.)
  function showVoiceConversation(view,{ownerOpened=false}={}){
    if(activeDialogProfile()!=='biggy'||!view||typeof view.key!=='string'||!view.key||view.key.length>64
      ||typeof view.status!=='string'||view.status.length>240||!Array.isArray(view.turns)||!view.turns.length||view.turns.length>24
      ||view.turns.some(t=>!t||typeof t.via!=='string'||t.via.length>24||typeof t.heard!=='string'||t.heard.length>2000
        ||typeof t.reply!=='string'||t.reply.length>10000
        ||(t.speaker!==undefined&&(typeof t.speaker!=='string'||t.speaker.length>24))))return false;
    if(chiefView||workspaceView)return false;
    if(document.body.dataset.biggyShellReady!=='true')return false;
    if(ownerOpened)voiceDismissed='';
    else if(view.key===voiceDismissed)return false;
    const next=Object.freeze({key:view.key,status:view.status,turns:view.turns.map(t=>Object.freeze({via:t.via.toUpperCase(),heard:t.heard,reply:t.reply,core:t.core===true,speaker:typeof t.speaker==='string'?t.speaker.toUpperCase():''}))});
    if(voiceView&&panel){voiceView=next;render();return true;}
    disconnect();voiceView=next;setVisible(true,{ephemeral:true,userInitiated:ownerOpened});
    if(!panel){voiceView=null;return false;}
    stopPolling();document.body.append(panel);panel.classList.add('is-workspace-discussion');
    title.textContent='YOU ↔ BIGGY · VOICE';panel.setAttribute('aria-label','Voice conversation with Biggy');
    workspaceRefresh.hidden=workspaceKeep.hidden=true;panel.classList.remove('is-collapsed');
    const toggle=panel.querySelector('.live-dialog-heading button');toggle.textContent='Hide';toggle.setAttribute('aria-expanded','true');
    render();return true;
  }
  function clearVoiceConversation(){if(voiceView)setVisible(false,{ephemeral:true});}
  window.__biggyLiveDialogue = {
    setVisible,
    showWorkspaceDiscussion,
    showVoiceConversation,
    clearVoiceConversation,
    showChiefConversation,
    showContractorConversation,
    isChiefConversation() { return !!(chiefView?.provider==='chief' && panel && visible); },
    hideForCleanHome,
    isVisible() { return !!(panel && visible); },
  };
  document.addEventListener('visibilitychange', () => {
    if (!visible) return;
    if (document.hidden) disconnect(); else refresh();
  });
  window.addEventListener('pagehide', () => { disconnect(); stopPolling(); });
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    if (visible && panel) startPolling();
  });
  if (window.__biggyBootHydrationPhase || !readDialoguePreference()) hideForCleanHome();
  else syncSettingsToggle();
})();

/* Keep the same conversation nodes above large app panes; no conversation state or input routing changes. */
(() => {
  'use strict';
  if (window.__biggyConversationOverlay) return;
  window.__biggyConversationOverlay = true;
  const states = new WeakMap(), tracked = new Set();
  const shown = node => !!node?.isConnected && !node.hidden && getComputedStyle(node).display !== 'none'
    && getComputedStyle(node).visibility !== 'hidden' && node.getBoundingClientRect().width > 0;
  const large = node => shown(node) && node.getBoundingClientRect().width >= innerWidth * .65
    && node.getBoundingClientRect().height >= innerHeight * .55;
  const captureScroll = node => [...node.querySelectorAll('.live-dialog-scroll,.biggy-dialogue-history,textarea')]
    .map(element => ({element,top:element.scrollTop,left:element.scrollLeft}));
  const restoreScroll = state => { for (const item of state?.scroll || []) {
    item.element.scrollTop = item.top; item.element.scrollLeft = item.left;
  } };
  let scheduled = false;
  function restore(node, state) {
    if (node.matches(':popover-open')) node.hidePopover();
    if (state?.popoverAdded) node.removeAttribute('popover');
    node.removeAttribute('data-biggy-conversation-overlay');
    node.removeAttribute('data-biggy-conversation-docked');
    for (const key of ['left','top','width','height']) node.style.removeProperty('--biggy-overlay-' + key);
    if (state?.home && node.parentNode !== state.home.parent) {
      const {parent, next} = state.home;
      (parent.isConnected ? parent : document.body).insertBefore(node, next?.parentNode === parent ? next : null);
    }
    restoreScroll(state);
    states.delete(node); tracked.delete(node);
  }
  function layout() {
    scheduled = false;
    const modals = [...document.querySelectorAll('dialog:modal')];
    const modal = modals.at(-1);
    const nativeFullscreen = document.fullscreenElement;
    // Embedded/player fullscreen owns a different input surface. Keep native controls intact.
    const embeddedFullscreen = nativeFullscreen && /^(IFRAME|VIDEO|CANVAS|EMBED|OBJECT|IMG)$/.test(nativeFullscreen.tagName);
    const fullscreen = embeddedFullscreen ? null : nativeFullscreen;
    const surfaces = [...document.querySelectorAll('#biggyPhantomDialog,#biggyNativePanel,#argusSentinelCameraView,#biggyA2AWorkspace,#biggyTemporalWorkspace,#argusSentinelPanel,#biggyPlannerWorkspace,#biggyPaperclipWorkspace,.biggy-vision-surface,body > [role=dialog]')].filter(node => !['biggyLiveDialog','biggyDialoguePane'].includes(node.id) && large(node));
    surfaces.sort((a,b) => (parseInt(getComputedStyle(a).zIndex) || 0) - (parseInt(getComputedStyle(b).zIndex) || 0));
    // Small confirmation dialogs keep native foreground/focus precedence.
    const surface = embeddedFullscreen ? null : modal ? (large(modal) ? modal : null) : fullscreen || surfaces.at(-1);
    for (const node of new Set([...document.querySelectorAll('#biggyLiveDialog,#biggyDialoguePane'), ...tracked])) {
      let state = states.get(node);
      if (!node.isConnected && state?.home && node.parentNode === state.modalHost && !state.modalHost?.isConnected) {
        const home = state.home;
        (home.parent.isConnected ? home.parent : document.body).append(node);
        restoreScroll(state);
      }
      if (!node.isConnected) { states.delete(node); tracked.delete(node); continue; }
      // Rick 2026-11-28 07:51: with Network (or PhaseWorks, a camera) open the conversation box started lower and ran
      // off the bottom. This overlay moved it under the big pane's header, which made sense while the pane lay under
      // it. A pane that starts at the conversation's right edge is not under it, so the box keeps its own place and
      // height. A modal or fullscreen surface still takes the overlay.
      const paneBeside = surface && !modal && !fullscreen && surface.getBoundingClientRect().left >= 12 + Math.min(560, innerWidth * .3) - 2;
      if (!surface || !shown(node) || paneBeside) { if (state) restore(node, state); continue; }
      if (!state) { state = {surface:null, popoverAdded:!node.hasAttribute('popover'), home:null,scroll:captureScroll(node)}; states.set(node,state); tracked.add(node); }
      state.scroll = captureScroll(node);
      const topHost = modal || fullscreen;
      if (topHost && node.parentNode !== topHost) {
        if (!state.home) state.home = {parent:node.parentNode,next:node.nextSibling};
        state.modalHost = topHost;
        topHost.append(node); // Existing controls must remain inside a native modal's non-inert subtree.
      } else if (!topHost && state.home) {
        const home = state.home; state.home = null; state.modalHost = null;
        (home.parent.isConnected ? home.parent : document.body).append(node);
        restoreScroll(state);
      }
      const rect = surface.getBoundingClientRect();
      const header = surface.querySelector(':scope > header,:scope > .biggy-vision-surface-bar,:scope > div:first-child');
      let top = Math.max(12, Math.min(innerHeight - 80, (header?.getBoundingClientRect().bottom || rect.top + 42) + 8));
      let left = 12, width = Math.min(560, innerWidth * .3), height = Math.max(60, innerHeight - top - 12);
      const phone = surface.id === 'biggyPhantomDialog' ? surface.querySelector('.phantom-device')?.getBoundingClientRect() : null;
      const nav = surface.id === 'biggyPhantomDialog' ? surface.querySelector('.phantom-pill')?.getBoundingClientRect() : null;
      const sidebar = phone ? surface.querySelector('.phantom-side')?.getBoundingClientRect() : null;
      const freeLeft = sidebar?.width > 0 ? sidebar.right + 12 : left;
      const beside = phone?.width > 0 ? phone.left - freeLeft - 12 : 0;
      if (innerWidth > 800 && (!phone || beside >= 280)) {
        if (phone) { left = freeLeft; width = Math.min(width, beside); }
      } else {
        width = Math.min(420, innerWidth - 24);
        // Keep the phone's vertical navigation pill outside the compact overlay.
        if (nav?.width > 0 && nav.left > 180) width = Math.min(width, nav.left - left - 12);
        height = Math.min(node.id === 'biggyDialoguePane' ? 360 : 240, innerHeight * (node.id === 'biggyDialoguePane' ? .5 : .3));
        top = Math.max(top, innerHeight - height - 12);
        if (nav?.width > 0 && top < nav.bottom && top + height > nav.top
            && left < nav.right && left + width > nav.left) {
          const afterNav = nav.right + 12, available = innerWidth - afterNav - 12;
          if (available >= 180) { left = afterNav; width = Math.min(width, available); }
        }
      }
      width = Math.max(160, Math.min(width, innerWidth - 24));
      // A pane may give the live dialog its own place: an element marked data-biggy-conversation-dock inside it.
      // Rick 2026-12-07 11:00, the Robot window only: over the pane the box covered the model and a camera view.
      const dock = node.id === 'biggyLiveDialog' ? surface.querySelector('[data-biggy-conversation-dock]') : null;
      const dockRect = dock && shown(dock) ? dock.getBoundingClientRect() : null;
      const docked = !!dockRect && dockRect.height >= 30;
      if (docked) { left = dockRect.left; top = dockRect.top; width = dockRect.width; height = dockRect.height; }
      node.toggleAttribute('data-biggy-conversation-docked', docked);
      node.setAttribute('data-biggy-conversation-overlay','');
      for (const [key,value] of Object.entries({left,top,width,height})) {
        const css = Math.round(value) + 'px';
        if (node.style.getPropertyValue('--biggy-overlay-' + key) !== css) node.style.setProperty('--biggy-overlay-' + key,css);
      }
      if (typeof node.showPopover === 'function') {
        if (!node.hasAttribute('popover')) node.setAttribute('popover','manual');
        if (state.surface !== surface && node.matches(':popover-open')) node.hidePopover();
        if (!node.matches(':popover-open')) node.showPopover();
      }
      restoreScroll(state);
      state.surface = surface;
    }
  }
  const schedule = () => { if (!scheduled) { scheduled = true; requestAnimationFrame(layout); } };
  new MutationObserver(schedule).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','class','style','open']});
  document.addEventListener('scroll',event => { for (const node of tracked) {
    if (node.contains(event.target) && shown(node)) states.get(node).scroll = captureScroll(node);
  } },true);
  window.addEventListener('resize',schedule);
  document.addEventListener('fullscreenchange',schedule);
  document.addEventListener('toggle',schedule,true);
  schedule();
})();
