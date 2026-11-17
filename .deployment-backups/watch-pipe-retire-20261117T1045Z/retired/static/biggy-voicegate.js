/* Biggy Voice gate -> GUI display (v0.6). Rule R4: the GUI only displays; the gate never waits on this page.
   Reads the signed-in route /api/biggy/voicegate/feed (same boundary as the Watch<>Biggy pane read).
   - Gate turns go through the pane's own queue (queueWatchTurn), so the pane's recency rule orders them
     against old-pipe turns (review v0.5 finding 3).
   - This page plays NO audio. Destination GUI = the gate hands the reply to Smedley's own speaker path
     (Room/Headset/Mute, shared with the pedal): one receiver however many screens are open (finding 1/2).
   - Spoken pane open/close runs through the existing executor under EXTERNAL safety, bound to the Biggy
     session captured at receipt, inside a window mapped conservatively from request start (finding 4).
   - window.BiggyVoicegateOutput is the pane's GUI/Phone control for gate turns (writes need a signed-in owner). */
(() => {
  'use strict';
  const FEED = '/api/biggy/voicegate/feed', DEST = '/api/biggy/voicegate/destination';
  const POLL_MS = 1500, FETCH_MS = 4000, MAX_TTL_MS = 25000, FUTURE_MS = 1000;
  const PANES = new Set(['sentinel','rag','workspace','resources','paperclip','nats','temporal'].flatMap(p => [p + '_open', p + '_close']));
  const ROUTE_NOTE = {smedley: 'Sent to Smedley speakers', smedley_unconfirmed: 'Smedley speakers did not confirm',
    muted: 'Smedley is muted; text only', smedley_offline: 'Smedley speakers offline; text only', phone: 'Sent to phone'};

  // ---- pure helpers (unit-tested with node) ----
  /* All server times are mapped onto THIS page's clock at the moment the request was SENT. The server's now_ms
     was taken after that moment, so a deadline only gets shorter and an age only gets longer, whatever the
     network did; the browser clock is never compared with the gate clock. The window is fixed once. */
  function commandWindow(pane, serverNowMs, sentLocalMs) {
    if (!pane || !PANES.has(pane.action) || !/^[a-f0-9]{32}$/.test(pane.command_id || '')) return null;
    for (const v of [pane.at_ms, pane.deadline_ms, serverNowMs, sentLocalMs]) if (!Number.isSafeInteger(v)) return null;
    const ttl = pane.deadline_ms - pane.at_ms, remaining = pane.deadline_ms - serverNowMs;
    if (ttl <= 0 || ttl > MAX_TTL_MS) return null;            // malformed or over-long deadline
    if (pane.at_ms > serverNowMs + FUTURE_MS) return null;     // future-dated by the gate's own clock
    if (remaining <= 0 || remaining > ttl) return null;        // expired, or longer than it was ever allowed
    return sentLocalMs + remaining;
  }
  function localTurn(turn, serverNowMs, sentLocalMs) {
    if (!turn || !Number.isSafeInteger(turn.updated_at_ms) || !Number.isSafeInteger(serverNowMs)) return null;
    if (turn.updated_at_ms > serverNowMs + FUTURE_MS) return null;   // invalid, not "fresh"
    const age = Math.max(0, serverNowMs - turn.updated_at_ms);
    return {...turn, updated_at_ms: sentLocalMs - age};
  }
  function executorJob(pane, expiresAt, owner) {
    const job = {action: pane.action, command_id: pane.command_id, expires_at: expiresAt, owner};
    if (/^(?:nats|temporal)_/.test(pane.action)) job.detail = {operations: pane.action.replace(/_(?:open|close)$/, '')};
    return job;
  }
  if (typeof module !== 'undefined') module.exports = {commandWindow, localTurn, executorJob};
  if (typeof document === 'undefined' || window.__biggyVoicegate) return;
  window.__biggyVoicegate = true;

  const GEN = crypto.randomUUID();
  const seenCommands = new Set();
  let epoch = null, cursor = -1, timer = null, stopped = false, polling = false;
  let destination = {destination: null, revision: null};
  let executor = null, running = false, active = null;   // active = {rid, sid, expiresAt} of the one running command
  let lastTurn = null;
  const outputs = new Set();

  const activeProfile = () => typeof S === 'undefined' ? '' : String(S.activeProfile || '');
  const sid = () => typeof S !== 'undefined' && S.activeProfile === 'biggy' && S.session?.profile === 'biggy'
    && typeof S.session.session_id === 'string' ? S.session.session_id : '';
  const csrf = () => ({'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || ''});
  const timeout = ms => typeof AbortSignal.timeout === 'function' ? AbortSignal.timeout(ms)
    : (c => (setTimeout(() => c.abort(), ms), c.signal))(new AbortController());
  const after = (ms, value) => new Promise(resolve => setTimeout(() => resolve(value), Math.max(0, ms)));
  // Every network wait is bounded (review v0.4 finding 3): fetch aborts, and the body read races the same bound.
  async function json(url, init = {}, ms = FETCH_MS) {
    const until = Date.now() + ms;
    const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', ...init, signal: timeout(ms)});
    const body = await Promise.race([response.json().catch(() => null), after(until - Date.now(), Symbol.for('timeout'))]);
    if (body === Symbol.for('timeout')) throw Error('voicegate_body_timeout');
    return {status: response.status, body};
  }

  // ---- feed ----
  function schedule() { if (!stopped) { clearTimeout(timer); timer = setTimeout(poll, POLL_MS); } }
  async function poll() {
    if (polling) return;                                       // one read at a time; the running read reschedules
    polling = true;
    try {
      if (document.hidden || activeProfile() !== 'biggy' || document.body.dataset.biggyShellReady !== 'true') return;
      const sent = Date.now();
      const {status, body} = await json(FEED + '?after=' + cursor, {headers: csrf()});
      if (status !== 200 || !body || !/^[a-f0-9]{12}$/.test(body.epoch || '') || !Number.isSafeInteger(body.seq)
          || !Number.isSafeInteger(body.now_ms)) return;
      if (document.hidden || activeProfile() !== 'biggy') return;      // page/profile changed during the read
      if (body.destination?.destination) setDestination(body.destination);
      if (body.epoch !== epoch) { epoch = body.epoch; cursor = body.seq; return; }   // first load / gate restart: no replay
      const events = Array.isArray(body.events) ? body.events.filter(e => Number.isSafeInteger(e?.seq) && e.seq > cursor) : [];
      if (!events.length) return;
      cursor = Math.max(cursor, ...events.map(e => e.seq));
      for (const e of events) if (e.pane) runPane(e.pane, body.now_ms, sent);
      const turn = localTurn(events[events.length - 1].turn, body.now_ms, sent);
      if (turn && turn.gate?.epoch === epoch) present(turn);
    } catch (_) { /* display only: a failed read never touches the gate or the watch */ }
    finally { polling = false; schedule(); }
  }

  function present(turn) {
    lastTurn = turn;
    // The pane's own queue: it keeps watchPending, so an older old-pipe turn cannot replace this one.
    try { window.__biggyLiveDialogue?.queueWatchTurn?.(turn); } catch (_) {}
    for (const o of outputs) o.render();
  }

  // ---- spoken pane open/close ----
  function runPane(pane, serverNow, sent) {
    if (!pane || seenCommands.has(pane.command_id)) return;
    seenCommands.add(pane.command_id);                         // page-lifetime: a command never runs twice
    const expiresAt = commandWindow(pane, serverNow, sent);
    const owned = sid();                                       // the Biggy session on screen when it arrived
    if (!expiresAt || !owned || running || Date.now() >= expiresAt) return;
    running = true;
    const me = {rid: 'voicegate:' + pane.command_id, sid: owned, expiresAt};
    active = me;
    (async () => {
      try {
        if (!window.BiggyGuiExecutor || typeof window.__biggyGuiSafetyExternal !== 'function') {
          await Promise.race([window.__biggyGuiDriverReady || Promise.resolve(), after(Math.min(2000, expiresAt - Date.now()), null)]);
        }
        const external = window.__biggyGuiSafetyExternal;
        if (!window.BiggyGuiExecutor || typeof external !== 'function') return;
        if (Date.now() >= expiresAt || sid() !== owned || document.hidden) return;   // recheck after the wait
        if (!executor) executor = window.BiggyGuiExecutor.create({
          // Live scope: the executor compares it with the job owner before and after every await.
          scope: () => ({session_id: sid(), generation: GEN, request_id: active?.rid || '', profile: activeProfile()}),
          state: action => external(action),                    // external context: S.busy always blocks
          confirm: async () => ({ok: !!active && Date.now() < active.expiresAt && sid() === active.sid}),  // local only
          ack: async () => ({ok: true}),                        // local only; never a server receipt
        });
        const job = executorJob(pane, expiresAt, {session_id: owned, generation: GEN, request_id: me.rid, profile: 'biggy'});
        // The executor re-checks safety, scope and expires_at after every await; the race only frees this page.
        await Promise.race([executor.execute(job), after(expiresAt - Date.now() + 1500, null)]);
      } catch (_) {}
      finally { if (active === me) active = null; running = false; }
    })();
  }

  // ---- GUI / Phone speech control, mounted by the Watch<>Biggy pane for gate turns ----
  function setDestination(d) {
    if (!['phone', 'gui'].includes(d?.destination) || !Number.isSafeInteger(d.revision)) return;
    if (destination.revision !== null && d.revision < destination.revision) return;
    destination = {destination: d.destination, revision: d.revision};
    for (const o of outputs) o.render();
  }
  async function choose(value) {
    if (!Number.isSafeInteger(destination.revision) || destination.destination === value) return 'same';
    const {status, body} = await json(DEST, {method: 'POST', headers: {...csrf(), 'Content-Type': 'application/json'},
      body: JSON.stringify({destination: value, expected_revision: destination.revision})});
    if ((status === 200 || status === 409) && body) setDestination(body);
    return status === 200 ? 'changed' : status === 409 ? 'stale' : status === 403 || status === 401 ? 'signin' : 'failed';
  }
  window.BiggyVoicegateOutput = Object.freeze({
    mount(controls, {turn} = {}) {
      controls.className = 'biggy-voicegate-output';
      const label = document.createElement('span'), gui = document.createElement('button'), phone = document.createElement('button');
      const note = document.createElement('small');
      label.textContent = 'Speech: '; gui.type = phone.type = 'button';
      gui.textContent = 'GUI'; phone.textContent = 'Phone';
      gui.title = 'Smedley Room/Headset speakers (follows Mute)'; phone.title = 'The phone paired with the watch';
      controls.replaceChildren(label, gui, phone, note);
      let pending = false, message = '', alive = true;
      const self = {
        render() {
          if (!alive) return;
          const d = destination.destination;
          gui.setAttribute('aria-pressed', String(d === 'gui')); phone.setAttribute('aria-pressed', String(d === 'phone'));
          gui.disabled = phone.disabled = pending || !d;
          const view = typeof turn === 'function' ? turn() : null, g = view?.source === 'voicegate' ? view.gate || {} : {};
          const parts = [message, ROUTE_NOTE[g.audio_route] || '',
            Number.isFinite(g.server_ms) ? 'Server processing ' + (g.server_ms / 1000).toFixed(1) + ' s' : ''];
          note.textContent = parts.filter(Boolean).join(' · ');
        },
        update() { self.render(); },
        dispose() { alive = false; outputs.delete(self); controls.remove(); },
      };
      const pick = value => async () => {
        if (pending) return; pending = true; message = ''; self.render();
        try {
          const r = await choose(value);
          message = {stale: 'Changed on another screen; showing the current choice.', signin: 'Sign in to change where speech plays.',
            failed: 'Speech setting not changed.'}[r] || '';
        } catch (_) { message = 'Speech setting not changed.'; }
        finally { pending = false; self.render(); }
      };
      gui.addEventListener('click', pick('gui')); phone.addEventListener('click', pick('phone'));
      outputs.add(self); self.render();
      return self;
    },
  });

  document.addEventListener('visibilitychange', () => { if (!document.hidden) { clearTimeout(timer); poll(); } });
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); });
  poll();
})();
