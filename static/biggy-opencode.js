/* Per-conversation runtime selection. Biggy owns settings, chat, tools and Stop. */
(() => {
  'use strict';
  const style = document.createElement('style');
  style.textContent = `
    body[data-biggy-conversation-runtime="opencode"] .composer-flyout:has(#clarifyCard.visible){z-index:30!important}

    #biggyPromptInlineControls .biggy-runtime-control{display:inline-flex;align-items:center;gap:7px;flex:0 0 auto;margin:0 5px 0 0;color:#91a9b0;font:500 10px/1.2 ui-monospace,SFMono-Regular,monospace;letter-spacing:.05em}
    #biggyPromptInlineControls #biggyConversationRuntime{appearance:none;-webkit-appearance:none;box-sizing:border-box;max-width:172px;min-height:30px;margin:0;padding:6px 27px 6px 10px;border:1px solid #29454a;border-radius:6px;background-color:#0b151a;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' fill='none' stroke='%2389c8bd' stroke-width='1.5'%3E%3Cpath d='m3 4.5 3 3 3-3'/%3E%3C/svg%3E");background-repeat:no-repeat;background-position:right 8px center;color:#c4e7df;font:500 11px/1.3 ui-monospace,SFMono-Regular,monospace;letter-spacing:.02em;cursor:pointer;transition:border-color .15s,background-color .15s}
    #biggyPromptInlineControls #biggyConversationRuntime:hover:not(:disabled){border-color:#65bca9;background-color:#102126}
    #biggyPromptInlineControls #biggyConversationRuntime:focus-visible{outline:2px solid #74d5bd;outline-offset:2px}
    #biggyPromptInlineControls #biggyConversationRuntime:disabled{cursor:default;color:#8eaaa5;border-color:#253b40}
    #biggyConversationRuntime option{background:#0b151a;color:#c4e7df}
    #opencodeStartRecovery,#biggyPromptAudioRecovery,#biggyManagedAudioRecovery,#biggyCoordinatedAudioRecovery{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:6px 0;padding:8px;color:#ffdba1;background:#392a19;border:1px solid #947048;border-radius:6px;font:12px/1.4 system-ui}
    #opencodeStartRecovery[hidden],#biggyPromptAudioRecovery[hidden],#biggyManagedAudioRecovery[hidden],#biggyCoordinatedAudioRecovery[hidden]{display:none}
    #opencodeStartRecovery button,#biggyPromptAudioRecovery button,#biggyManagedAudioRecovery button,#biggyCoordinatedAudioRecovery button{border:1px solid #b8905b;background:#211b16;color:#ffe8c9;border-radius:4px;padding:5px 8px;cursor:pointer}
    #biggyOpenCodeRecovery{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px;color:#ffdba1;background:#392a19;border:1px solid #947048;border-radius:6px;font:12px/1.4 system-ui}
    #biggyOpenCodeRecovery[hidden]{display:none}
    #biggyOpenCodeRecovery button{border:1px solid #b8905b;background:#211b16;color:#ffe8c9;border-radius:4px;padding:5px 8px;cursor:pointer}
    @media(max-width:680px){#biggyPromptInlineControls .biggy-runtime-caption{display:none}#biggyPromptInlineControls .biggy-runtime-control{gap:0;margin-right:2px}#biggyPromptInlineControls #biggyConversationRuntime{max-width:156px;min-height:32px;font-size:10px}}
  `;
  document.head.append(style);
  function sync() {
    const session = typeof S !== 'undefined' ? S.session : null;
    document.body.dataset.biggyConversationRuntime = session?.agent_runtime || 'opencode';
    // Runtime is an implementation detail, not an owner-facing composer control.
    document.getElementById('biggyConversationRuntime')?.closest('.biggy-runtime-control')?.remove();
  }
  let recoveryBusy = false;
  const recoveryObservations = new Map();
  async function checkRecovery(action) {
    const session = typeof S !== 'undefined' ? S.session : null;
    if (!session?.session_id || session.agent_runtime !== 'opencode' || recoveryBusy || (!action && document.hidden)) return;
    const scope = String(S.activeProfile || session.profile || 'default') + ':' + session.session_id;
    let observation = recoveryObservations.get(scope);
    if (!observation) { observation = {missing:false,failures:0,nextAt:0}; recoveryObservations.set(scope,observation); }
    if (!action && (observation.missing || Date.now() < observation.nextAt)) return;
    const host = document.getElementById('biggyPromptInlineControls');
    if (!host) return;
    recoveryBusy = true;
    try {
      const path = '/api/opencode/recovery';
      const data = action
        ? await api(path, {method:'POST', body:JSON.stringify({session_id:session.session_id, action})})
        : await api(path + '?session_id=' + encodeURIComponent(session.session_id));
      if (S.session?.session_id !== session.session_id || String(S.activeProfile || S.session.profile || 'default') + ':' + S.session.session_id !== scope) return;
      Object.assign(observation,{missing:false,failures:0,nextAt:0});
      let bar = document.getElementById('biggyOpenCodeRecovery');
      if (!bar && data.held && data.phase === 'unresolved') {
        bar = document.createElement('div'); bar.id = 'biggyOpenCodeRecovery';
        bar.setAttribute('role','status');
        const message = document.createElement('span'); message.textContent = 'Previous work needs checking before another task can start.'; bar.append(message);
        for (const [label, name] of [['Check work','reconcile'],['Stop work','stop']]) {
          const button = document.createElement('button'); button.type='button'; button.textContent=label;
          button.addEventListener('click', () => checkRecovery(name)); bar.append(button);
        }
        host.parentElement.insertBefore(bar, host);
      }
      if (bar) bar.hidden = !data.held;
      if (action && typeof showToast === 'function') showToast(data.message || 'Previous work checked.', 6000);
    } catch (error) {
      observation.missing = error?.status === 404 || error?.status === 410;
      observation.failures++; observation.nextAt = Date.now() + Math.min(60000,4000*2**Math.min(observation.failures-1,4));
      if (action && typeof showToast === 'function') showToast('Previous work could not be verified. It remains on hold.', 6000);
    } finally { recoveryBusy = false; }
  }
  const recoveryTimer = setInterval(() => checkRecovery(), 4000);
  checkRecovery();
  const observer = new MutationObserver(sync);
  observer.observe(document.body,{childList:true,subtree:true});sync();
  window.addEventListener('pagehide',()=>observer.disconnect());
  window.addEventListener('pageshow',()=>{observer.observe(document.body,{childList:true,subtree:true});sync();});
})();
