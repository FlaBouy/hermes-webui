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
    #biggyOpenCodeRecovery{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px;color:#ffdba1;background:#392a19;border:1px solid #947048;border-radius:6px;font:12px/1.4 system-ui}
    #biggyOpenCodeRecovery[hidden]{display:none}
    #biggyOpenCodeRecovery button{border:1px solid #b8905b;background:#211b16;color:#ffe8c9;border-radius:4px;padding:5px 8px;cursor:pointer}
    @media(max-width:680px){#biggyPromptInlineControls .biggy-runtime-caption{display:none}#biggyPromptInlineControls .biggy-runtime-control{gap:0;margin-right:2px}#biggyPromptInlineControls #biggyConversationRuntime{max-width:156px;min-height:32px;font-size:10px}}
  `;
  document.head.append(style);
  let changing = false;
  function sync() {
    const host = document.getElementById('biggyPromptInlineControls');
    if (!host) return;
    let select = document.getElementById('biggyConversationRuntime');
    if (!select) {
      const label = document.createElement('label');
      label.className = 'biggy-runtime-control';
      const caption = document.createElement('span');
      caption.className = 'biggy-runtime-caption'; caption.textContent = 'Runtime';
      label.append(caption);
      select = document.createElement('select');
      select.id = 'biggyConversationRuntime';
      select.setAttribute('aria-label', 'Conversation runtime');
      for (const [value, title] of [['opencode','OpenCode'],['hermes','Hermes']]) {
        const option = document.createElement('option'); option.value=value; option.textContent=title;select.append(option);
      }
      select.addEventListener('change', async () => {
        const choice = select.value; changing=true; select.disabled=true;
        try {
          if (!S.session) await newSession(false);
          const data = await api('/api/session/update', {method:'POST',body:JSON.stringify({session_id:S.session.session_id,agent_runtime:choice})});
          S.session = {...S.session,...data.session};
        } catch (error) {
          if (typeof showToast === 'function') showToast(error.message || String(error), 6000);
        } finally { changing=false;sync(); }
      });
      label.append(select); host.prepend(label);
    }
    if (changing) return;
    const session = typeof S !== 'undefined' ? S.session : null;
    const value = session?.agent_runtime || 'opencode';
    document.body.dataset.biggyConversationRuntime=value;
    let legacy = select.querySelector('option[value="deepseek-harness"]');
    if (value === 'deepseek-harness' && !legacy) { legacy = new Option('DeepSeek Harness (history only)', 'deepseek-harness'); legacy.disabled = true; select.append(legacy); }
    if (value !== 'deepseek-harness' && legacy) legacy.remove();
    if (select.value !== value) select.value=value;
    const locked = !!(session && ((session.message_count || 0)>0 || (session.messages || []).length || session.active_stream_id));
    select.disabled=locked;
    select.title=locked ? 'This conversation retains its runtime. Use New conversation to select another runtime.' : 'Uses the selected model. OpenCode uses its native reasoning defaults.';
  }
  let recoveryBusy = false;
  async function checkRecovery(action) {
    const session = typeof S !== 'undefined' ? S.session : null;
    if (!session?.session_id || recoveryBusy) return;
    const host = document.getElementById('biggyPromptInlineControls');
    if (!host) return;
    recoveryBusy = true;
    try {
      const path = '/api/opencode/recovery';
      const data = action
        ? await api(path, {method:'POST', body:JSON.stringify({session_id:session.session_id, action})})
        : await api(path + '?session_id=' + encodeURIComponent(session.session_id));
      let bar = document.getElementById('biggyOpenCodeRecovery');
      if (!bar && data.held && data.phase === 'unresolved') {
        bar = document.createElement('div'); bar.id = 'biggyOpenCodeRecovery';
        bar.setAttribute('role','status');
        const message = document.createElement('span'); message.textContent = 'OpenCode work needs checking before another task can start.'; bar.append(message);
        for (const [label, name] of [['Check work','reconcile'],['Stop work','stop']]) {
          const button = document.createElement('button'); button.type='button'; button.textContent=label;
          button.addEventListener('click', () => checkRecovery(name)); bar.append(button);
        }
        host.parentElement.insertBefore(bar, host);
      }
      if (bar) bar.hidden = !data.held;
      if (action && typeof showToast === 'function') showToast(data.message || 'OpenCode recovery checked.', 6000);
    } catch (error) {
      if (action && typeof showToast === 'function') showToast('OpenCode could not be verified. The hold remains.', 6000);
    } finally { recoveryBusy = false; }
  }
  const recoveryTimer = setInterval(() => checkRecovery(), 4000);
  checkRecovery();
  const observer = new MutationObserver(sync);
  observer.observe(document.body,{childList:true,subtree:true});sync();
  window.addEventListener('pagehide',()=>observer.disconnect());
  window.addEventListener('pageshow',()=>{observer.observe(document.body,{childList:true,subtree:true});sync();});
})();
