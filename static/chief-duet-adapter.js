// Chief dialog pane <-> Claude Duet. Rick 2026-11-26.
// The pane is the interface. The Biggy Chief Duet Watcher extension (/Users/rick/Projects/chief-duet-watcher)
// carries messages between this page and a background Duet tab. The pane connects itself: opening it finds the
// Duet tab or has the watcher open one in the background, and it reconnects if that tab goes away.
(() => {
  'use strict';
  if (typeof document === 'undefined' || window.__biggyChiefDuet) return;
  window.__biggyChiefDuet = true;
  const ROOM = '212320ea54408196a7cdc61cb03f148a';
  const pending = new Map();
  let seq = 0, messages = [], connected = false, working = false, sending = false, shown = false, notice = '', poll = null, voice = false;
  const dialog = () => window.__biggyLiveDialogue;
  const light = () => window.biggyApplyChiefConnectionIndicator?.();
  const WHY = {no_watcher: 'Watcher not answering. Reload this page.', watcher_reloaded: 'Watcher updated. Reload this page.',
    watcher_unreachable: 'Watcher not answering.', not_connected: 'Chief not connected. Reconnecting…', no_duet_tab: 'Chief did not open.',
    duet_tab_unreachable: 'Chief not answering.', duet_page_not_ready: 'Chief is still loading.', duet_has_draft: 'Chief has an unsent draft in his own box.',
    send_not_confirmed: 'Not sent. Chief did not take it.', bad_text: 'Nothing to send.'};
  function request(op, text) {
    return new Promise(resolve => {
      const id = 'd' + (++seq);
      const timer = setTimeout(() => { pending.delete(id); resolve({ok: false, reason: 'no_watcher'}); }, op === 'read' ? 5000 : 20000);
      pending.set(id, {resolve, timer});
      window.postMessage({source: 'biggy-chief-duet-page', id, op, text}, location.origin);
    });
  }
  function apply(result) {
    if (result?.ok === true && Array.isArray(result.messages)) {
      connected = true; working = result.busy === true;
      messages = result.messages.filter(m => m && typeof m.id === 'string' && typeof m.text === 'string').slice(-64)
        .map(m => ({id: (ROOM + '~' + m.id).slice(0, 500), speaker: m.side === 'agent' ? 'Chief' : 'Rick', text: m.text}));
      if (!talking) notice = working ? 'Chief working…' : 'Chief connected.';
    } else {
      if (['not_connected', 'no_duet_tab', 'duet_tab_unreachable', 'no_watcher', 'watcher_reloaded', 'watcher_unreachable'].includes(result?.reason)) connected = false;
      notice = WHY[result?.reason] || 'Chief unavailable.';
    }
    light();
  }
  const actions = {
    owner: 'chief-duet',
    async submit(draft) {
      sending = true; paint();
      const result = await request('send', draft);
      sending = false; apply(result); paint();
      return {accepted: result?.ok === true};
    },
    close() {
      shown = false; voice = false; clearInterval(poll); poll = null; light(); stream = null; hush();
      // While the GUI is still starting it clears its dialog box once. A Chief pane he opened in those first seconds
      // comes back, once; a pane he closed himself, or one another view replaced, stays closed.
      if (performance.now() < 45000 && Date.now() - userClosedAt > 600 && !reopened) {
        reopened = true;
        setTimeout(() => { if (!shown && !dialog()?.isVisible?.()) open(); }, 400);
      }
    },
    restoreFocus: () => document.getElementById('biggyFleetChief')?.focus(),
  };
  function paint(reveal = false) {
    if (!shown && !reveal) return;
    const ok = dialog()?.showChiefConversation?.({room: ROOM, contextBinding: 'duet', messages, notice,
      canSubmit: connected && !sending}, reveal ? {...actions, reveal: true} : actions);
    if (reveal && ok !== false) { shown = true; if (!poll) poll = setInterval(refresh, 800); light(); }
  }
  let connectTriedAt = 0, refreshing = false;
  async function refresh() {
    if (!shown || sending || refreshing || document.hidden) return;
    refreshing = true;
    try {
      // Connected: read. Not connected: ask the watcher to connect (it opens a background Duet tab if none), every 5 s.
      const retry = !connected && Date.now() - connectTriedAt > 5000;
      if (retry) connectTriedAt = Date.now();
      apply(await request(retry ? 'connect' : 'read')); paint();
    } finally { refreshing = false; }
  }
  let opening = false, reopened = false, userClosedAt = 0;
  for (const name of ['click', 'keydown']) document.addEventListener(name, event => {
    if (name === 'keydown' ? event.key === 'Escape' : !!event.target?.closest?.('.live-dialog-heading button')) userClosedAt = Date.now();
  }, true);
  async function open() {
    if (opening) return;
    opening = true;
    try {
      for (let i = 0; i < 40 && document.body.dataset.biggyShellReady !== 'true'; i++) await new Promise(done => setTimeout(done, 250));
      if (!connected) notice = 'Connecting to Chief…';
      paint(true); connectTriedAt = Date.now(); apply(await request('connect')); paint();
    } finally { opening = false; }
  }
  window.addEventListener('message', event => {
    if (event.source !== window || event.origin !== location.origin) return;
    const data = event.data;
    if (!data || data.source !== 'biggy-chief-duet-ext') return;
    if (data.id && pending.has(data.id)) { const wait = pending.get(data.id); pending.delete(data.id); clearTimeout(wait.timer); wait.resolve(data); return; }
    if (data.event === 'update') { apply({ok: true, messages: data.messages, busy: data.busy}); paint(); }
  });
  // Voice (the pane's PTT button). While lit, the voice service hands this pane what Rick said by pedal, PTT or
  // Biggy Voice (static/voicemodule-glue.js) and speaks the answer returned here as Chief.
  const trace = note => window.postMessage({source: 'biggy-chief-duet-page', id: 't' + (++seq), op: 'hello', note}, location.origin);   // build log only
  // Chief's voice starts as soon as his first sentence is in (Rick 2026-11-26 09:41: the quickest spoken reply).
  // say() sends what Rick said and returns Chief's first sentence with a clip name; the voice service makes the
  // audio under that name and this page plays it the moment it exists. more() hands over the rest of the answer the
  // same way. Clips play in order. A new voice turn, Stop or closing the pane silences whatever is still queued.
  const sleep = ms => new Promise(done => setTimeout(done, ms));
  const clips = [];
  let playing = null, stream = null, spokeAt = 0;
  function hush() {
    for (const clip of clips) clip.dropped = true;
    clips.length = 0;
    if (playing) { const was = playing; playing = null; try { was.pause(); } catch (_) {} }
  }
  function pump() {
    while (clips.length && clips[0].failed) clips.shift();
    if (playing || !clips.length || !clips[0].url) return;
    const clip = clips.shift(), audio = new Audio(clip.url);
    playing = audio;
    const end = () => { URL.revokeObjectURL(clip.url); if (playing === audio) { playing = null; pump(); } };
    audio.onended = end; audio.onerror = end;
    audio.play().then(() => trace('clip playing +' + (Date.now() - spokeAt) + ' ms'), () => { trace('clip refused'); if (stream) stream.unheard = true; end(); });
  }
  // The voice service is making this clip now: ask for it until it is there (a few tenths), then play it in turn.
  function expect(id, owner) {
    const clip = {id, url: '', failed: false, dropped: false};
    clips.push(clip); owner.pending = (owner.pending || 0) + 1;
    (async () => {
      const until = Date.now() + 15000;
      while (Date.now() < until && !clip.dropped) {
        try {
          const got = await fetch('/api/voicemodule/v1/audio/' + id, {credentials: 'same-origin', cache: 'no-store',
            headers: {'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || ''}});
          if (got.ok) { const blob = await got.blob(); owner.pending--; if (clip.dropped) return; clip.url = URL.createObjectURL(blob); return pump(); }
        } catch (_) {}
        await sleep(150);
      }
      owner.pending--;
      if (!clip.dropped) { clip.failed = true; owner.unheard = true; trace('clip never arrived'); pump(); }
    })();
  }
  const clipName = () => Array.from(crypto.getRandomValues(new Uint8Array(6)), b => b.toString(16).padStart(2, '0')).join('');
  // How much of the unspoken text to hand over: the first sentence alone to begin with (the shortest wait for his
  // voice), then every finished sentence; everything once Duet has stopped writing.
  function finished(rest, all, opening) {
    const ends = Array.from(rest.matchAll(/[.!?…]+["'”’)\]]*\s+/g), hit => hit.index + hit[0].length);
    if (opening && ends.length) return ends[0];
    if (all) return rest.length;
    return ends.length ? ends[ends.length - 1] : 0;
  }
  async function nextPart(s, waitMs) {
    const until = Date.now() + waitMs;
    while (Date.now() < until && s === stream) {
      const full = messages.filter(m => m.speaker === 'Chief' && !s.before.has(m.id)).map(m => m.text).join(' ').replace(/\s+/g, ' ').trim();
      if (full !== s.seen) { s.seen = full; s.since = Date.now(); }
      const quiet = Date.now() - s.since, rest = full.slice(s.spoken);
      const idle = !!full && !working && quiet >= 700;                                      // Duet has stopped writing
      const settled = quiet >= 350 && /[.!?…]["'”’)\]]*$/.test(rest);         // whole sentences, standing still
      const take = finished(rest, idle || settled, s.spoken === 0);
      if (take > 0 && rest.slice(0, take).trim()) {
        s.spoken += take;
        const clip = clipName(); expect(clip, s);
        return {text: rest.slice(0, take).trim(), clip, done: idle && s.spoken >= full.length};
      }
      if (idle && s.spoken >= full.length) return {text: '', clip: '', done: true};
      await sleep(100);
    }
    return null;
  }
  async function say(text) {
    trace('voice turn arrived, ' + String(text || '').length + ' chars');
    // A key tapped in a quiet room comes back from speech-to-text as a stray mark ("!"). That is not a message.
    if (!/[\p{L}\p{N}]/u.test(String(text || ''))) return {ok: false, detail: 'nothing was heard'};
    hush(); spokeAt = Date.now();
    const before = new Set(messages.filter(m => m.speaker === 'Chief').map(m => m.id));
    sending = true; paint();
    const result = await request('send', String(text || ''));
    sending = false; apply(result); paint();
    if (result?.ok !== true) return {ok: false, detail: (WHY[result?.reason] || 'he did not take it').replace(/\.$/, '')};
    const mine = stream = {before, spoken: 0, seen: '', since: Date.now(), unheard: false, token: 's' + Date.now().toString(36), deadline: Date.now() + 80000};
    const quick = setInterval(() => { if (stream === mine && Date.now() < mine.deadline) refresh(); else clearInterval(quick); }, 200);
    const part = await nextPart(mine, 60000);
    if (mine !== stream) return {ok: false, detail: 'a newer message replaced it'};
    if (!part) {
      const clip = clipName(); expect(clip, mine);
      return {ok: true, detail: JSON.stringify({stream: true, text: 'Chief is still working on it. The answer will show in the pane.', clip, more: false, token: mine.token})};
    }
    return {ok: true, detail: JSON.stringify({stream: true, text: part.text, clip: part.clip, more: !part.done, token: mine.token})};
  }
  // The voice service comes back here for the rest of the answer, and to learn whether his voice was heard.
  async function more(payload) {
    const mine = stream;
    if (!mine || payload?.token !== mine.token) return {ok: false, detail: 'that answer is over'};
    const out = {};
    if (payload.next === true) {
      const part = await nextPart(mine, 20000);
      if (mine !== stream) return {ok: false, detail: 'a newer message replaced it'};
      out.text = part ? part.text : ''; out.clip = part ? part.clip : '';
      out.more = part ? !part.done : Date.now() < mine.deadline;
    }
    else { const until = Date.now() + 6000; while (mine.pending > 0 && Date.now() < until) await sleep(80); }     // the last word: wait for his clips to be in hand
    out.heard = !mine.unheard && !(payload.next !== true && mine.pending > 0);
    return {ok: true, detail: JSON.stringify(out)};
  }
  window.__biggyChiefVoice = {armed: () => voice && shown && connected && !document.hidden, say, more,
    toggle() { voice = !voice && shown; trace('ptt ' + (voice ? 'on' : 'off') + ' shown=' + shown + ' connected=' + connected + ' hidden=' + document.hidden); return voice; }};
  // The space bar is the talk key while PTT is lit (Rick 2026-11-26 09:32): hold it and talk, release to send. It
  // uses the page's own push-to-talk capture, so the turn reaches the voice service as "ptt" and comes back
  // through say() above. Typing in a text box is left alone.
  let talking = false;
  const talk = on => {
    const vm = window.__voicemodule;
    if (on === talking || typeof vm?.pttDown !== 'function' || typeof vm?.pttUp !== 'function') return;
    talking = on;
    if (on) { stream = null; hush(); notice = 'Listening…'; paint(); vm.pttDown(); } else { notice = 'Sent to Chief…'; paint(); vm.pttUp(); }
  };
  document.addEventListener('keydown', event => {
    if (event.code !== 'Space' || event.ctrlKey || event.metaKey || event.altKey) return;
    if (!window.__biggyChiefVoice.armed() || event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
    event.preventDefault(); event.stopPropagation();
    if (!event.repeat) talk(true);
  }, true);
  document.addEventListener('keyup', event => { if (event.code === 'Space' && talking) { event.preventDefault(); event.stopPropagation(); talk(false); } }, true);
  window.addEventListener('blur', () => talk(false));      // the key came up somewhere else: send what was heard
  document.addEventListener('click', event => { if (event.target?.closest?.('#btnGptVoiceStop')) { stream = null; hush(); } }, true);   // the GUI's Stop
  window.biggyChiefDuetOpen = open;
  // The Chief light: lit only while the pane is open and connected to Duet (Rick 2026-11-26: closed pane, light off).
  window.biggyChiefDuetState = () => ({connected: shown && connected, working});
})();
