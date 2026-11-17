(() => {
  'use strict';
  function transcript(messages) {
    return (messages || []).filter(m => m && ['user', 'assistant'].includes(m.role)
      && !m._hidden && !m._thinking && !m.tool_only && typeof m.content === 'string' && m.content.trim())
      .map(m => ({speaker: m.role === 'user' ? 'CODEX' : 'BIGGY', text: m.content, time: m.timestamp}));
  }
  if (typeof module !== 'undefined') module.exports = {transcript};
  if (typeof document === 'undefined' || window.__biggyLiveDialog) return;
  window.__biggyLiveDialog = true;
  const version = '20260928.2';
  const css = document.createElement('link');
  css.rel = 'stylesheet'; css.href = `/static/biggy-live-dialog.css?v=${version}`;
  document.head.append(css);
  let panel, body, status, followButton, source, streamId = '', sessionId = '', signature = '';
  let following = true, busy = false, timer, liveText = '', toolText = '', rows = [], seen = new Set();
  const button = (label, action) => {
    const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
    b.addEventListener('click', action); return b;
  };
  function disconnect() { if (source) source.close(); source = null; streamId = ''; }
  function render() {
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
    if (busy || !panel || panel.classList.contains('is-collapsed') || document.hidden) return;
    busy = true;
    try {
      const channel = await get('/static/biggy-dialogue-channel.json');
      const id = String(channel.session_id || '');
      if (!/^[a-zA-Z0-9_-]{6,128}$/.test(id)) throw new Error('No dialogue selected');
      if (sessionId !== id) { disconnect(); rows = []; liveText = ''; toolText = ''; signature = ''; sessionId = id; }
      const data = await get(`/api/session?session_id=${encodeURIComponent(id)}`);
      const session = data.session;
      if (!session || session.profile !== 'biggy' || session.session_id !== id) throw new Error('Dialogue unavailable');
      rows = transcript(session.messages);
      if (!session.is_streaming) { disconnect(); liveText = ''; toolText = ''; }
      else connect(session.active_stream_id || '');
      status.textContent = session.is_streaming ? 'Working · live' : 'Connected · waiting';
      render();
    } catch (error) {
      status.textContent = `Unavailable · ${error.message}`;
      disconnect();
    } finally { busy = false; }
  }
  function mount() {
    const host = document.querySelector('#mainChat.biggy-brand-iwo');
    if (!host || document.body.dataset.biggyShellReady !== 'true') { timer = setTimeout(mount, 300); return; }
    panel = document.createElement('section'); panel.id = 'biggyLiveDialog';
    panel.setAttribute('aria-label', 'Live Codex and Biggy dialogue');
    const head = document.createElement('header'); head.className = 'live-dialog-heading';
    const title = document.createElement('strong'); title.textContent = 'CODEX ↔ BIGGY';
    status = document.createElement('span'); status.className = 'live-dialog-status'; status.textContent = 'Connecting…';
    const toggle = button('Hide', () => {
      const closed = panel.classList.toggle('is-collapsed'); toggle.textContent = closed ? 'Show' : 'Hide';
      toggle.setAttribute('aria-expanded', String(!closed)); host.classList.toggle('biggy-live-dialog-open', !closed);
      if (closed) disconnect(); else refresh();
    });
    toggle.setAttribute('aria-label','Show or hide live dialogue'); toggle.setAttribute('aria-expanded','true');
    head.append(title, toggle);
    body = document.createElement('div'); body.className = 'live-dialog-scroll'; body.tabIndex = 0;
    body.setAttribute('role','log'); body.setAttribute('aria-label','Coordination messages'); body.setAttribute('aria-live','off');
    followButton = button('Following latest', () => { following = true; body.scrollTop = body.scrollHeight; followButton.textContent = 'Following latest'; });
    body.addEventListener('scroll', () => {
      following = body.scrollHeight - body.scrollTop - body.clientHeight < 35;
      followButton.textContent = following ? 'Following latest' : 'Follow latest';
    });
    const footer = document.createElement('footer'); footer.append(status, followButton);
    panel.append(head,body,footer); host.append(panel); host.classList.add('biggy-live-dialog-open');
    refresh(); timer = setInterval(refresh, 2000);
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) disconnect(); else refresh(); });
  window.addEventListener('pagehide', () => { disconnect(); clearInterval(timer); });
  window.addEventListener('pageshow', event => { if (event.persisted && panel) { timer = setInterval(refresh, 2000); refresh(); } });
  mount();
})();
