/* Phantom face builder (Rick 2026-11-24): our own Watch Face Studio-style tool, attached to the Phantom pane's Watch
   view. Center = the face on the watch (drag parts to place them, drag the corner to size them, arrow keys nudge);
   under it the test data (time, battery, style, always-on, steps, heart rate, notifications, weather, wrist tilt);
   right = Face, Layers, Properties. A face is a design: an ordered list of parts. The picture is always drawn by the
   server from the same generator that builds the installable face, so what shows here is what the watch gets.
   Opened by static/phantom-pane.js (New face / Edit); server side in api/phantom_face_builder.py. */
(function () {
  'use strict';
  if (window.PhantomFaceBuilder) return;
  const API = '/api/biggy/pa/phantom/watch';
  const FACE = 450;
  const csrf = () => { try { return window.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { return ''; } };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const styles = () => {
    if (document.getElementById('phantomFaceBuilderCss')) return;
    const link = document.createElement('link');
    link.id = 'phantomFaceBuilderCss'; link.rel = 'stylesheet'; link.href = '/static/phantom-face-builder.css?v=20261125.2';
    document.head.append(link);
  };
  const rpc = (body, signal) => fetch(API + '/rpc', {method: 'POST', cache: 'no-store', signal,
    headers: {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf()}, body: JSON.stringify(body)});
  // A chosen file as base64, for the picture, font and import uploads.
  const b64 = async file => {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let text = '';
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(text);
  };
  // Parts that came with an imported face: their box is fixed (sized with Scale) and the preview says which are drawn now.
  const IMPORTED = ['wff', 'wtext', 'wpic', 'wshape'];
  // Which fields show for a part as it is set now (the rest would only be clutter).
  const SHOW = {
    shape: {radius: l => l.kind === 'round', fill_mode: l => !['line', 'arc'].includes(l.kind), fill: l => !['line', 'arc'].includes(l.kind) && l.fill_mode !== 'none',
      fill2: l => !['line', 'arc'].includes(l.kind) && ['linear', 'radial', 'sweep'].includes(l.fill_mode), dash: l => l.thickness > 0, cap: l => ['line', 'arc'].includes(l.kind),
      start: l => l.kind === 'arc', sweep: l => l.kind === 'arc'},
    gauge: {r: l => l.style === 'arc', start: l => l.style === 'arc', sweep: l => l.style === 'arc', ccw: l => l.style === 'arc', w: l => l.style === 'bar', expr: l => l.source === 'FORMULA'},
    text: {curve_r: l => l.curve !== 'none', curve_span: l => l.curve !== 'none', width: l => l.curve === 'none', align: l => l.curve === 'none', effect_color: l => l.effect !== 'none'},
    image: {tint: l => l.tinted, image2: l => !!l.image, image3: l => !!l.image2, change: l => !!l.image2},
    wtext: {color: l => !l.themed}, wpic: {tint: l => l.tinted && !l.themed},
    wshape: {fill: l => l.has_fill, stroke: l => l.has_stroke && !l.themed, thickness: l => l.has_stroke},
    anim: {thumb: () => false, loops: l => !l.repeat},
    complication: {w: l => l.kind === 'LONG_TEXT', label: l => ['SHORT_TEXT', 'RANGED_VALUE'].includes(l.kind), size: l => l.kind !== 'ICON', color: l => l.kind !== 'ICON'},
    hands: Object.fromEntries(['hour', 'minute', 'second'].flatMap(h => [[h + '_img', l => l[h]], [h + '_len', l => l[h]],
      [h + '_w', l => l[h] && !l[h + '_img']], [h + '_color', l => l[h] && !l[h + '_img']]]).concat([['sweep', l => l.second], ['cap', l => l.cap_show]]))
  };

  // host: {face, el, btn, card, log, signal, battery, saved(id), closed()} from the Phantom pane.
  async function open(host) {
    styles();
    const {el, btn, card} = host;
    const fetchDesign = async query => {
      const r = await fetch(API + query, {cache: 'no-store', signal: host.signal});
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.design) throw Error(d.error || 'The face builder is not answering.');
      return d;
    };
    const first = await fetchDesign(host.face ? '?design=' + encodeURIComponent(host.face) : '?preset=analog');
    let design = first.design, isNew = !!first.new, dirty = false, closed = false, status = '', statusWarn = false;
    const cat = first.catalog, types = new Map(cat.types.map(t => [t.type, t]));
    let sel = design.layers.length ? design.layers[design.layers.length - 1].id : '';
    const now = new Date();
    const prev = {min: now.getHours() * 60 + now.getMinutes(), battery: Number.isInteger(host.battery) && host.battery >= 0 ? host.battery : 84,
      ambient: false, solo: false, takers: false, style: 0, look: 0, data: {steps: 6420, heart: 64, unread: 0, temp: 72, tiltx: 0, tilty: 0, charging: 0, day: 1}};
    // What the last preview drew of an imported face (layer id -> the words it shows), and whether Layers lists only that.
    let drawn = null, drawnKey = '', onlyShown = !!design.imported, stylesOpen = false;
    const isShown = l => !l.hidden && (IMPORTED.includes(l.type) ? !drawn || l.id in drawn : prev.ambient ? l.aod !== 'hide' : l.aod !== 'only');
    let exprTarget = 'fx_angle';                        // the formula box a ready-made formula goes into: the last one clicked
    const layer = () => design.layers.find(l => l.id === sel) || null;
    const call = async body => {                       // an rpc that answers with JSON; throws the server's own words on refusal
      const r = await rpc(body, host.signal);
      const d = await r.json().catch(() => ({}));
      if (!r.ok || d.ok === false) throw Error(d.error || 'That did not work.');
      return d;
    };

    // ---- undo / redo: a snapshot of the design after each settled change
    const history = [JSON.stringify(design)]; let at = 0, histTimer = 0;
    const remember = () => {
      clearTimeout(histTimer);
      histTimer = setTimeout(() => {
        const snap = JSON.stringify(design);
        if (snap === history[at]) return;
        history.length = at + 1; history.push(snap); if (history.length > 80) history.shift(); at = history.length - 1; syncHistory();
      }, 350);
    };
    const travel = by => {
      clearTimeout(histTimer);
      const snap = JSON.stringify(design);
      if (snap !== history[at]) { history.length = at + 1; history.push(snap); at = history.length - 1; }
      const to = at + by; if (to < 0 || to >= history.length) return;
      at = to; design = JSON.parse(history[at]); if (!layer()) sel = design.layers.length ? design.layers[design.layers.length - 1].id : '';
      dirty = true; drawPanels(); refresh();
    };
    const syncHistory = () => { const u = root.querySelector('[data-act="undo"]'), r = root.querySelector('[data-act="redo"]'); if (u) u.disabled = at <= 0; if (r) r.disabled = at >= history.length - 1; };

    // ---- center: the face on the watch, with the test data under it
    const stage = el('div', null, 'phantom-fb-stage');
    const wcase = el('div', null, 'phantom-watch phantom-fb-case');
    const img = el('img'); img.alt = 'Face preview'; img.draggable = false;
    const over = el('div', null, 'phantom-fb-over'); over.tabIndex = 0; over.setAttribute('aria-label', 'Face canvas');
    const selBox = el('div', null, 'phantom-fb-sel'); selBox.hidden = true;
    const grip = el('div', null, 'phantom-fb-grip'); grip.title = 'Drag to size'; selBox.append(grip);
    over.append(selBox); wcase.append(img, over);
    const tools = el('div', null, 'phantom-fb-tools');
    const slider = (label, min, max, value, show, set, cls) => {
      const w = el('label', null, cls || ''), i = el('input'), out = el('b', show(value));
      i.type = 'range'; i.min = min; i.max = max; i.value = value; i.setAttribute('aria-label', label);
      i.oninput = () => { set(Number(i.value)); out.textContent = show(Number(i.value)); refresh(); };
      w.append(el('span', label), i, out); return w;
    };
    const toggle = (label, get, set) => { const b = btn(label, () => { set(!get()); b.setAttribute('aria-pressed', String(!!get())); refresh(); }); b.setAttribute('aria-pressed', String(!!get())); return b; };
    const clock = m => new Date(2026, 0, 1, Math.floor(m / 60), m % 60).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
    const styleTool = el('label'); styleTool.hidden = true;        // which wearer style the preview shows
    const lookTool = el('label'); lookTool.hidden = true;          // which wearer-switched look the preview shows
    tools.append(slider('Time', 0, 1439, prev.min, clock, v => { prev.min = v; }),
      slider('Battery', 0, 100, prev.battery, v => v + '%', v => { prev.battery = v; }), styleTool, lookTool,
      toggle('Always-on', () => prev.ambient, v => { prev.ambient = v; }), toggle('Solo', () => prev.solo, v => { prev.solo = v; }));
    // The rest of the test data: closed until asked for.
    const more = el('details', null, 'phantom-fb-more'); more.append(el('summary', 'Test data'));
    const grid2 = el('div', null, 'phantom-fb-tools');
    const D = prev.data;
    grid2.append(slider('Steps', 0, 15000, D.steps, v => String(v), v => { D.steps = v; }, 'is-narrow'), slider('Heart', 40, 190, D.heart, v => v + ' bpm', v => { D.heart = v; }, 'is-narrow'),
      slider('Unread', 0, 9, D.unread, v => String(v), v => { D.unread = v; }, 'is-narrow'), slider('Temp', -10, 110, D.temp, v => v + '°', v => { D.temp = v; }, 'is-narrow'),
      slider('Tilt X', -90, 90, D.tiltx, v => v + '°', v => { D.tiltx = v; }, 'is-narrow'), slider('Tilt Y', -90, 90, D.tilty, v => v + '°', v => { D.tilty = v; }, 'is-narrow'),
      toggle('Charging', () => D.charging, v => { D.charging = v ? 1 : 0; }), toggle('Daytime', () => D.day, v => { D.day = v ? 1 : 0; }));
    more.append(grid2);
    stage.append(wcase, tools, more);
    const drawStyleTool = () => {
      const list = design.styles || [];
      styleTool.hidden = list.length < 2; styleTool.replaceChildren();
      if (list.length < 2) { prev.style = 0; return; }
      prev.style = Math.min(prev.style, list.length - 1);
      const pick = el('select'); pick.setAttribute('aria-label', 'Style');
      list.forEach((s, i) => { const o = el('option', s.name); o.value = i; pick.append(o); });
      pick.value = prev.style; pick.onchange = () => { prev.style = Number(pick.value); refresh(); };
      styleTool.append(el('span', 'Style'), pick);
    };
    const drawLookTool = () => {
      const list = design.looks || [];
      lookTool.hidden = list.length < 2; lookTool.replaceChildren();
      if (list.length < 2) { prev.look = 0; return; }
      prev.look = Math.min(prev.look, list.length - 1);
      const pick = el('select'); pick.setAttribute('aria-label', 'Look');
      list.forEach((s, i) => { const o = el('option', s); o.value = i; pick.append(o); });
      pick.value = prev.look; pick.onchange = () => { prev.look = Number(pick.value); refresh(); };
      lookTool.append(el('span', 'Look'), pick);
    };

    let seq = 0, timer = 0, url = '';
    const render = async () => {
      const mine = ++seq;
      try {
        const r = await rpc({op: 'design_preview', design, at: [Math.floor(prev.min / 60), prev.min % 60, 32], battery: prev.battery, ambient: prev.ambient, style: prev.style, look: prev.look, data: prev.data,
          solo: prev.solo ? sel : prev.takers ? design.layers.filter(l => l.themed && !l.hidden).map(l => l.id) : null}, host.signal);
        if (!r.ok) throw Error('preview');
        const solo = prev.solo || prev.takers, told = r.headers.get('X-Phantom-Parts');
        const blob = await r.blob();
        if (mine !== seq || closed) return;
        if (told && !solo && told !== drawnKey) {
          try {
            const first = !drawn; drawn = JSON.parse(told); drawnKey = told;
            const cur = layer();
            if (first && design.imported && cur && !isShown(cur)) {        // open on a part that is on the face, not a hidden one
              const top = [...design.layers].reverse().find(isShown);
              if (top) { sel = top.id; drawPanels(); }
            }
            markLayers();
          } catch (_) { /* keep the last */ }
        }
        const next = URL.createObjectURL(blob);
        img.src = next; if (url) URL.revokeObjectURL(url); url = next;
      } catch (_) { /* the next change draws again */ }
    };
    const refresh = () => { clearTimeout(timer); timer = setTimeout(render, 90); };

    // Where a part sits on the face (450 x 450), for the selection outline and for picking it with the pointer:
    // [left, top, width, height, round]. Parts that cover the whole face are picked in Layers.
    const box = l => {
      if (l.type === 'text' && l.curve !== 'none') { const R = l.curve_r + l.size; return [l.x - R, l.y - R, 2 * R, 2 * R, true]; }
      if (l.type === 'text' || l.type === 'time') { const h = l.size * 1.3; return [l.x - l.width / 2, l.y - h / 2, l.width, h, false]; }
      if (l.type === 'complication' && l.kind === 'LONG_TEXT') return [l.x - l.w / 2, l.y - l.r, l.w, 2 * l.r, false];
      if (l.type === 'ring' || l.type === 'complication' || l.type === 'button') return [l.x - l.r, l.y - l.r, 2 * l.r, 2 * l.r, true];
      if (l.type === 'gauge' && l.style === 'bar') return [l.x - l.w / 2, l.y - l.thickness / 2, l.w, l.thickness, false];
      if (l.type === 'gauge') { const R = l.r + l.thickness / 2; return [l.x - R, l.y - R, 2 * R, 2 * R, true]; }
      if (['image', 'shape', 'anim', 'photo'].concat(IMPORTED).includes(l.type)) return [l.x - l.w / 2, l.y - l.h / 2, l.w, l.h, l.type === 'shape' && (l.kind === 'ellipse' || l.kind === 'arc')];
      return null;
    };
    const hit = (x, y) => {
      for (let i = design.layers.length - 1; i >= 0; i--) {
        const l = design.layers[i], b = l.hidden || l.locked ? null : box(l);
        if (!b) continue;
        if (l.id !== sel && !isShown(l)) continue;                                          // not drawn in this view: picked in Layers
        if (b[2] * b[3] > 150000 && l.id !== sel) continue;   // a background is picked in Layers, not by a stray click
        const d = Math.hypot(x - l.x, y - l.y), ring = (l.type === 'gauge' && l.style === 'arc') ? l.r : (l.type === 'text' && l.curve !== 'none') ? l.curve_r : 0;
        const band = l.type === 'gauge' ? l.thickness / 2 + 8 : l.size;
        if (ring ? Math.abs(d - ring) <= band : b[4] && b[2] === b[3] ? d <= b[2] / 2 : (x >= b[0] && x <= b[0] + b[2] && y >= b[1] && y <= b[1] + b[3])) return l;
      }
      return null;
    };
    const placeSel = () => {
      const l = layer(), b = l && !l.hidden ? box(l) : null;
      selBox.hidden = !b; if (!b) return;
      Object.assign(selBox.style, {left: b[0] / FACE * 100 + '%', top: b[1] / FACE * 100 + '%', width: b[2] / FACE * 100 + '%', height: b[3] / FACE * 100 + '%',
        transform: l.angle ? 'rotate(' + l.angle + 'deg)' : ''});
      selBox.classList.toggle('is-round', !!b[4]); grip.hidden = !!l.locked || IMPORTED.includes(l.type);
    };
    const changed = () => { dirty = true; setStatus(''); placeSel(); refresh(); remember(); };
    const setInput = (key, value) => { const i = root.querySelector('.phantom-fb-props [data-key="' + key + '"]'); if (i) i.value = value; };

    let drag = null;
    const point = e => { const r = over.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * FACE, (e.clientY - r.top) / r.height * FACE]; };
    const moveTo = (l, x, y, snap) => {
      let nx = clamp(Math.round(x), 0, FACE), ny = clamp(Math.round(y), 0, FACE);
      if (snap) { if (Math.abs(nx - FACE / 2) <= 3) nx = FACE / 2; if (Math.abs(ny - FACE / 2) <= 3) ny = FACE / 2; }
      if (nx === l.x && ny === l.y) return;
      if (l.group) for (const m of design.layers) if (m !== l && m.group === l.group && 'x' in m && !m.locked) {      // a group moves as one
        m.x = clamp(m.x + nx - l.x, 0, FACE); m.y = clamp(m.y + ny - l.y, 0, FACE);
      }
      l.x = nx; l.y = ny; setInput('x', nx); setInput('y', ny); changed();
    };
    // Sizing by the corner grip: what "bigger" means depends on the part.
    const sizeTo = (l, x, y, keep) => {
      if (IMPORTED.includes(l.type)) return;                              // an imported part is sized with Scale, not by its box
      const dx = Math.abs(x - l.x), dy = Math.abs(y - l.y), set = (k, v, lo, hi) => { l[k] = clamp(Math.round(v), lo, hi); setInput(k, l[k]); };
      if (['image', 'shape', 'anim', 'photo'].includes(l.type)) {
        const ratio = l.w / Math.max(1, l.h);
        if (keep || l.type !== 'shape' && !drag.free) { const w = Math.max(2 * dx, 2 * dy * ratio); set('w', w, 8, 900); set('h', w / ratio, 8, 900); }
        else { set('w', 2 * dx, 2, 900); set('h', 2 * dy, 2, 900); }
      } else if (l.type === 'text' && l.curve !== 'none') set('curve_r', Math.hypot(dx, dy) / Math.SQRT2 - l.size, 20, 225);
      else if (l.type === 'text' || l.type === 'time') { set('width', 2 * dx, 20, FACE); set('size', 2 * dy / 1.3, 8, 180); }
      else if (l.type === 'gauge' && l.style === 'bar') { set('w', 2 * dx, 10, FACE); set('thickness', 2 * dy, 1, 60); }
      else if (l.type === 'complication' && l.kind === 'LONG_TEXT') { set('w', 2 * dx, 60, FACE); set('r', dy, 16, 120); }
      else set('r', Math.max(dx, dy), l.type === 'gauge' ? 8 : l.type === 'ring' ? 4 : 16, l.type === 'gauge' ? 222 : l.type === 'ring' ? 225 : 120);
      changed();
    };
    grip.onpointerdown = e => {
      const l = layer(); if (e.button !== 0 || !l || l.locked) return;
      e.preventDefault(); e.stopPropagation(); drag = {id: e.pointerId, size: true, free: e.altKey}; grip.setPointerCapture(e.pointerId);
    };
    grip.onpointermove = e => { const l = layer(); if (drag && drag.size && drag.id === e.pointerId && l) { const [x, y] = point(e); sizeTo(l, x, y, e.shiftKey); } };
    grip.onpointerup = grip.onpointercancel = e => { if (drag && drag.id === e.pointerId) drag = null; };
    over.onpointerdown = e => {
      if (e.button !== 0 || e.target === grip) return;
      over.focus({preventScroll: true});
      const [x, y] = point(e), l = hit(x, y);
      if (!l) return;
      e.preventDefault();
      if (l.id !== sel) { sel = l.id; drawPanels(); }
      drag = {id: e.pointerId, dx: l.x - x, dy: l.y - y};
      over.setPointerCapture(e.pointerId);
    };
    over.onpointermove = e => {
      if (drag && drag.size) return;
      const [x, y] = point(e);
      if (!drag) { over.classList.toggle('is-move', !!hit(x, y)); return; }
      const l = layer();
      if (l && drag.id === e.pointerId) moveTo(l, x + drag.dx, y + drag.dy, !e.altKey);
    };
    over.onpointerup = over.onpointercancel = e => { if (drag && !drag.size && drag.id === e.pointerId) drag = null; };
    over.onkeydown = e => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); travel(e.shiftKey ? 1 : -1); return; }
      const step = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key], l = layer();
      if (!step || !l || !box(l) || l.locked) return;
      e.preventDefault();
      const n = e.shiftKey ? 10 : 1;
      moveTo(l, l.x + step[0] * n, l.y + step[1] * n, false);
    };

    // ---- right column: Face, Layers, Properties, Save / Close
    const root = el('div', null, 'phantom-fb');
    const field = (label, input, wide) => { const w = el('label', null, 'phantom-fb-field' + (wide ? ' is-wide' : '')); w.append(el('span', label), input); return w; };
    const upload = (accept, limitMb, op, done) => {     // a hidden file chooser that sends the file and hands back the answer
      const file = el('input'); file.type = 'file'; file.accept = accept; file.hidden = true;
      file.onchange = async () => {
        const chosen = file.files && file.files[0]; if (!chosen) return;
        setStatus('Loading…');
        try {
          if (chosen.size > limitMb * 1024 * 1024) throw Error('That file is too large (' + limitMb + ' MB at most).');
          done(await call({op, data_b64: await b64(chosen)})); setStatus('');
        } catch (e) { setStatus(e.message, true); }
        file.value = '';
      };
      return file;
    };
    const control = (f, obj) => {
      let i;
      if (f.kind === 'opt') {
        i = el('select');
        for (const [value, text] of f.options) { const o = el('option', text); o.value = value; i.append(o); }
        i.value = obj[f.key]; i.onchange = () => { obj[f.key] = i.value; changed(); if (f.redraw) drawPanels(); };
      } else if (f.kind === 'bool') {
        i = el('input'); i.type = 'checkbox'; i.checked = !!obj[f.key]; i.onchange = () => { obj[f.key] = i.checked; changed(); if (f.redraw) drawPanels(); };
      } else if (f.kind === 'col') {
        i = el('input'); i.type = 'color'; i.value = obj[f.key]; i.oninput = () => { obj[f.key] = i.value; changed(); };
      } else if (f.kind === 'num') {
        i = el('input'); i.type = 'number'; i.min = f.min; i.max = f.max; i.step = 1; i.value = obj[f.key];
        i.oninput = () => { const v = Math.round(Number(i.value)); if (i.value === '' || !Number.isFinite(v)) return; obj[f.key] = clamp(v, f.min, f.max); changed(); };
        i.onchange = () => { i.value = obj[f.key]; };
      } else if (f.kind === 'expr') {              // a formula: checked by the server when the box is left
        i = el('input'); i.type = 'text'; i.maxLength = f.max || 200; i.value = obj[f.key] || ''; i.spellcheck = false; i.classList.add('phantom-fb-expr');
        i.onfocus = () => { exprTarget = f.key; };
        i.onchange = async () => {
          try { const d = await call({op: 'expr_check', text: i.value}); obj[f.key] = d.text; i.value = d.text; i.classList.remove('is-bad'); changed(); }
          catch (e) { i.classList.add('is-bad'); setStatus(e.message, true); }
        };
      } else {
        i = el('input'); i.type = 'text'; i.maxLength = f.max; i.value = obj[f.key]; i.oninput = () => { obj[f.key] = i.value; changed(); };
      }
      i.dataset.key = f.key; return i;
    };
    const mini = (text, label, run) => { const b = btn(text, run, 'phantom-fb-mini'); b.title = label; b.setAttribute('aria-label', label); return b; };
    const setStatus = (text, warn) => {
      status = text; statusWarn = !!warn;
      const s = root.querySelector('.phantom-fb-status'); if (s) { s.textContent = text; s.title = text; s.classList.toggle('is-warn', statusWarn); }
    };
    const section = (grid, text) => { const p = el('p', text, 'phantom-fb-section'); grid.append(p); };

    function drawFace() {
      const c = card('Face', isNew ? 'new' : 'saved'), grid = el('div', null, 'phantom-fb-grid');
      grid.append(field('Name', control({key: 'name', kind: 'str', max: 30}, design), true),
        field('Background', control({key: 'background', kind: 'col'}, design)));
      // Styles: accent colours the wearer switches on the watch; parts set to follow the style take them.
      design.styles = design.styles || [];
      // Shown by doing, not by a list: each swatch draws the face in that colour, and "Parts" draws only the parts that
      // take it. The names, colours and removal sit folded away under "Edit colours".
      const takers = design.layers.filter(l => l.themed && !l.hidden);
      if (design.styles.length) {
        prev.style = Math.min(prev.style, design.styles.length - 1);
        const strip = el('div', null, 'phantom-fb-field is-wide phantom-fb-swatches');
        strip.append(el('span', 'Colours'));
        design.styles.forEach((s, i) => {
          const sw = el('button', '', 'phantom-fb-swatch' + (i === prev.style ? ' is-on' : '')); sw.type = 'button'; sw.style.background = s.color;
          sw.title = s.name + ': show the face in this colour'; sw.setAttribute('aria-label', 'Show the face in ' + s.name);
          sw.onclick = () => { prev.style = i; drawPanels(); refresh(); };
          strip.append(sw);
        });
        const only = mini('Parts ' + takers.length, 'Show only the parts that take this colour', () => { prev.takers = !prev.takers; drawPanels(); refresh(); });
        only.setAttribute('aria-pressed', String(!!prev.takers)); only.disabled = !takers.length;
        strip.append(only);
        grid.append(strip);
      }
      const edit = el('details', null, 'phantom-fb-more phantom-fb-fold'); edit.open = stylesOpen;
      edit.ontoggle = () => { stylesOpen = edit.open; };
      edit.append(el('summary', design.styles.length ? 'Edit ' + design.styles.length + ' colours' : 'Colours'));
      design.styles.forEach((s, i) => {
        const row = el('div', null, 'phantom-fb-field is-wide');
        const del = mini('×', 'Remove style ' + s.name, () => { design.styles.splice(i, 1); drawPanels(); changed(); });
        del.classList.add('phantom-del');
        const name = control({key: 'name', kind: 'str', max: 16}, s);
        name.addEventListener('change', drawStyleTool);
        name.addEventListener('focus', () => { if (prev.style !== i) { prev.style = i; drawStyleTool(); refresh(); } });      // the face shows the colour being edited
        row.append(el('span', 'Style ' + (i + 1)), name, control({key: 'color', kind: 'col'}, s), del);
        edit.append(row);
      });
      const addStyle = btn('Add style', () => {
        const n = design.styles.length;
        design.styles.push({name: ['Green', 'Amber', 'Blue', 'Red', 'White', 'Violet', 'Teal', 'Rose'][n] || 'Style ' + (n + 1),
          color: ['#4ecca3', '#ffb347', '#62dbff', '#ff6b6b', '#ffffff', '#b48cff', '#3fd0c9', '#ff8fb1'][n] || '#4ecca3'});
        drawPanels(); changed();
      }, 'phantom-fb-mini');
      addStyle.disabled = design.styles.length >= (cat.max_styles || 8);
      const addRow = el('div', null, 'phantom-fb-field'); addRow.append(addStyle); edit.append(addRow);
      grid.append(edit);
      // Looks: whole alternative sets of parts the wearer switches on the watch; each part can belong to one look.
      design.looks = design.looks || [];
      design.looks.forEach((name_, i) => {
        const row = el('div', null, 'phantom-fb-field is-wide'), holder = {name: name_};
        const del = mini('×', 'Remove look ' + name_, () => {
          design.looks.splice(i, 1);
          for (const m of design.layers) if ('look' in m) m.look = m.look === i ? -1 : m.look > i ? m.look - 1 : m.look;
          drawPanels(); changed();
        });
        del.classList.add('phantom-del');
        const box_ = control({key: 'name', kind: 'str', max: 16}, holder);
        box_.addEventListener('input', () => { design.looks[i] = box_.value; }, true);
        box_.addEventListener('change', drawLookTool);
        row.append(el('span', 'Look ' + (i + 1)), box_, del); grid.append(row);
      });
      const addLook = btn('Add look', () => { design.looks.push(['Classic', 'Sport', 'Night', 'Travel', 'Work', 'Plain'][design.looks.length] || 'Look'); drawPanels(); changed(); }, 'phantom-fb-mini');
      addLook.disabled = design.looks.length >= (cat.max_looks || 6);
      const lookRow = el('div', null, 'phantom-fb-field'); lookRow.append(addLook); grid.append(lookRow);
      // Languages: the names the watch shows (face, styles, looks) in another language. An empty box keeps ours.
      design.languages = design.languages || [];
      const langs = cat.languages || [];
      design.languages.forEach((lang, i) => {
        const row = el('div', null, 'phantom-fb-field is-wide');
        const title = (langs.find(x => x[0] === lang.code) || [0, lang.code])[1];
        const del = mini('×', 'Remove ' + title, () => { design.languages.splice(i, 1); drawPanels(); changed(); });
        del.classList.add('phantom-del');
        const box_ = control({key: 'name', kind: 'str', max: 30}, lang); box_.placeholder = 'Face name';
        row.append(el('span', title), box_, del); grid.append(row);
        const names = (label, key, n) => {
          if (n < 2) return;
          const holder = {v: (lang[key] || []).join(', ')}, inp = control({key: 'v', kind: 'str', max: 120}, holder);
          inp.placeholder = 'in order, commas between';
          inp.addEventListener('input', () => { lang[key] = inp.value.split(',').map(s => s.trim().slice(0, 16)).slice(0, n); }, true);
          grid.append(field(label, inp, true));
        };
        names(title + ' styles', 'styles', design.styles.length); names(title + ' looks', 'looks', design.looks.length);
      });
      const addLang = el('select'); const none = el('option', 'Add language…'); none.value = ''; addLang.append(none);
      for (const [code, title] of langs) if (!design.languages.some(x => x.code === code)) { const o = el('option', title); o.value = code; addLang.append(o); }
      addLang.setAttribute('aria-label', 'Add language');
      addLang.onchange = () => { if (!addLang.value) return; design.languages.push({code: addLang.value, name: '', styles: [], looks: []}); drawPanels(); changed(); };
      if (langs.length) grid.append(field('Languages', addLang, true));
      if (isNew) {
        const start = el('select'); const blank = el('option', 'Start from…'); blank.value = ''; start.append(blank);
        for (const [value, text] of cat.presets) { const o = el('option', text); o.value = value; start.append(o); }
        start.onchange = async () => {
          if (!start.value) return;
          try { design = (await fetchDesign('?preset=' + encodeURIComponent(start.value))).design; sel = design.layers.length ? design.layers[design.layers.length - 1].id : ''; dirty = false; drawPanels(); refresh(); remember(); }
          catch (e) { setStatus(e.message, true); }
        };
        grid.append(field('Layout', start));
      }
      c.append(grid); return c;
    }
    const move = (l, by) => {
      const i = design.layers.indexOf(l), j = i + by;
      if (j < 0 || j >= design.layers.length) return;
      design.layers.splice(i, 1); design.layers.splice(j, 0, l); drawPanels(); changed();
    };
    const freshId = type => { let n = 1; while (design.layers.some(l => l.id === type[0] + n)) n++; return type[0] + n; };
    function addLayer(type) {
      const t = types.get(type);
      if (!t || t.addable === false || design.layers.length >= (cat.max_layers || 40)) return;
      const l = {id: freshId(type), type, name: t.name, hidden: false, locked: false, aod: 'show', themed: false, rule: 'always', rule_n: 20, rule_from: 7, rule_to: 19, rule_expr: '',
        group: '', mask: false, look: -1};
      for (const f of t.fields.concat(t.common ? cat.common : [])) l[f.key] = f.default;
      design.layers.push(l); sel = l.id; drawPanels(); changed();
    }
    // Layers rows as the last preview drew the face: parts not drawn now are dimmed (and left out of the short list), and
    // an imported text part shows the words it has at this moment. Rows are updated in place so typing is never interrupted.
    function markLayers() {
      for (const row of root.querySelectorAll('.phantom-fb-layer')) {
        const l = design.layers.find(m => m.id === row.dataset.id);
        if (!l) continue;
        const on = isShown(l), now = row.querySelector('.phantom-fb-layer-now');
        row.classList.toggle('is-off', !on);
        row.hidden = !!design.imported && onlyShown && !on && l.id !== sel;
        if (now) now.textContent = on && drawn && drawn[l.id] ? drawn[l.id] : '';
      }
    }
    function drawLayers() {
      const c = card('Layers', String(design.layers.length)), list = el('div', null, 'phantom-fb-layers');
      for (const l of [...design.layers].reverse()) {                  // top of the list = drawn on top
        const row = el('div', null, 'phantom-fb-layer' + (l.id === sel ? ' is-selected' : '') + (l.hidden ? ' is-hidden' : '') + (l.locked ? ' is-locked' : ''));
        row.dataset.id = l.id;
        const name = el('button', l.name, 'phantom-fb-layer-name'); name.type = 'button';
        name.onclick = () => { sel = l.id; drawPanels(); };
        const del = mini('×', 'Delete ' + l.name, () => {
          if (del.dataset.armed !== '1') { del.dataset.armed = '1'; del.textContent = 'Sure?'; setTimeout(() => { if (!closed && del.isConnected) { del.dataset.armed = ''; del.textContent = '×'; } }, 4000); return; }
          design.layers.splice(design.layers.indexOf(l), 1);
          if (sel === l.id) sel = design.layers.length ? design.layers[design.layers.length - 1].id : '';
          drawPanels(); changed();
        });
        del.classList.add('phantom-del');
        if (l.themed && design.styles.length) {                           // takes the wearer's colour: the dot is that colour
          const dot = el('span', '', 'phantom-fb-dot'); dot.title = 'Takes the face colour';
          dot.style.background = (design.styles[Math.min(prev.style, design.styles.length - 1)] || {}).color || '';
          row.append(dot);
        }
        row.append(name, el('span', '', 'phantom-fb-layer-now'), mini('↑', 'Bring ' + l.name + ' forward', () => move(l, 1)), mini('↓', 'Send ' + l.name + ' back', () => move(l, -1)),
          mini(l.hidden ? 'Show' : 'Hide', (l.hidden ? 'Show ' : 'Hide ') + l.name, () => { l.hidden = !l.hidden; drawPanels(); changed(); }), del);
        list.append(row);
      }
      if (design.imported) {                                               // a long imported face: list what is drawn now, or everything
        const pick = el('div', null, 'phantom-fb-actions');
        pick.append(mini(onlyShown ? 'Shown now' : 'All parts', onlyShown ? 'Listing the parts drawn right now. Press for all parts.' : 'Listing every part. Press for only those drawn right now.',
          () => { onlyShown = !onlyShown; drawPanels(); }));
        c.append(pick);
      }
      const add = el('select'); const blank = el('option', 'Add part…'); blank.value = ''; add.append(blank);
      for (const t of cat.types) {
        if (t.addable === false) continue;                               // imported parts arrive with Import, never from this list
        const o = el('option', t.name); o.value = t.type;
        o.disabled = (t.type === 'hands' && design.layers.filter(l => l.type === 'hands').length >= (cat.max_hands || 3))   // extra sets make shadows
          || (t.type === 'photo' && design.layers.some(l => l.type === 'photo'));                                         // one photo slot per face
        add.append(o);
      }
      add.disabled = design.layers.length >= (cat.max_layers || 40);
      add.setAttribute('aria-label', 'Add part');
      add.onchange = () => { if (add.value) addLayer(add.value); };
      c.append(list, add); return c;
    }
    // One field of a part, in the form its kind needs.
    function fieldFor(l, f, grid) {
      if (f.kind === 'img') {                    // a picture: choose a file, it is stored and sized to the face
        const file = upload('image/png,image/jpeg,image/webp', 8, 'design_image', d => {
          l[f.key] = d.id; if (f.key === 'image' && ['image', 'photo'].includes(l.type)) { l.w = d.w; l.h = d.h; } drawPanels(); changed();
        });
        const row = el('div', null, 'phantom-fb-field is-wide');
        row.append(el('span', f.label), mini(l[f.key] ? 'Change' : 'Choose', f.label, () => file.click()));
        if (f.key === 'image' && ['image', 'photo'].includes(l.type)) {
          const fill = mini('Fill face', 'Size the picture to cover the face', () => { const k = FACE / Math.min(l.w, l.h); l.w = Math.round(l.w * k); l.h = Math.round(l.h * k); l.x = l.y = FACE / 2; drawPanels(); changed(); });
          fill.disabled = !l.image; row.append(fill);
        } else if (l[f.key]) row.append(mini('Clear', 'Remove this picture', () => { l[f.key] = ''; drawPanels(); changed(); }));
        if (l.type === 'image' && f.key !== 'image' && l[f.key]) row.append(mini('Clear', 'Remove this picture', () => { l[f.key] = ''; if (f.key === 'image2') { l.image2 = l.image3; l.image3 = ''; } drawPanels(); changed(); }));
        row.append(file); grid.append(row); return;
      }
      if (f.kind === 'anim') {                   // an animation: one animated GIF / WebP, or several stills picked together (played in name order)
        const file = el('input'); file.type = 'file'; file.accept = 'image/gif,image/webp,image/png,image/jpeg'; file.multiple = true; file.hidden = true;
        file.onchange = async () => {
          const chosen = [...(file.files || [])].sort((a, b) => a.name.localeCompare(b.name, undefined, {numeric: true}));
          if (!chosen.length) return;
          setStatus('Loading…');
          try {
            if (chosen.reduce((n, c) => n + c.size, 0) > 12 * 1024 * 1024) throw Error('That animation is too large (12 MB at most).');
            const d = await call({op: 'design_anim', fps: 12, files: await Promise.all(chosen.map(b64))});
            l.media = d.id; l.thumb = d.thumb; l.w = d.w; l.h = d.h; drawPanels(); changed(); setStatus(d.frames + ' frames');
          } catch (e) { setStatus(e.message, true); }
          file.value = '';
        };
        const row = el('div', null, 'phantom-fb-field is-wide');
        row.append(el('span', f.label), mini(l.media ? 'Change' : 'Choose', 'Choose an animated GIF / WebP, or several pictures', () => file.click()), file);
        grid.append(row); return;
      }
      if (f.kind === 'font') {                   // the device font, or one of our own (added once, kept for every face)
        const pick = el('select'); const dev = el('option', 'Watch font'); dev.value = ''; pick.append(dev);
        for (const [id, name] of cat.fonts) { const o = el('option', name); o.value = id; pick.append(o); }
        const add = el('option', 'Add a font…'); add.value = '+'; pick.append(add);
        const addPics = el('option', 'Add a picture font…'); addPics.value = '++'; pick.append(addPics);
        pick.value = l[f.key] || '';
        // A picture font: one picture per character, each file named for its character (0.png, 1.png, colon.png).
        const pics = el('input'); pics.type = 'file'; pics.accept = 'image/png,image/webp,image/jpeg'; pics.multiple = true; pics.hidden = true;
        pics.onchange = async () => {
          const chosen = [...(pics.files || [])];
          if (!chosen.length) return;
          setStatus('Loading…');
          try {
            if (chosen.reduce((n, c) => n + c.size, 0) > 12 * 1024 * 1024) throw Error('Those pictures are too large (12 MB at most).');
            const files = await Promise.all(chosen.map(async c => ({name: c.name, data_b64: await b64(c)})));
            const d = await call({op: 'design_bitmap_font', files});
            cat.fonts = d.fonts; l[f.key] = d.id; drawPanels(); changed(); setStatus(d.characters + ' characters');
          } catch (e) { setStatus(e.message, true); }
          pics.value = '';
        };
        const file = upload('.ttf,.otf', 6, 'design_font', d => { cat.fonts = d.fonts; l[f.key] = d.id; drawPanels(); changed(); });
        pick.onchange = () => {
          if (pick.value === '+' || pick.value === '++') { const which = pick.value === '+' ? file : pics; pick.value = l[f.key] || ''; which.click(); return; }
          l[f.key] = pick.value; changed();
        };
        pick.dataset.key = f.key;
        const row = field(f.label, pick, true); row.append(file, pics); grid.append(row); return;
      }
      const input = control({...f, redraw: f.kind === 'opt' || f.kind === 'bool'}, l);
      grid.append(field(f.label, input, f.kind === 'str' || f.kind === 'expr'));
      if (f.key === 'text') {
        const tag = el('select'); const blank = el('option', 'Insert…'); blank.value = ''; tag.append(blank);
        for (const [value, text] of cat.tags) { const o = el('option', text); o.value = value; tag.append(o); }
        tag.onchange = () => {
          if (!tag.value) return;
          input.value = (input.value + '{' + tag.value + '}').slice(0, f.max); tag.value = '';
          input.dispatchEvent(new Event('input'));
        };
        grid.append(field('Data', tag, true));
      }
    }
    function drawProps() {
      const l = layer();
      const c = card(l ? types.get(l.type).name : 'Properties'); c.classList.add('phantom-fb-props');
      if (!l) return c;
      const t = types.get(l.type), grid = el('div', null, 'phantom-fb-grid'), shown = SHOW[l.type] || {};
      // quick tools for the selected part
      const quick = el('div', null, 'phantom-fb-actions');
      quick.append(mini('Copy', 'Duplicate this part', () => {
        if (design.layers.length >= (cat.max_layers || 40) || (l.type === 'hands')) return;
        const copy = JSON.parse(JSON.stringify(l)); copy.id = freshId(l.type); copy.name = (l.name + ' copy').slice(0, 30);
        if ('x' in copy) { copy.x = clamp(copy.x + 12, 0, FACE); copy.y = clamp(copy.y + 12, 0, FACE); }
        design.layers.splice(design.layers.indexOf(l) + 1, 0, copy); sel = copy.id; drawPanels(); changed();
      }), mini(l.locked ? 'Unlock' : 'Lock', 'Keep this part from being dragged', () => { l.locked = !l.locked; drawPanels(); changed(); }));
      if ('x' in l) quick.append(mini('Centre ↔', 'Centre across the face', () => { l.x = FACE / 2; drawPanels(); changed(); }),
        mini('Centre ↕', 'Centre up and down', () => { l.y = FACE / 2; drawPanels(); changed(); }));
      c.append(quick);
      const name = control({key: 'name', kind: 'str', max: 30}, l);
      name.addEventListener('input', () => { const n = root.querySelector('.phantom-fb-layer[data-id="' + l.id + '"] .phantom-fb-layer-name'); if (n) n.textContent = l.name; });
      grid.append(field('Name', name, true));
      for (const f of t.fields) if (!shown[f.key] || shown[f.key](l)) fieldFor(l, f, grid);
      if (t.accent) grid.append(field('Follow style', control({key: 'themed', kind: 'bool'}, l)));
      if (t.common) {
        section(grid, 'Transform');
        for (const f of cat.common) if (f.kind !== 'expr' && f.key !== 'tilt') fieldFor(l, f, grid);
        grid.append(field('Always-on', control({key: 'aod', kind: 'opt', options: cat.aod}, l)));
        section(grid, 'Motion');
        for (const f of cat.common) if (f.kind === 'expr') {
          fieldFor(l, f, grid);
          if (f.key === 'fx_angle') {            // ready-made formulas, dropped into the Turn by box
            const pick = el('select'); const blank = el('option', 'Ready-made…'); blank.value = ''; pick.append(blank);
            for (const [value, text] of cat.motions) { const o = el('option', text); o.value = value; pick.append(o); }
            pick.onchange = () => { if (!pick.value) return; const box_ = grid.querySelector('[data-key="' + exprTarget + '"]') || grid.querySelector('[data-key="fx_angle"]'); box_.value = pick.value; pick.value = ''; box_.dispatchEvent(new Event('change')); };
            grid.append(field('Formulas', pick, true));
          }
        }
        fieldFor(l, cat.common.find(f => f.key === 'tilt'), grid);
        section(grid, 'Group');                    // parts sharing a group name move and are drawn as one
        const names = [...new Set(design.layers.map(m => m.group).filter(Boolean))];
        const grp = control({key: 'group', kind: 'str', max: 12}, l);
        grp.setAttribute('list', 'phantomFbGroups'); grp.placeholder = 'none';
        grp.addEventListener('change', () => { l.group = l.group.toLowerCase().replace(/[^a-z0-9 ]/g, '').trim(); drawPanels(); });
        const listEl = el('datalist'); listEl.id = 'phantomFbGroups'; for (const n of names) { const o = el('option'); o.value = n; listEl.append(o); }
        const grow = field('Group', grp); grow.append(listEl); grid.append(grow);
        if (l.group) grid.append(field('Is the mask', control({key: 'mask', kind: 'bool'}, l)));
        if (l.group) {                             // the whole group turned, faded or sized as one, about its own middle
          design.groups = design.groups || [];
          let g = design.groups.find(x => x.name === l.group);
          if (!g) { g = {name: l.group, angle: 0, alpha: 100, scale: 100, fx_angle: '', fx_alpha: ''}; design.groups.push(g); }
          grid.append(field('Group turn', control({key: 'angle', kind: 'num', min: -360, max: 360}, g)),
            field('Group opacity %', control({key: 'alpha', kind: 'num', min: 0, max: 100}, g)),
            field('Group scale %', control({key: 'scale', kind: 'num', min: 10, max: 400}, g)),
            field('Group turn by', control({key: 'fx_angle', kind: 'expr', max: 200}, g), true),
            field('Group opacity by', control({key: 'fx_alpha', kind: 'expr', max: 200}, g), true));
        }
        if ((design.looks || []).length >= 2) {
          const look = el('select'); const all = el('option', 'Every look'); all.value = -1; look.append(all);
          design.looks.forEach((n, i) => { const o = el('option', n); o.value = i; look.append(o); });
          look.value = l.look; look.onchange = () => { l.look = Number(look.value); changed(); };
          grid.append(field('Look', look, true));
        }
      }
      if (t.rules) {                               // show/hide rule: when this part is on the face
        section(grid, 'Show');
        const rule = cat.rules.find(r => r[0] === l.rule) || cat.rules[0];
        const show = control({key: 'rule', kind: 'opt', options: cat.rules.map(r => [r[0], r[1]])}, l);
        show.addEventListener('change', () => { const r = cat.rules.find(x => x[0] === l.rule); if (r && r[2] === 'n') l.rule_n = r[3] > 100 ? (l.rule_n <= 100 ? 5000 : l.rule_n) : Math.min(l.rule_n, 100) || 20; drawPanels(); });
        grid.append(field('When', show, true));
        if (rule[2] === 'n') grid.append(field(rule[3] > 100 ? 'Steps' : 'Percent', control({key: 'rule_n', kind: 'num', min: 0, max: rule[3]}, l)));
        if (rule[2] === 'hours') grid.append(field('From hour', control({key: 'rule_from', kind: 'num', min: 0, max: 23}, l)), field('To hour', control({key: 'rule_to', kind: 'num', min: 0, max: 23}, l)));
        if (rule[2] === 'expr') grid.append(field('Formula', control({key: 'rule_expr', kind: 'expr', max: 200}, l), true));
      }
      c.append(grid); return c;
    }
    function drawActions() {
      const row = el('div', null, 'phantom-fb-actions');
      const save = btn('Save', async () => {
        save.disabled = true; setStatus('Saving…');
        try {
          const d = await call({op: 'design_save', design, new: isNew});
          design = d.design; isNew = false; dirty = false;
          if (!layer()) sel = design.layers.length ? design.layers[design.layers.length - 1].id : '';
          host.log?.('Watch: saved face ' + design.name); host.saved?.(d.face);
          status = 'Saved'; statusWarn = false; drawPanels();
        } catch (e) { save.disabled = false; setStatus(e.message, true); }
      });
      // Check: build, sign and run the watch face validator on the design as it stands (nothing is saved).
      const check = btn('Check', async () => {
        check.disabled = true; setStatus('Checking…');
        try { const d = await call({op: 'design_build', design}); setStatus('Passes the watch check · ' + Math.round(d.bytes / 1024) + ' KB'); }
        catch (e) { setStatus(e.message, true); }
        check.disabled = false;
      });
      const undo = mini('Undo', 'Undo (Ctrl/Cmd+Z on the face)', () => travel(-1)); undo.dataset.act = 'undo';
      const redo = mini('Redo', 'Redo', () => travel(1)); redo.dataset.act = 'redo';
      const close = btn('Close', () => {
        if (dirty && close.dataset.armed !== '1') { close.dataset.armed = '1'; close.textContent = 'Discard changes'; setTimeout(() => { if (!closed && close.isConnected) { close.dataset.armed = ''; close.textContent = 'Close'; } }, 4000); return; }
        destroy(); host.closed?.();
      });
      const s = el('span', status, 'phantom-fb-status' + (statusWarn ? ' is-warn' : '')); s.setAttribute('role', 'status'); s.title = status;
      // Export: the built, signed face file of the saved face, as a download.
      const exportBtn = mini('Export', 'Download the built face file (save first)', () => {
        const a = el('a'); a.href = API + '?export=' + encodeURIComponent(design.id); a.download = design.id + '.apk'; a.hidden = true;
        root.append(a); a.click(); a.remove(); setStatus('Building the face file…'); setTimeout(() => setStatus(''), 6000);
      });
      exportBtn.disabled = isNew || dirty;
      row.append(save, check, undo, redo, exportBtn, close);
      const wrap = el('div', null, 'phantom-fb-foot'); wrap.append(row, s); return wrap;
    }
    function drawPanels() {
      const top = root.parentNode ? root.parentNode.scrollTop : 0;
      const was = root.querySelector('.phantom-fb-layers'), listTop = was ? was.scrollTop : 0;
      root.replaceChildren(el('p', 'Face builder', 'phantom-right-label'), drawFace(), drawLayers(), drawProps(), drawActions());
      placeSel(); drawStyleTool(); drawLookTool(); syncHistory(); markLayers();
      if (prev.solo) refresh();                                              // Solo follows the selection
      if (root.parentNode) root.parentNode.scrollTop = top;
      // The Layers list stays where it was scrolled; a part picked on the face is brought into view if it is out of sight.
      const list = root.querySelector('.phantom-fb-layers'), row = list && list.querySelector('.is-selected');
      if (list) {
        list.scrollTop = listTop;
        if (row) {
          const at = row.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
          if (at < list.scrollTop || at + row.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = Math.max(0, at - (list.clientHeight - row.offsetHeight) / 2);
        }
      }
    }

    const fit = () => {
      const size = Math.max(160, Math.min(stage.clientHeight - 130, stage.clientWidth - 40, 520));
      wcase.style.width = wcase.style.height = size + 'px';
    };
    const sizer = new ResizeObserver(fit); sizer.observe(stage);
    more.addEventListener('toggle', fit);
    function destroy() {
      if (closed) return; closed = true;
      clearTimeout(timer); clearTimeout(histTimer); sizer.disconnect(); if (url) URL.revokeObjectURL(url);
      stage.remove(); root.remove();
    }
    drawPanels(); render();
    return {root, stage, destroy, get dirty() { return dirty; }};
  }

  styles();          // the Faces card's Edit button row is styled here too, so load with the page
  window.PhantomFaceBuilder = {open, b64};
})();
