/* Phantom face builder (Rick 2026-11-24): our own Watch Face Studio-style tool, attached to the Phantom pane's Watch
   view. Center = the face on the watch (drag parts to place them, arrow keys nudge); right = Face, Layers, Properties.
   A face is a design: an ordered list of parts. The picture is always drawn by the server from the same generator
   that builds the installable face, so what shows here is what the watch gets.
   Opened by static/phantom-pane.js (New face / Edit); server side in api/phantom_face_builder.py. */
(function () {
  'use strict';
  if (window.PhantomFaceBuilder) return;
  const API = '/api/biggy/pa/phantom/watch';
  const FACE = 450, MAX_LAYERS = 40;
  const csrf = () => { try { return window.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { return ''; } };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const styles = () => {
    if (document.getElementById('phantomFaceBuilderCss')) return;
    const link = document.createElement('link');
    link.id = 'phantomFaceBuilderCss'; link.rel = 'stylesheet'; link.href = '/static/phantom-face-builder.css?v=20261124.4';
    document.head.append(link);
  };
  const rpc = (body, signal) => fetch(API + '/rpc', {method: 'POST', cache: 'no-store', signal,
    headers: {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf()}, body: JSON.stringify(body)});
  // A chosen file as base64, for the picture and import uploads.
  const b64 = async file => {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let text = '';
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(text);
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
    const prev = {min: now.getHours() * 60 + now.getMinutes(), battery: Number.isInteger(host.battery) && host.battery >= 0 ? host.battery : 84, ambient: false, style: 0};
    const layer = () => design.layers.find(l => l.id === sel) || null;

    // ---- center: the face on the watch, with the preview controls under it
    const stage = el('div', null, 'phantom-fb-stage');
    const wcase = el('div', null, 'phantom-watch phantom-fb-case');
    const img = el('img'); img.alt = 'Face preview'; img.draggable = false;
    const over = el('div', null, 'phantom-fb-over'); over.tabIndex = 0; over.setAttribute('aria-label', 'Face canvas');
    const selBox = el('div', null, 'phantom-fb-sel'); selBox.hidden = true;
    over.append(selBox); wcase.append(img, over);
    const tools = el('div', null, 'phantom-fb-tools');
    const slider = (label, min, max, value, show, set) => {
      const w = el('label'), i = el('input'), out = el('b', show(value));
      i.type = 'range'; i.min = min; i.max = max; i.value = value; i.setAttribute('aria-label', label);
      i.oninput = () => { set(Number(i.value)); out.textContent = show(Number(i.value)); refresh(); };
      w.append(el('span', label), i, out); return w;
    };
    const clock = m => new Date(2026, 0, 1, Math.floor(m / 60), m % 60).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
    const aod = btn('Always-on', () => { prev.ambient = !prev.ambient; aod.setAttribute('aria-pressed', String(prev.ambient)); refresh(); });
    aod.setAttribute('aria-pressed', 'false');
    const styleTool = el('label'); styleTool.hidden = true;        // which wearer style the preview shows
    tools.append(slider('Time', 0, 1439, prev.min, clock, v => { prev.min = v; }),
      slider('Battery', 0, 100, prev.battery, v => v + '%', v => { prev.battery = v; }), styleTool, aod);
    stage.append(wcase, tools);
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

    let seq = 0, timer = 0, url = '';
    const render = async () => {
      const mine = ++seq;
      try {
        const r = await rpc({op: 'design_preview', design, at: [Math.floor(prev.min / 60), prev.min % 60, 32], battery: prev.battery, ambient: prev.ambient, style: prev.style}, host.signal);
        if (!r.ok) throw Error('preview');
        const blob = await r.blob();
        if (mine !== seq || closed) return;
        const next = URL.createObjectURL(blob);
        img.src = next; if (url) URL.revokeObjectURL(url); url = next;
      } catch (_) { /* the next change draws again */ }
    };
    const refresh = () => { clearTimeout(timer); timer = setTimeout(render, 90); };

    // Where a part sits on the face (450 x 450), for the selection outline and for picking it with the pointer.
    const box = l => {
      if (l.type === 'text' || l.type === 'time') { const h = l.size * 1.3; return [l.x - l.width / 2, l.y - h / 2, l.width, h, false]; }
      if (l.type === 'ring' || l.type === 'complication' || l.type === 'button') return [l.x - l.r, l.y - l.r, 2 * l.r, 2 * l.r, true];
      if (l.type === 'gauge') { const R = l.r + l.thickness / 2; return [l.x - R, l.y - R, 2 * R, 2 * R, true]; }
      if (l.type === 'image') return [l.x - l.w / 2, l.y - l.h / 2, l.w, l.h, false];
      return null;                                   // marks, numbers and hands cover the whole face: pick them in Layers
    };
    const hit = (x, y) => {
      for (let i = design.layers.length - 1; i >= 0; i--) {
        const l = design.layers[i], b = l.hidden ? null : box(l);
        if (!b) continue;
        if (l.type === 'image' && l.w * l.h > 150000 && l.id !== sel) continue;   // a background is picked in Layers, not by a stray click
        const d = Math.hypot(x - l.x, y - l.y);
        if (l.type === 'gauge' ? Math.abs(d - l.r) <= l.thickness / 2 + 8 : b[4] ? d <= l.r : (x >= b[0] && x <= b[0] + b[2] && y >= b[1] && y <= b[1] + b[3])) return l;
      }
      return null;
    };
    const placeSel = () => {
      const l = layer(), b = l && !l.hidden ? box(l) : null;
      selBox.hidden = !b; if (!b) return;
      Object.assign(selBox.style, {left: b[0] / FACE * 100 + '%', top: b[1] / FACE * 100 + '%', width: b[2] / FACE * 100 + '%', height: b[3] / FACE * 100 + '%'});
      selBox.classList.toggle('is-round', b[4]);
    };
    const changed = () => { dirty = true; setStatus(''); placeSel(); refresh(); };

    let drag = null;
    const at = e => { const r = over.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * FACE, (e.clientY - r.top) / r.height * FACE]; };
    const moveTo = (l, x, y, snap) => {
      let nx = clamp(Math.round(x), 0, FACE), ny = clamp(Math.round(y), 0, FACE);
      if (snap) { if (Math.abs(nx - FACE / 2) <= 3) nx = FACE / 2; if (Math.abs(ny - FACE / 2) <= 3) ny = FACE / 2; }
      if (nx === l.x && ny === l.y) return;
      l.x = nx; l.y = ny;
      for (const k of ['x', 'y']) { const i = root.querySelector('.phantom-fb-props [data-key="' + k + '"]'); if (i) i.value = l[k]; }
      changed();
    };
    over.onpointerdown = e => {
      if (e.button !== 0) return;
      over.focus({preventScroll: true});
      const [x, y] = at(e), l = hit(x, y);
      if (!l) return;
      e.preventDefault();
      if (l.id !== sel) { sel = l.id; drawPanels(); }
      drag = {id: e.pointerId, dx: l.x - x, dy: l.y - y};
      over.setPointerCapture(e.pointerId);
    };
    over.onpointermove = e => {
      const [x, y] = at(e);
      if (!drag) { over.classList.toggle('is-move', !!hit(x, y)); return; }
      const l = layer();
      if (l && drag.id === e.pointerId) moveTo(l, x + drag.dx, y + drag.dy, !e.altKey);
    };
    over.onpointerup = over.onpointercancel = e => { if (drag && drag.id === e.pointerId) drag = null; };
    over.onkeydown = e => {
      const step = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key], l = layer();
      if (!step || !l || !box(l)) return;
      e.preventDefault();
      const n = e.shiftKey ? 10 : 1;
      moveTo(l, l.x + step[0] * n, l.y + step[1] * n, false);
    };

    // ---- right column: Face, Layers, Properties, Save / Close
    const root = el('div', null, 'phantom-fb');
    const field = (label, input, wide) => { const w = el('label', null, 'phantom-fb-field' + (wide ? ' is-wide' : '')); w.append(el('span', label), input); return w; };
    const control = (f, obj) => {
      let i;
      if (f.kind === 'opt') {
        i = el('select');
        for (const [value, text] of f.options) { const o = el('option', text); o.value = value; i.append(o); }
        i.value = obj[f.key]; i.onchange = () => { obj[f.key] = i.value; changed(); };
      } else if (f.kind === 'bool') {
        i = el('input'); i.type = 'checkbox'; i.checked = !!obj[f.key]; i.onchange = () => { obj[f.key] = i.checked; changed(); };
      } else if (f.kind === 'col') {
        i = el('input'); i.type = 'color'; i.value = obj[f.key]; i.oninput = () => { obj[f.key] = i.value; changed(); };
      } else if (f.kind === 'num') {
        i = el('input'); i.type = 'number'; i.min = f.min; i.max = f.max; i.step = 1; i.value = obj[f.key];
        i.oninput = () => { const v = Math.round(Number(i.value)); if (i.value === '' || !Number.isFinite(v)) return; obj[f.key] = clamp(v, f.min, f.max); changed(); };
        i.onchange = () => { i.value = obj[f.key]; };
      } else {
        i = el('input'); i.type = 'text'; i.maxLength = f.max; i.value = obj[f.key]; i.oninput = () => { obj[f.key] = i.value; changed(); };
      }
      i.dataset.key = f.key; return i;
    };
    const mini = (text, label, run) => { const b = btn(text, run, 'phantom-fb-mini'); b.title = label; b.setAttribute('aria-label', label); return b; };
    const setStatus = (text, warn) => {
      status = text; statusWarn = !!warn;
      const s = root.querySelector('.phantom-fb-status'); if (s) { s.textContent = text; s.classList.toggle('is-warn', statusWarn); }
    };

    function drawFace() {
      const c = card('Face', isNew ? 'new' : 'saved'), grid = el('div', null, 'phantom-fb-grid');
      grid.append(field('Name', control({key: 'name', kind: 'str', max: 30}, design), true),
        field('Background', control({key: 'background', kind: 'col'}, design)));
      // Styles: accent colours the wearer switches on the watch; parts set to follow the style take them.
      design.styles = design.styles || [];
      design.styles.forEach((s, i) => {
        const row = el('div', null, 'phantom-fb-field is-wide');
        const del = mini('×', 'Remove style ' + s.name, () => { design.styles.splice(i, 1); drawPanels(); changed(); });
        del.classList.add('phantom-del');
        const name = control({key: 'name', kind: 'str', max: 16}, s);
        name.addEventListener('change', drawStyleTool);
        row.append(el('span', 'Style ' + (i + 1)), name, control({key: 'color', kind: 'col'}, s), del);
        grid.append(row);
      });
      const addStyle = btn('Add style', () => {
        const n = design.styles.length;
        design.styles.push({name: ['Green', 'Amber', 'Blue', 'Red', 'White', 'Violet', 'Teal', 'Rose'][n] || 'Style ' + (n + 1),
          color: ['#4ecca3', '#ffb347', '#62dbff', '#ff6b6b', '#ffffff', '#b48cff', '#3fd0c9', '#ff8fb1'][n] || '#4ecca3'});
        drawPanels(); changed();
      }, 'phantom-fb-mini');
      addStyle.disabled = design.styles.length >= (cat.max_styles || 8);
      const addRow = el('div', null, 'phantom-fb-field'); addRow.append(addStyle); grid.append(addRow);
      if (isNew) {
        const start = el('select'); const blank = el('option', 'Start from…'); blank.value = ''; start.append(blank);
        for (const [value, text] of cat.presets) { const o = el('option', text); o.value = value; start.append(o); }
        start.onchange = async () => {
          if (!start.value) return;
          try { design = (await fetchDesign('?preset=' + encodeURIComponent(start.value))).design; sel = design.layers.length ? design.layers[design.layers.length - 1].id : ''; dirty = false; drawPanels(); refresh(); }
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
    function addLayer(type) {
      const t = types.get(type);
      if (!t || design.layers.length >= MAX_LAYERS) return;
      let n = 1; while (design.layers.some(l => l.id === type[0] + n)) n++;
      const l = {id: type[0] + n, type, name: t.name, hidden: false, aod: true, themed: false, rule: 'always', rule_n: 20, rule_from: 7, rule_to: 19};
      for (const f of t.fields) l[f.key] = f.default;
      design.layers.push(l); sel = l.id; drawPanels(); changed();
    }
    function drawLayers() {
      const c = card('Layers', String(design.layers.length)), list = el('div', null, 'phantom-fb-layers');
      for (const l of [...design.layers].reverse()) {                  // top of the list = drawn on top
        const row = el('div', null, 'phantom-fb-layer' + (l.id === sel ? ' is-selected' : '') + (l.hidden ? ' is-hidden' : ''));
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
        row.append(name, mini('↑', 'Bring ' + l.name + ' forward', () => move(l, 1)), mini('↓', 'Send ' + l.name + ' back', () => move(l, -1)),
          mini(l.hidden ? 'Show' : 'Hide', (l.hidden ? 'Show ' : 'Hide ') + l.name, () => { l.hidden = !l.hidden; drawPanels(); changed(); }), del);
        list.append(row);
      }
      const add = el('select'); const blank = el('option', 'Add part…'); blank.value = ''; add.append(blank);
      for (const t of cat.types) {
        const o = el('option', t.name); o.value = t.type;
        o.disabled = t.type === 'hands' && design.layers.some(l => l.type === 'hands');   // one set of hands per face
        add.append(o);
      }
      add.disabled = design.layers.length >= MAX_LAYERS;
      add.setAttribute('aria-label', 'Add part');
      add.onchange = () => { if (add.value) addLayer(add.value); };
      c.append(list, add); return c;
    }
    function drawProps() {
      const l = layer();
      const c = card(l ? types.get(l.type).name : 'Properties'); c.classList.add('phantom-fb-props');
      if (!l) return c;
      const t = types.get(l.type), grid = el('div', null, 'phantom-fb-grid');
      const name = control({key: 'name', kind: 'str', max: 30}, l);
      name.addEventListener('input', () => { const n = root.querySelector('.phantom-fb-layer[data-id="' + l.id + '"] .phantom-fb-layer-name'); if (n) n.textContent = l.name; });
      grid.append(field('Name', name, true));
      for (const f of t.fields) {
        if (f.kind === 'img') {                    // a picture: choose a file, it is stored and sized to the face
          const file = el('input'); file.type = 'file'; file.accept = 'image/png,image/jpeg,image/webp'; file.hidden = true;
          const pick = btn(l.image ? 'Change' : 'Choose', () => file.click(), 'phantom-fb-mini');
          file.onchange = async () => {
            const chosen = file.files && file.files[0]; if (!chosen) return;
            pick.disabled = true; setStatus('Loading picture…');
            try {
              if (chosen.size > 8 * 1024 * 1024) throw Error('That picture is too large (8 MB at most).');
              const r = await rpc({op: 'design_image', data_b64: await b64(chosen)}, host.signal);
              const d = await r.json().catch(() => ({}));
              if (!r.ok || !d.ok) throw Error(d.error || 'The picture could not be loaded.');
              l.image = d.id; l.w = d.w; l.h = d.h; setStatus(''); drawPanels(); changed();
            } catch (e) { pick.disabled = false; setStatus(e.message, true); }
          };
          const fill = btn('Fill face', () => { const k = FACE / Math.min(l.w, l.h); l.w = Math.round(l.w * k); l.h = Math.round(l.h * k); l.x = l.y = FACE / 2; drawPanels(); changed(); }, 'phantom-fb-mini');
          fill.disabled = !l.image;
          const row = el('div', null, 'phantom-fb-field is-wide'); row.append(el('span', f.label), pick, fill, file);
          grid.append(row);
          continue;
        }
        const input = control(f, l);
        grid.append(field(f.label, input, f.kind === 'str'));
        if (l.type === 'text' && f.key === 'text') {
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
      if (t.aod_switch) grid.append(field('Always-on', control({key: 'aod', kind: 'bool'}, l)));
      if (t.accent) grid.append(field('Follow style', control({key: 'themed', kind: 'bool'}, l)));
      if (t.rules) {                               // show/hide rule: when this part is on the face
        const rule = cat.rules.find(r => r[0] === l.rule) || cat.rules[0];
        const show = control({key: 'rule', kind: 'opt', options: cat.rules.map(r => [r[0], r[1]])}, l);
        show.addEventListener('change', () => { const r = cat.rules.find(x => x[0] === l.rule); if (r && r[2] === 'n') l.rule_n = l.rule === 'steps_above' ? (l.rule_n <= 100 ? 5000 : l.rule_n) : (l.rule_n > 100 ? 20 : l.rule_n); drawPanels(); });
        grid.append(field('Show', show, true));
        if (rule[2] === 'n') grid.append(field(l.rule === 'steps_above' ? 'Steps' : 'Percent', control({key: 'rule_n', kind: 'num', min: 0, max: rule[3]}, l)));
        if (rule[2] === 'hours') grid.append(field('From hour', control({key: 'rule_from', kind: 'num', min: 0, max: 23}, l)), field('To hour', control({key: 'rule_to', kind: 'num', min: 0, max: 23}, l)));
      }
      c.append(grid); return c;
    }
    function drawActions() {
      const row = el('div', null, 'phantom-fb-actions');
      const save = btn('Save', async () => {
        save.disabled = true; setStatus('Saving…');
        try {
          const r = await rpc({op: 'design_save', design, new: isNew}, host.signal);
          const d = await r.json().catch(() => ({}));
          if (!r.ok || !d.ok) throw Error(d.error || 'Save failed.');
          design = d.design; isNew = false; dirty = false;
          if (!layer()) sel = design.layers.length ? design.layers[design.layers.length - 1].id : '';
          host.log?.('Watch: saved face ' + design.name); host.saved?.(d.face);
          status = 'Saved'; statusWarn = false; drawPanels();
        } catch (e) { save.disabled = false; setStatus(e.message, true); }
      });
      const close = btn('Close', () => {
        if (dirty && close.dataset.armed !== '1') { close.dataset.armed = '1'; close.textContent = 'Discard changes'; setTimeout(() => { if (!closed && close.isConnected) { close.dataset.armed = ''; close.textContent = 'Close'; } }, 4000); return; }
        destroy(); host.closed?.();
      });
      const s = el('span', status, 'phantom-fb-status' + (statusWarn ? ' is-warn' : '')); s.setAttribute('role', 'status');
      row.append(save, close, s); return row;
    }
    function drawPanels() {
      root.replaceChildren(el('p', 'Face builder', 'phantom-right-label'), drawFace(), drawLayers(), drawProps(), drawActions());
      placeSel(); drawStyleTool();
    }

    const fit = () => {
      const size = Math.max(160, Math.min(stage.clientHeight - 96, stage.clientWidth - 40, 520));
      wcase.style.width = wcase.style.height = size + 'px';
    };
    const sizer = new ResizeObserver(fit); sizer.observe(stage);
    function destroy() {
      if (closed) return; closed = true;
      clearTimeout(timer); sizer.disconnect(); if (url) URL.revokeObjectURL(url);
      stage.remove(); root.remove();
    }
    drawPanels(); render();
    return {root, stage, destroy, get dirty() { return dirty; }};
  }

  styles();          // the Faces card's Edit button row is styled here too, so load with the page
  window.PhantomFaceBuilder = {open, b64};
})();
