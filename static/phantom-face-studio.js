/* Phantom face editor, the full screen (Rick 2026-11-25: "a full blown editor"): toolbar, layers tree, canvas with
   real-shape pointing, handles, snapping and keys, properties, run bar. Forked from the first builder below; the panels'
   field code is shared in spirit and kept identical where it was sound. Spec: /Users/rick/Projects/phantom/EDITOR-REBUILD.md
   --- original header: Phantom face builder (Rick 2026-11-24): our own Watch Face Studio-style tool, attached to the Phantom pane's Watch
   view. Center = the face on the watch (drag parts to place them, drag the corner to size them, arrow keys nudge);
   under it the test data (time, battery, style, always-on, steps, heart rate, notifications, weather, wrist tilt);
   right = Face, Layers, Properties. A face is a design: an ordered list of parts. The picture is always drawn by the
   server from the same generator that builds the installable face, so what shows here is what the watch gets.
   Opened by static/phantom-pane.js (New face / Edit); server side in api/phantom_face_builder.py. */
(function () {
  'use strict';
  if (window.PhantomFaceStudio) return;
  const API = '/api/biggy/pa/phantom/watch';
  const FACE = 450;
  const csrf = () => { try { return window.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { return ''; } };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const styles = () => {
    if (document.getElementById('phantomFaceStudioCss')) return;
    const link = document.createElement('link');
    link.id = 'phantomFaceStudioCss'; link.rel = 'stylesheet'; link.href = '/static/phantom-face-studio.css?v=20261125.3';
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
    let stylesOpen = false;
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
      dirty = true; rev++; drawPanels(); refresh();
    };
    const syncHistory = () => syncBar();

    // ================= the screen (Rick 2026-11-25 09:13, approved 09:14): the face is the workspace. Any element is picked
    // on the face and shows in a pane of its own controls at the top of the right sidebar; lists and functions run below
    // it in the sidebar and are never the way to find an element. Centre = toolbar / the face / run bar. ==================
    const stage = el('div', null, 'phantom-fs');
    const bar = el('div', null, 'phantom-fs-bar');
    const body = el('div', null, 'phantom-fs-body');
    const tree = el('div', null, 'phantom-fs-tree');
    const view = el('div', null, 'phantom-fs-view'); view.tabIndex = 0; view.setAttribute('aria-label', 'Face canvas');
    const wcase = el('div', null, 'phantom-watch phantom-fs-case');
    const img = el('img'); img.alt = 'Face preview'; img.draggable = false;
    const tint = el('canvas', null, 'phantom-fs-tint'); tint.width = tint.height = FACE;       // the part under the pointer, lit
    const over = el('div', null, 'phantom-fs-over');
    const chip = el('div', '', 'phantom-fs-chip'); chip.hidden = true;
    wcase.append(img, tint, over); view.append(wcase, chip);
    const runbar = el('div', null, 'phantom-fs-run');
    body.append(view); stage.append(bar, body, runbar);
    stage.__studio = {get map() { return map; }, get design() { return design; }, get picks() { return [...picks]; }, get sel() { return sel; }, get maps() { return mapCount; }, get fresh() { return current(); }};      // for the checks

    // ---- selection: sel is the main part, picks every selected part
    sel = '';                                      // opens on the face itself: its own settings, nothing selected
    const picks = new Set();
    const picked = () => design.layers.filter(l => picks.has(l.id));
    const select = (id, add) => {
      if (!id) { picks.clear(); sel = ''; }
      else if (add) { if (picks.has(id) && picks.size > 1) { picks.delete(id); sel = [...picks].pop(); } else { picks.add(id); sel = id; } }
      else { picks.clear(); picks.add(id); sel = id; }
      drawPanels();
    };

    // ---- the map of the face: which part is drawn on top at every point, each part's drawn box and words
    let map = null, mapTimer = 0, mapSeq = 0, mapCount = 0, shot = null;
    let rev = 0, mapRev = -1;                      // the design's change count, and the count the map was drawn at
    const current = () => !!map && mapRev === rev; // the map shows the design as it is now (not a moment ago)
    const isShown = l => !l.hidden && (!map || l.id in map.parts);
    const mapSoon = () => { clearTimeout(mapTimer); mapTimer = setTimeout(loadMap, 260); };
    const loadMap = async () => {
      if (closed || drag) { if (drag) mapSoon(); return; }
      const mine = ++mapSeq, asked = rev;
      try {
        const d = await call({op: 'design_map', design, at: [Math.floor(prev.min / 60), prev.min % 60, 32], battery: prev.battery, ambient: prev.ambient, style: prev.style, look: prev.look, data: prev.data});
        // decoded here, not fetched: the page's own security policy does not allow fetching a data: address
        const raw = atob(d.map_b64), bytes = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
        const bmp = await createImageBitmap(new Blob([bytes], {type: 'image/png'}));
        if (mine !== mapSeq || closed) return;
        if (asked !== rev) { mapSoon(); return; }  // the design changed while this was being drawn: it would mislead
        const c = document.createElement('canvas'); c.width = c.height = FACE;
        const g = c.getContext('2d', {willReadFrequently: true}); g.imageSmoothingEnabled = false; g.drawImage(bmp, 0, 0, FACE, FACE);
        const px = g.getImageData(0, 0, FACE, FACE).data, ids = new Uint8Array(FACE * FACE);
        for (let i = 0; i < ids.length; i++) ids[i] = px[i * 4];
        map = {order: d.order, parts: d.parts, ids}; mapRev = asked; mapCount++; moved.clear(); thumbs.clear();
        shot = null;
        if (img.complete && img.naturalWidth) { const s = document.createElement('canvas'); s.width = s.height = FACE; s.getContext('2d').drawImage(img, 0, 0, FACE, FACE); shot = s; }
        drawTree(); drawHead(); placeSel(); paintTint();
      } catch (_) { if (!closed && mine === mapSeq) { clearTimeout(mapTimer); mapTimer = setTimeout(loadMap, 1500); } }      // ask again: the editor points by this map
    };
    const idAt = (x, y) => { if (!current() || x < 0 || y < 0 || x >= FACE || y >= FACE) return ''; const n = map.ids[Math.floor(y) * FACE + Math.floor(x)]; return n ? map.order[n - 1] : ''; };

    // ---- geometry: a part's box on the face [left, top, width, height, round] as the design places it
    const SIZED = {image: 1, shape: 1, anim: 1, photo: 1, text: 1, time: 1, ring: 1, button: 1, complication: 1, gauge: 1, wff: 1, wtext: 1, wpic: 1, wshape: 1};
    const box = l => {
      let b = null;
      if (l.type === 'text' && l.curve !== 'none') { const R = l.curve_r + l.size; b = [l.x - R, l.y - R, 2 * R, 2 * R, true]; }
      else if (l.type === 'text' || l.type === 'time') { const h = l.size * 1.3; b = [l.x - l.width / 2, l.y - h / 2, l.width, h, false]; }
      else if (l.type === 'complication' && l.kind === 'LONG_TEXT') b = [l.x - l.w / 2, l.y - l.r, l.w, 2 * l.r, false];
      else if (l.type === 'ring' || l.type === 'complication' || l.type === 'button') b = [l.x - l.r, l.y - l.r, 2 * l.r, 2 * l.r, true];
      else if (l.type === 'gauge' && l.style === 'bar') b = [l.x - l.w / 2, l.y - l.thickness / 2, l.w, l.thickness, false];
      else if (l.type === 'gauge') { const R = l.r + l.thickness / 2; b = [l.x - R, l.y - R, 2 * R, 2 * R, true]; }
      else if (['image', 'shape', 'anim', 'photo'].concat(IMPORTED).includes(l.type)) b = [l.x - l.w / 2, l.y - l.h / 2, l.w, l.h, l.type === 'shape' && (l.kind === 'ellipse' || l.kind === 'arc')];
      if (b && l.scale && l.scale !== 100) { const k = l.scale / 100, cx = b[0] + b[2] / 2, cy = b[1] + b[3] / 2; b = [cx - b[2] * k / 2, cy - b[3] * k / 2, b[2] * k, b[3] * k, b[4]]; }
      return b;
    };
    // The box to outline: what the part really draws now when the map knows it and the part has not been moved since.
    const outline = l => {
      const b = box(l), m = map && map.parts[l.id];
      if (m && current() && !(l.angle % 360)) return [m.box[0], m.box[1], m.box[2] - m.box[0], m.box[3] - m.box[1], false];
      return b;
    };
    const moved = new Set();                      // parts changed since the map was drawn: their drawn box is out of date
    const big = b => b && b[2] * b[3] > 0.55 * FACE * FACE;
    const under = (x, y) => {                     // every drawn part whose box holds the point, top first
      const out = [];
      for (let i = design.layers.length - 1; i >= 0; i--) {
        const l = design.layers[i], b = !l.locked && isShown(l) ? outline(l) : null;
        if (b && x >= b[0] && x <= b[0] + b[2] && y >= b[1] && y <= b[1] + b[3]) out.push(l);
      }
      return out;
    };
    const pickAt = (x, y) => {                    // the part a click means: what is really drawn at that point
      const top = design.layers.find(l => l.id === idAt(x, y) && !l.locked), all = under(x, y);
      if (top && !big(outline(top))) return top;
      if (current()) {                             // on a background: a small tight part (words, between their letters) still wins
        const area = l => { const b = outline(l); return b[2] * b[3]; };
        const tight = all.filter(l => area(l) < 4000).sort((p, q) => area(p) - area(q))[0];
        return tight || top || null;
      }
      const small = all.filter(l => !big(outline(l)));   // no current map yet: go by where the design places things
      return small[0] || all[0] || null;
    };

    // ---- hover: the part under the pointer is lit (its real drawing) and named
    let hot = '';
    const paintTint = () => {
      const g = tint.getContext('2d'); g.clearRect(0, 0, FACE, FACE);
      if (!hot || !current() || drag) return;
      const n = map.order.indexOf(hot) + 1; if (!n) return;
      const hb = map.parts[hot].box;                // a background is named, not lit: lighting it would wash the whole face
      if ((hb[2] - hb[0]) * (hb[3] - hb[1]) > 0.55 * FACE * FACE) return;
      const d = g.createImageData(FACE, FACE), p = d.data, ids = map.ids;
      for (let i = 0; i < ids.length; i++) if (ids[i] === n) { p[i * 4] = 117; p[i * 4 + 1] = 240; p[i * 4 + 2] = 181; p[i * 4 + 3] = 120; }
      g.putImageData(d, 0, 0);
    };
    const setHot = (l, e) => {
      const id = l ? l.id : '';
      if (id !== hot) { hot = id; paintTint(); for (const r of tree.querySelectorAll('.phantom-fs-row')) r.classList.toggle('is-hot', r.dataset.id === hot); }
      chip.hidden = !l;
      if (l && e) {
        const words = map && map.parts[l.id] && map.parts[l.id].words;
        chip.textContent = l.name + (words && !l.name.includes(words) ? '  ·  ' + words : '');
        const r = view.getBoundingClientRect();
        chip.style.left = Math.min(r.width - 150, e.clientX - r.left + view.scrollLeft + 14) + 'px'; chip.style.top = (e.clientY - r.top + view.scrollTop + 16) + 'px';
      }
    };

    // ---- selection outline, handles, guides
    const HANDLES = [['nw', 0, 0], ['n', .5, 0], ['ne', 1, 0], ['e', 1, .5], ['se', 1, 1], ['s', .5, 1], ['sw', 0, 1], ['w', 0, .5]];
    const pct = v => (v / FACE * 100) + '%';
    const placeSel = () => {
      for (const n of [...over.querySelectorAll('.phantom-fs-sel')]) n.remove();
      for (const l of picked()) {
        if (l.hidden) continue;
        const b = outline(l) || [0, 0, FACE, FACE, true];
        const s = el('div', null, 'phantom-fs-sel' + (b[4] ? ' is-round' : '') + (l.id === sel ? ' is-main' : ''));
        s.style.left = pct(b[0]); s.style.top = pct(b[1]); s.style.width = pct(b[2]); s.style.height = pct(b[3]);
        if (l.angle % 360) s.style.transform = 'rotate(' + l.angle + 'deg)';
        if (l.id === sel && picks.size === 1 && !l.locked && SIZED[l.type] && outline(l)) {
          for (const [name, hx, hy] of HANDLES) {
            const h = el('div', null, 'phantom-fs-handle is-' + name); h.dataset.handle = name; h.style.left = (hx * 100) + '%'; h.style.top = (hy * 100) + '%'; s.append(h);
          }
          if ('angle' in l) { const r = el('div', null, 'phantom-fs-handle is-turn'); r.dataset.handle = 'turn'; r.title = 'Drag to turn'; s.append(r); }
        }
        over.append(s);
      }
    };
    const guides = lines => {
      for (const n of [...over.querySelectorAll('.phantom-fs-guide')]) n.remove();
      for (const [axis, v] of lines) { const g = el('div', null, 'phantom-fs-guide is-' + axis); g.style[axis === 'x' ? 'left' : 'top'] = pct(v); over.append(g); }
    };

    const setInput = (key, value) => { const i = root.querySelector('.phantom-fb-props [data-key="' + key + '"]'); if (i && document.activeElement !== i) i.value = value; };
    const changed = () => { dirty = true; rev++; setStatus(''); placeSel(); refresh(); remember(); syncBar(); };

    // ---- moving, sizing, turning
    let drag = null, moreOpen = false, beneathTimer = 0;
    const point = e => { const r = over.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * FACE, (e.clientY - r.top) / r.height * FACE]; };
    const snapTargets = () => {
      const xs = [0, FACE / 2, FACE], ys = [0, FACE / 2, FACE];
      for (const l of design.layers) {
        if (picks.has(l.id) || !isShown(l)) continue;
        const b = outline(l); if (!b || big(b)) continue;
        xs.push(b[0], b[0] + b[2] / 2, b[0] + b[2]); ys.push(b[1], b[1] + b[3] / 2, b[1] + b[3]);
      }
      return [xs, ys];
    };
    const moveBy = (dx, dy) => {
      for (const l of picked()) {
        if (!('x' in l) || l.locked) continue;
        const mates = l.group ? design.layers.filter(m => m.group === l.group && 'x' in m && !m.locked && !picks.has(m.id)) : [];
        for (const m of [l, ...mates]) { m.x = clamp(Math.round(m.x + dx), -FACE, 2 * FACE); m.y = clamp(Math.round(m.y + dy), -FACE, 2 * FACE); moved.add(m.id); }
      }
      const l = layer(); if (l && 'x' in l) { setInput('x', l.x); setInput('y', l.y); }
      changed();
    };
    const dragMove = (x, y, free) => {
      const l = layer(); if (!l || !('x' in l)) return;
      let nx = Math.round(x + drag.dx), ny = Math.round(y + drag.dy);
      const lines = [];
      if (!free) {
        const b = box(l) || [l.x, l.y, 0, 0], [xs, ys] = drag.snap, w = b[2], h = b[3];
        let bestX = 5, bestY = 5, sx = null, sy = null;
        for (const off of [-w / 2, 0, w / 2]) for (const t of xs) { const d = Math.abs(nx + off - t); if (d < bestX) { bestX = d; sx = [t - off, t]; } }
        for (const off of [-h / 2, 0, h / 2]) for (const t of ys) { const d = Math.abs(ny + off - t); if (d < bestY) { bestY = d; sy = [t - off, t]; } }
        if (sx) { nx = Math.round(sx[0]); lines.push(['x', sx[1]]); }
        if (sy) { ny = Math.round(sy[0]); lines.push(['y', sy[1]]); }
      }
      guides(lines);
      if (nx !== l.x || ny !== l.y) moveBy(nx - l.x, ny - l.y);
    };
    // Sizing by a handle: what "bigger" means depends on the part. Imported parts keep their shape and are scaled.
    const dragSize = (x, y, e) => {
      const l = layer(), s = drag.start; if (!l) return;
      const set = (k, v, lo, hi) => { l[k] = clamp(Math.round(v), lo, hi); setInput(k, l[k]); };
      const a = -(l.angle || 0) * Math.PI / 180, rx = (x - s.cx) * Math.cos(a) - (y - s.cy) * Math.sin(a), ry = (x - s.cx) * Math.sin(a) + (y - s.cy) * Math.cos(a);
      const h = drag.handle, wide = /e|w/.test(h), tall = /n|s/.test(h);
      const dx = Math.max(1, Math.abs(rx)), dy = Math.max(1, Math.abs(ry));
      const k = Math.hypot(wide ? dx : 0, tall ? dy : 0) / Math.max(1, Math.hypot(wide ? s.w / 2 : 0, tall ? s.h / 2 : 0));
      if (IMPORTED.includes(l.type) || l.type === 'complication' && l.kind !== 'LONG_TEXT') { if (IMPORTED.includes(l.type)) set('scale', s.scale * k, 10, 400); else set('r', s.r * k, 16, 120); }
      else if (['image', 'shape', 'anim', 'photo'].includes(l.type)) {
        const keep = l.type !== 'shape' ? !e.altKey && wide && tall : e.shiftKey;
        if (keep) { set('w', s.lw * k, 2, 900); set('h', s.lh * k, 2, 900); }
        else { if (wide) set('w', 2 * dx / (s.scale / 100), 2, 900); if (tall) set('h', 2 * dy / (s.scale / 100), 2, 900); }
      } else if (l.type === 'text' && l.curve !== 'none') set('curve_r', Math.hypot(dx, dy) / Math.SQRT2 - l.size, 20, 225);
      else if (l.type === 'text' || l.type === 'time') { if (wide) set('width', 2 * dx, 20, FACE); if (tall) set('size', 2 * dy / 1.3, 8, 180); }
      else if (l.type === 'gauge' && l.style === 'bar') { if (wide) set('w', 2 * dx, 10, FACE); if (tall) set('thickness', 2 * dy, 1, 60); }
      else if (l.type === 'complication') { if (wide) set('w', 2 * dx, 60, FACE); if (tall) set('r', dy, 16, 120); }
      else set('r', Math.max(wide ? dx : 0, tall ? dy : 0), l.type === 'gauge' ? 8 : l.type === 'ring' ? 4 : 24, l.type === 'gauge' ? 222 : l.type === 'ring' ? 225 : 120);
      changed();
    };
    const dragTurn = (x, y, e) => {
      const l = layer(), s = drag.start; if (!l) return;
      let deg = Math.round(Math.atan2(x - s.cx, -(y - s.cy)) * 180 / Math.PI);
      if (!e.altKey) for (const t of [-180, -135, -90, -45, 0, 45, 90, 135, 180]) if (Math.abs(deg - t) <= 3) deg = t;
      l.angle = clamp(deg, -360, 360); setInput('angle', l.angle); changed();
    };
    over.onpointerdown = e => {
      if (e.button !== 0) return;
      closeMenu(); view.focus({preventScroll: true});
      clearTimeout(beneathTimer);
      const [x, y] = point(e), handle = e.target.dataset && e.target.dataset.handle, l0 = layer();
      e.preventDefault();
      if (handle && l0) {
        const b = box(l0) || [0, 0, FACE, FACE];
        drag = {id: e.pointerId, handle, start: {cx: b[0] + b[2] / 2, cy: b[1] + b[3] / 2, w: b[2], h: b[3], lw: l0.w, lh: l0.h, r: l0.r, scale: l0.scale || 100}};
        over.setPointerCapture(e.pointerId); setHot(null); return;
      }
      let l = pickAt(x, y);
      if (e.altKey) { const all = under(x, y), i = all.findIndex(m => m.id === sel); if (all.length) l = all[(i + 1) % all.length]; }      // Alt: straight to the part beneath
      if (!l) {                                    // empty face: start a box to select several
        if (!e.shiftKey) select('');
        drag = {id: e.pointerId, band: [x, y], add: e.shiftKey}; over.setPointerCapture(e.pointerId); return;
      }
      if (e.shiftKey) { select(l.id, true); return; }
      if (!picks.has(l.id) && big(outline(l))) {   // on a background: a click picks it, a drag draws a box to select several
        drag = {id: e.pointerId, band: [x, y], add: false, tap: l.id}; over.setPointerCapture(e.pointerId); return;
      }
      const fresh = !picks.has(l.id);
      if (fresh) select(l.id);
      else if (sel !== l.id) { sel = l.id; drawPanels(); }
      if (!('x' in l) || fresh && big(outline(l))) return;       // a background is picked by the first click, moved only once picked
      drag = {id: e.pointerId, dx: l.x - x, dy: l.y - y, snap: snapTargets(), from: [x, y], live: false, beneath: false};      // a plain click never jumps to another part; Alt-click goes to the one beneath
      over.setPointerCapture(e.pointerId); setHot(null);
    };
    over.onpointermove = e => {
      const [x, y] = point(e);
      if (!drag) { const l = pickAt(x, y); over.classList.toggle('is-move', !!l && picks.has(l.id)); setHot(l, e); return; }
      if (drag.id !== e.pointerId) return;
      if (drag.band) {
        const [x0, y0] = drag.band; let b = over.querySelector('.phantom-fs-band');
        if (!b) { b = el('div', null, 'phantom-fs-band'); over.append(b); }
        b.style.left = pct(Math.min(x, x0)); b.style.top = pct(Math.min(y, y0)); b.style.width = pct(Math.abs(x - x0)); b.style.height = pct(Math.abs(y - y0));
        drag.to = [x, y];
      } else if (drag.handle === 'turn') dragTurn(x, y, e);
      else if (drag.handle) dragSize(x, y, e);
      else { if (!drag.live && Math.hypot(x - drag.from[0], y - drag.from[1]) < 2) return; drag.live = true; dragMove(x, y, e.altKey); }
    };
    over.onpointerup = over.onpointercancel = e => {
      if (!drag || drag.id !== e.pointerId) return;
      const d = drag; drag = null; guides([]);
      if (d.beneath && !d.live) {                  // after a moment, so the second click of a double-click does not do it
        clearTimeout(beneathTimer);
        beneathTimer = setTimeout(() => {
          if (closed || drag) return;
          const all = under(d.from[0], d.from[1]), small = all.filter(l => !big(outline(l))), ring = small.length > 1 ? small : all;
          const i = ring.findIndex(l => l.id === sel);
          if (ring.length > 1 && i >= 0) select(ring[(i + 1) % ring.length].id);
        }, 320);
      }
      const band = over.querySelector('.phantom-fs-band'); if (band) band.remove();
      if (d.band && d.to && Math.hypot(d.to[0] - d.band[0], d.to[1] - d.band[1]) > 4) {
        const x0 = Math.min(d.band[0], d.to[0]), x1 = Math.max(d.band[0], d.to[0]), y0 = Math.min(d.band[1], d.to[1]), y1 = Math.max(d.band[1], d.to[1]);
        if (!d.add) picks.clear();
        for (const l of design.layers) { const b = !l.locked && isShown(l) ? outline(l) : null; if (b && !big(b) && b[0] < x1 && b[0] + b[2] > x0 && b[1] < y1 && b[1] + b[3] > y0) { picks.add(l.id); sel = l.id; } }
        if (!picks.size) sel = '';
        drawPanels();
      } else if (d.band && d.tap) select(d.tap);
      mapSoon();
    };
    over.onpointerleave = () => { if (!drag) setHot(null); };
    over.ondblclick = e => {                       // words edited in place
      clearTimeout(beneathTimer);
      const [x, y] = point(e), l = pickAt(x, y);
      if (!l || !('text' in l) || l.locked) return;
      select(l.id);
      const b = outline(l) || box(l), i = el('input', null, 'phantom-fs-inline'); i.type = 'text'; i.maxLength = 120; i.value = l.text; i.spellcheck = false;
      i.style.left = pct(Math.max(0, b[0] - 20)); i.style.top = pct(b[1]); i.style.width = pct(Math.min(FACE, b[2] + 40));
      let over_ = false;
      const done = keep => { if (over_) return; over_ = true; if (keep && i.value !== l.text) { l.text = i.value; setInput('text', l.text); changed(); mapSoon(); } i.remove(); view.focus({preventScroll: true}); };
      i.onkeydown = ev => { ev.stopPropagation(); if (ev.key === 'Enter') done(true); if (ev.key === 'Escape') done(false); };
      i.onblur = () => done(true); i.onpointerdown = ev => ev.stopPropagation(); i.ondblclick = ev => ev.stopPropagation();
      over.append(i); i.focus(); i.select();
    };

    // ---- actions on the selection (toolbar, keys, right-click menu)
    let clip = [];
    const act = {
      undo: () => travel(-1), redo: () => travel(1),
      del: () => { if (!picks.size) return; design.layers = design.layers.filter(l => !picks.has(l.id) || l.locked); picks.clear(); sel = ''; drawPanels(); changed(); mapSoon(); },
      copy: () => { clip = picked().map(l => JSON.stringify(l)); syncBar(); },
      paste: (shift = 12) => {
        if (!clip.length) return;
        const made = [];
        for (const text of clip) {
          const l = JSON.parse(text);
          if (design.layers.length >= (cat.max_layers || 40) || l.type === 'hands' && design.layers.filter(m => m.type === 'hands').length >= (cat.max_hands || 3) || l.type === 'photo' && design.layers.some(m => m.type === 'photo')) continue;
          l.id = freshId(l.type); if (design.layers.some(m => m.name === l.name)) l.name = (l.name + ' copy').slice(0, 30);
          if ('x' in l) { l.x = clamp(l.x + shift, 0, FACE); l.y = clamp(l.y + shift, 0, FACE); }
          design.layers.push(l); made.push(l.id);
        }
        if (!made.length) return;
        picks.clear(); for (const id of made) picks.add(id); sel = made[made.length - 1]; drawPanels(); changed(); mapSoon();
      },
      dup: () => { const keep = clip; act.copy(); act.paste(12); clip = keep; syncBar(); },
      group: () => {
        const ls = picked().filter(l => 'group' in l); if (ls.length < 2) return;
        let n = 1; while (design.layers.some(l => l.group === 'group ' + n)) n++;
        for (const l of ls) l.group = 'group ' + n; drawPanels(); changed();
      },
      ungroup: () => { const names = new Set(picked().map(l => l.group).filter(Boolean)); if (!names.size) return; for (const l of design.layers) if (names.has(l.group)) { l.group = ''; l.mask = false; } drawPanels(); changed(); },
      order: how => {
        const ids = new Set(picks); if (!ids.size) return;
        const a = design.layers, mine = a.filter(l => ids.has(l.id)), rest = a.filter(l => !ids.has(l.id));
        if (how === 'front') design.layers = rest.concat(mine);
        else if (how === 'back') design.layers = mine.concat(rest);
        else {
          const by = how === 'up' ? 1 : -1, order = by > 0 ? [...a].reverse() : [...a];
          for (const l of order) { if (!ids.has(l.id)) continue; const i = a.indexOf(l), j = i + by; if (j < 0 || j >= a.length || ids.has(a[j].id)) continue; a.splice(i, 1); a.splice(j, 0, l); }
        }
        drawPanels(); changed(); mapSoon();
      },
      align: how => {
        const ls = picked().filter(l => 'x' in l && !l.locked && box(l)); if (!ls.length) return;
        const bs = ls.map(box), one = ls.length === 1;
        const x0 = one ? 0 : Math.min(...bs.map(b => b[0])), x1 = one ? FACE : Math.max(...bs.map(b => b[0] + b[2]));
        const y0 = one ? 0 : Math.min(...bs.map(b => b[1])), y1 = one ? FACE : Math.max(...bs.map(b => b[1] + b[3]));
        ls.forEach((l, i) => {
          const b = bs[i];
          if (how === 'left') l.x += Math.round(x0 - b[0]); if (how === 'right') l.x += Math.round(x1 - b[0] - b[2]); if (how === 'centre') l.x += Math.round((x0 + x1) / 2 - b[0] - b[2] / 2);
          if (how === 'top') l.y += Math.round(y0 - b[1]); if (how === 'bottom') l.y += Math.round(y1 - b[1] - b[3]); if (how === 'middle') l.y += Math.round((y0 + y1) / 2 - b[1] - b[3] / 2);
        });
        if ((how === 'spread-x' || how === 'spread-y') && ls.length > 2) {
          const k = how === 'spread-x' ? 'x' : 'y', sorted = [...ls].sort((p, q) => p[k] - q[k]), a = sorted[0][k], z = sorted[sorted.length - 1][k];
          sorted.forEach((l, i) => { l[k] = Math.round(a + (z - a) * i / (sorted.length - 1)); });
        }
        drawPanels(); changed(); mapSoon();
      },
      hide: () => { const ls = picked(); if (!ls.length) return; const to = !ls.every(l => l.hidden); for (const l of ls) l.hidden = to; drawPanels(); changed(); mapSoon(); },
      lock: () => { const ls = picked(); if (!ls.length) return; const to = !ls.every(l => l.locked); for (const l of ls) l.locked = to; drawPanels(); changed(); },
      all: () => { picks.clear(); for (const l of design.layers) if (isShown(l) && !l.locked && !big(outline(l))) { picks.add(l.id); sel = l.id; } drawPanels(); }
    };
    view.onkeydown = e => {
      if (e.target !== view) return;
      const k = e.key.toLowerCase(), mod = e.metaKey || e.ctrlKey;
      if (mod && k === 'z') { e.preventDefault(); travel(e.shiftKey ? 1 : -1); return; }
      if (mod && k === 'y') { e.preventDefault(); travel(1); return; }
      if (mod && k === 'c') { e.preventDefault(); act.copy(); return; }
      if (mod && k === 'v') { e.preventDefault(); act.paste(); return; }
      if (mod && k === 'd') { e.preventDefault(); act.dup(); return; }
      if (mod && k === 'g') { e.preventDefault(); e.shiftKey ? act.ungroup() : act.group(); return; }
      if (mod && k === 'a') { e.preventDefault(); act.all(); return; }
      if (k === 'delete' || k === 'backspace') { e.preventDefault(); act.del(); return; }
      if (k === 'escape') { e.preventDefault(); e.stopPropagation(); closeMenu(); select(''); return; }      // not the pane's own Escape
      const step = {arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1]}[k];
      if (!step || !picks.size) return;
      e.preventDefault();
      const n = e.shiftKey ? 10 : 1; moveBy(step[0] * n, step[1] * n); mapSoon();
    };

    // ---- right-click menu
    let menu = null;
    const closeMenu = () => { if (menu) { menu.remove(); menu = null; } };
    over.oncontextmenu = e => {
      e.preventDefault(); closeMenu();
      const [x, y] = point(e), l = pickAt(x, y);
      if (l && !picks.has(l.id)) select(l.id);
      if (!picks.size) return;
      menu = el('div', null, 'phantom-fs-menu');
      const item = (text, run, off) => { const b = el('button', text); b.type = 'button'; b.disabled = !!off; b.onclick = () => { closeMenu(); run(); }; menu.append(b); };
      const cur = layer(), many = picks.size > 1;
      item('Duplicate', act.dup); item('Copy', act.copy); item('Paste', () => act.paste(), !clip.length); item('Delete', act.del);
      menu.append(el('hr'));
      item('Bring to front', () => act.order('front')); item('Bring forward', () => act.order('up')); item('Send backward', () => act.order('down')); item('Send to back', () => act.order('back'));
      menu.append(el('hr'));
      item(cur && cur.hidden ? 'Show' : 'Hide', act.hide); item(cur && cur.locked ? 'Unlock' : 'Lock', act.lock);
      item('Group', act.group, !many); item('Ungroup', act.ungroup, !picked().some(m => m.group));
      menu.append(el('hr'));
      item(prev.solo ? 'Leave solo' : 'Show alone', () => { prev.solo = !prev.solo; drawRun(); refresh(); }, many);
      const r = view.getBoundingClientRect();
      menu.style.left = (e.clientX - r.left + view.scrollLeft) + 'px'; menu.style.top = (e.clientY - r.top + view.scrollTop) + 'px';
      view.append(menu);
    };

    // ---- zoom
    let zoom = 1, baseSize = 420;
    const fit = () => {
      baseSize = Math.max(200, Math.min(view.clientHeight - 36, view.clientWidth - 36, 760));
      const s = Math.round(baseSize * zoom); wcase.style.width = wcase.style.height = s + 'px';
      wcase.style.margin = s < view.clientHeight - 20 ? 'auto' : '18px auto';
    };
    const setZoom = z => { zoom = clamp(Math.round(z * 100) / 100, 0.5, 4); fit(); syncBar(); };
    view.addEventListener('wheel', e => { if (!(e.ctrlKey || e.metaKey)) return; e.preventDefault(); setZoom(zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1)); }, {passive: false});
    const sizer = new ResizeObserver(fit); sizer.observe(view);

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
      slider('Battery', 0, 100, prev.battery, v => v + '%', v => { prev.battery = v; }), styleTool, lookTool);
    // The rest of the test data: closed until asked for.
    const more = el('details', null, 'phantom-fb-more'); more.append(el('summary', 'Test data'));
    const grid2 = el('div', null, 'phantom-fb-tools');
    const D = prev.data;
    grid2.append(slider('Steps', 0, 15000, D.steps, v => String(v), v => { D.steps = v; }, 'is-narrow'), slider('Heart', 40, 190, D.heart, v => v + ' bpm', v => { D.heart = v; }, 'is-narrow'),
      slider('Unread', 0, 9, D.unread, v => String(v), v => { D.unread = v; }, 'is-narrow'), slider('Temp', -10, 110, D.temp, v => v + '°', v => { D.temp = v; }, 'is-narrow'),
      slider('Tilt X', -90, 90, D.tiltx, v => v + '°', v => { D.tiltx = v; }, 'is-narrow'), slider('Tilt Y', -90, 90, D.tilty, v => v + '°', v => { D.tilty = v; }, 'is-narrow'),
      toggle('Charging', () => D.charging, v => { D.charging = v ? 1 : 0; }), toggle('Daytime', () => D.day, v => { D.day = v ? 1 : 0; }));
    more.append(grid2);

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
          solo: prev.solo && picks.size === 1 ? sel : prev.takers ? design.layers.filter(l => l.themed && !l.hidden).map(l => l.id) : null}, host.signal);
        if (!r.ok) throw Error('preview');
        const solo = prev.solo || prev.takers;
        const blob = await r.blob();
        if (mine !== seq || closed) return;
        const next = URL.createObjectURL(blob);
        img.src = next; if (url) URL.revokeObjectURL(url); url = next;
        if (!solo) mapSoon();
      } catch (_) { /* the next change draws again */ }
    };
    // every redraw of the face (a change to the design, or to what is shown: time, data, colour, view) outdates the map
    const refresh = () => { rev++; clearTimeout(timer); timer = setTimeout(render, 90); };


    // ---- right column: the selected part's properties, or the face's own settings when nothing is selected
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
        i = el('input'); i.type = 'color'; i.value = obj[f.key]; i.setAttribute('list', 'phantomFsColours'); i.oninput = () => { obj[f.key] = i.value; changed(); };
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
      const s = statusEl && bar.querySelector('.phantom-fb-status'); if (s) { s.textContent = text; s.title = text; s.classList.toggle('is-warn', statusWarn); }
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
        section(grid, 'Turn, fade, size');
        for (const f of cat.common) if (f.kind !== 'expr' && f.key !== 'tilt') fieldFor(l, f, grid);
        grid.append(field('Always-on', control({key: 'aod', kind: 'opt', options: cat.aod}, l)));
        const moreBox = el('details', null, 'phantom-fb-more phantom-fb-fold'); moreBox.open = moreOpen; moreBox.ontoggle = () => { moreOpen = moreBox.open; };
        moreBox.append(el('summary', 'Motion, group, look')); const mgrid = el('div', null, 'phantom-fb-grid'); moreBox.append(mgrid);
        section(mgrid, 'Motion');
        for (const f of cat.common) if (f.kind === 'expr') {
          fieldFor(l, f, mgrid);
          if (f.key === 'fx_angle') {            // ready-made formulas, dropped into the Turn by box
            const pick = el('select'); const blank = el('option', 'Ready-made…'); blank.value = ''; pick.append(blank);
            for (const [value, text] of cat.motions) { const o = el('option', text); o.value = value; pick.append(o); }
            pick.onchange = () => { if (!pick.value) return; const box_ = mgrid.querySelector('[data-key="' + exprTarget + '"]') || mgrid.querySelector('[data-key="fx_angle"]'); box_.value = pick.value; pick.value = ''; box_.dispatchEvent(new Event('change')); };
            mgrid.append(field('Formulas', pick, true));
          }
        }
        fieldFor(l, cat.common.find(f => f.key === 'tilt'), mgrid);
        section(mgrid, 'Group');                    // parts sharing a group name move and are drawn as one
        const names = [...new Set(design.layers.map(m => m.group).filter(Boolean))];
        const grp = control({key: 'group', kind: 'str', max: 12}, l);
        grp.setAttribute('list', 'phantomFbGroups'); grp.placeholder = 'none';
        grp.addEventListener('change', () => { l.group = l.group.toLowerCase().replace(/[^a-z0-9 ]/g, '').trim(); drawPanels(); });
        const listEl = el('datalist'); listEl.id = 'phantomFbGroups'; for (const n of names) { const o = el('option'); o.value = n; listEl.append(o); }
        const grow = field('Group', grp); grow.append(listEl); mgrid.append(grow);
        if (l.group) mgrid.append(field('Is the mask', control({key: 'mask', kind: 'bool'}, l)));
        if (l.group) {                             // the whole group turned, faded or sized as one, about its own middle
          design.groups = design.groups || [];
          let g = design.groups.find(x => x.name === l.group);
          if (!g) { g = {name: l.group, angle: 0, alpha: 100, scale: 100, fx_angle: '', fx_alpha: ''}; design.groups.push(g); }
          mgrid.append(field('Group turn', control({key: 'angle', kind: 'num', min: -360, max: 360}, g)),
            field('Group opacity %', control({key: 'alpha', kind: 'num', min: 0, max: 100}, g)),
            field('Group scale %', control({key: 'scale', kind: 'num', min: 10, max: 400}, g)),
            field('Group turn by', control({key: 'fx_angle', kind: 'expr', max: 200}, g), true),
            field('Group opacity by', control({key: 'fx_alpha', kind: 'expr', max: 200}, g), true));
        }
        if ((design.looks || []).length >= 2) {
          const look = el('select'); const all = el('option', 'Every look'); all.value = -1; look.append(all);
          design.looks.forEach((n, i) => { const o = el('option', n); o.value = i; look.append(o); });
          look.value = l.look; look.onchange = () => { l.look = Number(look.value); changed(); };
          mgrid.append(field('Look', look, true));
        }
        grid.append(moreBox);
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

    // ---- layers: a tree of the parts, top of the list drawn on top
    let treeFind = '', onlyDrawn = !!design.imported, dragRow = '';
    const folded = new Set(), thumbs = new Map();
    const treeHead = el('div', null, 'phantom-fs-tree-head'), treeList = el('div', null, 'phantom-fs-rows');
    const findBox = el('input'); findBox.type = 'search'; findBox.placeholder = 'Find'; findBox.setAttribute('aria-label', 'Find a part'); findBox.spellcheck = false;
    findBox.oninput = () => { treeFind = findBox.value.trim().toLowerCase(); drawTree(); };
    const drawnBtn = btn('Drawn', () => { onlyDrawn = !onlyDrawn; drawTree(); }, 'phantom-fb-mini'); drawnBtn.title = 'List only the parts drawn on the face right now, or every part';
    const treeCount = el('span', '', 'phantom-fs-count');
    treeHead.append(findBox, drawnBtn, treeCount); tree.append(treeHead, treeList);
    const thumbBig = l => { const c = thumbOf(l), b = el('canvas', null, 'phantom-fs-thumb is-big'); b.width = b.height = 44; b.getContext('2d').drawImage(c, 0, 0, 44, 44); return b; };
    const thumbOf = l => {
      const c = el('canvas', null, 'phantom-fs-thumb'); c.width = c.height = 26;
      const m = map && map.parts[l.id];
      if (!m || !shot) return c;
      let pic = thumbs.get(l.id);
      if (!pic) {
        const [x0, y0, x1, y1] = m.box, w = Math.max(1, x1 - x0), h = Math.max(1, y1 - y0), n = map.order.indexOf(l.id) + 1;
        const d = shot.getContext('2d', {willReadFrequently: true}).getImageData(x0, y0, w, h), p = d.data;
        for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (map.ids[(y0 + y) * FACE + x0 + x] !== n) p[(y * w + x) * 4 + 3] = 0;
        pic = document.createElement('canvas'); pic.width = w; pic.height = h; pic.getContext('2d').putImageData(d, 0, 0);
        thumbs.set(l.id, pic);
      }
      const k = Math.min(26 / pic.width, 26 / pic.height), g = c.getContext('2d');
      g.drawImage(pic, (26 - pic.width * k) / 2, (26 - pic.height * k) / 2, pic.width * k, pic.height * k);
      return c;
    };
    const listed = () => [...design.layers].reverse().filter(l => {
      if (picks.has(l.id)) return true;
      if (onlyDrawn && !isShown(l) && !l.hidden) return false;       // a part hidden with its eye stays listed, so it can be shown again
      const words = map && map.parts[l.id] ? map.parts[l.id].words : '';
      return !treeFind || l.name.toLowerCase().includes(treeFind) || (words || '').toLowerCase().includes(treeFind) || (l.group || '').includes(treeFind);
    });
    function drawTree() {
      const top = treeList.scrollTop, rows = listed(), seen = new Set(), kids = [];
      drawnBtn.setAttribute('aria-pressed', String(onlyDrawn)); drawnBtn.hidden = !map;
      treeCount.textContent = rows.length === design.layers.length ? String(rows.length) : rows.length + ' of ' + design.layers.length;
      for (const l of rows) {
        if (l.group && !seen.has(l.group)) {          // a group's header, where its topmost part sits
          seen.add(l.group);
          const g = l.group, head = el('div', null, 'phantom-fs-row is-group'), mates = design.layers.filter(m => m.group === g);
          const fold = el('button', folded.has(g) ? '▸' : '▾', 'phantom-fs-fold'); fold.type = 'button'; fold.setAttribute('aria-label', (folded.has(g) ? 'Open group ' : 'Fold group ') + g);
          fold.onclick = e => { e.stopPropagation(); folded.has(g) ? folded.delete(g) : folded.add(g); drawTree(); };
          head.append(fold, el('span', g, 'phantom-fs-name'), el('span', String(mates.length), 'phantom-fs-words'));
          head.onclick = () => { picks.clear(); for (const m of mates) { picks.add(m.id); sel = m.id; } drawPanels(); };
          kids.push(head);
        }
        if (l.group && folded.has(l.group) && !picks.has(l.id)) continue;
        const row = el('div', null, 'phantom-fs-row' + (picks.has(l.id) ? ' is-on' : '') + (l.id === sel ? ' is-main' : '') + (isShown(l) ? '' : ' is-off') + (l.group ? ' is-in' : '') + (l.id === hot ? ' is-hot' : ''));
        row.dataset.id = l.id; row.draggable = true;
        const name = el('span', l.name, 'phantom-fs-name'); name.title = l.name;
        const words = map && map.parts[l.id] && map.parts[l.id].words;
        const eye = el('button', l.hidden ? '○' : '●', 'phantom-fs-eye'); eye.type = 'button'; eye.title = l.hidden ? 'Hidden. Show it' : 'Shown. Hide it'; eye.setAttribute('aria-label', (l.hidden ? 'Show ' : 'Hide ') + l.name);
        eye.onclick = e => { e.stopPropagation(); l.hidden = !l.hidden; drawPanels(); changed(); mapSoon(); };
        const lock = el('button', l.locked ? '■' : '□', 'phantom-fs-eye'); lock.type = 'button'; lock.title = l.locked ? 'Locked. Unlock it' : 'Lock it in place'; lock.setAttribute('aria-label', (l.locked ? 'Unlock ' : 'Lock ') + l.name);
        lock.onclick = e => { e.stopPropagation(); l.locked = !l.locked; drawPanels(); changed(); };
        row.append(thumbOf(l), name, el('span', words && !l.name.includes(words) ? words : '', 'phantom-fs-words'), eye, lock);
        row.onclick = e => {
          const now = Date.now(), twice = lastRow.id === l.id && now - lastRow.t < 450 && !e.shiftKey && !e.metaKey && !e.ctrlKey;
          lastRow = twice ? {id: '', t: 0} : {id: l.id, t: now};
          if (twice) { if (!picks.has(l.id) || picks.size > 1) select(l.id); renameRow(l); return; }
          if (e.shiftKey && sel) {                    // a run of rows
            const ids = listed().map(m => m.id), a = ids.indexOf(sel), z = ids.indexOf(l.id);
            if (a >= 0 && z >= 0) { for (const id of ids.slice(Math.min(a, z), Math.max(a, z) + 1)) picks.add(id); sel = l.id; drawPanels(); return; }
          }
          select(l.id, e.metaKey || e.ctrlKey);
        };
        row.onmouseenter = () => { if (!drag) { hot = l.id; paintTint(); } };
        row.onmouseleave = () => { if (hot === l.id) { hot = ''; paintTint(); } };
        row.ondragstart = e => { dragRow = l.id; e.dataTransfer.effectAllowed = 'move'; try { e.dataTransfer.setData('text/plain', l.id); } catch (_) { /* some browsers */ } };
        row.ondragover = e => { if (!dragRow || dragRow === l.id) return; e.preventDefault(); const r = row.getBoundingClientRect(), above = e.clientY < r.top + r.height / 2; row.classList.toggle('is-above', above); row.classList.toggle('is-below', !above); };
        row.ondragleave = () => { row.classList.remove('is-above', 'is-below'); };
        row.ondrop = e => {
          e.preventDefault(); const above = row.classList.contains('is-above'); row.classList.remove('is-above', 'is-below');
          const ids = picks.has(dragRow) ? new Set(picks) : new Set([dragRow]); dragRow = '';
          if (ids.has(l.id)) return;
          const moving = design.layers.filter(m => ids.has(m.id)), rest = design.layers.filter(m => !ids.has(m.id));
          const i = rest.indexOf(l); rest.splice(above ? i + 1 : i, 0, ...moving);      // above in the list = drawn later
          design.layers = rest; drawPanels(); changed(); mapSoon();
        };
        row.ondragend = () => { dragRow = ''; };
        kids.push(row);
      }
      treeList.replaceChildren(...kids);
      treeList.scrollTop = top;
      const main = treeList.querySelector('.is-main');
      if (main) { const a = main.getBoundingClientRect(), b = treeList.getBoundingClientRect(); if (a.top < b.top || a.bottom > b.bottom) treeList.scrollTop += a.top - b.top - (b.height - a.height) / 2; }
    }

    // Double-click a row to rename the part. The list is redrawn by the first click, so the second is timed, not left to the browser.
    let lastRow = {id: '', t: 0};
    const renameRow = l => {
      const row = treeList.querySelector('.phantom-fs-row[data-id="' + l.id + '"]'), name = row && row.querySelector('.phantom-fs-name');
      if (!name) return;
      const i = el('input'); i.type = 'text'; i.maxLength = 30; i.value = l.name; i.className = 'phantom-fs-rename';
      let over_ = false;
      const done = keep => { if (over_) return; over_ = true; if (keep && i.value.trim() && i.value !== l.name) { l.name = i.value.trim().slice(0, 30); changed(); } drawPanels(); };
      i.onkeydown = ev => { ev.stopPropagation(); if (ev.key === 'Enter') done(true); if (ev.key === 'Escape') done(false); };
      i.onblur = () => done(true); i.onclick = ev => ev.stopPropagation();
      name.replaceWith(i); i.focus(); i.select();
    };

    // ---- toolbar
    const sep = () => el('span', '', 'phantom-fs-sep');
    const tb = {};
    const statusEl = el('span', '', 'phantom-fb-status'); statusEl.setAttribute('role', 'status');
    const zoomLabel = el('span', '100%', 'phantom-fs-zoom');
    function drawBar() {
      const add = el('select'); const blank = el('option', 'Add…'); blank.value = ''; add.append(blank); add.setAttribute('aria-label', 'Add a part');
      for (const t of cat.types) { if (t.addable === false) continue; const o = el('option', t.name); o.value = t.type; add.append(o); }
      add.onchange = () => { const v = add.value; add.value = ''; if (v) { addLayer(v); mapSoon(); } };
      tb.add = add;
      const b = (key, text, label, run) => { tb[key] = mini(text, label, run); return tb[key]; };
      const save = btn('Save', async () => {
        save.disabled = true; setStatus('Saving…');
        try {
          const d = await call({op: 'design_save', design, new: isNew});
          design = d.design; isNew = false; dirty = false;
          host.log?.('Watch: saved face ' + design.name); host.saved?.(d.face);
          status = 'Saved'; statusWarn = false; drawPanels(); setStatus('Saved');
        } catch (e) { setStatus(e.message, true); }
        save.disabled = false;
      }, 'phantom-fb-mini');
      const check = btn('Check', async () => {
        check.disabled = true; setStatus('Checking…');
        try { const d = await call({op: 'design_build', design}); setStatus('Passes the watch check · ' + Math.round(d.bytes / 1024) + ' KB'); }
        catch (e) { setStatus(e.message, true); }
        check.disabled = false;
      }, 'phantom-fb-mini');
      tb.exp = mini('Export', 'Download the built face file (save first)', () => {
        const a = el('a'); a.href = API + '?export=' + encodeURIComponent(design.id); a.download = design.id + '.apk'; a.hidden = true;
        bar.append(a); a.click(); a.remove(); setStatus('Building the face file…'); setTimeout(() => setStatus(''), 6000);
      });
      const close = btn('Close', () => {
        if (dirty && close.dataset.armed !== '1') { close.dataset.armed = '1'; close.textContent = 'Discard changes'; setTimeout(() => { if (!closed && close.isConnected) { close.dataset.armed = ''; close.textContent = 'Close'; } }, 4000); return; }
        destroy(); host.closed?.();
      }, 'phantom-fb-mini');
      bar.append(add, sep(), b('undo', 'Undo', 'Undo (Ctrl/Cmd+Z)', act.undo), b('redo', 'Redo', 'Redo (Ctrl/Cmd+Y)', act.redo), sep(),
        b('copy', 'Copy', 'Copy (Ctrl/Cmd+C)', act.copy), b('paste', 'Paste', 'Paste (Ctrl/Cmd+V)', () => act.paste()), b('dup', 'Duplicate', 'Duplicate (Ctrl/Cmd+D)', act.dup), b('del', 'Delete', 'Delete (Del)', act.del), sep(),
        b('group', 'Group', 'Group the selected parts (Ctrl/Cmd+G)', act.group), b('ungroup', 'Ungroup', 'Ungroup', act.ungroup), sep(),
        b('al', 'Left', 'Align left edges (one part: to the face)', () => act.align('left')), b('ac', 'Centre', 'Centre across', () => act.align('centre')), b('ar', 'Right', 'Align right edges', () => act.align('right')),
        b('at', 'Top', 'Align top edges', () => act.align('top')), b('am', 'Middle', 'Centre up and down', () => act.align('middle')), b('ab', 'Bottom', 'Align bottom edges', () => act.align('bottom')),
        b('sx', 'Space ↔', 'Space three or more evenly across', () => act.align('spread-x')), b('sy', 'Space ↕', 'Space three or more evenly up and down', () => act.align('spread-y')), sep(),
        b('front', 'Front', 'Bring to front', () => act.order('front')), b('up', 'Forward', 'Bring forward', () => act.order('up')), b('down', 'Backward', 'Send backward', () => act.order('down')), b('back', 'Back', 'Send to back', () => act.order('back')), sep(),
        mini('−', 'Zoom out', () => setZoom(zoom / 1.25)), zoomLabel, mini('+', 'Zoom in (Ctrl/Cmd + wheel)', () => setZoom(zoom * 1.25)), mini('Fit', 'Fit the face to the window', () => setZoom(1)),
        el('span', '', 'phantom-fs-grow'), statusEl, save, check, tb.exp, close);
    }
    function syncBar() {
      if (!tb.undo) return;
      const n = picks.size, any = n > 0;
      tb.undo.disabled = at <= 0; tb.redo.disabled = at >= history.length - 1;
      for (const k of ['copy', 'dup', 'del', 'al', 'ac', 'ar', 'at', 'am', 'ab', 'front', 'up', 'down', 'back']) tb[k].disabled = !any;
      tb.paste.disabled = !clip.length; tb.group.disabled = n < 2; tb.ungroup.disabled = !picked().some(l => l.group);
      tb.sx.disabled = tb.sy.disabled = n < 3; tb.exp.disabled = isNew || dirty;
      tb.add.disabled = design.layers.length >= (cat.max_layers || 40);
      for (const o of tb.add.options) if (o.value === 'hands') o.disabled = design.layers.filter(l => l.type === 'hands').length >= (cat.max_hands || 3); else if (o.value === 'photo') o.disabled = design.layers.some(l => l.type === 'photo');
      zoomLabel.textContent = Math.round(zoom * 100) + '%';
    }

    // ---- run bar: which face is shown (normal / always-on / one part alone) and the data it is drawn with
    const tabN = btn('Normal', () => { prev.ambient = false; prev.solo = false; drawRun(); refresh(); }, 'phantom-fb-mini');
    const tabA = btn('Always-on', () => { prev.ambient = true; prev.solo = false; drawRun(); refresh(); }, 'phantom-fb-mini');
    const tabS = btn('Alone', () => { prev.solo = !prev.solo; drawRun(); refresh(); }, 'phantom-fb-mini'); tabS.title = 'Show the selected part by itself, whatever would hide it';
    const tabs = el('div', null, 'phantom-fs-tabs'); tabs.append(tabN, tabA, tabS);
    function drawRun() { tabN.setAttribute('aria-pressed', String(!prev.ambient && !prev.solo)); tabA.setAttribute('aria-pressed', String(prev.ambient && !prev.solo)); tabS.setAttribute('aria-pressed', String(!!prev.solo)); tabS.disabled = picks.size !== 1; }
    runbar.append(tabs, tools, more);

    // ---- several parts selected
    function drawMany() {
      const c = card(picks.size + ' parts'); c.classList.add('phantom-fb-props');
      const list = el('div', null, 'phantom-fs-many');
      for (const l of picked()) list.append(el('span', l.name));
      const row = el('div', null, 'phantom-fb-actions');
      row.append(mini('Group', 'Group these parts', act.group), mini('Duplicate', 'Duplicate these parts', act.dup), mini('Hide', 'Hide or show these parts', act.hide), mini('Lock', 'Lock or unlock these parts', act.lock), mini('Delete', 'Delete these parts', act.del));
      c.append(list, row); return c;
    }

    // the right sidebar's fixed places
    const paneHost = el('div', null, 'phantom-fs-pane'), headHost = el('div', null, 'phantom-fs-head');
    const partsCard = card('Parts'); partsCard.classList.add('phantom-fs-parts');
    const palette = el('datalist'); palette.id = 'phantomFsColours';
    // What is picked, said plainly: its picture as drawn now, its name, the words it shows.
    function drawHead() {
      const l = picks.size === 1 ? layer() : null;
      if (!l) { headHost.replaceChildren(); return; }
      const words = map && map.parts[l.id] && map.parts[l.id].words, text = el('div', null, 'phantom-fs-head-text');
      text.append(el('strong', l.name), el('span', (types.get(l.type) || {}).name + (words ? '  ·  shows ' + words : isShown(l) ? '' : '  ·  not drawn right now')));
      headHost.replaceChildren(thumbBig(l), text);
    }
    function drawPanels() {
      const ids = new Set(design.layers.map(l => l.id));
      for (const id of [...picks]) if (!ids.has(id)) picks.delete(id);
      if (sel && !ids.has(sel)) sel = '';
      if (sel && !picks.has(sel)) { picks.clear(); picks.add(sel); }
      if (!sel && picks.size) sel = [...picks].pop();
      const top = paneHost.scrollTop, same = paneHost.dataset.for === sel + '/' + picks.size;
      if (!root.contains(paneHost)) { root.classList.add('phantom-fs-side'); partsCard.append(tree); root.replaceChildren(el('p', 'Face editor', 'phantom-right-label'), paneHost, partsCard, palette); }
      // the colours this face already uses, offered first by every colour box
      const used = new Set((design.styles || []).map(x => x.color));
      for (const l of design.layers) for (const k of ['color', 'fill', 'stroke', 'tint', 'major_color', 'minor_color', 'label_color', 'track']) if (typeof l[k] === 'string' && /^#[0-9a-f]{6}$/i.test(l[k])) used.add(l[k].toLowerCase());
      palette.replaceChildren(...[...used].slice(0, 40).map(c => { const o = el('option'); o.value = c; return o; }));
      // top of the sidebar: the picked element and its controls (the face's own settings when nothing is picked);
      // under it the running list of parts, then the face's settings
      const one = picks.size === 1 ? layer() : null;
      paneHost.replaceChildren(...(picks.size > 1 ? [drawMany(), drawFace()] : one ? [headHost, drawProps(), drawFace()] : [drawFace()]));
      paneHost.dataset.for = sel + '/' + picks.size;
      drawHead();
      drawTree(); placeSel(); drawStyleTool(); drawLookTool(); drawRun(); syncBar();
      if (prev.solo && picks.size === 1) refresh();
      paneHost.scrollTop = same ? top : 0;         // a newly picked element shows from its top; the same one keeps its place
    }

    function destroy() {
      if (closed) return; closed = true;
      clearTimeout(timer); clearTimeout(histTimer); clearTimeout(mapTimer); sizer.disconnect(); closeMenu(); if (url) URL.revokeObjectURL(url);
      stage.remove(); root.remove();
    }
    drawBar(); drawPanels(); fit(); render();
    return {root, stage, destroy, get dirty() { return dirty; }};
  }

  // The Phantom pane opens this editor (switched in 2026-11-25 after its checks passed on an imported face and a face made
  // here). The first builder is kept one step away: localStorage phantomStudio = '0', or window.__phantomStudio = false.
  const wanted = () => { try { return window.__phantomStudio !== false && localStorage.getItem('phantomStudio') !== '0'; } catch (_) { return window.__phantomStudio !== false; } };
  const old = window.PhantomFaceBuilder;
  window.PhantomFaceStudio = {open};
  if (old && !old.__studio) window.PhantomFaceBuilder = Object.assign({}, old, {__studio: true, open: host => (wanted() ? open(host) : old.open(host))});
})();
