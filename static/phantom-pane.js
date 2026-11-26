/* Phantom pane (Rick 2026-11-21, layout redone 2026-11-22 against Pinky's window): configuration and control for
   Biggy's phone, opened from the Watch Phone menu and automatically whenever Biggy takes the phone.
   Layout like Pinky: left sidebar (phone and watch cards, view menu, Stop Biggy at the bottom); center = the phone
   in a device frame as large as the pane allows, with a header (name, link, battery) and a nav pill under it;
   right = card panels for the selected view (Activity, Functions, Watch, Notifications, Settings).
   The center is a LIVE mirror: H.264 from the phone (GET /api/biggy/pa/phantom/stream) decoded by WebCodecs.
   Rick's own taps, swipes and keys go to /api/biggy/pa/phantom/input. GUI pane shell + colours from biggy-brand.css. */
(function () {
  'use strict';
  if (window.openPhantomPane) return;
  const ID = 'biggyPhantomDialog';
  const VIEWS = [['activity', 'Activity'], ['functions', 'Functions'], ['watch', 'Watch'], ['notifications', 'Notifications'], ['settings', 'Settings']];
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
  const csrf = () => { try { return window.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { return ''; } };
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const ago = s => s == null ? 'never' : s < 90 ? 'just now' : s < 5400 ? Math.round(s / 60) + ' min ago' : Math.round(s / 3600) + ' h ago';
  const post = async (url, body) => {
    const r = await fetch(url, {method: 'POST', cache: 'no-store', headers: {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf()}, body: JSON.stringify(body)});
    const data = await r.json().catch(() => ({})); if (!r.ok) throw Error(data.error || 'Phone action failed.'); return data;
  };
  // Small line icons (stroke = currentColor) for the nav pill and sidebar.
  const ICON = {
    back: 'M15 5 8 12l7 7', home: 'M12 4a8 8 0 1 0 0 16a8 8 0 1 0 0-16', recents: 'M6 6h12v12H6z',
    up: 'M12 19V5M6 11l6-6 6 6', down: 'M12 5v14M6 13l6 6 6-6', close: 'M7 7l10 10M17 7 7 17',
    activity: 'M12 7v5l3 2M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18', functions: 'M4 6h16M4 12h16M4 18h10',
    watch: 'M9 3h6l1 4H8zM9 21h6l1-4H8zM12 7a5 5 0 1 0 0 10a5 5 0 1 0 0-10', notifications: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20h4',
    settings: 'M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6M4 12h2M18 12h2M12 4v2M12 18v2', stop: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M9 9h6v6H9z',
    inbox: 'M4 13h4l2 3h4l2-3h4M5 13l2-7h10l2 7v6H5z'
  };
  const icon = name => {
    const ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); s.classList.add('phantom-icon');
    const p = document.createElementNS(ns, 'path'); p.setAttribute('d', ICON[name]); s.append(p); return s;
  };
  let dismissedAt = 0, currentDismiss = null;
  window.closePhantomPane = () => {
    dismissedAt = Date.now(); window.BiggyPhoneDismissedAt = dismissedAt;
    currentDismiss?.();
  };
  let control = {stopped: false, act: 0, last: '', last_at: 0, now: 0};

  function open(view) {
    const existing = document.getElementById(ID);
    if (existing) { existing.dispatchEvent(new CustomEvent('phantom-view', {detail: view})); return; }
    const panel = el('section', null, 'biggy-vision-surface');
    panel.id = ID; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Phantom');
    const bar = el('div', null, 'biggy-vision-surface-bar');
    const close = el('button', 'Close', 'biggy-vision-close-surface'); close.type = 'button'; close.setAttribute('aria-label', 'Close Phantom');
    const layout = el('div', null, 'phantom-layout');
    const side = el('nav', null, 'phantom-side'); side.setAttribute('aria-label', 'Phantom');
    const stage = el('div', null, 'phantom-stage');
    const right = el('div', null, 'phantom-right');
    layout.append(side, stage, right);
    let snapshot = null, closed = false, view_ = 'activity', busy = '';
    const activity = [];
    const abort = new AbortController();
    const log = (text, who) => {
      activity.unshift({t: new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'}), text, who: who || 'you'});
      activity.length = Math.min(activity.length, 80);
      if (view_ === 'activity') drawRight();
    };

    // ---- building blocks
    const card = (title, extra) => {
      const c = el('section', null, 'phantom-card');
      if (title) { const h = el('header'); h.append(el('h3', title)); if (extra) h.append(el('span', extra, 'phantom-tag')); c.append(h); }
      return c;
    };
    const kv = (box, label, value, warn) => { const r = el('div', null, 'phantom-kv' + (warn ? ' is-warn' : '')); r.append(el('span', label), el('b', value)); box.append(r); };
    const empty = (text) => { const c = el('div', null, 'phantom-empty'); const i = el('span', null, 'phantom-empty-icon'); i.append(icon('inbox')); c.append(i, el('p', text)); return c; };
    const btn = (text, run, cls) => { const b = el('button', text, 'biggy-vision-function' + (cls ? ' ' + cls : '')); b.type = 'button'; b.onclick = run; return b; };

    // ---- center: header, phone frame, nav pill
    const head = el('header', null, 'phantom-head');
    const title = el('div', null, 'phantom-title');
    const nameEl = el('h2', 'Phone'), subEl = el('span', 'connecting…');
    title.append(nameEl, subEl);
    const battEl = el('span', '', 'phantom-batt');
    head.append(title, battEl);
    const area = el('div', null, 'phantom-device-area');
    const frame = el('div', null, 'phantom-device');
    const screen = el('div', null, 'phantom-screen');
    const canvas = el('canvas'); canvas.setAttribute('aria-label', 'Live phone screen');
    const ctx = canvas.getContext('2d');
    const veil = el('div', null, 'phantom-veil'); const spin = el('span', null, 'phantom-spin'); const note = el('p', 'Connecting…');
    note.setAttribute('role', 'status'); veil.append(spin, note);
    const caption = el('p', '', 'phantom-caption'); caption.hidden = true;
    screen.append(canvas, veil, caption); frame.append(screen);
    const pill = el('div', null, 'phantom-pill'); pill.setAttribute('role', 'toolbar'); pill.setAttribute('aria-label', 'Phone controls');
    const pillBtn = (name, label, run) => { const b = el('button'); b.type = 'button'; b.title = label; b.setAttribute('aria-label', label); b.append(icon(name)); b.onclick = run; return b; };
    area.append(frame, pill);          // pill stands beside the phone so the phone gets the full height
    // Watch view: the watch takes the center (Rick 2026-11-22). No live mirror: face preview + live info.
    const wstage = el('div', null, 'phantom-watch-stage'); wstage.hidden = true;
    const wcase = el('div', null, 'phantom-watch'); const wface = el('img'); wface.alt = ''; wface.hidden = true;
    const wover = el('div', null, 'phantom-watch-over');
    wcase.append(wface, wover); const wcap = el('p', '', 'phantom-watch-cap'); wstage.append(wcase, wcap);
    stage.append(area, wstage);
    let selFace = '', importNote = '', importing = false;
    // Face builder (Rick 2026-11-24, static/phantom-face-builder.js): takes the Watch view's center and right column while open.
    let builder = null;
    async function openBuilder(face) {
      if (builder || closed || !window.PhantomFaceBuilder) return;
      try {
        const b = await window.PhantomFaceBuilder.open({face, el, btn, card, log, signal: abort.signal, battery: watchState?.info?.battery,
          saved: id => { selFace = id; loadWatch(); },
          closed: () => { builder = null; wstage.hidden = view_ !== 'watch'; drawWatchStage(); drawRight(); loadWatch(); }});
        if (closed) { b.destroy(); return; }
        builder = b; stage.append(b.stage); b.stage.hidden = view_ !== 'watch'; wstage.hidden = true; drawRight();
      } catch (e) { if (!closed) log('Face builder: ' + e.message); }
    }

    let decoder = null, config = null, codec = '', keyed = false, stamp = 0, live = false, lastFrameAt = 0, streamDevice = '', streamId = '', sourceFrameAt = 0, streamEpoch = 0, streamOpen = false;
    const frameSources = new Map();
    let shownSource = null;
    panel.__phoneMirror = () => ({view:view_,live:live && Date.now()-lastFrameAt >= 0 && Date.now()-lastFrameAt < 2000 && !!shownSource && shownSource.epoch === streamEpoch && shownSource.device === snapshot?.device,frame_at:lastFrameAt,stream_id:shownSource?.stream || '',device:shownSource?.device || '',connected:snapshot?.connected === true});
    const fit = () => {
      const w0 = canvas.width || 1080, h0 = canvas.height || 2340;   // S26 shape until the first frame arrives
      const pad = 7;                                                    // bezel
      const side = (pill.offsetWidth || 46) + 14;
      const scale = Math.min((area.clientHeight - 2 * pad - 12) / h0, (area.clientWidth - 2 * pad - 2 * side) / w0);
      if (!(scale > 0)) return;
      screen.style.width = Math.floor(w0 * scale) + 'px'; screen.style.height = Math.floor(h0 * scale) + 'px';
    };
    const codecOf = bytes => {             // avc1.PPCCLL from the SPS (NAL type 7)
      for (let i = 0; i + 7 < bytes.length; i++) {
        if (bytes[i] === 0 && bytes[i + 1] === 0 && bytes[i + 2] === 1 && (bytes[i + 3] & 0x1f) === 7) {
          return 'avc1.' + [bytes[i + 4], bytes[i + 5], bytes[i + 6]].map(b => b.toString(16).padStart(2, '0')).join('');
        }
      }
      return 'avc1.42e01f';
    };
    const currentSource = () => !closed && streamOpen && !!shownSource && shownSource.epoch === streamEpoch && !!shownSource.device && !!shownSource.stream && snapshot?.connected === true && shownSource.device === snapshot.device;
    const setLive = on => { live = on && currentSource(); veil.hidden = live; drawHead(); };
    const invalidateFrame = () => { streamEpoch++; frameSources.clear(); shownSource = null; lastFrameAt = 0; sourceFrameAt = 0; keyed = false; setLive(false); };
    // Receipt freshness is checked by __phoneMirror; a connected still video keeps its last decoded pixels.
    const draw = frame_ => {
      const source = frameSources.get(frame_.timestamp); frameSources.delete(frame_.timestamp);
      if(!source || source.epoch !== streamEpoch || !source.device || !source.stream || (snapshot && (snapshot.connected !== true || source.device !== snapshot.device))){frame_.close();return;}
      if (canvas.width !== frame_.displayWidth || canvas.height !== frame_.displayHeight) {
        canvas.width = frame_.displayWidth; canvas.height = frame_.displayHeight; fit();
      }
      ctx.drawImage(frame_, 0, 0); frame_.close(); shownSource=source; lastFrameAt=source.at;
      if (!live) setLive(true);
    };
    const configure = bytes => {
      config = bytes; const next = codecOf(bytes); keyed = false;
      if (decoder && decoder.state !== 'closed' && next === codec) return;
      try { decoder?.close(); } catch (_) {}
      codec = next;
      decoder = new VideoDecoder({output: draw, error: e => { keyed = false; note.textContent = 'Video decoder error: ' + e.message; invalidateFrame(); }});
      decoder.configure({codec, optimizeForLatency: true});
    };
    const decode = (kind, bytes) => {
      if (!decoder || decoder.state !== 'configured') return;
      const time_ = stamp += 16667;
      frameSources.set(time_,{at:sourceFrameAt,device:streamDevice,stream:streamId,epoch:streamEpoch});
      while(frameSources.size>32)frameSources.delete(frameSources.keys().next().value);
      if (kind === 3) {
        const data = new Uint8Array(config.length + bytes.length); data.set(config); data.set(bytes, config.length);
        decoder.decode(new EncodedVideoChunk({type: 'key', timestamp: time_, data})); keyed = true;
      } else if (keyed) {
        if (decoder.decodeQueueSize > 8) { keyed = false; return; }    // falling behind: skip to the next key frame
        decoder.decode(new EncodedVideoChunk({type: 'delta', timestamp: time_, data: bytes}));
      }
    };
    async function runStream() {
      if (typeof window.VideoDecoder !== 'function') { note.textContent = 'This browser cannot play the live view.'; return; }
      while (!closed) {
        try {
          const r = await fetch('/api/biggy/pa/phantom/stream', {cache: 'no-store', signal: abort.signal});
          if (!r.ok) throw Error(r.status === 503 ? 'Phone not connected.' : 'Live view not answering.');
          streamDevice = r.headers.get('X-Biggy-Phone-Device') || ''; streamId=r.headers.get('X-Biggy-Phone-Stream') || '';
          streamOpen = true; streamEpoch++;frameSources.clear();sourceFrameAt=0;lastFrameAt=0;shownSource=null;setLive(false);
          const reader = r.body.getReader();
          let buf = new Uint8Array(0);
          for (;;) {
            const {value, done} = await reader.read();
            if (done) break;
            const merged = new Uint8Array(buf.length + value.length); merged.set(buf); merged.set(value, buf.length); buf = merged;
            let at = 0;
            while (buf.length - at >= 5) {
              const kind = buf[at], size = new DataView(buf.buffer, buf.byteOffset + at + 1, 4).getUint32(0);
              if (buf.length - at - 5 < size) break;
              const payload = buf.slice(at + 5, at + 5 + size); at += 5 + size;
              if (kind === 5 && payload.length===8) sourceFrameAt=new DataView(payload.buffer,payload.byteOffset,8).getFloat64(0);
              else if (kind === 2) configure(payload); else if (kind === 3 || kind === 4) decode(kind, payload);
            }
            buf = buf.slice(at);
          }
        } catch (error) { if (closed) return; note.textContent = error.message + ' Retrying…'; }
        streamOpen = false; invalidateFrame(); await wait(1000);
      }
    }

    // Rick's own hand on the mirror (not Biggy: Stop does not apply to these)
    const input = async (body, label) => {
      try { await post('/api/biggy/pa/phantom/input', body); log(label); }
      catch (e) { log(label + ' failed: ' + e.message); }
    };
    let start = null;
    const at = e => { const r = canvas.getBoundingClientRect(); return {x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)), cx: e.clientX, cy: e.clientY, t: performance.now()}; };
    canvas.onpointerdown = e => { if (e.button !== 0 || !canvas.width) return; e.preventDefault(); canvas.setPointerCapture(e.pointerId); start = {...at(e), id: e.pointerId}; };
    canvas.onpointerup = e => {
      if (!start || start.id !== e.pointerId) return; const s = start; start = null; const end = at(e);
      if (Math.hypot(end.cx - s.cx, end.cy - s.cy) > 12) input({kind: 'swipe', x: s.x, y: s.y, end_x: end.x, end_y: end.y, ms: Math.round(end.t - s.t)}, 'Swipe');
      else input({kind: 'tap', x: s.x, y: s.y}, 'Tap');
    };
    canvas.onpointercancel = () => { start = null; };
    canvas.onwheel = e => {                // trackpad/mouse wheel on the picture scrolls the phone
      if (!canvas.width) return; e.preventDefault();
      const down = e.deltaY > 0; input({kind: 'swipe', x: .5, y: down ? .7 : .3, end_x: .5, end_y: down ? .35 : .65, ms: 160}, down ? 'Scroll down' : 'Scroll up');
    };
    const sep = () => el('span', null, 'phantom-pill-sep');
    pill.append(
      pillBtn('back', 'Back', () => input({kind: 'key', key: 'back'}, 'Back')),
      pillBtn('home', 'Home', () => input({kind: 'key', key: 'home'}, 'Home')),
      pillBtn('recents', 'Recents', () => input({kind: 'key', key: 'recents'}, 'Recents')), sep(),
      pillBtn('up', 'Scroll up', () => input({kind: 'swipe', x: .5, y: .30, end_x: .5, end_y: .72, ms: 220}, 'Scroll up')),
      pillBtn('down', 'Scroll down', () => input({kind: 'swipe', x: .5, y: .72, end_x: .5, end_y: .30, ms: 220}, 'Scroll down')), sep(),
      pillBtn('close', 'Close app', async () => { try { await post('/api/biggy/pa/phone-device', {device: snapshot?.device || '', visual: true, action: 'close_app'}); log('Close app'); } catch (e) { log('Close app failed: ' + e.message); } }));

    // ---- status
    async function load() {
      const r = await fetch('/api/biggy/pa/phantom', {cache: 'no-store', signal: abort.signal});
      if (!r.ok) throw Error('Phantom status is not answering.');
      snapshot = await r.json(); if (shownSource) setLive(true); return snapshot;
    }
    const linkOf = s => /adb-tls-connect/.test(s.device || '') ? 'Wi-Fi' : /:\d+$/.test(s.device || '') ? 'Wi-Fi' : s.device ? 'USB' : '';
    const stateOf = () => {
      const s = snapshot || {};
      if (control.stopped) return ['stopped', 'Biggy stopped'];
      if (snapshot && !s.connected) return ['off', 'Not connected'];
      if (busy) return ['busy', 'Biggy working'];
      return ['idle', snapshot ? 'Idle' : '…'];
    };
    function drawHead() {
      const s = snapshot || {};
      nameEl.textContent = s.device_name || 'Phone';
      const parts = ['Android']; const link = linkOf(s); if (link) parts.push(link);
      parts.push(live ? 'live' : snapshot && !s.connected ? 'not connected' : 'connecting');
      if (control.stream?.screen === 'locked') parts.push('locked');
      subEl.textContent = parts.join(' · ');
      const b = s.battery || {};
      battEl.textContent = b.level != null ? b.level + '%' + (b.plugged?.length ? ' ⚡' : '') : '';
    }

    // ---- left sidebar
    const deviceCard = (name, sub, state, onclick) => {
      const c = el('button', null, 'phantom-device-card' + (state ? ' is-' + state : '')); c.type = 'button';
      const dot = el('span', null, 'phantom-dot'); const t = el('span', null, 'phantom-device-text');
      t.append(el('b', name), el('small', sub)); c.append(dot, t); if (onclick) c.onclick = onclick; return c;
    };
    function drawSide() {
      const s = snapshot || {};
      const [state, label] = stateOf();
      const w = watchState || {};
      const watchOk = !!(w.link && w.watch_connected);
      const top = el('div', null, 'phantom-side-top');
      top.append(el('p', 'Phone', 'phantom-side-label'), deviceCard(s.device_name || 'S26 phone', label, state));
      top.append(el('p', 'Watch', 'phantom-side-label'), deviceCard(w.watch_name || 'Galaxy Watch5 Pro', watchState ? (watchOk ? 'Linked' + (w.info?.battery >= 0 ? ' · ' + w.info.battery + '%' : '') : !w.link ? 'Phone link down' : 'Away from the phone') : '…', watchState ? (watchOk ? 'idle' : 'off') : '', () => setView('watch')));
      const menu = el('div', null, 'phantom-side-menu');
      for (const [v, label_] of VIEWS) {
        const b = el('button', null, 'phantom-side-item'); b.type = 'button'; b.append(icon(v), el('span', label_));
        if (v === 'notifications' && noteUnseen) b.append(el('em', String(noteUnseen), 'phantom-badge'));
        b.setAttribute('aria-pressed', String(v === view_)); b.onclick = () => setView(v); menu.append(b);
      }
      const stop = el('button', null, 'phantom-side-item phantom-stop'); stop.type = 'button';
      stop.append(icon('stop'), el('span', control.stopped ? 'Resume Biggy' : 'Stop Biggy'));
      stop.setAttribute('aria-pressed', String(!!control.stopped));
      stop.onclick = async () => {
        try { control = {...control, ...(await post('/api/biggy/pa/phantom/control', {stop: !control.stopped}))}; log(control.stopped ? 'You stopped Biggy on the phone' : 'You resumed Biggy'); drawSide(); }
        catch (e) { log('Stop failed: ' + e.message); }
      };
      menu.append(stop);
      side.replaceChildren(top, menu);
    }
    const setView = v => {
      if (!VIEWS.some(x => x[0] === v)) return; view_ = v;
      const w = v === 'watch'; area.hidden = w; wstage.hidden = !w || !!builder;
      if (builder) builder.stage.hidden = !w;
      if (w) { drawWatchStage(); if (!watchState || Date.now() - watchAt > 20000) loadWatch(); }
      else fit();
      drawSide(); drawRight();
    };

    // ---- Watch view: everything through the Phantom link (phone over Tailscale -> watch over Bluetooth). No adb.
    let watchState = null, watchPoll = 0, watchAt = 0, apps = null, pushState = null;
    async function loadWatch() {
      let ok = false;
      for (let i = 0; i < 3 && !ok && !closed; i++) {          // ride out a GUI restart instead of showing an error
        try { const r = await fetch('/api/biggy/pa/phantom/watch', {cache: 'no-store', signal: abort.signal}); watchState = await r.json(); watchAt = Date.now(); ok = true; }
        catch (e) { if (i < 2) await wait(2500); }
      }
      if (!ok && !closed) watchState = {error: 'Watch status unreadable; retrying.'};
      if (closed) return;
      drawSide(); if (view_ === 'watch') { drawWatchStage(); drawRight(); }
      clearTimeout(watchPoll);
      if (!ok) watchPoll = setTimeout(loadWatch, 5000);
      else if (['installing', 'sent'].includes(watchState?.last_install?.state)) watchPoll = setTimeout(loadWatch, 3000);
    }
    const watchRpc = async (op, args) => post('/api/biggy/pa/phantom/watch/rpc', {op, args: args || {}});
    function drawWatchStage() {
      if (builder) return;
      const w = watchState || {}, i = w.info || {};
      const f = (w.faces || []).find(x => x.id === selFace) || (w.faces || [])[0];
      // Live preview: the watch's own battery, today's date and the current time (Rick 2026-11-22 04:55).
      const live = i.battery >= 0 ? '&battery=' + i.battery + '&t=' + Math.floor(Date.now() / 60000) : '';
      if (f && f.preview) { const src = '/api/biggy/pa/phantom/watch/preview?face=' + encodeURIComponent(f.id) + '&v=' + (f.built_at || 0) + live; if (wface.getAttribute('src') !== src) wface.src = src; wface.hidden = false; selFace = f.id; }
      else wface.hidden = true;
      wover.replaceChildren();
      if (!watchState) wover.append(el('b', '…'));
      else if (!w.link) wover.append(el('b', 'No link'), el('small', w.link_error || ''));
      else if (!w.watch_connected) wover.append(el('b', 'Watch away'), el('small', 'not connected to the phone'));
      wover.hidden = !wover.childNodes.length;
      const bits = [];
      if (f) bits.push('Preview: ' + f.name + (live ? ' (battery, date and time from the watch; temperature is a sample)' : ' (sample numbers)'));
      if (i.battery != null && i.battery >= 0) bits.push(i.battery + '%' + (i.charging ? ' charging' : ''));
      if (i.screen_on != null) bits.push('screen ' + (i.screen_on ? 'on' : 'off'));
      wcap.textContent = bits.join('  ·  ');
      const size = Math.max(160, Math.min(wstage.clientHeight - 80, wstage.clientWidth - 40, 520));
      wcase.style.width = wcase.style.height = size + 'px';
    }
    function drawWatch() {
      const w = watchState;
      if (!w) { right.append(card('Watch', 'loading')); return; }
      if (w.error) { const c = card('Watch'); c.append(el('p', w.error)); right.append(c); return; }
      const i = w.info || {}, li = w.last_install || {};
      const st = card(w.watch_name || 'Galaxy Watch5 Pro', !w.link ? 'no link' : w.watch_connected ? 'linked' : 'away');
      st.classList.add(!w.link ? 'is-off' : w.watch_connected ? 'is-idle' : 'is-off');
      if (!w.link) { st.append(el('p', w.link_error || 'Phone link not answering.', 'phantom-muted')); right.append(st); return; }
      kv(st, 'Phone app', w.phone_app || '—');
      if (w.info) {
        kv(st, 'Battery', i.battery + '%' + (i.charging ? ' (charging)' : ''));
        kv(st, 'Software', 'Android ' + i.android + ' · ' + (i.build || ''));
        kv(st, 'Storage free', Math.round(i.storage_free_mb / 1024 * 10) / 10 + ' of ' + Math.round(i.storage_total_mb / 1024) + ' GB');
        kv(st, 'Screen timeout', i.screen_timeout_s + ' s');
        kv(st, 'Phantom on watch', i.phantom || '—', (i.phantom || '') < '0.4');
      } else if (w.watch_connected) {
        const old = /0\.4\.0/.test(w.info_error || '');
        kv(st, 'Watch info', old ? 'comes with Phantom 0.4.0 on the watch (installs by itself when the watch next connects)' : (w.info_error || 'no answer'), !old);
      }
      st.append(btn('Refresh', () => loadWatch()));
      right.append(st);
      // Faces
      const faces = card('Faces', String((w.faces || []).length));
      const grid = el('div', null, 'phantom-faces');
      for (const f of w.faces || []) {
        const fc = el('div', null, 'phantom-face' + (f.id === selFace ? ' is-selected' : ''));
        if (f.preview) { const img = el('img'); img.src = '/api/biggy/pa/phantom/watch/preview?face=' + encodeURIComponent(f.id) + '&v=' + (f.built_at || 0); img.alt = f.name; img.onclick = () => { selFace = f.id; drawWatchStage(); drawRight(); }; fc.append(img); }
        fc.append(el('span', f.name));
        const installing = li.state === 'installing';
        const b = btn(installing && li.face === f.id ? 'Installing…' : 'Install', async () => {
          b.disabled = true; log('Watch: installing ' + f.name);
          try { await post('/api/biggy/pa/phantom/watch/install', {face: f.id}); } catch (e) { log('Watch: ' + e.message); }
          loadWatch();
        });
        b.disabled = installing || !w.watch_connected;
        // Delete (Rick 2026-11-22): second click confirms; the face goes to the archive folder, not erased.
        const del = btn('Delete', async () => {
          if (del.dataset.armed !== '1') { del.dataset.armed = '1'; del.textContent = 'Confirm delete'; setTimeout(() => { if (!closed) { del.dataset.armed = ''; del.textContent = 'Delete'; } }, 4000); return; }
          del.disabled = true;
          try { await post('/api/biggy/pa/phantom/watch/delete', {face: f.id}); log('Watch: deleted ' + f.name); if (selFace === f.id) selFace = ''; }
          catch (e) { log('Watch: ' + e.message); }
          loadWatch();
        }, 'phantom-del');
        del.disabled = installing && li.face === f.id;
        const row = el('div', null, 'phantom-face-btns'); row.append(b, del);
        if (f.editable) row.prepend(btn('Edit', () => openBuilder(f.id)));
        fc.append(row); grid.append(fc);
      }
      // Import (Rick 2026-11-21: faces from outside tools too): an .apk, .aab or source .zip from Watch Face Studio and the like.
      const pick = el('input'); pick.type = 'file'; pick.accept = '.apk,.aab,.zip'; pick.hidden = true;
      const imp = btn(importing ? 'Importing…' : 'Import', () => pick.click()); imp.disabled = importing;
      pick.onchange = async () => {
        const file = pick.files && pick.files[0]; if (!file || importing) return;
        importing = true; importNote = ''; drawRight(); log('Watch: importing ' + file.name);
        try {
          if (file.size > 24 * 1024 * 1024) throw Error('That file is too large to import (24 MB at most).');
          const d = await post('/api/biggy/pa/phantom/watch/rpc', {op: 'face_import', name: file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' '), data_b64: await window.PhantomFaceBuilder.b64(file)});
          selFace = d.face; log('Watch: imported ' + d.name);
        } catch (e) { importNote = e.message; log('Watch: import failed: ' + e.message); }
        importing = false; if (!closed) loadWatch();
      };
      const tools = el('div', null, 'phantom-fb-actions'); tools.append(btn('New face', () => openBuilder(null)), imp, pick);
      faces.append(grid, tools);
      if (importNote) faces.append(el('p', importNote, 'phantom-muted phantom-detail'));
      if (li.state && li.state !== 'idle') kv(faces, 'Last install', li.face + ': ' + li.state, li.state === 'failed');
      if (li.state === 'failed' && li.detail) faces.append(el('p', li.detail, 'phantom-muted phantom-detail'));
      right.append(faces);
      // Face push slot (why installs work or not)
      const ps = card('Face push', pushState ? (pushState.push || 'error') : '—');
      if (pushState?.push === 'ok') kv(ps, 'In Phantom slot', (pushState.installed || []).map(x => x.package.split('.').pop() + (x.active ? ' (active)' : '')).join(', ') || 'empty');
      else if (pushState) ps.append(el('p', pushState.reason || pushState.error || '', 'phantom-muted phantom-detail'));
      ps.append(btn('Check', async () => { try { const r = await watchRpc('faces'); pushState = r.ok ? r.data : {error: r.error}; } catch (e) { pushState = {error: e.message}; } drawRight(); }));
      right.append(ps);
      // Apps on the watch
      const ap = card('Apps on the watch', apps ? String(apps.length) : '');
      if (!apps) ap.append(btn('Load apps', async () => {
        try { const r = await watchRpc('apps'); if (!r.ok) throw Error(r.error); apps = r.data.apps; } catch (e) { log('Watch apps: ' + e.message); }
        drawRight();
      }));
      else {
        const list = el('div', null, 'phantom-apps');
        for (const a of apps) {
          const row = el('div', null, 'phantom-app'); row.append(el('span', a.label));
          row.append(btn('Open', async () => {
            try { const r = await watchRpc('launch', {package: a.package}); log(r.ok ? 'Watch: opened ' + a.label : 'Watch: ' + a.label + ' refused (' + r.error + ')'); }
            catch (e) { log('Watch: ' + e.message); }
          }));
          list.append(row);
        }
        ap.append(list);
      }
      right.append(ap);
      right.append(drawLayout());
    }

    // ---- Layout (Rick 2026-11-22): apps screen, tiles, quick panel, worked through Galaxy Wearable on the phone.
    let layoutState = null, layoutTimer = 0;
    async function loadLayout() {
      try { const r = await fetch('/api/biggy/pa/phantom/layout', {cache: 'no-store', signal: abort.signal}); layoutState = await r.json(); } catch (_) { layoutState = layoutState || {state: 'idle'}; }
      if (closed) return;
      if (view_ === 'watch') drawRight();
      clearTimeout(layoutTimer);
      if (layoutState?.state === 'running') layoutTimer = setTimeout(loadLayout, 3000);
    }
    const layoutDo = async (op, name, label) => {
      try { await post('/api/biggy/pa/phantom/layout', {op, name}); log('Layout: ' + label); }
      catch (e) { log('Layout: ' + e.message); }
      setTimeout(loadLayout, 500);
    };
    const confirmBtn = (text, run) => {
      const b = btn(text, () => {
        if (b.dataset.armed !== '1') { b.dataset.armed = '1'; b.textContent = 'Confirm'; setTimeout(() => { if (!closed) { b.dataset.armed = ''; b.textContent = text; } }, 4000); return; }
        b.disabled = true; run();
      }, 'phantom-del'); return b;
    };
    function drawLayout() {
      if (!layoutState) loadLayout();
      const L = layoutState || {}, R = L.reading || {}, busy = L.state === 'running';
      const c = card('Layout', busy ? 'working' : L.at ? 'read ' + new Date(L.at * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : 'not read');
      c.append(el('p', 'Samsung keeps these in Galaxy Wearable on the phone; Phantom works its screens (watch the phone view). A read takes about a minute.', 'phantom-muted'));
      if (busy) c.append(el('p', 'Working: ' + (L.op || '') + (L.name ? ' ' + L.name.replace(/^\d+:/, '') : '') + '…'));
      if (L.state === 'failed') c.append(el('p', 'Stopped: ' + (L.error || 'unknown'), 'phantom-muted phantom-detail'));
      const rd = btn(busy ? 'Working…' : 'Read from the watch', () => layoutDo('read', null, 'reading apps, tiles, quick panel'));
      rd.disabled = busy; c.append(rd);
      const sect = (title, items) => { c.append(el('p', title, 'phantom-side-label')); items.forEach(x => c.append(x)); };
      if (R.tiles) sect('Tiles (' + R.tiles.length + ')', R.tiles.map((t, i) => {
        const row = el('div', null, 'phantom-app'); row.append(el('span', (i + 1) + '. ' + t));
        const b = confirmBtn('Remove', () => layoutDo('tile_remove', (i + 1) + ':' + t, 'removing tile ' + t)); b.disabled = busy; row.append(b); return row;
      }));
      if (R.quick) {
        sect('Quick panel (' + R.quick.buttons.length + ')', R.quick.buttons.map(q => {
          const row = el('div', null, 'phantom-app'); row.append(el('span', q));
          const b = confirmBtn('Remove', () => layoutDo('quick_remove', q, 'removing ' + q)); b.disabled = busy; row.append(b); return row;
        }));
        if (R.quick.available?.length) sect('Quick panel: can add', R.quick.available.map(q => {
          const row = el('div', null, 'phantom-app'); row.append(el('span', q));
          const b = btn('Add', () => layoutDo('quick_add', q, 'adding ' + q)); b.disabled = busy; row.append(b); return row;
        }));
      }
      if (R.apps) {
        c.append(el('p', 'Apps screen order (' + R.apps.length + ')', 'phantom-side-label'));
        const ol = el('ol', null, 'phantom-applist'); R.apps.forEach(a => ol.append(el('li', a))); c.append(ol);
        c.append(el('p', 'Reorder apps and tiles in Galaxy Wearable on the phone: Samsung offers no way for Phantom to move them.', 'phantom-muted'));
      }
      return c;
    }

    // ---- Notifications (Rick 2026-11-21): pick apps; only picked apps' notifications leave the phone.
    let notes = null, noteFeed = [], noteLatest = 0, noteUnseen = 0, noteTimer = 0;
    async function loadNotes() {
      try {
        const r = await fetch('/api/biggy/pa/phantom/notifications?after=' + noteLatest, {cache: 'no-store', signal: abort.signal});
        const d = await r.json(); if (!r.ok) throw Error(d.error || 'unreadable');
        notes = d;
        if (d.items?.length) { noteFeed = d.items.concat(noteFeed).slice(0, 100); if (view_ !== 'notifications' && noteLatest) noteUnseen += d.items.length; for (const i of d.items.slice().reverse()) if (noteLatest) log('Phone: ' + i.app + (i.title ? ' — ' + i.title : ''), 'phone'); }
        noteLatest = Math.max(noteLatest, d.latest || 0);
      } catch (e) { if (!closed) notes = {error: e.message}; }
      if (closed) return;
      drawSide(); if (view_ === 'notifications') drawRight();
      noteTimer = setTimeout(loadNotes, 5000);
    }
    function drawNotify() {
      noteUnseen = 0;
      if (!notes) { right.append(card('Notifications', 'loading')); return; }
      if (notes.error) { const c = card('Notifications', 'no link'); c.classList.add('is-off'); c.append(el('p', notes.error, 'phantom-muted')); right.append(c); return; }
      const feed = card('From the phone', notes.listening ? 'listening' : 'listener off');
      feed.classList.add(notes.listening ? 'is-idle' : 'is-off');
      if (!noteFeed.length) feed.append(el('p', (notes.apps || []).some(a => a.allowed) ? 'Nothing new from your picked apps yet.' : 'Pick apps below; their notifications show here.', 'phantom-muted'));
      else {
        const list = el('ol', null, 'phantom-steps');
        for (const n of noteFeed) {
          const li = el('li', null, 'is-biggy'); const t = new Date(n.at).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
          const body = el('span'); body.append(el('b', n.app), document.createTextNode(n.title ? ' — ' + n.title : '')); if (n.text) body.append(el('br'), el('small', n.text, 'phantom-muted'));
          li.append(el('span', t, 'phantom-time'), body); list.append(li);
        }
        feed.append(list);
      }
      right.append(feed);
      const apps = card('Apps that post', String((notes.apps || []).length));
      if (!(notes.apps || []).length) apps.append(el('p', 'Apps appear here as soon as they post a notification.', 'phantom-muted'));
      for (const a of notes.apps || []) {
        const row = el('div', null, 'phantom-app'); row.append(el('span', a.app));
        const sw = btn(a.allowed ? 'Showing' : 'Hidden', async () => {
          sw.disabled = true;
          try { await post('/api/biggy/pa/phantom/notifications/allow', {package: a.package, allowed: !a.allowed}); a.allowed = !a.allowed; if (!a.allowed) noteFeed = noteFeed.filter(n => n.package !== a.package); log('Notifications: ' + a.app + (a.allowed ? ' shown' : ' hidden')); }
          catch (e) { log('Notifications: ' + e.message); }
          drawRight();
        });
        sw.setAttribute('aria-pressed', String(!!a.allowed)); row.append(sw); apps.append(row);
      }
      right.append(apps);
    }

    // ---- right column
    function drawRight() {
      panel.dataset.phantomView = view_;
      if (view_ === 'watch' && builder) { if (builder.root.parentNode !== right) right.replaceChildren(builder.root); return; }
      const s = snapshot || {};
      right.replaceChildren(el('p', VIEWS.find(v => v[0] === view_)[1], 'phantom-right-label'));
      if (view_ === 'activity') {
        const [state, label] = stateOf();
        const now = card('Biggy', label); now.classList.add('is-' + state);
        now.append(el('p', control.stopped ? 'Biggy will not touch the phone until you resume.' : busy ? busy : 'Ask Biggy by voice, watch or typing to use the phone. Its steps show here and on the picture.', 'phantom-muted'));
        right.append(now);
        if (!activity.length) { right.append(empty('No steps yet. Biggy’s steps and yours appear here as they happen.')); return; }
        const steps = card('Steps', String(activity.length));
        const list = el('ol', null, 'phantom-steps');
        for (const a of activity) { const li = el('li', null, 'is-' + (a.who === 'biggy' ? 'biggy' : 'you')); li.append(el('span', a.t, 'phantom-time'), el('span', a.text)); list.append(li); }
        steps.append(list); right.append(steps);
        return;
      }
      if (view_ === 'functions') {
        const cat = s.capabilities || {};
        if (!snapshot) { right.append(card('Functions', 'loading')); return; }
        if (cat.error) { const c = card('Functions'); c.append(el('p', 'Function list unreadable.')); right.append(c); return; }
        for (const c of cat.capabilities || []) {
          const k = card(c.name.replace(/_/g, ' '), c.owner_locked ? (c.locked_now ? 'locked' : 'unlocked') : 'on');
          k.append(el('p', c.summary, 'phantom-muted')); right.append(k);
        }
        if (cat.not_installed?.length) { const k = card('Not installed'); k.append(el('p', cat.not_installed.join(', ').replace(/_/g, ' '), 'phantom-muted')); right.append(k); }
        right.append(empty('Custom functions you build will be listed here, each with the tier you set at install.'));
        return;
      }
      if (view_ === 'watch') { drawWatch(); if (!watchState) loadWatch(); return; }
      if (view_ === 'notifications') { drawNotify(); return; }
      const st = card('Phone');
      kv(st, 'Name', s.device_name || '—');
      kv(st, 'Link', s.connected ? 'connected by ' + (linkOf(s) || '—') : 'not connected', !s.connected);
      if (s.app) kv(st, 'Phantom app', s.app.error ? 'unreadable' : s.app.installed ? s.app.version : 'not installed', !s.app.installed);
      if (s.battery) kv(st, 'Battery', s.battery.error ? 'unreadable' : (s.battery.level ?? '?') + '% ' + (s.battery.state || ''));
      if (s.stay_awake) kv(st, 'Stay awake on power', s.stay_awake.error ? 'unreadable' : s.stay_awake.while_plugged?.length ? s.stay_awake.while_plugged.join('/') : 'off');
      const bg = card('Biggy');
      if (s.reader) kv(bg, 'Screen reader', s.reader.error ? 'unreadable' : s.reader.unavailable ? 'slow read in use' : s.reader.connected || s.reader.enabled_on_phone ? 'ready' : 'on demand');
      const v = s.voice || {};
      kv(bg, 'Voice route', v.error ? 'not answering' : (v.enrolled_device || 'none') + (v.phone_reachable ? '' : ' (not reachable)'), !!v.error || !v.phone_reachable);
      kv(bg, 'Last voice use', ago(v.last_request_s));
      kv(bg, 'Biggy tapping', s.tap?.unlocked === true ? 'unlocked' : 'owner-locked');
      const lv = card('Live view'); lv.append(el('p', 'H.264 from the phone, 60 fps, stops 15 s after the pane closes.', 'phantom-muted'));
      const refresh = btn('Refresh', async () => { try { await load(); drawAll(); } catch (e) { log(e.message); } });
      right.append(st, bg, lv, refresh);
    }
    const drawAll = () => { drawHead(); drawSide(); drawRight(); };

    // ---- Biggy's actions (from the poller below): caption on the picture and a step in Activity
    let captionTimer, busyTimer;
    panel.addEventListener('phantom-biggy', e => {
      caption.textContent = 'Biggy: ' + e.detail; caption.hidden = false; busy = e.detail;
      clearTimeout(captionTimer); captionTimer = setTimeout(() => { caption.hidden = true; }, 6000);
      clearTimeout(busyTimer); busyTimer = setTimeout(() => { busy = ''; drawSide(); if (view_ === 'activity') drawRight(); }, 15000);
      log(e.detail, 'biggy'); drawSide();
    });
    panel.addEventListener('phantom-control', () => drawAll());

    // ---- placement: full screen (Rick 2026-11-22 03:40), Close button kept in the bar.
    let placed = '';
    const position = () => {
      const m = 10, key = [innerWidth, innerHeight].join();
      if (key === placed) return;
      placed = key;
      Object.assign(panel.style, {top: m + 'px', left: m + 'px', width: (innerWidth - 2 * m) + 'px', height: (innerHeight - 2 * m) + 'px',
        maxWidth: 'none', transform: 'none', zIndex: '400'});
      fit();
    };
    const placeTimer = setInterval(position, 800);      // the dialog and docks open and close on their own
    const resize = new ResizeObserver(fit);
    const dismiss = () => {
      if (closed) return; closed = true; abort.abort(); resize.disconnect(); clearInterval(placeTimer); clearTimeout(watchPoll); clearTimeout(noteTimer); clearTimeout(layoutTimer);
      try { decoder?.close(); } catch (_) {}
      builder?.destroy(); builder = null;
      panel.remove();
      if (currentDismiss === dismiss) currentDismiss = null;
      window.removeEventListener('resize', position); document.removeEventListener('keydown', escape);
      window.removeEventListener('pagehide', dismiss);
    };
    const escape = e => { if (e.key === 'Escape') { e.preventDefault(); if (builder?.dirty) return; window.closePhantomPane(); } };   // unsaved face: use the builder's Close
    currentDismiss = dismiss;
    close.addEventListener('click', window.closePhantomPane);
    panel.addEventListener('phantom-view', e => setView(e.detail));
    const barTitle = el('div', null, 'phantom-bar-title'); barTitle.append(el('b', 'Phantom'), head);
    bar.append(barTitle, close); panel.append(bar, layout); document.body.append(panel);
    window.addEventListener('resize', position); document.addEventListener('keydown', escape);
    window.addEventListener('pagehide', dismiss); resize.observe(area);
    position(); drawAll(); close.focus({preventScroll: true});
    if (VIEWS.some(t => t[0] === view) && view !== 'activity') setView(view);
    const watchResize = new ResizeObserver(() => { if (!closed && view_ === 'watch') drawWatchStage(); }); watchResize.observe(wstage);
    abort.signal.addEventListener('abort', () => watchResize.disconnect(), {once: true});
    runStream();
    load().then(() => { if (!closed) drawAll(); }).catch(e => { if (!closed) note.textContent = e.message; });
    loadWatch(); loadNotes();
  }

  // ---- Biggy takes the phone: open the pane and caption what he does (Rick 10:25: auto open).
  // One small read every 0.6 s while this page is visible; no screenshot, no phone contact.
  let seenAct = null, polling = false;
  async function poll() {
    if (polling || document.hidden) return;
    polling = true;
    try {
      const r = await fetch('/api/biggy/pa/phantom/control?view_protocol=1', {cache: 'no-store', signal: AbortSignal.timeout(3000)});
      if (!r.ok) return;
      const next = await r.json();
      const changedStop = next.stopped !== control.stopped;
      const changedScreen = (next.stream?.screen || '') !== (control.stream?.screen || '');
      control = next;
      const pane = () => document.getElementById(ID);
      if (seenAct === null) { seenAct = next.act; return; }          // never replay an old action on page load
      if (next.act !== seenAct) {
        const steps = (next.recent || []).filter(s => s.n > seenAct && next.now - s.at < 15 && s.at * 1000 > dismissedAt);
        seenAct = next.act;
        if (steps.length) {
          if (!pane() && steps.some(s => s.visual_managed !== true)) open('activity');
          let prev = '';
          for (const s of steps) { if (s.text !== prev) pane()?.dispatchEvent(new CustomEvent('phantom-biggy', {detail: s.text})); prev = s.text; }
        }
      }
      if (changedStop || changedScreen) pane()?.dispatchEvent(new Event('phantom-control'));
    } catch (_) { /* quiet: next tick tries again */ }
    finally { polling = false; }
  }
  setInterval(poll, 600);
  window.openPhantomPane = open;
  window.BiggyPhoneMirrorProtocol = 1;
})();
