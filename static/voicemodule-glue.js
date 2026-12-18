/* VoiceModule glue for the Biggy GUI.

   DRAFT, NOT INSTALLED, NEVER RUN IN THE REAL GUI. Lives in /Users/rick/Projects/voicemodule/cutover/ until Rick's
   cutover go. Read cutover/README.md first.

   What it does when switched on (it does nothing at all when off, so the old voice path is untouched):
     typed box        Enter / Send on the Biggy profile  -> harness (source "typed")
     microphone       hold                               -> harness (source "ptt")
     Biggy Voice      click on / click off               -> harness (source "biggy_voice"), hands free
     Stop             the existing voice Stop button     -> harness Stop
     pane commands    harness -> this page -> the page's existing executor (BiggyGuiExecutor), same safety probes
                      the old voice gate used (window.__biggyGuiSafetyExternal)
     display          NO box or styling of its own (Rick 2026-11-15). Status: two chips in the cockpit strip, in
                      the cockpit's own classes. Conversation: the GUI's existing Live Dialogue box.
     which screen     the page a typed/PTT/Biggy Voice turn came from takes its pane commands; the pedal goes to
                      the screen in front that Rick touched last; the watch answers on the phone unless this
                      screen is selected for it (the "Watch" chip in the cockpit strip)
     what is on screen every pane this page can tell is open is reported to the harness (see getPanes)
     map route        a route the harness worked out is handed to the page's own travel map (see drawRoute)

   Switch: ON by default on every page. localStorage "biggy_voicemodule" = "off" puts one browser back on the old path.
       off:  open /static/voicemodule-off.html      on again:  open /static/voicemodule-on.html

   Left on the old path on purpose (they need the Hermes chat agent, not a voice turn):
     a message that starts with "/", a message with files attached, any profile other than Biggy.

   NOT DONE (see README): lesson intake; voice turns are not saved into the chat session's history (display only;
   they come back from the harness's own recent-turn list after a reload); the Audio and Phone panes and the travel
   map are not reported in "what is on screen".
*/
(() => {
  'use strict';
  if (window.__voicemoduleGlue) return;
  // ON for every Biggy page (Rick 2026-11-15 06:13: no per-screen step). One browser can be put back on the old
  // path with localStorage biggy_voicemodule = "off" (the page /static/voicemodule-off.html does it).
  // 2026-11-15 06:24: Rick stopped the attended test ("not ready for production"). Back to OFF by default:
  // the old voice path is what every page gets. Only a browser that sets biggy_voicemodule = "on" gets this.
  let on = false;
  // Rick 2026-11-15 07:46 "go": ON for every screen, no step from him. "off" in one browser still opts it out.
  try { on = localStorage.getItem('biggy_voicemodule') !== 'off'; } catch (_) { on = true; }
  if (!on || !window.VoiceModule) return;
  window.__voicemoduleGlue = true;

  const MIC = '#btnMic, #biggyPromptDictateProxy';
  const VOICE = '#btnGptVoice, #biggyPromptVoiceProxy';
  const STOP = '#btnGptVoiceStop';
  // The executor's own rule for which actions carry a "detail" (copied from static/biggy-gui-executor.js, SCREEN).
  const SCREEN = /^(?:(?:audio|phone|phaseworks|luminous|visual_ies|vision|rea|uglys|settings|model_selector|model_effort|nats|temporal|webui|daily_brief|daily_planner|planner_reviews|project_reviews|weather|travel|pa_phone|pa_planner|pa_calendar|pa_mail|pa_tasks|pa_notes|pa_alerts|pa_lodging|pa_meals|pa_entertainment|pa_fuel|ani|email_filters|subscriptions|armory)_|sentinel_view$)/;
  const SURFACES = {workspace: 'workspace', biggycalc: 'phaseworks', 'photometrics-quick': 'luminous',
    'photometrics-studio': 'visual_ies', 'uglys-reference': 'uglys', rea: 'rea', 'rea-software': 'rea',
    'rea-workspace': 'rea', armory: 'armory'};
  const GEN = crypto.randomUUID();
  const $ = id => document.getElementById(id);
  const profile = () => typeof S === 'undefined' ? '' : String(S.activeProfile || '');
  const sid = () => typeof S !== 'undefined' && S.activeProfile === 'biggy' && S.session?.profile === 'biggy'
    && typeof S.session.session_id === 'string' ? S.session.session_id : '';
  const biggy = () => profile() === 'biggy';
  // Who a pane command belongs to: the open Biggy chat session, or, on a page with none (the home screen), this
  // page load itself. The executor only needs the owner to stay the same from start to finish, so opening or
  // switching a chat mid-command still cancels it.
  const owner = () => sid() || (biggy() ? 'voicemodule-page-' + GEN : '');
  const shown = node => !!node && !!(node.offsetWidth || node.offsetHeight || node.getClientRects().length);
  const after = (ms, value) => new Promise(resolve => setTimeout(() => resolve(value), Math.max(0, ms)));

  // ---- display: nothing of its own ---------------------------------------------------------------------------
  // Rick 2026-11-15: anything added to the GUI follows the GUI's own CSS, and conversation goes in the dialog boxes
  // the GUI already has. So this file sets NO styles and builds no box of its own:
  //   status        two chips in the cockpit strip, made exactly like the chips already there
  //                 (class "biggy-fleet-machine biggy-cockpit-action" + ok / active / down / muted)
  //   conversation  the existing Live Dialogue box (window.__biggyLiveDialogue.showVoiceConversation)
  function cockpitChip(id, testid) {
    const b = document.createElement('button');
    b.type = 'button'; b.id = id; b.dataset.testid = testid;
    b.className = 'biggy-fleet-machine biggy-cockpit-action ok';
    return b;
  }
  // Rick 2026-11-15 10:23: Voice does not belong on the top rail. It is a button in Settings > SESSION CONTROLS,
  // made exactly like the buttons already in that row (class "biggy-settings-session-control"); clicking it shows
  // the voice status in the Live Dialogue box. Nothing of Voice's is on the rail.
  const voiceChip = document.createElement('button');
  voiceChip.type = 'button'; voiceChip.id = 'biggyVoiceModule'; voiceChip.dataset.testid = 'biggy-voicemodule';
  voiceChip.className = 'biggy-settings-session-control';
  voiceChip.addEventListener('click', () => { const row = voiceRows().find(r => r.text === 'STATUS DETAIL'); if (row) row.run(); });
  const watchChip = cockpitChip('biggyVoiceWatch', 'biggy-voice-watch');
  setTimeout(() => {      // after the rest of this file has run: the menus read state declared further down
    chipMenu(watchChip, 'Watch and phone connection status', watchRows);
    mount();
  }, 0);
  function setChip(chip, state, text, title) {
    const cls = ('biggy-fleet-machine biggy-cockpit-action ' + state).trim();
    if (chip.className !== cls) chip.className = cls;
    if (chip.textContent !== text) chip.textContent = text;
    if (chip.title !== title) { chip.title = title; chip.setAttribute('aria-label', title); }
  }
  function mount() {
    const bar = $('biggyCockpitStrip');
    if (!bar) return;
    const watch = watchChip.parentElement;                                       // the chip sits in its menu wrap
    if (!watch) return;                                                          // menu not built yet (first tick)
    if (watch.parentElement !== bar) {
      const at = $('biggyPtt');
      if (at && at.parentElement === bar) at.after(watch); else bar.append(watch);
    }
    watch.hidden = !biggy();
    const row = document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
    if (row && voiceChip.parentElement !== row) row.append(voiceChip);
    voiceChip.hidden = !biggy();
    relocate(bar, row);
  }
  // Rick 2026-11-15 12:27: PTT - Link does not belong on the top rail, it goes in Settings > SESSION CONTROLS;
  // SYNC goes in the Animator panel. Both are the GUI's own controls, moved as they are (same node, same handlers,
  // no styles of their own). The cockpit strip is rebuilt on profile and session changes, which puts fresh ones on
  // the rail; each pass moves the fresh one and drops the one it replaced.
  // PTT is moved only once the GUI has wired it (it then carries ok / down / ptt-pending): the GUI looks for it
  // in the header while wiring, and would not find it in Settings.
  let movedSync = null;
  function relocate(bar, row) {
    const ptt = bar.querySelector('#biggyPtt');
    if (ptt && row && ['ok', 'down', 'ptt-pending'].some(name => ptt.classList.contains(name))) {
      row.querySelectorAll('#biggyPtt').forEach(old => old.remove());
      ptt.classList.remove('biggy-fleet-machine', 'biggy-cockpit-action');
      ptt.classList.add('biggy-settings-session-control');
      row.append(ptt);
    }
    const animator = $('biggyPetPanel');
    if (!animator) return;
    const sync = bar.querySelector('.biggy-fleet-sync-wrap');
    if (sync) {
      animator.querySelectorAll('.biggy-fleet-sync-wrap').forEach(old => old.remove());
      animator.append(sync); movedSync = sync;
    } else if (movedSync && movedSync.parentElement !== animator) animator.append(movedSync);
  }

  // Rick 2026-11-15: an indicator on the top rail must have a drop-down with connection status or troubleshooting.
  // This is the rail's own drop-down, the one the VISION chip uses (span.biggy-vision-wrap > button + div.biggy-vision-menu
  // of button.biggy-vision-menu-item, styled by biggy-brand.css). No styles of its own.
  const menus = [];
  function chipMenu(chip, label, rows) {
    const wrap = document.createElement('span');
    wrap.className = 'biggy-vision-wrap'; wrap.dataset.testid = chip.dataset.testid + '-wrap';
    const menu = document.createElement('div');
    menu.id = chip.id + 'Menu'; menu.className = 'biggy-vision-menu'; menu.hidden = true;
    menu.setAttribute('role', 'menu'); menu.setAttribute('aria-label', label); menu.dataset.testid = chip.dataset.testid + '-menu';
    chip.setAttribute('aria-haspopup', 'menu'); chip.setAttribute('aria-expanded', 'false'); chip.setAttribute('aria-controls', menu.id);
    wrap.append(chip, menu);
    // 2026-11-15 11:31: nothing in the menu worked. The rows were rebuilt on every status update (about once a
    // second), so the button under the pointer was replaced between press and release and the click was lost.
    // The rows are now rebuilt only when what they say changes, and the click is taken on the menu itself.
    let current = [], drawn = '';
    const fill = () => {
      current = rows();
      const sig = current.map(row => row.text + '|' + (row.tone || '') + '|' + (row.run ? 1 : 0)).join('\n');
      if (sig === drawn && menu.children.length === current.length) return;
      drawn = sig;
      menu.replaceChildren(...current.map((row, index) => {
        const item = document.createElement('button');
        item.type = 'button'; item.setAttribute('role', 'menuitem'); item.dataset.row = String(index);
        item.className = 'biggy-vision-menu-item' + (row.tone ? ' ' + row.tone : '');
        item.textContent = row.text;
        if (!row.run) item.setAttribute('aria-disabled', 'true');
        return item;
      }));
    };
    menu.addEventListener('click', event => {
      const item = event.target.closest('[data-row]');
      if (!item) return;
      event.preventDefault(); event.stopPropagation();
      const row = current[Number(item.dataset.row)];
      if (row && row.run) { setOpen(false); row.run(); }
    });
    const setOpen = open => {
      if (open) { for (const other of menus) if (other.menu !== menu) other.setOpen(false); fill(); }
      menu.hidden = !open; wrap.classList.toggle('is-menu-open', !!open); chip.setAttribute('aria-expanded', String(!!open));
      if (open) liftMenu(wrap, menu); else dropMenu(wrap, menu);
    };
    // The click is NOT stopped from travelling on: the rail's other menus close themselves on an outside click
    // (2026-11-15: the Watch and VISION menus were both left open, one over the other).
    chip.addEventListener('click', event => { event.preventDefault(); setOpen(menu.hidden); });
    const entry = {menu, wrap, setOpen, refresh: () => { if (!menu.hidden) fill(); }};
    menus.push(entry);
    return entry;
  }
  document.addEventListener('click', event => {
    for (const m of menus) if (!m.menu.hidden && !m.wrap.contains(event.target) && !m.menu.contains(event.target)) m.setOpen(false);
  }, true);       // capture: seen even when another control stops its own click from travelling
  // Rick 2026-11-15: every drop-down from the top rail must be readable, with an opaque background. The brain art is
  // a layer on the page body that paints above the whole main view, so a menu inside the rail was drawn UNDER it.
  // While a rail menu is open it is placed on the page body, above that layer, at the same spot under its chip; when
  // it closes it goes back where it was. Position only, the way the rail's own menu code sets it; no other styling.
  function liftMenu(wrap, menu) {
    try {
      const r = wrap.getBoundingClientRect();
      document.body.append(menu);
      Object.assign(menu.style, {position: 'fixed', left: Math.round(r.left + r.width / 2) + 'px',
        top: Math.round(r.bottom + 8) + 'px', right: 'auto', bottom: 'auto'});
    } catch (_) {}
  }
  function dropMenu(wrap, menu) {
    try {
      if (menu.parentElement !== wrap) wrap.append(menu);
      for (const key of ['position', 'left', 'top', 'right', 'bottom']) menu.style[key] = '';
    } catch (_) {}
  }
  // The rail's existing VISION drop-down gets the same treatment, from outside, without touching its code.
  function liftVisionMenu() {
    const menu = $('biggyVisionMenu'), wrap = menu && (menu.closest('.biggy-vision-wrap') || $('biggyVision')?.parentElement);
    if (!menu || !wrap || wrap.dataset.voicemoduleLift) return;
    wrap.dataset.voicemoduleLift = '1';
    new MutationObserver(() => {
      const open = wrap.classList.contains('is-menu-open') && !menu.hidden;
      if (open) for (const m of menus) m.setOpen(false);          // one rail menu at a time
      if (open && menu.parentElement === wrap) liftMenu(wrap, menu);
      else if (!open && menu.parentElement !== wrap) dropMenu(wrap, menu);
    }).observe(wrap, {attributes: true, attributeFilter: ['class']});
  }
  setInterval(liftVisionMenu, 3000);
  document.addEventListener('keydown', event => { if (event.key === 'Escape') for (const m of menus) m.setOpen(false); });
  const GOOD = 'is-live-activity', BAD = 'is-error-activity';
  let lastStatus = null;
  function voiceRows() {
    const flags = (lastStatus && lastStatus.flags) || {}, gui = (lastStatus && lastStatus.gui) || {};
    const line = (name, label, okText) => {
      const f = flags[name];
      if (!f) return null;
      const fine = f.state === 'ok' || f.state === 'off';
      return {text: label + ' · ' + (fine ? (okText || 'OK') : String(f.state).toUpperCase() + (f.detail ? ' · ' + f.detail : '')),
              tone: fine ? GOOD : BAD};
    };
    // Short rows only (2026-11-15: long rows wrapped in the narrow menu, ran down over the brain and could not be
    // read). One summary row when all is well, one row per link that is not; the detail goes in the dialogue box.
    const links = [line('whisper', 'HEARING'), line('model', 'MODEL', 'OK'), line('speech', 'SPEECH', 'OK'),
      line('internet', 'INTERNET'), line('core', 'CORE GATE'), line('memory', 'MEMORY')].filter(Boolean);
    const bad = links.filter(row => row.tone === BAD).map(row => ({text: row.text.slice(0, 26), tone: BAD}));
    const screen = reachable && gui.connected;
    const noMic = /microphone/.test(lastState.note || '');
    const report = ['Voice service: ' + (reachable ? 'up' : 'NOT reachable (it runs on Smedley)') + '.']
      .concat(links.map(row => row.text.replace(' · ', ': ').toLowerCase().replace(/^./, c => c.toUpperCase()) + '.'))
      .concat(['This screen: ' + (screen ? 'connected' : 'not connected') + '.',
        noMic ? 'Microphone: blocked for this page. Allow it in the browser’s site settings, then reload.' : '',
        !reachable ? 'What to do: the voice service on Smedley has stopped. Tell Claude.' : '',
        reachable && !screen ? 'What to do: reload this page.' : '']).filter(Boolean).join(' ');
    return [
      !reachable ? {text: 'SERVICE · DOWN', tone: BAD}
        : bad.length || !screen || noMic ? null : {text: 'ALL LINKS · OK', tone: GOOD},
      ...(reachable ? bad : []),
      reachable && !screen ? {text: 'SCREEN · NOT LINKED', tone: BAD} : null,
      noMic ? {text: 'MIC · BLOCKED', tone: BAD} : null,
      workMode ? {text: 'WORK MODE · ON', tone: GOOD} : null,
      {text: 'SHOW CONVERSATION', run: () => { if (!dialogueKey) dialogueKey = 'opened-' + Date.now(); showDialogue(true); }},
      {text: 'STOP SPEAKING', run: () => vm.stop()},
      {text: 'STATUS DETAIL', run: () => showHelp('Voice', report)},
    ].filter(Boolean);
  }
  // Detail and troubleshooting go in the GUI's existing dialogue box, where there is room to read them.
  function showHelp(what, text) {
    const box = window.__biggyLiveDialogue;
    let up = false;
    try {
      up = !!box && typeof box.showVoiceConversation === 'function' && box.showVoiceConversation({key: 'help-' + Date.now(),
        status: what + ' status', turns: [{via: 'status', heard: '', reply: text.slice(0, 9000), core: false, speaker: what + ' status'}]},
        {ownerOpened: true}) !== false;
    } catch (_) {}
    // The dialogue box is taken (another conversation is showing in it): say it in the GUI's own toast instead.
    if (!up && typeof window.showToast === 'function') { try { window.showToast(text.slice(0, 400), 9000); } catch (_) {} }
  }
  function watchRows() {
    const ago = phone && phone.device ? (phone.seen_ago_s < 90 ? 'JUST NOW' : phone.seen_ago_s < 5400 ? Math.round(phone.seen_ago_s / 60) + ' MIN AGO'
      : Math.round(phone.seen_ago_s / 3600) + ' H AGO') : '';
    const online = !!(phone && phone.reachable), heard = !!(phone && phone.device);
    const help = 'Watch gate: ' + (reachable ? 'up' : 'NOT reachable') + '. '
      + 'Phone: ' + (online ? 'online (it answers on Tailscale)' : phone && phone.reachable === false ? 'OFFLINE (it does not answer on Tailscale)' : 'not checked') + '. '
      + (heard ? 'Last watch or phone request: ' + ago.toLowerCase() + ' (' + phone.device + '). ' : 'No watch or phone request on record. ')
      + 'Watch requests act on: ' + (watchSelected ? 'this screen' : 'the phone') + '. '
      + 'IF THE WATCH SAYS IT CAN’T REACH THE PHONE: the watch is not paired to this phone. Pair it in Galaxy Wearable. '
      + 'IF THE PHONE SAYS IT IS NOT ENROLLED: open the Phantom app on the phone, save its token, then tap Test. '
      + 'IF NOTHING HAPPENS AT ALL: the phone must be on Tailscale, and the Phantom app must be allowed to run in the background.';
    return [
      !reachable ? {text: 'GATE · DOWN', tone: BAD}
        : online ? {text: 'PHONE · ONLINE', tone: GOOD}
        : phone && phone.reachable === false ? {text: 'PHONE · OFFLINE', tone: BAD} : {text: 'PHONE · NOT CHECKED'},
      {text: heard ? 'LAST REQUEST · ' + ago : 'LAST REQUEST · NONE'},
      {text: 'ACTS ON · ' + (watchSelected ? 'THIS SCREEN' : 'PHONE')},
      watchSelected ? {text: 'SWITCH TO PHONE', run: () => vm.selectWatch(false)}
                    : {text: 'SWITCH TO THIS SCREEN', run: () => vm.selectWatch(true)},
      // Rick 2026-11-21: the Phantom pane (phone configuration and control) opens from this menu.
      {text: 'PHANTOM', run: () => { if (typeof window.openPhantomPane === 'function') window.openPhantomPane('phone'); }},
      {text: 'TROUBLESHOOT', run: () => showHelp('Watch', help)},
    ];
  }
  let latched = false;      // microphone button tapped (not held): listening until the next tap
  let workMode = false, faults = [], reachable = true, lastNote = '', lastState = {state: 'idle', mode: '', note: ''};
  function paintHead() {
    const busy = lastState.state !== 'idle';
    const noMic = !busy && /microphone/.test(lastState.note || '');   // the page could not open the microphone
    const state = !reachable || faults.length || noMic ? 'down' : (workMode || busy || lastState.mode === 'voice') ? 'active' : 'ok';
    const text = 'Voice' + (workMode ? ' · Work' : '') + (lastState.mode === 'voice' ? ' · Open' : '') + (busy ? ' · ' + lastState.state : '')
      + (noMic ? ' · no mic' : '');
    const title = !reachable ? 'Voice: the voice service is not reachable.'
      : 'Voice: ' + lastState.state + (lastState.note ? ' (' + lastState.note + ')' : '') + '.'
        + (workMode ? ' Work mode: Core path, heavy model.' : '')
        + (faults.length ? ' Not ok: ' + faults.join(', ') + '.' : '')
        + (lastNote ? ' Last turn: ' + lastNote + '.' : '') + ' Click for connection status.';
    // Rick 2026-11-20: a memory-only problem is not a voice fault. MEMORY when the memory flag is the only one down.
    const voiceFaults = faults.filter(f => !/^memory /.test(f));
    const label = text + (state !== 'down' ? '' : (!reachable || voiceFaults.length || noMic) ? ' · FAULT' : ' · MEMORY');
    if (voiceChip.textContent !== label) voiceChip.textContent = label;
    if (voiceChip.title !== title) { voiceChip.title = title; voiceChip.setAttribute('aria-label', title); }
    // The GUI's own lit states for its two buttons (style.css: .mic-btn.recording, .gpt-voice-btn.active).
    const talking = lastState.mode === 'ptt' && lastState.state === 'listening';
    for (const b of document.querySelectorAll(MIC)) { b.classList.toggle('recording', talking); b.setAttribute('aria-pressed', String(talking)); }
    for (const b of document.querySelectorAll(VOICE)) { b.classList.toggle('active', lastState.mode === 'voice'); b.setAttribute('aria-pressed', String(lastState.mode === 'voice')); }
  }
  // The Watch chip is an indicator as well as a switch (Rick 2026-11-15: it looked dead). Green when the phone has
  // checked in with the gate since the voice service started; plain when it has not been heard from. The words say
  // where a watch request acts: Phone (default) or GUI (this screen).
  let watchSelected = false, phone = null;
  function paintWatch(selected) {
    if (typeof selected === 'boolean') watchSelected = selected;
    // 2026-11-15 11:31: the chip looked offline whenever the watch had not just been used. It now shows the
    // phone itself: lit when the phone answers on Tailscale (checked by the voice service every 20 seconds).
    const ago = phone && phone.device ? (phone.seen_ago_s < 90 ? 'just now' : phone.seen_ago_s < 5400 ? Math.round(phone.seen_ago_s / 60) + ' min ago'
      : Math.round(phone.seen_ago_s / 3600) + ' h ago') : '';
    const link = (phone && phone.reachable ? 'Phone online. ' : phone && phone.reachable === false ? 'Phone OFFLINE. ' : 'Phone not checked. ')
      + (ago ? 'Last watch or phone request ' + ago + '. ' : '');
    setChip(watchChip, phone && phone.reachable ? 'ok' : phone && phone.reachable === false ? 'down' : '', watchSelected ? 'Watch · GUI' : 'Watch · Phone',
      link + (watchSelected ? 'Watch requests can open panes on this screen.' : 'Watch requests answer on the phone and touch no screen.')
        + ' Click for connection status and options.');
  }
  function onState(s) { lastState = s; if (s.mode !== 'ptt') latched = false; paintHead(); showDialogue(false); }
  function onStatus(status) {
    reachable = !!status;
    if (status) {
      lastStatus = status;
      workMode = status.work_mode === true;
      phone = status.watch && typeof status.watch.device === 'string' ? status.watch : null;
      paintWatch();
      faults = Object.keys(status.flags || {}).filter(name => {
        const s = status.flags[name].state; return s !== 'ok' && s !== 'off' && name !== 'core';
      }).map(name => name.replace(/_/g, ' ') + ' ' + status.flags[name].state);
    }
    if (!status) lastStatus = null;
    paintHead();
    for (const m of menus) m.refresh();
  }

  // ---- conversation: the GUI's existing Live Dialogue box -----------------------------------------------------
  // Display only: voice turns are not part of the chat session's saved history and the chat agent does not see them.
  const turns = [], seenTurns = new Set();
  let meterTurn = null;
  let dialogueKey = '';                 // the newest turn Rick has not dismissed; '' = nothing new to show
  let quietTurn = false;                // set when Rick has just had the voice panel closed by voice (see addTurn)
  const statusText = () => !reachable ? 'The voice service is not reachable.'
    : (workMode ? 'Work mode · ' : '') + ({idle: 'Ready', listening: 'Listening', hearing: 'Hearing you',
        thinking: 'Biggy is working', speaking: 'Biggy is speaking'}[lastState.state] || lastState.state)
      + (faults.length ? ' · not ok: ' + faults.join(', ') : '');
  function showDialogue(ownerOpened) {
    const box = window.__biggyLiveDialogue;
    if (!turns.length || !dialogueKey || !box || typeof box.showVoiceConversation !== 'function') return false;
    try {
      const up = box.showVoiceConversation({key: dialogueKey, status: statusText().slice(0, 240), turns: turns.slice(-12)},
        {ownerOpened: ownerOpened === true});
      if (up && meterTurn && biggy() && typeof window.__biggyRoundTrip?.voiceTurn === 'function') {
        window.__biggyRoundTrip?.voiceTurn?.(meterTurn, {owner: owner(), session_id: sid(), profile: profile()});
        meterTurn = null;
      }
      if (up) setTimeout(clearDocuments, 0);      // a document the voice module opened must not sit on this box
      return up;
    } catch (_) { return false; }
  }
  window.addEventListener('biggy:round-trip-ready', () => { if (meterTurn) showDialogue(false); });
  function addTurn(turn, old) {
    const key = String(turn.turn_id || '');
    if (key && seenTurns.has(key)) return false;
    if (key) seenTurns.add(key);
    const said = [...(turn.announcements || []), turn.reply || ''].filter(Boolean).join(' ');
    if (!turn.heard && !said) return false;
    turns.push({via: String(turn.source || 'voice').replace('_', ' ').slice(0, 24), heard: String(turn.heard || '').slice(0, 2000),
      reply: said.slice(0, 10000), core: turn.path === 'CORE', speaker: String(turn.speaker || '').slice(0, 24)});
    while (turns.length > 24) turns.shift();
    const t = turn.timings || {};
    lastNote = [t.total_s != null ? t.total_s + ' s' : '', turn.tool ? 'tool ' + turn.tool : '',
      turn.failed_link ? 'broken link: ' + turn.failed_link : '', turn.refused ? 'refused: ' + turn.refused : '',
      turn.speech && turn.speech.note || ''].filter(Boolean).join(', ');
    if (!old) {
      // Glass 2026-11-28 07:52: "Close dialogue" closed the panel and the reply to that request raised it again (a pedal
      // turn arrives through syncTurns, so the earlier guard in onTurn never saw it). The reply to a close is kept in
      // the history under the key Rick's close dismissed, so nothing raises the panel until the next request.
      if (quietTurn) { quietTurn = false; meterTurn = null; }
      else { dialogueKey = (key || String(Date.now())).slice(0, 64); meterTurn = turn; }
    }
    return true;
  }
  function onTurn(turn) { if (addTurn(turn, false)) { paintHead(); showDialogue(false); } }
  let synced = false;
  async function syncTurns() {          // the harness's recent turns: restores them after a reload (without popping the
    if (!biggy() || document.hidden) return;   // dialog), and brings in turns from the pedal, the watch or another screen
    try {
      const r = await fetch('/api/voicemodule/v1/turns?limit=20', {headers: {'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || ''}});
      if (!r.ok) return;
      let fresh = false;
      for (const turn of (await r.json()).turns || []) fresh = addTurn(turn, !synced) || fresh;
      if (synced && fresh) { paintHead(); showDialogue(false); }
      synced = true;
    } catch (_) {}
  }

  // ---- what is on screen ----------------------------------------------------------------------------------------
  // Names are the harness's module names. Each line only reports what the page can positively tell is open, using
  // the same panels and view objects the page executor checks. NOT reported: Audio and Phone (no "is it open" check
  // was found for them).
  const upNow = node => shown(node) && !node.hidden && !node.inert;
  const viewShown = (views, panel) => { try { return !!views && typeof views.shown === 'function' && views.shown(panel) === true; } catch (_) { return false; } };
  function getPanes() {
    const out = new Set();
    const panel = $('biggyPlannerWorkspace');
    const kind = panel && shown(panel) ? SURFACES[panel.dataset.surfaceKind] : '';
    if (kind) out.add(kind);
    for (const [id, name] of [['argusSentinelPanel', 'sentinel'], ['biggyArgusRagOverview', 'rag'],
      ['biggySmedleyResources', 'resources'], ['biggyPaperclipWorkspace', 'paperclip'], ['fleetNatsStatusPanel', 'nats'],
      ['biggyTemporalWorkspace', 'temporal'], ['biggyVisionSurface', 'vision']])    // the travel map is NOT reported:
      // its dock reads as shown on the home screen even when no map is up (seen in the real GUI 2026-11-15 05:53)
      if (upNow($(id))) out.add(name);
    for (const [p, name] of [['daily', 'planner'], ['brief', 'daily_brief'], ['reviews', 'project_review']])
      if (viewShown(window.BiggyPersonalViews, p)) out.add(name);
    for (const [p, name] of [['rules', 'email_filters'], ['subscriptions', 'subscriptions']])
      if (viewShown(window.BiggyMailListViews, p)) out.add(name);
    // Native OLYMPUS is separate from the travel-map dock: report its actual ready, rendered mount only.
    try {
      const native = window.biggyNativeInstrument?.inspect?.();
      const panel = $('biggyNativePanel');
      const rendered = node => { if (!upNow(node)) return false; const box = node.getBoundingClientRect(); return box.width > 0 && box.height > 0 && getComputedStyle(node).visibility !== 'hidden'; };
      if (biggy() && native?.ready === true && native.panel === panel && panel?.isConnected && rendered(panel)
        && native.frame?.isConnected && panel.contains(native.frame) && rendered(native.frame)) out.add('olympus');
    } catch (_) {}
    if (shown($('biggyPhantomDialog')) || shown($('argus-phone-screen'))) out.add('phone');
    if (shown($('biggySettingsSessionControls'))) out.add('settings');
    if (upNow($('biggyHephLive'))) out.add('hephaestus_live');   // 2026-12-02: the live HEPHAESTUS view
    try { const d = window.BiggyLab?.which?.(); if (d) out.add(d); } catch (_) {}   // 2026-12-06: Tools > LAB panes (jetson, pi5, rospider)
    try { const d = window.BiggyInstruments?.which?.(); if (d) out.add(d); } catch (_) {}   // 2026-12-07: Tools > INSTRUMENTS panes
    // Create 3D dialog with its VOICE button lit (Rick 2026-11-25): pedal, PTT and Biggy Voice go to that dialog.
    try { if (window.__biggyCreate3d?.armed() === true) out.add('create3d_dialog'); } catch (_) {}
    // Chief dialog pane with its PTT button lit (Rick 2026-11-26): pedal, PTT and Biggy Voice go to Chief (Duet).
    try { if (window.__biggyChiefVoice?.armed() === true) out.add('chief_dialog'); } catch (_) {}
    return [...out];
  }

  // ---- a route on the map ---------------------------------------------------------------------------------------
  // The harness worked the route out (Mapbox). The page's travel map draws it through its own entry point,
  // window.__biggyRenderMapViewModel. That function only accepts models from the emitters it lists; the harness is
  // named honestly here ("VoiceModule"), so the map refuses it until that name is added to its list at cutover
  // (one line in static/biggy-brand.js, renderMapViewModelOnce). Until then Biggy still speaks the route.
  async function drawRoute(command) {
    const p = command.payload || {}, o = p.origin || {}, d = p.destination || {};
    const render = window.__biggyRenderMapViewModel;
    if (typeof render !== 'function') return {ok: false, detail: 'the map is not loaded on this screen'};
    const num = v => Number.isFinite(Number(v)) ? Number(v) : null;
    if (!p.geometry || num(o.lat) === null || num(o.lon) === null || num(d.lat) === null || num(d.lon) === null)
      return {ok: false, detail: 'the route had no line to draw'};
    const model = {schema: 'argus.map_view_model.v1', emitted_by: 'VoiceModule', available: true,
      origin: {label: String(o.label || 'Start'), lat: num(o.lat), lon: num(o.lon)},
      destination: {label: String(d.label || 'Destination'), lat: num(d.lat), lon: num(d.lon)},
      route: {distance_m: num(p.distance_m), duration_min: num(p.duration_s) === null ? null : Math.round(num(p.duration_s) / 60),
        geometry: p.geometry},
      navigation: {}, source: String(p.source || '')};
    try {
      const done = await Promise.race([Promise.resolve(render(model)), after(3500, 'slow')]);
      if (done === false) return {ok: false, detail: 'the map did not accept the route'};
      return upNow($('biggyTravelMapDialog')) ? {ok: true, detail: ''} : {ok: false, detail: 'the map did not come up'};
    } catch (error) {
      return {ok: false, detail: String(error && error.message || error).slice(0, 160)};
    }
  }

  // The viewer centres a library PDF; the voice conversation sits at the left. When the two would overlap and there
  // is room, the document is moved right until it clears the conversation, using the viewer's own move control (the
  // arrow keys on its title bar, 20 px a step), so the viewer still owns its position and Rick can drag it after.
  // Rick 2026-11-15: the document opened on top of the conversation.
  // Where a pane starts: just under the top rail. Published as a CSS variable for the GUI's stylesheet to use
  // (the voice dialogue's own rule in biggy-live-dialog.css reads it); this file still sets no styles on elements.
  function paneTop() {
    const rail = $('biggyTopRailGroup') || $('biggyCockpitStrip');
    return rail ? Math.round(rail.getBoundingClientRect().bottom + 12) : 69;
  }
  function publishPaneTop() {
    const value = paneTop() + 'px', root = document.documentElement;
    if (root.style.getPropertyValue('--biggy-voice-pane-top') !== value) root.style.setProperty('--biggy-voice-pane-top', value);
    // The left pane's width: the same as the right pane's (its last seen width).
    const wide = Math.round(dockWidth) + 'px';
    if (root.style.getPropertyValue('--biggy-voice-pane-width') !== wide) root.style.setProperty('--biggy-voice-pane-width', wide);
    // Rick 11:29: all three panes are the same height: the left and centre end where the right pane ends.
    const low = Math.round(dockBottom) + 'px';
    if (root.style.getPropertyValue('--biggy-voice-pane-bottom') !== low) root.style.setProperty('--biggy-voice-pane-bottom', low);
  }
  let dockWidth = 560, dockRight = 64, dockBottom = 60;   // the right dock's last seen size and its gap to the page bottom
  publishPaneTop(); setInterval(publishPaneTop, 2000); window.addEventListener('resize', publishPaneTop);
  setInterval(() => {                          // the right pane is measured even when no document is open
    const dock = $('biggyTravelMapDialog'), r = dock ? dock.getBoundingClientRect() : null;
    if (r && r.width > 40 && r.height > 200 && (Math.round(r.width) !== Math.round(dockWidth) || Math.round(innerHeight - r.bottom) !== Math.round(dockBottom))) {
      dockWidth = r.width; dockRight = innerWidth - r.right; dockBottom = Math.max(0, innerHeight - r.bottom); publishPaneTop();
    }
  }, 1500);
  const voiceDocs = [];
  setInterval(() => clearDocuments(), 1500);  // keeps the centre pane fitted as side panes open and close
  function clearDocuments() {
    for (let i = voiceDocs.length - 1; i >= 0; i--) {
      if (!voiceDocs[i].isConnected) voiceDocs.splice(i, 1); else clearOfDialogue(voiceDocs[i]);
    }
  }
  function clearOfDialogue(panel) {
    try {
      if (!panel || !panel.isConnected || panel.dataset.voicemoduleMoved) return;
      // Rick 2026-11-15 11:11: the centre pane sits in the centre of the page, tucked under the top rail. It is not
      // pushed sideways for the dialogue: the dialogue keeps to the left column (its width is set in the GUI's own
      // biggy-live-dialog.css) and the right column stays free for a right pane.
      const bar = panel.querySelector('.biggy-document-header'), grip = panel.querySelector('.biggy-document-resize');
      if (!bar) return;
      // Rick 2026-11-15 11:23 (screenshots): with the left dialogue and a right pane both open, the centre pane must
      // fit between them, over the brain. Its width is what the narrower side leaves, kept centred on the page.
      // The right column is the GUI's right dock (the Phone, Planner, Travel... pane): its real edge when it is
      // open, and the width it last had when it is closed, so the centre pane does not jump when it opens.
      const centre = innerWidth / 2, gap = 12;
      const dialogue = $('biggyLiveDialog'), dock = $('biggyTravelMapDialog');
      const dockRect = dock ? dock.getBoundingClientRect() : null;
      if (dockRect && dockRect.width > 40 && dockRect.height > 200) {
        dockWidth = dockRect.width; dockRight = innerWidth - dockRect.right; dockBottom = Math.max(0, innerHeight - dockRect.bottom); publishPaneTop();
      }
      const leftEdge = shown(dialogue) ? dialogue.getBoundingClientRect().right : 12 + Math.min(dockWidth, innerWidth * 0.3);
      const rightEdge = dockRect && dockRect.width > 40 ? dockRect.left : innerWidth - dockRight - dockWidth;
      // Rick 11:26: left and right panes are the same width; the centre pane uses what is left between them.
      const width = Math.max(320, Math.floor(rightEdge - leftEdge - 2 * gap));
      const leftAt = Math.round(leftEdge + gap);
      // Sized and moved with the viewer's own drag handling, so the viewer keeps track of where the window is.
      const drag = (handle, x0, y0, dx, dy) => {
        const at = (type, x, y) => handle.dispatchEvent(new PointerEvent(type, {pointerId: 941, button: 0,
          buttons: type === 'pointerup' ? 0 : 1, clientX: x, clientY: y, bubbles: true, cancelable: true}));
        try { at('pointerdown', x0, y0); } catch (_) {}
        try { at('pointermove', x0 + dx, y0 + dy); } catch (_) {}
        try { at('pointerup', x0 + dx, y0 + dy); } catch (_) {}
      };
      let p = panel.getBoundingClientRect();
      const dw = Math.round(width - p.width), dh = Math.round(innerHeight - dockBottom - paneTop() - p.height);
      if ((dw || dh) && grip) { drag(grip, Math.round(p.right - 4), Math.round(p.bottom - 4), dw, dh); p = panel.getBoundingClientRect(); }
      const dx = Math.round(leftAt - p.left), dy = Math.round(paneTop() - p.top);
      if (dx || dy) drag(bar, Math.round(p.left + 24), Math.round(p.top + 10), dx, dy);
    } catch (_) { /* placement is a nicety; the document is already open */ }
  }

  // ---- a library document: the GUI's own document viewer (window.BiggyDocumentViewer), nothing new ------------
  async function showDocument(command) {
    const p = command.payload || {}, rel = String(p.source || '').trim();
    if (!rel || rel.startsWith('/') || rel.startsWith('~') || /[\\\x00]/.test(rel) || rel.split('/').some(s => !s || s === '.' || s === '..'))
      return {ok: false, detail: 'the library gave no usable file path'};
    const lower = rel.toLowerCase(), encoded = rel.split('/').map(encodeURIComponent).join('/');
    // Same addresses the GUI's library filter uses (biggy-brand.js ragLibraryViewerUrl).
    let url = /\.(pdf|docx?|xlsx?|pptx?)$/.test(lower) ? '/api/biggy/rag/preview/' + encoded
      : '/api/biggy/rag-file?path=' + encodeURIComponent(rel);
    const page = Number(p.page);
    // The viewer shows a PDF in place only when the address names a page (2026-11-15: an answer with no page number
    // opened an empty box with a link instead of the document). No page known means page 1.
    if (lower.endsWith('.pdf')) url += '#page=' + (Number.isSafeInteger(page) && page > 0 ? page : 1);
    // One voice-opened document at a time: the one before is closed, unless Rick has moved it (then it is his).
    for (let i = voiceDocs.length - 1; i >= 0; i--) {
      const old = voiceDocs[i];
      if (!old.isConnected) { voiceDocs.splice(i, 1); continue; }
      if (old.dataset.voicemoduleMoved) continue;
      try { old.querySelector('.biggy-document-close')?.click(); } catch (_) {}
      voiceDocs.splice(i, 1);
    }
    try {
      await Promise.race([Promise.resolve(window.__biggyDocumentViewerReady), after(3000, null)]);
      if (!window.BiggyDocumentViewer || typeof window.BiggyDocumentViewer.open !== 'function')
        return {ok: false, detail: 'the document viewer is not loaded on this screen'};
      const before = new Set(document.querySelectorAll('.biggy-document-window'));
      const opened = window.BiggyDocumentViewer.open(url, rel.split('/').pop());
      if (opened !== false) {
        const panel = [...document.querySelectorAll('.biggy-document-window')].find(p => !before.has(p));
        if (panel) {
          // The conversation box often appears a moment AFTER the document (it shows when the turn finishes), so
          // the document is checked again as the box comes up (2026-11-15: it stayed on top of the box).
          voiceDocs.push(panel);
          const mine = event => { if (event.isTrusted) panel.dataset.voicemoduleMoved = '1'; };
          panel.querySelector('.biggy-document-header')?.addEventListener('pointerdown', mine);   // Rick moved it: leave it
          panel.querySelector('.biggy-document-resize')?.addEventListener('pointerdown', mine);   // or sized it
          clearOfDialogue(panel);
          for (const ms of [400, 1200, 2500, 5000]) setTimeout(() => clearOfDialogue(panel), ms);
        }
      }
      return opened === false ? {ok: false, detail: 'the document viewer would not open that file'} : {ok: true, detail: ''};
    } catch (error) {
      return {ok: false, detail: String(error && error.message || error).slice(0, 160)};
    }
  }

  // ---- pane commands: the page's existing executor, external safety, local confirm --------------------------
  let executor = null, active = null;
  // Rick 2026-11-19 08:43: "when he closes the Brief, he leaves the Workspace open". The Daily Brief, the Daily
  // Planner and the Planner reviews live inside the Workspace. When Biggy's own open brought the Workspace up for
  // one of them, closing that view takes the Workspace down too. A Workspace Rick already had open is left alone.
  // Workspace lifetime is owned by the personal-view adapter's exact panel/frame/document lease.

  // One finite Calendar request through the signed-in page's existing auth and CSRF boundary.
  const calendarCommands = new Set();
  let calendarBusy = false;
  async function runCalendar(command) {
    const p = command.payload || {}, owned = owner();
    const fail = message => ({ok: false, detail: message});
    if (calendarBusy || !biggy() || document.hidden || !sid() || p.owner?.session_id !== sid())
      return fail('The originating signed-in Biggy session is unavailable.');
    if (p.schema !== 'biggy.calendar.gui-request.v1' || !/^[a-f0-9]{32}$/.test(p.request_id || '') ||
        !/^[a-f0-9]{12}$/.test(p.turn_id || '') || !/^[a-f0-9]{32}$/.test(command.id || '') ||
        !p.owner?.account || !['context', 'list', 'action'].includes(p.phase) ||
        !p.request || typeof p.request !== 'object' || Array.isArray(p.request) || calendarCommands.has(command.id))
      return fail('Unbound or repeated Calendar command.');
    let url, method = 'GET', body;
    const keys = Object.keys(p.request);
    if (p.phase === 'context' && keys.every(k => ['calendar_id', 'event_id'].includes(k))) {
      url = '/api/biggy/pa/calendar-context?' + new URLSearchParams(p.request);
    } else if (p.phase === 'list' && keys.length === 3 && keys.every(k => ['calendar_id', 'start', 'end'].includes(k))) {
      url = '/api/biggy/pa/calendar-list?' + new URLSearchParams(p.request);
    } else if (p.phase === 'action' && keys.length === 6 &&
               keys.every(k => ['action', 'schema', 'operation_id', 'expected', 'fields', 'mode'].includes(k)) &&
               ['create', 'update'].includes(p.request.action) && p.request.schema === 'biggy-calendar-write-v1' &&
               ['save', 'check'].includes(p.request.mode)) {
      url = '/api/biggy/pa/calendar-action'; method = 'POST'; body = JSON.stringify(p.request);
    } else return fail('Unsupported Calendar phase.');
    if (body && body.length > 32768) return fail('Calendar request is too large.');
    calendarCommands.add(command.id);
    while (calendarCommands.size > 256) calendarCommands.delete(calendarCommands.values().next().value);
    calendarBusy = true;
    const controller = new AbortController();
    const headers = {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || '',
      'X-Biggy-Calendar-Owner': p.owner.account, 'X-Biggy-Calendar-Session': p.owner.session_id,
      'X-Biggy-Calendar-Turn': p.turn_id, 'X-Biggy-Calendar-Client': vm.clientId,
      'X-Biggy-Calendar-Command': command.id, 'X-Biggy-Calendar-Request': p.request_id};
    const expires = Date.now() + 12000;
    const valid = () => biggy() && !document.hidden && owner() === owned && sid() === p.owner.session_id && Date.now() < expires;
    const timer = setInterval(() => {if (!valid()) controller.abort();}, 100);
    try {
      // Existing ACK endpoint only validates a still-current, uncancelled exact command here.
      // This preflight grants no calendar permission; the actual request independently requires owner auth/CSRF.
      const preflight = await fetch('/api/voicemodule/v1/gui/ack', {method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers, signal: controller.signal, body: JSON.stringify({client_id: vm.clientId, command_id: command.id, calendar_validate: p.request_id})});
      if (!preflight.ok || (await preflight.json()).ok !== true || !valid()) return fail('Calendar command expired or was stopped before dispatch.');
      const response = await fetch(url, {method, body, headers, credentials: 'same-origin', cache: 'no-store', signal: controller.signal});
      let result;
      if (response.status === 401 || response.status === 403) result = {ok: false, status: 'not_submitted', error: 'Sign in normally to Biggy before Calendar writes.'};
      else {
        const raw = await response.text();
        if (raw.length > 60000) return fail('Calendar response exceeded its bound; no retry.');
        result = JSON.parse(raw);
      }
      if (!valid() || !result || typeof result !== 'object' || Array.isArray(result)) return fail('Calendar outcome is unconfirmed; no retry.');
      return {ok: true, detail: JSON.stringify({schema: 'biggy.calendar.gui-receipt.v1', command_id: command.id,
        request_id: p.request_id, turn_id: p.turn_id, phase: p.phase, result})};
    } catch (_) {
      return fail('Calendar outcome is unconfirmed; no retry.');
    } finally {
      clearInterval(timer); calendarBusy = false;
    }
  }

  // One finite Planner request through the signed-in page's existing auth and CSRF boundary.
  const plannerCommands = new Set();
  let plannerBusy = false;
  async function runPlanner(command) {
    const p = command.payload || {}, owned = owner();
    const fail = message => ({ok: false, detail: message});
    if (plannerBusy || !biggy() || document.hidden || !sid() || p.owner?.session_id !== sid())
      return fail('The originating signed-in Biggy session is unavailable.');
    if (p.schema !== 'biggy.planner.gui-request.v1' || !/^[a-f0-9]{32}$/.test(p.request_id || '') ||
        !/^[a-f0-9]{12}$/.test(p.turn_id || '') || !/^[a-f0-9]{32}$/.test(command.id || '') ||
        !p.owner?.account || !['context', 'list', 'action'].includes(p.phase) ||
        !p.request || typeof p.request !== 'object' || Array.isArray(p.request) || plannerCommands.has(command.id))
      return fail('Unbound or repeated Planner command.');
    let url, method = 'GET', body;
    const keys = Object.keys(p.request);
    if (p.phase === 'context' && keys.length <= 1 && keys.every(k => ['task_id'].includes(k))) {
      url = '/api/biggy/pa/planner-context?' + new URLSearchParams(p.request);
    } else if (p.phase === 'list' && keys.length <= 1 && keys.every(k => ['query'].includes(k))) {
      url = '/api/biggy/pa/planner-list?' + new URLSearchParams(p.request);
    } else if (p.phase === 'action' && keys.length === 6 &&
               keys.every(k => ['action', 'schema', 'operation_id', 'expected', 'fields', 'mode'].includes(k)) &&
               ['create', 'update', 'complete', 'reopen'].includes(p.request.action) && p.request.schema === 'biggy-planner-write-v1' &&
               ['save', 'check'].includes(p.request.mode)) {
      url = '/api/biggy/pa/planner-action'; method = 'POST'; body = JSON.stringify(p.request);
    } else return fail('Unsupported Planner phase.');
    if (body && body.length > 32768) return fail('Planner request is too large.');
    plannerCommands.add(command.id);
    while (plannerCommands.size > 256) plannerCommands.delete(plannerCommands.values().next().value);
    plannerBusy = true;
    const controller = new AbortController();
    const headers = {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || '',
      'X-Biggy-Planner-Owner': p.owner.account, 'X-Biggy-Planner-Session': p.owner.session_id,
      'X-Biggy-Planner-Turn': p.turn_id, 'X-Biggy-Planner-Client': vm.clientId,
      'X-Biggy-Planner-Command': command.id, 'X-Biggy-Planner-Request': p.request_id};
    const expires = Date.now() + 12000;
    const valid = () => biggy() && !document.hidden && owner() === owned && sid() === p.owner.session_id && Date.now() < expires;
    const timer = setInterval(() => {if (!valid()) controller.abort();}, 100);
    try {
      // Existing ACK endpoint only validates a still-current, uncancelled exact command here.
      // This preflight grants no planner permission; the actual request independently requires owner auth/CSRF.
      const preflight = await fetch('/api/voicemodule/v1/gui/ack', {method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers, signal: controller.signal, body: JSON.stringify({client_id: vm.clientId, command_id: command.id, planner_validate: p.request_id})});
      if (!preflight.ok || (await preflight.json()).ok !== true || !valid()) return fail('Planner command expired or was stopped before dispatch.');
      const response = await fetch(url, {method, body, headers, credentials: 'same-origin', cache: 'no-store', signal: controller.signal});
      let result;
      if (response.status === 401 || response.status === 403) result = {ok: false, status: 'not_submitted', error: 'Sign in normally to Biggy before Planner writes.'};
      else {
        const raw = await response.text();
        if (raw.length > 60000) return fail('Planner response exceeded its bound; no retry.');
        result = JSON.parse(raw);
      }
      if (!valid() || !result || typeof result !== 'object' || Array.isArray(result)) return fail('Planner outcome is unconfirmed; no retry.');
      return {ok: true, detail: JSON.stringify({schema: 'biggy.planner.gui-receipt.v1', command_id: command.id,
        request_id: p.request_id, turn_id: p.turn_id, phase: p.phase, result})};
    } catch (_) {
      return fail('Planner outcome is unconfirmed; no retry.');
    } finally {
      clearInterval(timer); plannerBusy = false;
    }
  }

  async function runPane(command) {
    if (command.refused) return {ok: false, detail: command.refused};
    if (command.module === 'calendar' && command.action === 'calendar') return runCalendar(command);
    if (command.module === 'planner' && command.action === 'planner') return runPlanner(command);
    if (command.action === 'route') {
      if (!biggy() || document.hidden) return {ok: false, detail: 'the Biggy screen is not in front'};
      return drawRoute(command);
    }
    if (command.module === 'reolink' && command.action === 'private_camera') {
      if (!biggy() || document.hidden) return {ok:false,detail:'the Biggy screen is not in front'};
      const m=await import('/static/biggy-private-camera.js?v=7262a5951744f0f6');
      return m.runPrivateCamera(window,document,command.payload);
    }
    if (command.module === 'screen' && command.action === 'control') {
      // Rick 2026-11-28: views the screen has a button for but no command (Health, the Watch view, a Sentinel Network
      // tab, an open document, the voice panel). The harness names one fixed target; the page presses its own button.
      if (!biggy() || document.hidden) return {ok: false, detail: 'the Biggy screen is not in front'};
      let spec; try { spec = JSON.parse(String(command.query || '')); } catch (_) { return {ok: false, detail: 'the screen request was not readable'}; }
      const seen = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
      const docs = d => { const out = []; const walk = x => { if (!x) return; out.push(x); for (const f of x.querySelectorAll('iframe')) { try { walk(f.contentDocument); } catch (_) {} } }; walk(d); return out; };
      const within = sel => { const out = []; for (const h of [...document.querySelectorAll(sel)].filter(seen)) { out.push(h); for (const f of (h.tagName === 'IFRAME' ? [h] : h.querySelectorAll('iframe'))) { try { out.push(...docs(f.contentDocument)); } catch (_) {} } } return out; };
      const find = (roots, label) => { const want = label.toLowerCase(); for (const r of roots) for (const e of r.querySelectorAll('button,[role=tab],[role=button],a')) { if ((e.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase() === want && seen(e)) return e; } return null; };
      const until = async (fn, ms) => { const end = Date.now() + ms; for (;;) { const v = fn(); if (v) return v; if (Date.now() > end) return null; await new Promise(r => setTimeout(r, 120)); } };
      // review 99/100: is this delivered command's turn still standing? (Rick's Stop ends it.) Asked before hardware acts.
      const liveTurn = async () => { try { const r = await fetch('/api/voicemodule/v1/gui/ack', {method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || ''}, signal: AbortSignal.timeout(3000),
        body: JSON.stringify({client_id: vm.clientId, command_id: command.id, command_live: true})}); return r.ok && (await r.json()).live === true; } catch (_) { return false; } };
      const TABS = ['Overview', 'Dashboard', 'Entrance', 'Photo Rack', 'Main Office', 'Media Rack', 'Bedroom', 'Monitor Wall'];
      const t = String(spec.target || '');
      if (t === 'document_close') {
        const open = () => [...document.querySelectorAll('.biggy-document-window')].filter(seen);
        if (!open().length) return {ok: false, detail: 'no document is open'};
        for (const w of open()) { try { w.querySelector('.biggy-document-close')?.click(); } catch (_) {} }
        return (await until(() => !open().length, 2500)) ? {ok: true, detail: ''} : {ok: false, detail: 'the document did not close'};
      }
      if (t === 'luminous_quick') {
        // Rick 2026-11-28 (02:08 run: "Change the fixture rows to three" had no control). Luminous' own room-layout form:
        // the values Rick gave go into its own fields and its own Calculate button is pressed; the answer is what
        // Luminous then shows. Nothing else in the pane is touched.
        const pane = document.querySelector('#biggyPlannerWorkspace[data-surface-kind="photometrics-quick"]');
        if (!pane || !seen(pane)) return {ok: false, detail: 'Luminous is not open on the screen'};
        const form = [...pane.querySelectorAll('form.bp-form')].find(f => f.querySelector('input[name="rows"]'));
        if (!form) return {ok: false, detail: 'the Luminous room layout form is not on the screen'};
        const KEYS = ['length', 'width', 'mountingHeight', 'workplaneHeight', 'rows', 'count', 'lumens', 'beamAngle', 'gridSpacing', 'targetMin', 'targetMax'];
        const fields = spec.fields && typeof spec.fields === 'object' && !Array.isArray(spec.fields) ? spec.fields : {};
        const names = Object.keys(fields);
        if (!names.length || names.some(k => !KEYS.includes(k) || typeof fields[k] !== 'number' || !Number.isFinite(fields[k])))
          return {ok: false, detail: 'that is not a Luminous room layout value'};
        const status = pane.querySelector('.bp-status');
        const was = {}; for (const k of names) was[k] = form.querySelector('input[name="' + k + '"]').value;
        for (const k of names) { const input = form.querySelector('input[name="' + k + '"]'); input.value = String(fields[k]); input.dispatchEvent(new Event('input', {bubbles: true})); }
        const bad = names.find(k => !form.querySelector('input[name="' + k + '"]').checkValidity());
        if (bad) {
          const label = form.querySelector('input[name="' + bad + '"]').getAttribute('aria-label');
          for (const k of names) { const input = form.querySelector('input[name="' + k + '"]'); input.value = was[k]; input.dispatchEvent(new Event('input', {bubbles: true})); }
          return {ok: false, detail: 'Luminous will not take that value for ' + label};
        }
        if (status) status.textContent = '';
        if (typeof form.requestSubmit === 'function') form.requestSubmit(); else form.querySelector('button[type=submit]').click();
        const said = await until(() => (status && status.textContent.trim()) || '', 3000);
        if (!said || status.classList.contains('is-error')) {
          for (const k of names) { const input = form.querySelector('input[name="' + k + '"]'); input.value = was[k]; input.dispatchEvent(new Event('input', {bubbles: true})); }
          return {ok: false, detail: said ? 'Luminous says: ' + said.slice(0, 150) : 'Luminous did not answer'};
        }
        const shown = {}; for (const k of names) shown[k] = form.querySelector('input[name="' + k + '"]').value;
        const stats = (pane.querySelector('.bp-stats')?.innerText || '').replace(/\s+/g, ' ').trim();
        return {ok: true, detail: JSON.stringify({said: said.slice(0, 80), shown, stats: stats.slice(0, 400)})};
      }
      if (t === 'review_close') {
        // Rick 2026-11-28 09:05 ("Close MCC Elevation"): a pane open on the project page (MCC Elevation, Single Line,
        // Create 3D) is closed with its own close button. The pane his words name; or, when the caller says any, the one
        // pane that is open.
        const norm = s => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
        const open = () => [...document.querySelectorAll('.c3d')].filter(seen).map(el => ({el, name: norm(String(el.querySelector('.bp-crumb')?.textContent || '').split('/').pop())}));
        const subs = open();
        if (!subs.length) return {ok: false, detail: 'no pane is open on the project page'};
        const want = norm(spec.label).split(' ').filter(Boolean);
        const near = (a, b) => a === b || (Math.min(a.length, b.length) >= 4 && (a.startsWith(b) || b.startsWith(a)));
        let hit = want.length ? subs.filter(s => { const have = s.name.split(' '); return have.some(h => want.some(w => near(h, w))); }) : [];
        if (hit.length !== 1 && spec.any === true && subs.length === 1) hit = subs;
        if (hit.length !== 1) return {ok: false, detail: hit.length ? 'more than one open pane matches that' : 'no open pane on the project page has that name'};
        const button = hit[0].el.querySelector('[data-c3="close"]');
        if (!button) return {ok: false, detail: 'that pane has no close button'};
        button.click();
        return (await until(() => !hit[0].el.isConnected || !seen(hit[0].el), 3000)) ? {ok: true, detail: JSON.stringify({closed: hit[0].name})} : {ok: false, detail: 'the pane did not close'};
      }
      if (t === 'review_button') {
        // Rick 2026-11-28 08:57 ("Open MCC Elevation"): any button on the Project Review page by its own name. The one
        // button his words name is pressed: its own text first, then the row it sits in ("Context" + View). Remove and
        // Clear are left to his hand.
        const norm = s => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
        const want = norm(spec.label).split(' ').filter(Boolean);
        if (!want.length) return {ok: false, detail: 'no button was named'};
        const WHERE = '.bp-proj button, .bp-sections button, .c3d button, [class*="bp-gen"] button, .bp-proj a[href], .bp-sections a[href]';
        const pool = () => { const modal = [...document.querySelectorAll('.bp-modal')].find(seen); return modal ? [...modal.querySelectorAll('button,a[href]')] : [...document.querySelectorAll(WHERE)]; };
        if (!pool().some(seen)) return {ok: false, detail: 'no project page is on the screen in Project Review'};
        const has = (set, w) => set.some(s => s === w || (Math.min(s.length, w.length) >= 4 && (s.startsWith(w) || w.startsWith(s))));
        const seenOnce = new Set(), found = [];
        const scan = () => {
          found.length = 0; seenOnce.clear();
          for (const b of pool()) {
            if (seenOnce.has(b) || !seen(b) || b.disabled || b.hasAttribute('data-ref-del') || b.hasAttribute('data-tpl-clear')) continue;
            seenOnce.add(b);
            const own = norm((b.textContent || '') + ' ' + (b.getAttribute('aria-label') || '')).split(' ').filter(Boolean);
            const rowEl = b.closest('.bp-row2, .bp-item');
            const lab = rowEl ? (rowEl.querySelector('b') || rowEl.querySelector('span')) : null;
            const rowText = norm(lab ? [...lab.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ') : '');
            const row = rowText.split(' ').filter(Boolean);
            if (!want.every(w => has(own, w) || has(row, w))) continue;
            const inOwn = want.filter(w => has(own, w)).length;
            found.push({b, score: 2 * inOwn + (want.length - inOwn) - 0.01 * own.filter(w => !has(want, w)).length, own: own.join(' '), row: rowText});
          }
          return found.length ? found : null;
        };
        if (!(await until(scan, 6000))) return {ok: false, detail: 'no button by that name is on the project page'};
        found.sort((x, y) => y.score - x.score);
        let top = found.filter(f => Math.abs(f.score - found[0].score) < 0.005);
        if (top.length > 1) { for (const first of ['view', 'edit', 'set', 'change', 'open']) { const pick = top.filter(f => f.own === first); if (pick.length === 1) { top = pick; break; } } }
        if (top.length !== 1) return {ok: false, detail: 'more than one button matches that: ' + top.slice(0, 4).map(f => (f.row ? f.row + ' ' : '') + f.own).join(', ')};
        const text = (top[0].b.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 60);
        top[0].b.click();
        return {ok: true, detail: JSON.stringify({pressed: text, row: top[0].row.slice(0, 60)})};
      }
      if (t === 'create3d_open' || t === 'create3d_close') {
        // Rick 2026-11-28 08:48: "Open Create 3D" had no command. Create 3D opens from the CREATE 3D button on a
        // project's page in Project Review and closes with its own close button; the page presses those.
        const up = () => { const h = document.querySelector('.c3d .c3d-head'); return h && seen(h) ? h : null; };
        if (t === 'create3d_close') {
          const h = up();
          if (!h) return {ok: false, detail: 'Create 3D is not open'};
          h.querySelector('[data-c3="close"]')?.click();
          return (await until(() => !up(), 3000)) ? {ok: true, detail: ''} : {ok: false, detail: 'Create 3D did not close'};
        }
        let h = up();
        if (!h) {
          const button = await until(() => [...document.querySelectorAll('button[data-act="create-3d"]')].find(b => seen(b) && !b.disabled) || null, 8000);
          if (!button) return {ok: false, detail: 'no project with a CREATE 3D button is on the screen'};
          button.click();
          h = await until(up, 12000);
          if (!h) return {ok: false, detail: 'Create 3D did not open'};
        }
        return {ok: true, detail: JSON.stringify({crumb: (h.querySelector('.bp-crumb')?.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 160)})};
      }
      if (t === 'heph_live_open' || t === 'heph_live_close') {
        // 2026-12-02: the live HEPHAESTUS view beside the dialogue pane (view only). The screen is asked by event; the
        // pane that owns the view answers by showing or hiding it.
        const want = t === 'heph_live_open';
        window.dispatchEvent(new CustomEvent('biggy:heph-live', {detail: {open: want}}));
        const ok = await until(() => { const n = document.getElementById('biggyHephLive'); return want ? !!n && seen(n) : !n || !seen(n); }, 2500);
        return ok ? {ok: true, detail: ''} : {ok: false, detail: 'the HEPHAESTUS screen did not ' + (want ? 'open' : 'close')};
      }
      if (t === 'microscope_pane') {
        // Rick 2026-12-16: the microscope is on TESLA, viewed in SharpCap. Open is the INSTRUMENTS > MICROSCOPE button's own
        // opener (SharpCap on the USB camera, TESLA's desktop in the pane); close closes the pane, SharpCap keeps running.
        const m = window.BiggyMicroscope;
        if (!m) return {ok: false, detail: 'the microscope button is not on this page'};
        if (spec.open === false) {
          if (m.showing()) m.close();
          return (await until(() => !m.showing(), 2500)) ? {ok: true, detail: 'closed'} : {ok: false, detail: 'the pane did not close'};
        }
        if (!(await liveTurn())) return {ok: false, detail: 'the turn was stopped; nothing was opened'};   // review 101
        const r = await m.open();
        if (r && r.ok === false) return {ok: false, detail: String(r.detail || 'Tesla did not start SharpCap').slice(0, 120)};
        return (await until(() => m.showing(), 8000)) ? {ok: true, detail: 'open'} : {ok: false, detail: 'the pane did not open'};
      }
      if (t === 'instrument_pane') {
        // 2026-12-07 (Rick 13:55: tighten Biggy's Lab Instruments training): Tools > INSTRUMENTS panes (oscilloscope, signal
        // generator, bench controller). The page opens the pane with the button's own opener and works the instrument
        // through the hook the pane publishes: SCPI for the scope and the generator, the bench controller's own calls.
        const ins = window.BiggyInstruments, dev = String(spec.instrument || '');
        if (!ins || !ins.devices.includes(dev)) return {ok: false, detail: 'the instrument panes are not on this page'};
        const report = (extra) => { const w = ins.which(); return JSON.stringify(Object.assign({instrument: w, state: w ? (ins.hook(w)?.state?.() || null) : null}, extra || {})); };
        if (spec.read === true) return {ok: true, detail: report()};
        if (spec.open === false) {
          if (ins.which() !== dev) return {ok: true, detail: report()};
          ins.close();
          return (await until(() => ins.which() !== dev, 2500)) ? {ok: true, detail: report()} : {ok: false, detail: 'the pane did not close'};
        }
        let fresh = false;
        if (ins.which() !== dev) {
          try { await ins.open(dev); } catch (e) { return {ok: false, detail: String(e && e.message || 'the pane did not open').slice(0, 120)}; }
          if (!(await until(() => ins.which() === dev, 8000))) return {ok: false, detail: 'the pane did not open'};
          fresh = true;
        }
        const pane = document.getElementById('biggyFleetDesktop');
        if (!pane || !seen(pane)) return {ok: false, detail: 'the pane is not showing'};
        // 2026-12-15: a pane that has only just opened is still finding its instrument (live or simulated); wait for it.
        let settled = false;
        try { await Promise.race([Promise.resolve(ins.hook(dev)?.ready?.()).then(() => { settled = true; }), new Promise((done) => setTimeout(done, 8000))]); } catch (_) { settled = true; }
        if (!settled) return {ok: false, detail: 'the instrument is still connecting; nothing was sent'};   // never the simulator by default (review 79)
        if (fresh && dev !== 'power_supply' && ins.hook(dev)?.state?.()?.live) await new Promise((done) => setTimeout(done, 2200));   // its first read-back
        const replies = [];
        // review 99: a batch already on the page stops at the next step once Rick stops its turn (asked before every send)
        const live = liveTurn;
        for (const op of Array.isArray(spec.ops) ? spec.ops : []) {
          const hook = ins.hook(dev), fn = String(op && op.fn || '');
          if (op.wait) await new Promise((done) => setTimeout(done, Math.min(1500, Number(op.wait) || 0)));
          if (fn !== 'scpi_none' && !(await live())) return {ok: false, detail: report({replies, stopped: true})};
          if (fn === 'scpi_none') continue;                         // a wait and nothing else
          if (!hook || !['scpi', 'press', 'limit', 'load', 'clear', 'help'].includes(fn) || typeof hook[fn] !== 'function') return {ok: false, detail: 'that control is not on this instrument'};
          window.__biggyBatchLive = live;                          // review 100: each line of a ";" entry asks too
          let r; try { r = await hook[fn](...(Array.isArray(op.args) ? op.args : [])); } finally { window.__biggyBatchLive = null; }
          const err = String(hook.state?.().error || '');
          replies.push({reply: r == null || typeof r === 'object' ? '' : String(r), error: err});
          if (err) break;                                           // a refused line stops the rest (review 79)
        }
        return {ok: true, detail: report({replies})};
      }
      if (t === 'purple_rain_pane') {
        // 2026-12-17 (Rick 12:06: train Biggy on Purple Rain): read and propose only. Opens with the Tools button's own
        // opener; an ask goes to the same /assist route as the workspace's ASK BIGGY (evidence-checked drafts only).
        const pr = () => window.PurpleRain;
        const st = () => { try { return pr()?.state?.() || null; } catch (_) { return null; } };
        const out = (extra) => ({ok: true, detail: JSON.stringify(Object.assign({state: st()}, extra || {})).slice(0, 1950)});
        if (spec.op === 'open' || ((spec.op === 'ask' || spec.op === 'search') && !pr()?.isOpen?.())) {
          if (!pr()?.isOpen?.()) {
            if (!pr()) {
              // the module the Tools button loads (pr-entry names it), so there is one Purple Rain, one store
              try {
                const src = await (await fetch('/static/purple-rain/pr-entry.js', {cache: 'no-store'})).text();
                const main = (src.match(/const MAIN = '([^']+)'/) || [])[1];
                if (main && main.startsWith('/static/purple-rain/')) await import(main);
              } catch (_) {}
            }
            if (!pr()) return {ok: false, detail: 'Purple Rain is not loaded on this page'};
            window.dispatchEvent(new CustomEvent('purple-rain:open', {detail: {}}));
            if (!(await until(() => pr()?.isOpen?.(), 10000))) return {ok: false, detail: 'Purple Rain did not open'};
          }
          if (spec.op === 'open') return out();
        }
        if (spec.op === 'status') return out();
        const s = st();
        if (!s || !s.rev) return out();
        const q = String(spec.q || '').slice(0, 200);
        try {
          if (spec.op === 'search') {
            const r = await fetch('/api/purple-rain/search?q=' + encodeURIComponent(q) + '&rev=' + encodeURIComponent(s.rev), {credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(15000)});
            const v = await r.json().catch(() => ({}));
            if (!r.ok) return out({error: v.error || ('HTTP ' + r.status)});
            return out({hits: (v.hits || []).slice(0, 30).map(h => ({page: h.page}))});
          }
          if (spec.op === 'ask') {
            const r = await fetch('/api/purple-rain/assist', {method: 'POST', credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(40000),
              headers: {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || ''},
              body: JSON.stringify({rev: s.rev, page: s.page || 0, question: q, model: 'local'})});
            const v = await r.json().catch(() => ({}));
            if (!r.ok) return out({error: v.detail || v.error || ('HTTP ' + r.status)});
            return out({assist: {answer: String(v.answer || '').slice(0, 1200), proposals: (v.proposals || []).map(p => p.kind)}});
          }
        } catch (e) { return out({error: String(e && e.message || 'the request failed').slice(0, 120)}); }
        return {ok: false, detail: 'that is not a Purple Rain request'};
      }
      if (t === 'vulcan_pane') {
        // 2026-12-15 (Rick 05:29: train Biggy on VULCAN): the VULCAN page under Tools > LAB. Opened with the LAB button's
        // own opener; actions go through the page's own request (window.BiggyVulcan.act), so the server's gates decide.
        const lab = window.BiggyLab;
        if (!lab || !lab.devices.includes('vulcan')) return {ok: false, detail: 'the VULCAN page is not on this page'};
        const report = (extra) => {
          const base = Object.assign({open: lab.which() === 'vulcan', state: window.BiggyVulcan?.state?.() || null}, extra || {});
          if (spec.want !== 'files') return JSON.stringify(base);
          // review 101: the file names get only the room left under 1,950 characters, measured as sent
          let room = Math.max(0, 1950 - JSON.stringify(base).length - 40), out = '';
          for (let i = 0; i < 8; i++) { out = JSON.stringify(Object.assign({}, base, {files: window.BiggyVulcan?.files?.(room) || null})); if (out.length <= 1950 || room <= 0) break; room = Math.floor(room * 0.75); }
          return out;
        };
        if (spec.read === true) return {ok: true, detail: report()};
        if (spec.open === false) {
          if (lab.which() !== 'vulcan') return {ok: true, detail: report()};
          lab.close();
          return (await until(() => lab.which() !== 'vulcan', 2500)) ? {ok: true, detail: report()} : {ok: false, detail: 'the VULCAN page did not close'};
        }
        if (lab.which() !== 'vulcan') {
          try { await lab.open('vulcan'); } catch (e) { return {ok: false, detail: String(e && e.message || 'the VULCAN page did not open').slice(0, 120)}; }
          if (!(await until(() => lab.which() === 'vulcan' && !!window.BiggyVulcan, 10000))) return {ok: false, detail: 'the VULCAN page did not open'};
        }
        // Lockout needs nothing from the printer (it works with the K8 offline); everything else waits for the page's
        // first reads, at most 10 s (review 79).
        // review 84: heaters off (Cool down, or one heater to 0) never waits on the first reads either
        const cut = spec.act && ((spec.act.op === 'temps' && spec.act.tool === 0 && spec.act.bed === 0) || (spec.act.op === 'temp' && spec.act.value === 0));
        if (!(spec.act && (spec.act.op === 'lockout' || cut))) { try { await window.BiggyVulcan.ready(); } catch (_) {} }
        if (spec.act && typeof spec.act === 'object') {
          const v = window.BiggyVulcan;
          if (!v?.act) return {ok: false, detail: 'the VULCAN page is not ready'};
          if (!cut && spec.act.op !== 'lockout' && !(await liveTurn())) return {ok: false, detail: report({stopped: true})};   // review 100: a cutoff or a Lockout always goes
          return {ok: true, detail: report({result: await v.act(spec.act)})};
        }
        return {ok: true, detail: report()};
      }
      if (t === 'lab_pane') {
        // 2026-12-06 (Rick: train Biggy on the Lab Equipment): Tools > LAB panes (Jetson, Pi 5, ROSpider) and the ROSpider
        // pane's own views. The page uses the LAB buttons' own openers (window.BiggyLab) and answers with what is showing.
        // 2026-12-07 (Rick 11:15: robot control on his voice or typed command): spec.command sends one command through
        // the open ROSpider pane as Biggy; the robot's supervisor accepts it only in SUPERVISED, set by Rick in the pane.
        const lab = window.BiggyLab, dev = String(spec.device || '');
        if (!lab || !lab.devices.includes(dev)) return {ok: false, detail: 'the Lab panes are not on this page'};
        const report = () => JSON.stringify({device: lab.which(), rospider: window.BiggyRospider?.state?.() || null});
        if (spec.read === true) return {ok: true, detail: report()};
        if (dev === 'rospider' && spec.command) {
          const r = window.BiggyRospider;
          if (!r || lab.which() !== 'rospider') return {ok: true, detail: JSON.stringify({device: lab.which(), closed: true})};
          const res = await r.command(String(spec.command), Array.isArray(spec.args) ? spec.args : [], String(spec.text || ''));
          return {ok: true, detail: JSON.stringify({device: 'rospider', command: res, robot: r.robot()})};
        }
        if (spec.open === false) {
          if (lab.which() !== dev) return {ok: true, detail: report()};
          lab.close();
          return (await until(() => lab.which() !== dev, 2500)) ? {ok: true, detail: report()} : {ok: false, detail: 'the ' + dev + ' pane did not close'};
        }
        if (lab.which() !== dev) {
          try { await lab.open(dev); } catch (e) { return {ok: false, detail: String(e && e.message || 'the pane did not open').slice(0, 120)}; }
          if (!(await until(() => lab.which() === dev && (dev !== 'rospider' || !!window.BiggyRospider), 8000))) return {ok: false, detail: 'the ' + dev + ' pane did not open'};
        }
        const pane = document.getElementById('biggyFleetDesktop');
        if (!pane || !seen(pane)) return {ok: false, detail: 'the ' + dev + ' pane is not showing'};
        if (dev === 'rospider' && spec.view) {
          const r = window.BiggyRospider;
          if (!r.views.includes(String(spec.view))) return {ok: false, detail: 'that is not one of the Talos views'};
          // A pane that has only just opened is still loading its model; the exploded view cannot be set until it has.
          if (!(await until(() => { r.view(String(spec.view)); return r.state()?.view === spec.view; }, 10000))) return {ok: false, detail: 'the ' + spec.view + ' view did not show'};
          if (spec.view === 'simulations' && spec.simulation) { r.simSelect(String(spec.simulation)); await until(() => r.state()?.sim?.selected === spec.simulation, 3000); }
        }
        return {ok: true, detail: report()};
      }
      const plan = t === 'health' ? ['#biggyPlannerWorkspace', 'Health'] : t === 'watch' ? ['#biggyPhantomDialog', 'Watch']
        : t === 'dialogue_close' ? ['#biggyLiveDialog,#biggyDialoguePane', 'Close']
        : t === 'network_tab' && TABS.includes(spec.tab) ? ['#argusSentinelPanel', spec.tab]
        // Rick 2026-11-28 (02:09 run: "Open Visual" refused while Luminous was open). The screen counts an open Luminous
        // as work in hand and refuses any other opener; Luminous' own button hands its layout to Visual IES.
        : t === 'luminous_visual' ? ['#biggyPlannerWorkspace[data-surface-kind="photometrics-quick"]', 'Open in Visual IES'] : null;
      if (!plan) return {ok: false, detail: 'that is not a view this screen can press'};
      if (t === 'network_tab') {
        // Glass 2026-11-28 08:00: on the Tailscale address the Network view is on its own origin (port 5280) and this page
        // cannot press its tabs. There the page names the area to the Network view, which switches and answers with the
        // tab it then shows. On 127.0.0.1 the view is same-origin and its own tab is pressed below as before.
        const NET = 'https://smedley.tail061f03.ts.net:5280';
        const ZONES = {'Overview': 'site', 'Dashboard': 'dashboard', 'Entrance': 'photo-entrance', 'Photo Rack': 'photo-rack', 'Main Office': 'main-office', 'Media Rack': 'media-rack', 'Bedroom': 'bedroom', 'Monitor Wall': 'monitor-wall'};
        const frame = () => { for (const r of within(plan[0])) { if (r.nodeType !== 9) continue; const f = r.querySelector('iframe[data-local-fleet-frame]'); if (f) return f; } return null; };
        // One budget for the frame and its answer: the first open after a reload has taken over 9 s to draw.
        const stop = Date.now() + 18000;
        const f = await until(frame, 9500);
        let origin = '';
        if (f) { try { origin = new URL(f.getAttribute('src'), f.ownerDocument.location.href).origin; } catch (_) {} }
        if (f && origin === NET && origin !== location.origin) {
          const zone = ZONES[spec.tab];
          const shown = await new Promise(resolve => {
            let timer = 0;
            const end = v => { clearInterval(timer); window.removeEventListener('message', got); resolve(v); };
            const got = e => { if (e.source !== f.contentWindow || e.origin !== NET || !e.data || e.data.type !== 'argus-sentinel:network-zone-shown' || e.data.zone !== zone) return; end(String(e.data.active || '')); };
            const send = () => { if (Date.now() > stop) return end(null); try { f.contentWindow.postMessage({type: 'argus-sentinel:show-network-zone', zone}, NET); } catch (_) {} };
            window.addEventListener('message', got);
            timer = setInterval(send, 400); send();
          });
          if (shown === null) return {ok: false, detail: 'the Network view did not answer'};
          return shown.toLowerCase().startsWith(spec.tab.toLowerCase()) ? {ok: true, detail: ''} : {ok: false, detail: 'the Network view shows ' + (shown || 'another tab')};
        }
      }
      const button = await until(() => find(within(plan[0]), plan[1]), 9500);   // 2026-11-28: the Network view took longer than 6 s to draw its tabs on the first open after a reload
      if (!button) return {ok: false, detail: 'the ' + plan[1] + ' button is not on the screen'};
      button.click();
      if (t === 'luminous_visual')
        return (await until(() => document.querySelector('#biggyPlannerWorkspace[data-surface-kind="photometrics-studio"]'), 4000))
          ? {ok: true, detail: ''} : {ok: false, detail: 'Visual IES did not come up'};
      if (t === 'dialogue_close') {
        // Glass 2026-11-28 07:10: Biggy said the voice panel was closed and it was still up, because the reply to that
        // very request put the panel back. The reply to a close is kept in the history without raising the panel.
        quietTurn = true;
        const gone = await until(() => !within(plan[0]).some(r => r.nodeType === 1 && seen(r)), 2500);
        if (!gone) { quietTurn = false; return {ok: false, detail: 'the voice panel did not close'}; }
      }
      return {ok: true, detail: ''};
    }
    if (command.module === 'olympus' && command.action === 'control') {
      // Rick 2026-11-27: OLYMPUS's own controls by voice; OLYMPUS opens first when it is closed.
      if (!biggy() || document.hidden) return {ok: false, detail: 'the Biggy screen is not in front'};
      const run = window.__biggyOlympusControl;
      if (typeof run !== 'function') return {ok: false, detail: 'OLYMPUS is not available on this screen'};
      let spec; try { spec = JSON.parse(String(command.query || '')); } catch (_) { return {ok: false, detail: 'the OLYMPUS control was not readable'}; }
      return run(spec, 45000);
    }
    if (command.action === 'camera') {
      // Rick 2026-11-23: one camera on OLYMPUS by his own words; OLYMPUS opens first when it is closed.
      if (!biggy() || document.hidden) return {ok: false, detail: 'the Biggy screen is not in front'};
      const run = window.__biggyOlympusCamera;
      if (typeof run !== 'function') return {ok: false, detail: 'OLYMPUS is not available on this screen'};
      return run(String(command.query || ''), 45000);
    }
    if (command.module === 'travel' && command.action === 'document') {
      // Rick 2026-11-27: his trip/briefing routine from a voice turn. The routine runs whole on the server against
      // this screen's own session. This screen first gives its session, then presents ARGUS's reply FROM that session
      // with the GUI's own travel display (route, lodging, meals, entertainment, fuel cards, calendar evidence).
      const show = window.__biggyHandoffTravelVisualsFromMessages, m = command.payload || {};
      const load = typeof window.loadSession === 'function' ? window.loadSession : (typeof loadSession === 'function' ? loadSession : null);
      if (!biggy() || document.hidden || typeof show !== 'function' || !load) return {ok: false, detail: 'the travel display is not on this screen'};
      if (m.session === true) {
        let sid = '';
        const valid = (v) => /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(v);
        try { sid = String((typeof S !== 'undefined' && S && S.session && S.session.session_id) || document.body.dataset.sessionId || ''); } catch (_) {}
        if (!valid(sid)) {
          // A screen with no conversation open yet gets one the way the GUI itself opens its first (same call).
          try {
            const r = await fetch('/api/session/new', {method: 'POST', headers: {'Content-Type': 'application/json'}, cache: 'no-store',
              body: JSON.stringify({profile: 'biggy', worktree: false})});
            const made = r.ok ? await r.json() : null;
            sid = String(made?.session_id || made?.session?.session_id || '');
            if (valid(sid)) await load(sid, {force: true, externalRefreshReason: 'gui-session-mint'});
          } catch (_) { sid = ''; }
        }
        return valid(sid) ? {ok: true, detail: sid} : {ok: false, detail: 'this screen has no session open'};
      }
      const sid = String(m.present?.session_id || ''), corr = String(m.present?.correlation_id || '');
      if (!sid || !corr) return {ok: false, detail: 'the travel display was not told what to present'};
      try {
        await load(sid, {force: true, externalRefreshReason: 'voicemodule-argus-routine'});
        const shown = await show(null, corr, {liveCompletion: true});
        return {ok: shown !== false, detail: shown === false ? 'not shown' : 'shown'};
      } catch (error) { return {ok: false, detail: String(error?.message || error).slice(0, 160)}; }
    }
    if (command.module === 'ani' && command.action === 'control') {
      // Rick 2026-11-27: ANI (the Animator) by voice: ANI's own controls, answered from what ANI then shows.
      let spec; try { spec = JSON.parse(String(command.query || '{}')); } catch (_) { return {ok: false, detail: 'the ANI request was not readable'}; }
      const pets = window.BiggyPets;
      if (document.hidden || typeof pets?.control !== 'function') return {ok: false, detail: 'ANI is not on this screen'};
      const result = await pets.control(String(spec.name || ''), spec.args || {});
      return {ok: result?.ok === true, detail: JSON.stringify(result || {})};
    }
    if (command.module === 'chief' && (command.action === 'open' || command.action === 'close')) {
      // Rick 2026-11-27: Biggy opens Chief (the YOU/CHIEF pane, with its PTT lit so Rick talks straight to Chief) or
      // closes it, with the pane's own controls. Answered only from what the pane then shows.
      const voice = window.__biggyChiefVoice, state = () => window.biggyChiefDuetState?.() || {};
      const ptt = () => document.getElementById('chief-live-dialog-ptt');
      const wait = async (test, ms) => { const until = Date.now() + ms; while (Date.now() < until && !test()) await new Promise(r => setTimeout(r, 100)); return test(); };
      if (document.hidden || typeof window.biggyChiefDuetOpen !== 'function' || !voice) return {ok: false, detail: 'the Chief pane is not on this screen'};
      if (command.action === 'open') {
        window.biggyChiefDuetOpen();
        if (!await wait(() => state().connected === true && !!ptt(), 20000)) return {ok: false, detail: 'Chief did not connect'};
        if (voice.armed() !== true) ptt().click();
        return await wait(() => voice.armed() === true, 3000) ? {ok: true, detail: 'Chief open, PTT lit'} : {ok: false, detail: 'Chief is open but his PTT did not light'};
      }
      if (!ptt()) return {ok: true, detail: 'Chief was not open'};
      const close = ptt().closest('#biggyLiveDialog')?.querySelector('.live-dialog-heading button');
      if (!close) return {ok: false, detail: 'the Chief pane has no Close button showing'};
      close.click();
      return await wait(() => !ptt() && voice.armed() !== true, 4000) ? {ok: true, detail: 'Chief closed'} : {ok: false, detail: 'the Chief pane did not close'};
    }
    if (command.module === 'chief' && command.action === 'document') {
      // What Rick said, for Chief. The answer comes back as the detail and the voice service speaks it as Chief.
      const chief = window.__biggyChiefVoice;
      const ask = command.payload || {};
      if (document.hidden || !chief || chief.armed() !== true) return {ok: false, detail: 'the Chief pane is not taking voice on this screen'};
      if (typeof ask.say === 'string') return chief.say(ask.say);
      // The rest of an answer already under way: a clip to play here and/or the next finished sentences.
      if (typeof ask.token === 'string' && typeof chief.more === 'function') return chief.more(ask);
      return {ok: false, detail: 'the Chief pane was not told what to do'};
    }
    if (command.module === 'create3d' && command.action === 'document') {
      // What Rick said, for the Create 3D dialog. Travels as 'document' for the same reason as 'speak' below.
      const dialog = window.__biggyCreate3d;
      if (document.hidden || !dialog || dialog.armed() !== true || typeof command.payload?.say !== 'string') return {ok: false, detail: 'the 3D dialog is not taking voice on this screen'};
      return dialog.say(command.payload.say);
    }
    if (command.action === 'document' && command.payload && command.payload.speak) {
      // A watch reply to be spoken HERE, not on the phone (the Watch chip is set to this screen). It travels as a
      // 'document' command because the WebUI proxy already passes that through; a name of its own ('speak') needs
      // a WebUI restart and is on the punch list.
      if (!biggy() || document.hidden) return {ok: false, detail: 'the Biggy screen is not in front'};
      if (!/^[a-f0-9]{12}$/.test(String(command.payload.speak))) return {ok: false, detail: 'no audio to play'};
      // The phone is told the screen has it only once sound has actually started here (2026-11-15: it was told at
      // once, nothing was heard, and the phone had been given no audio). Otherwise the phone speaks it.
      if (typeof vm.playAudioStarted !== 'function') return {ok: false, detail: 'this screen cannot confirm it is playing'};
      const started = await vm.playAudioStarted(command.payload.speak);
      return started ? {ok: true, detail: ''} : {ok: false, detail: 'the screen could not start the audio'};
    }
    if (command.action === 'document') {
      if (!biggy() || document.hidden) return {ok: false, detail: 'the Biggy screen is not in front'};
      return showDocument(command);
    }
    const action = command.executor_action;
    if (!action) return {ok: false, detail: 'the page was not told which action to run'};
    const pw = /^phaseworks_(?:read|set_inputs|set_settings|calculate)$/.test(action);   // 2026-11-28: owned by the conversation PhaseWorks was opened in (none on the home screen)
    const owned = pw ? sid() : owner(), expiresAt = Date.now() + 10000;       // the harness gives a command 12 s in all
    if (document.hidden || !biggy()) return {ok: false, detail: 'the Biggy screen is not in front'};
    if (!owned && !pw) return {ok: false, detail: 'the Biggy screen is not in front'};
    if (active) return {ok: false, detail: 'the GUI is still busy with the last command'};
    if (!window.BiggyGuiExecutor || typeof window.__biggyGuiSafetyExternal !== 'function')
      await Promise.race([window.__biggyGuiDriverReady || Promise.resolve(), after(2000, null)]);
    const external = window.__biggyGuiSafetyExternal;
    if (!window.BiggyGuiExecutor || typeof external !== 'function') return {ok: false, detail: 'the GUI executor is not loaded'};
    const me = {rid: 'voicemodule:' + command.id, sid: owned, pw, expiresAt, directOlympus: command.module==='olympus'&&command.action==='open'&&command.payload?.schema==='biggy.voice.olympus-open.v1'&&Object.keys(command.payload).length===1};
    active = me;
    try {
      if (!executor) executor = window.BiggyGuiExecutor.create({
        scope: () => ({session_id: active?.pw ? sid() : owner(), generation: GEN, request_id: active?.rid || '', profile: profile()}),
        olympusVoiceOpening: () => active?.directOlympus === true,
        state: a => external(a),          // external context: unsaved or in-flight work always blocks
        confirm: async () => ({ok: !!active && Date.now() < active.expiresAt && (active.pw ? sid() : owner()) === active.sid}),
        ack: async (id, ok, view) => { if (active) active.view = view; return {ok: true}; },    // local only; the harness gets its own acknowledgement below. 2026-11-28: keeps the receipt the executor hands over (PhaseWorks)
      });
      const job = {action, command_id: command.id, expires_at: expiresAt,
        owner: {session_id: owned, generation: GEN, request_id: me.rid, client_id:vm.clientId, profile: 'biggy'}};
      if (SCREEN.test(action)||/^synology_(?:find|login)$/.test(action)) job.detail = command.detail || {};
      const result = await Promise.race([executor.execute(job), after(expiresAt - Date.now() + 500, {state: 'outcome_unknown', reason: 'timed out on the page'})]);
      if (action==='olympus_open'&&me.directOlympus&&result?.state==='opening'&&result.olympus_phase==='opening')
        return {ok:true,detail:'olympus:opening'};
      if (result && result.state === 'committed') {
        if(/^phaseworks_(?:read|set_inputs|set_settings|calculate)$/.test(action)){
          // Rick 2026-11-28: PhaseWorks by voice. The harness gets what the pane's own receipt says, cut to what it speaks from.
          const v=me.view;
          if(!v || v.schema!=='phaseworks.receipt.v1' || v.operation_id!==command.detail?.operation_id)return {ok:false,detail:'missing PhaseWorks receipt'};
          return {ok:true,detail:JSON.stringify({operation_id:v.operation_id,revision:v.revision,status:v.status,error:String(v.error||'').slice(0,200),category:v.category,
            display:{label:v.display.label,text:v.display.text,unit:v.display.unit,origin:v.display.origin},settings:v.settings,notices:(v.notices||[]).slice(0,2)})};
        }
        if(action==='project_reviews_navigate'){
          if(!result.view || result.view.operation_id!==command.detail?.operation_id)return {ok:false,detail:'missing Project Reviews navigation receipt'};
          return {ok:true,detail:JSON.stringify({...result.view,command_id:command.id})};
        }
        if(/^synology_(?:find|login)$/.test(action)){
          if(!result.view||result.view.command_id!==command.id)return {ok:false,detail:'missing fixed Synology browser receipt'};
          return {ok:true,detail:JSON.stringify({...result.view,request_id:command.detail.request_id,...(command.detail.typed_request_id?{synology_request_id:command.detail.typed_request_id}:{})})};
        }
        if(action==='phone_open'){
          const frame=document.getElementById('biggyPhantomDialog')?.__phoneMirror?.();
          if(!frame?.live || frame.view!=='activity' || !frame.connected || !frame.device)return {ok:false,detail:'no fresh source phone frame'};
          return {ok:true,detail:JSON.stringify({schema:'biggy.phone-mirror.frame.v1',device:frame.device,frame_at:frame.frame_at,stream_id:frame.stream_id})};
        }
        return {ok: true, detail: ''};
      }
      const why = {active_or_unsaved_work: 'there is unsaved or running work on the screen',
        existing_central_editor_preserved: 'another editor is open in the middle of the screen',
        another_editor_surface_open: 'another editor is open in the middle of the screen',
        stale_scope: 'the Biggy screen changed while I was doing it',
        safety_state_unavailable: 'the screen could not tell me whether it was safe'}[result && result.reason]
        || (/^phaseworks_/.test(String(result && result.reason || '')) ? String(result.reason).slice(0, 120) : '');
      return {ok: false, detail: why || window.BiggyWorkspaceSafety?.describe(result?.reason) || ('the GUI answered ' + (result && (result.reason || result.state) || 'nothing'))};
    } catch (error) {
      return {ok: false, detail: String(error && error.message || error).slice(0, 160)};
    } finally { if (active === me) active = null; }
  }

  let visualTouch = null;
  for (const name of ['pointerdown','keydown','wheel','touchstart']) window.addEventListener(name, e => { if(e.isTrusted)visualTouch=Date.now(); }, {capture:true,passive:true});
  const getVisualContext = () => ({planner_protocol:1,calendar_protocol:1,private_camera_protocol:1,protocol:window.BiggyPhoneMirrorProtocol===1 && window.BiggyGuiExecutor?.phoneMirrorProtocol===1 ? 1 : 0,profile:profile(),session_id:sid(),focused:document.hasFocus(),
    cockpit:biggy() && document.body.dataset.biggyShellReady==='true' && shown($('biggyCockpitStrip')) && /^\/(?:session\/[A-Za-z0-9-]+)?\/?$/.test(location.pathname),
    preview:navigator.webdriver === true || /(?:preview|worker|exercise|test)=/i.test(location.search),
    touched_age_s:visualTouch === null ? null : (Date.now()-visualTouch)/1000});

  // ---- the client ---------------------------------------------------------------------------------------------
  const vm = window.VoiceModule.create({
    base: '/api/voicemodule',
    headers: () => ({'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || ''}),
    onTurn, onState, onStatus, getPanes, getVisualContext, runPane, onWatch: paintWatch,
  });
  window.__voicemodule = vm;
  // Chip clicks open the chip's drop-down (chipMenu); the actions that used to be on the click are rows in it.

  // ---- inputs (capture phase, so the old handlers never see what this takes) --------------------------------
  const take = event => { event.preventDefault(); event.stopImmediatePropagation(); };
  let pendingSynology=null;
  const releaseSynology=()=>{if(pendingSynology){window.BiggySynologyAction?.release(pendingSynology.id);pendingSynology=null;}};
  const nativeStop=vm.stop;vm.stop=(...args)=>{releaseSynology();return nativeStop(...args);};
  window.addEventListener('pagehide',releaseSynology);
  window.addEventListener('biggy:session-adopted',releaseSynology);
  window.addEventListener('biggy:cancel-olympus',releaseSynology);
  function typedTurn(event) {
    const box = $('msg');
    if (!box || !biggy()) return false;
    const text = box.value.trim();
    const files = typeof S !== 'undefined' && Array.isArray(S.pendingFiles) ? S.pendingFiles.length : 0;
    if (!text || text.startsWith('/') || files) return false;      // slash commands and attachments: old path
    const namedView=window.BiggySynologyAction?.isActionRequest(text)===true;
    const binding=vm.synologyBinding?.();
    if(namedView&&(!binding||binding.client_id!==vm.clientId)){take(event);window.showToast?.('The Synology viewer is still connecting. Your message is retained; try Send again.',7000,'info');return true;}
    take(event);
    // 2026-12-02 (Rick's recording): a typed turn sent to Biggy left the conversation's saved draft on the server, so
    // a later refresh put an older prompt back in the box. Clear it the same way the native send does.
    try{const draftSid=(typeof S!=='undefined'&&S.session&&S.session.session_id)||'';if(draftSid&&typeof window._clearComposerDraft==='function')window._clearComposerDraft(draftSid,text,[]);}catch(_){}
    box.value = '';
    box.dispatchEvent(new Event('input', {bubbles: true}));
    let nonce=namedView?crypto.randomUUID():'';
    if(namedView)window.BiggySynologyAction.markTypedTurn(text);
    const safety=window.__biggyGuiSafetyExternal?.('synology_login');
    if(!pendingSynology&&binding?.eligible===true&&binding.session_id===sid()&&window.BiggySynologyAction?.clearLogin(text)&&safety&&['dirty','pending','voice','capture'].every(k=>safety[k]===false)){
      const id=nonce;if(id&&window.BiggySynologyAction.reserveTyped({text,request_id:id,client_id:vm.clientId,session_id:owner()})){nonce=id;pendingSynology={id,owner:owner()};}
    }
    const mine=nonce;vm.sendText(text,nonce?{synology_request_id:nonce}:undefined).finally(()=>{if(mine&&pendingSynology?.id===mine)releaseSynology();});
    return true;
  }
  document.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.target !== $('msg')) return;
    typedTurn(event);
  }, true);
  document.addEventListener('click', event => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target || !biggy()) return;
    if (target.closest('#btnSend')) { typedTurn(event); return; }
    if (target.closest(MIC)) { take(event); return; }             // hold-to-talk is handled on pointer events
    if (target.closest(VOICE)) { take(event); if (vm.state().mode === 'voice') vm.stopVoice(); else vm.startVoice(); return; }
    if (target.closest(STOP)) { take(event); releaseSynology(); vm.stop(); }
  }, true);
  document.addEventListener('input', event => {                   // he is typing to Biggy: warm the model now
    if (event.target === $('msg') && biggy() && !$('msg').value.startsWith('/')) vm.wake(false);
  }, true);
  // The microphone button works both ways: hold it and talk (sends on release), or tap it, talk, and tap it
  // again to send. (2026-11-15: a plain tap did nothing, which read as a dead microphone.)
  let held = null, downAt = 0;
  document.addEventListener('pointerdown', event => {
    const button = event.target instanceof Element && biggy() ? event.target.closest(MIC) : null;
    if (!button) return;
    take(event);
    if (latched) { latched = false; held = null; vm.pttUp(); return; }      // second tap: send
    held = button; downAt = Date.now();
    try { button.setPointerCapture(event.pointerId); } catch (_) {}
    vm.pttDown();
  }, true);
  for (const name of ['pointerup', 'pointercancel'])
    document.addEventListener(name, event => {
      if (!held) return;
      take(event); held = null;
      if (name === 'pointerup' && Date.now() - downAt < 400) { latched = true; return; }   // a tap: keep listening
      vm.pttUp();
    }, true);
  document.addEventListener('contextmenu', event => {
    if (event.target instanceof Element && biggy() && event.target.closest(MIC)) event.preventDefault();
  }, true);
  document.addEventListener('keydown', event => {                 // Escape while Biggy is talking: Stop
    if (event.key === 'Escape' && biggy() && lastState.state === 'speaking'){releaseSynology();vm.stop();}
  });

  mount(); paintHead(); paintWatch(false);
  syncTurns();
  setInterval(mount, 2000);            // the cockpit strip is rebuilt on profile and session changes
  setInterval(syncTurns, 3000);
})();
