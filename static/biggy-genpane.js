// Biggy Project Reviews — Single Line / MCC Elevation review pane (Rick 2026-11-26).
// Works as Create 3D does: GENERATE builds a revision kept with the project, its line work is reviewed here
// (zoom, pan, layers, click a unit, items flagged to check), the dialog builds further revisions, and only
// APPROVE writes a DWG. Data: /api/biggy/projects/genreview/* and /create3d/chat?kind=
// (api/biggy_gen_review.py, api/biggy_create3d_chat.py). The line work comes from oda_generator/review2d.py.
const CSS = `
.c3d.gdp{position:absolute;inset:0;z-index:4;display:flex;flex-direction:column;background:#050a0e;border-radius:8px;color:#d9f7ff;font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace}
.gdp [hidden]{display:none!important}
.gdp-head,.gdp-bar{display:flex;align-items:center;gap:6px;padding:7px 10px;border-bottom:1px solid rgba(78,204,163,.22);flex-wrap:wrap}
.gdp-head .bp-crumb{flex:1;min-width:120px;color:#75e5b8;font-weight:800;letter-spacing:.1em;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gdp select{background:#0b1520;color:#d9f7ff;border:1px solid rgba(98,219,255,.28);border-radius:4px;font:10px ui-monospace,monospace;padding:4px 5px}
.gdp-bar{padding:5px 10px;gap:4px}.gdp-bar .bp-btn{padding:5px 7px}
.gdp .bp-btn.is-on{background:rgba(78,204,163,.2);border-color:#75e5b8;color:#e8fff6}
.gdp-main{flex:1;min-height:0;display:grid;grid-template-columns:190px minmax(0,1fr) 300px}
.gdp-layers{overflow:auto;padding:8px 10px;border-right:1px solid rgba(98,219,255,.14)}
.gdp h4{margin:2px 0 6px;color:#8eb4c8;font-size:9px;letter-spacing:.14em}
.gdp-layer{display:flex;align-items:center;gap:6px;padding:2px 0;cursor:pointer;white-space:nowrap}
.gdp-layer input{margin:0;flex:none}.gdp-layer span{overflow:hidden;text-overflow:ellipsis}.gdp-layer small{margin-left:auto;color:#7896a6}
.gdp-view{position:relative;min-width:0;min-height:0;background:#0b131a}.gdp-view canvas{display:block;width:100%;height:100%;outline:none;cursor:crosshair}
.gdp-stat{position:absolute;left:8px;bottom:6px;color:#7896a6;font-size:10px;pointer-events:none}.gdp-stat.is-error{color:#ff9b93}
.gdp-info{display:flex;flex-direction:column;overflow:hidden;border-left:1px solid rgba(98,219,255,.14)}
.gdp-facts{padding:8px 10px;overflow:auto;max-height:46%;flex:none}
.gdp-kv{display:grid;grid-template-columns:62px 1fr;gap:2px 6px;margin-bottom:8px}.gdp-kv b{color:#8eb4c8;font-weight:400}.gdp-kv span{overflow-wrap:anywhere}
.gdp-check{display:block;color:#ffcf6b;padding:2px 0 2px 7px;border-left:2px solid rgba(255,207,107,.5);margin-bottom:4px;cursor:pointer;overflow-wrap:anywhere}
.gdp-check.is-plain{cursor:default}
.gdp-chat{flex:1;min-height:0;display:flex;flex-direction:column;border-top:1px solid rgba(98,219,255,.14)}
.gdp-chat h4{display:flex;align-items:center;gap:6px;margin:0;padding:6px 10px}
.gdp-msgs{flex:1;min-height:0;overflow:auto;padding:0 10px 6px;display:flex;flex-direction:column;gap:6px}
.gdp-msg{overflow-wrap:anywhere;border-left:2px solid rgba(98,219,255,.3);padding:1px 0 1px 7px}
.gdp-msg span{white-space:pre-wrap}.gdp-msg.is-user{border-color:#75e5b8;color:#bff3df}.gdp-msg small{display:block;color:#7896a6;font-size:9px;letter-spacing:.08em}
.gdp-msg em{display:block;font-style:normal;color:#8eb4c8}.gdp-msg em.is-bad{color:#ff9b93}.gdp-msg em.is-warn{color:#ffcf6b}
.gdp-msg a{color:#75e5b8;cursor:pointer;text-decoration:underline}
.gdp-say{display:flex;gap:6px;padding:6px 10px 8px;align-items:flex-end}
.gdp-say textarea{flex:1;min-width:0;resize:none;background:#0b1520;color:#d9f7ff;border:1px solid rgba(98,219,255,.28);border-radius:4px;font:11px/1.35 ui-monospace,monospace;padding:5px 6px}
`;
let cssDone = false;
const clean = (s) => String(s ?? '').replace(/\{\\[A-Za-z][^;{}]*;?|\\[LlOoKk]|[{}]/g, '').replace(/\\P/g, ' / ').trim();

export async function openGenPane({ pane, rel, kind, label, get, post, esc, setup }) {
  if (!cssDone) { const s = document.createElement('style'); s.textContent = CSS; document.head.append(s); cssDone = true; }
  pane.querySelector('.c3d [data-c3="close"]')?.click(); pane.querySelector('.c3d')?.remove();
  const root = document.createElement('div'); root.className = 'c3d gdp';
  root.innerHTML = `<div class="gdp-head"><div class="bp-crumb">PROJECTS / ${esc(rel.split('/').pop())} / ${esc(label.toUpperCase())}</div>
      <select data-c3="rev" title="Revision"></select>
      <button class="bp-btn is-primary" data-c3="generate" title="Build a new revision for review">GENERATE</button>
      <button class="bp-btn" data-c3="approve" title="Write this revision to a DWG in the project drawing folder (never overwrites)">APPROVE</button>
      <button class="bp-btn" data-c3="setup" title="Files and settings for this generator">SETUP</button>
      <button class="bp-x" data-c3="close" aria-label="Close ${esc(label)}">×</button></div>
    <div class="gdp-bar"><button class="bp-btn" data-c3="fit">FIT</button><button class="bp-btn" data-c3="zin" title="Zoom in">+</button><button class="bp-btn" data-c3="zout" title="Zoom out">−</button>
      <button class="bp-btn is-on" data-c3="checks" title="Outline the units flagged to check">CHECKS</button><span data-c3="pos" class="bp-note"></span></div>
    <div class="gdp-main"><div class="gdp-layers"><h4>LAYERS</h4><div class="gdp-bar" style="padding:0 0 6px;border:0"><button class="bp-btn" data-c3="all">ALL</button><button class="bp-btn" data-c3="none">NONE</button></div><div data-c3="layers"></div></div>
      <div class="gdp-view"><canvas tabindex="0"></canvas><div class="gdp-stat"></div></div>
      <div class="gdp-info"><div class="gdp-facts"><h4>SELECTED</h4><div data-c3="sel" class="bp-note">Click a unit.</div><h4 style="margin-top:10px">REVISION</h4><div data-c3="revinfo" class="bp-note"></div><h4 style="margin-top:10px">TO CHECK</h4><div data-c3="checklist" class="bp-note"></div></div>
        <div class="gdp-chat"><h4>DIALOG<button class="bp-btn" data-c3="voice" title="While lit, pedal, PTT and Biggy Voice go to this dialog instead of Biggy" style="margin-left:auto;padding:4px 7px">VOICE</button><select data-c3="model" title="Who answers"></select></h4>
          <div class="gdp-msgs" data-c3="msgs"></div>
          <div class="gdp-say"><textarea data-c3="say" rows="2" placeholder="Ask or direct"></textarea><button class="bp-btn is-primary" data-c3="send">SEND</button></div></div></div></div>`;
  pane.append(root);
  const $ = (k) => root.querySelector(`[data-c3="${k}"]`);
  const canvas = root.querySelector('canvas'); const g = canvas.getContext('2d'); const statEl = root.querySelector('.gdp-stat');
  const stat = (m, err) => { statEl.textContent = m || ''; statEl.classList.toggle('is-error', !!err); };
  const st = { info: null, rev: null, data: null, batches: [], off: new Set(), view: { s: 1, x: 0, y: 0 }, picked: null, checks: true, chat: null, timer: null, voice: false, dirty: true };
  const alive = () => root.isConnected;
  const q = `rel=${encodeURIComponent(rel)}&kind=${encodeURIComponent(kind)}`;

  // ---------- drawing ----------
  function prepare(d) {
    const map = new Map();
    for (const p of d.prims) {
      const key = `${p[1]}|${p[2]}|${p[3]}`; let b = map.get(key);
      if (!b) { b = { layer: p[1], color: p[2], fill: p[3] === 1, path: new Path2D() }; map.set(key, b); }
      const c = p[5]; b.path.moveTo(c[0], c[1]); for (let i = 2; i < c.length; i += 2) b.path.lineTo(c[i], c[i + 1]); if (b.fill) b.path.closePath();
    }
    st.batches = [...map.values()].sort((a, b) => (a.fill ? 1 : 0) - (b.fill ? 1 : 0));
    st.flagged = new Set(d.checks.map((c) => c.loc).filter(Boolean));
  }
  function size() { const dpr = Math.min(2, window.devicePixelRatio || 1); const w = canvas.clientWidth || 1, h = canvas.clientHeight || 1; if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) { canvas.width = Math.floor(w * dpr); canvas.height = Math.floor(h * dpr); } return { dpr, w, h }; }
  function fit(box) {
    const d = st.data; if (!d) return; const b = box || d.box; const { w, h } = size(); const pad = box ? 0.35 : 0.03;
    const bw = Math.max(1e-6, b[2] - b[0]), bh = Math.max(1e-6, b[3] - b[1]); const s = Math.min(w / (bw * (1 + 2 * pad)), h / (bh * (1 + 2 * pad)));
    st.view = { s, x: w / 2 - s * (b[0] + bw / 2), y: h / 2 + s * (b[1] + bh / 2) }; st.dirty = true;
  }
  const toDraw = (px, py) => [(px - st.view.x) / st.view.s, (st.view.y - py) / st.view.s];
  function frame() {
    if (!alive()) return;
    if (st.dirty) {
      st.dirty = false; const { dpr } = size(); const v = st.view;
      g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = '#0b131a'; g.fillRect(0, 0, canvas.width, canvas.height);
      if (st.data) {
        g.setTransform(dpr * v.s, 0, 0, -dpr * v.s, dpr * v.x, dpr * v.y); g.lineWidth = 1 / v.s; g.lineJoin = 'round';
        for (const b of st.batches) { if (st.off.has(b.layer)) continue; if (b.fill) { g.fillStyle = b.color; g.fill(b.path, 'evenodd'); } else { g.strokeStyle = b.color; g.stroke(b.path); } }
        const boxOf = (e, color, width) => { const k = e.b; if (!k) return; const m = Math.max(k[2] - k[0], k[3] - k[1]) * 0.04 + 2 / v.s; g.strokeStyle = color; g.lineWidth = width / v.s; g.strokeRect(k[0] - m, k[1] - m, k[2] - k[0] + 2 * m, k[3] - k[1] + 2 * m); };
        if (st.checks) for (const e of st.data.ents) if (e.loc && st.flagged.has(e.loc)) boxOf(e, '#ffcf6b', 1.5);
        if (st.picked) boxOf(st.picked, '#ffff66', 2.5);
      }
    }
    requestAnimationFrame(frame);
  }
  new ResizeObserver(() => { st.dirty = true; }).observe(canvas);
  let drag = null;
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => { canvas.setPointerCapture(e.pointerId); drag = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY }; });
  canvas.addEventListener('pointermove', (e) => {
    const r = canvas.getBoundingClientRect(); const [dx, dy] = toDraw(e.clientX - r.left, e.clientY - r.top); if (st.data) $('pos').textContent = `${dx.toFixed(2)}, ${dy.toFixed(2)}`;
    if (!drag) return; st.view.x += e.clientX - drag.x; st.view.y += e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY; st.dirty = true;
  });
  canvas.addEventListener('pointerup', (e) => { const d = drag; drag = null; if (d && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 4 && e.button === 0) click(e); });
  function zoom(f, px, py) { const v = st.view; const s = Math.max(1e-4, Math.min(1e5, v.s * f)); v.x = px - (px - v.x) * (s / v.s); v.y = py - (py - v.y) * (s / v.s); v.s = s; st.dirty = true; }
  canvas.addEventListener('wheel', (e) => { e.preventDefault(); const r = canvas.getBoundingClientRect(); zoom(e.deltaY > 0 ? 0.87 : 1.15, e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  function click(e) {
    if (!st.data) return; const r = canvas.getBoundingClientRect(); const [x, y] = toDraw(e.clientX - r.left, e.clientY - r.top); const tol = 3 / st.view.s; let best = null, area = Infinity;
    const layerOn = new Map(st.data.layers.map((l, i) => [l.name, !st.off.has(i)]));
    for (const en of st.data.ents) {
      const b = en.b; if (!b || layerOn.get(en.layer) === false || x < b[0] - tol || x > b[2] + tol || y < b[1] - tol || y > b[3] + tol) continue;
      const a = (b[2] - b[0]) * (b[3] - b[1]) * (en.loc ? 0.25 : 1); if (a < area) { area = a; best = en; }
    }
    select(best);
  }
  function select(en) {
    st.picked = en; st.dirty = true; const s = $('sel');
    if (!en) { s.className = 'bp-note'; s.textContent = 'Click a unit.'; return; }
    const u = en.unit || {}; const lab = (u.lines && u.lines.length ? u.lines.map(clean).join(' / ') : clean(u.desc || en.text || ''));
    const chk = en.loc ? st.data.checks.filter((c) => c.loc === en.loc).map((c) => c.text) : [];
    const row = (k, v) => (v ? `<b>${k}</b><span>${esc(v)}</span>` : '');
    s.className = ''; s.innerHTML = `<div class="gdp-kv">${row('LOC', en.loc)}${row('TYPE', u.type || u.kind)}${row('BLOCK', u.block || en.name)}${row('LABEL', lab)}${row('ON E01', u.e01 && typeof u.e01 === 'string' && u.e01 !== en.loc ? clean(u.e01) : '')}${row('LAYER', en.layer)}${row('ITEM', en.loc ? '' : en.type)}</div>${chk.map((c) => `<div class="gdp-check is-plain">${esc(c)}</div>`).join('')}`;
    en.__say = { loc: en.loc || '', type: u.type || u.kind || en.type, block: u.block || en.name || '', label: lab.slice(0, 280), layer: en.layer, check: chk.join(' | ').slice(0, 280) };
  }
  function load(d) {
    st.data = d; st.picked = null; st.off = new Set(); prepare(d); select(null);
    $('layers').innerHTML = d.layers.map((l, i) => `<label class="gdp-layer" title="${esc(l.name)}"><input type="checkbox" checked data-layer="${i}"><span>${esc(l.name)}</span><small>${l.count}</small></label>`).join('');
    $('checklist').innerHTML = d.checks.length ? d.checks.map((c, i) => `<span class="gdp-check${c.loc ? '' : ' is-plain'}" data-check="${i}">${esc(c.text)}</span>`).join('') : 'Nothing flagged.';
    fit();
  }
  function layerVis() { st.off = new Set([...root.querySelectorAll('[data-layer]')].filter((x) => !x.checked).map((x) => Number(x.dataset.layer))); st.dirty = true; }

  // ---------- revisions ----------
  function revList() {
    const revs = st.info.revisions; $('rev').innerHTML = revs.length ? revs.slice().reverse().map((r) => `<option value="${esc(r.rev)}"${r.rev === st.rev ? ' selected' : ''}>${esc(r.rev.toUpperCase())}${r.approved ? ' · APPROVED' : ''}${r.routine ? ' · WORK' : ''}</option>`).join('') : '<option value="">no revisions</option>';
    const r = revs.find((x) => x.rev === st.rev); const blocked = r && (r.routine || (r.missing || []).length);
    $('approve').disabled = !st.rev || !!blocked; $('approve').title = r && r.routine ? 'Built with routine changes that are not accepted yet' : 'Write this revision to a DWG in the project drawing folder (never overwrites)';
    $('revinfo').innerHTML = r ? `<div class="gdp-kv"><b>BUILT</b><span>${esc(r.built || '')}</span><b>UNITS</b><span>${r.units} · ${r.found} of ${r.expected} found in the drawing</span>${(r.missing || []).length ? `<b>MISSING</b><span class="gdp-check is-plain">${esc(r.missing.join(', '))}</span>` : ''}<b>TO CHECK</b><span>${r.to_check}</span>${r.routine ? '<b>ROUTINE</b><span style="color:#ffcf6b">work copy, not accepted</span>' : ''}${r.approved ? `<b>APPROVED</b><span title="${esc(r.approved.dwg)}">${esc(r.approved.dwg.split('/').pop())}</span>` : ''}</div>` : '';
  }
  async function showRev(rev) {
    st.rev = rev; revList(); if (!rev) { st.data = null; st.dirty = true; return; }
    stat('Loading…');
    try { const r = await fetch(`/api/biggy/projects/genreview/viewer?${q}&rev=${encodeURIComponent(rev)}`, { credentials: 'same-origin', cache: 'no-store' }); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`); load(await r.json()); stat(''); }
    catch (e) { stat(e.message, true); }
  }
  async function refresh(pick) { st.info = await get('/genreview/info?' + q); const revs = st.info.revisions; await showRev(pick || (revs.length ? revs[revs.length - 1].rev : null)); if (st.info.running) poll(st.info.running); }
  function poll(job) {
    $('generate').disabled = true;
    const tick = async () => {
      if (!alive()) return;
      let s; try { s = await get('/genreview/status?job=' + encodeURIComponent(job)); } catch (e) { $('generate').disabled = false; return stat(e.message, true); }
      if (s.state === 'running') { stat(`Building ${s.rev} · ${s.elapsed}s`); return setTimeout(tick, 2000); }
      $('generate').disabled = false;
      if (s.state === 'failed' && !s.result?.rev) return stat(`Build failed: ${s.result?.error || 'see the generator'}`, true);
      stat(s.state === 'failed' ? `Built with a problem: ${s.result?.error || ''}` : '', s.state === 'failed'); await refresh(s.rev).catch(() => {});
    };
    tick();
  }

  // ---------- dialog (same as Create 3D) ----------
  function drawChat() {
    const c = st.chat; if (!c) return; const box = $('msgs'); const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    if (!$('model').options.length) $('model').innerHTML = c.models.map((m) => `<option value="${esc(m.id)}"${m.id === c.model ? ' selected' : ''}>${esc(m.label)}</option>`).join('');
    const who = (m) => (m.role === 'user' ? 'RICK' : (c.models.find((x) => x.id === m.model)?.label || 'ASSISTANT'));
    box.innerHTML = c.messages.map((m) => `<div class="gdp-msg${m.role === 'user' ? ' is-user' : ''}"><small>${who(m)} · ${esc((m.at || '').slice(11, 16))}${m.about ? ` · ${esc(m.about)}` : ''}</small><span>${esc(m.text || '')}</span>${(m.changed || []).map((x) => `<em>changed ${esc(x)}</em>`).join('')}${(m.refused || []).map((x) => `<em class="is-warn">not changed: ${esc(x)}</em>`).join('')}${m.rev && m.role !== 'user' ? `<em>built <a data-show-rev="${esc(m.rev)}">${esc(m.rev.toUpperCase())}</a>: ${esc(m.built || '')}${m.routine ? ' · work copy' : ''}</em>` : ''}${m.dwg ? `<em>generated ${esc(m.built || m.dwg)}</em>` : ''}${m.build_error ? `<em class="is-bad">build failed: ${esc(m.build_error)}</em>` : ''}${m.error ? `<em class="is-bad">${esc(m.error)}</em>` : ''}</div>`).join('')
      + (c.busy ? `<div class="gdp-msg"><small>${esc(c.busy.stage.toUpperCase())} · ${c.busy.elapsed}s</small></div>` : '');
    if (stick) box.scrollTop = box.scrollHeight;
    $('send').disabled = !!c.busy;
  }
  async function loadChat() {
    clearTimeout(st.timer); if (!alive()) return;
    const was = !!st.chat?.busy;
    try { st.chat = await get('/create3d/chat?' + q); } catch (e) { return; }
    drawChat();
    if (st.chat.busy) st.timer = setTimeout(loadChat, 2000);
    else if (was) { const last = st.chat.messages[st.chat.messages.length - 1]; if (last && last.rev) await refresh(last.rev).catch(() => {}); }
  }
  async function sendChat(spoken) {
    const ta = $('say'); const text = (typeof spoken === 'string' ? spoken : ta.value).trim(); if (!text) return { ok: false, detail: 'nothing was heard' };
    if (st.chat?.busy) return { ok: false, detail: 'it is still working on the last message' };
    try { st.chat = await post('/create3d/chat', { rel, kind, text, model: $('model').value, context: { rev: st.rev, selected: st.picked ? st.picked.__say : null } }); if (typeof spoken !== 'string') ta.value = ''; drawChat(); $('msgs').scrollTop = $('msgs').scrollHeight; st.timer = setTimeout(loadChat, 1500); return { ok: true, detail: '' }; }
    catch (e) { stat(e.message, true); return { ok: false, detail: String(e.message || e).slice(0, 160) }; }
  }
  // Voice: the voice service hands the pane in front what Rick said while VOICE is lit (static/voicemodule-glue.js).
  const voiceApi = { armed: () => alive() && st.voice, say: (text) => sendChat(String(text || '')) };
  window.__biggyCreate3d = voiceApi;
  const close = () => { clearTimeout(st.timer); if (window.__biggyCreate3d === voiceApi) delete window.__biggyCreate3d; root.remove(); };

  root.addEventListener('click', async (e) => {
    if (e.target.dataset.showRev) return showRev(e.target.dataset.showRev);
    if (e.target.dataset.check !== undefined) { const c = st.data.checks[Number(e.target.dataset.check)]; const en = c.loc && st.data.ents.find((x) => x.loc === c.loc); if (en) { select(en); fit(en.b); } return; }
    const t = e.target.closest('[data-c3]'); if (!t || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA') return;
    e.stopPropagation();
    try {
      const { w, h } = size();
      switch (t.dataset.c3) {
        case 'close': return close();
        case 'fit': return fit();
        case 'zin': return zoom(1.4, w / 2, h / 2);
        case 'zout': return zoom(1 / 1.4, w / 2, h / 2);
        case 'checks': st.checks = !st.checks; t.classList.toggle('is-on', st.checks); st.dirty = true; return;
        case 'all': case 'none': root.querySelectorAll('[data-layer]').forEach((x) => { x.checked = t.dataset.c3 === 'all'; }); return layerVis();
        case 'voice': st.voice = !st.voice; return t.classList.toggle('is-on', st.voice);
        case 'send': return sendChat();
        case 'setup': return setup();
        case 'generate': { st.info = await get('/genreview/info?' + q); if (!st.info.configured) { stat('Set up this generator for the project first.'); return setup(); } const r = await post('/genreview/start', { rel, kind }); return poll(r.job); }
        case 'approve': {
          if (t.dataset.armed !== '1') { t.dataset.armed = '1'; t.textContent = 'CONFIRM APPROVE'; setTimeout(() => { t.dataset.armed = ''; t.textContent = 'APPROVE'; }, 6000); return; }
          t.dataset.armed = ''; t.textContent = 'APPROVE'; t.disabled = true; stat('Writing the drawing…');
          try { const r = await post('/genreview/approve', { rel, kind, rev: st.rev }); st.info.revisions = r.revisions; revList(); stat(`Saved ${r.dwg.split('/').pop()} · ${r.found} of ${r.expected} units read back`); } finally { t.disabled = false; }
          return;
        }
      }
    } catch (err) { stat(err.message, true); }
  });
  root.addEventListener('change', (e) => { if (e.target.dataset.layer !== undefined) return layerVis(); if (e.target.dataset.c3 === 'rev') return showRev(e.target.value); });
  root.addEventListener('keydown', (e) => {
    if (e.target.dataset.c3 === 'say') { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); } else if (e.key === 'Escape') { e.stopPropagation(); e.target.blur(); } return; }
    if (e.key === 'Escape') { e.stopPropagation(); close(); }
  });
  frame(); loadChat();
  try { await refresh(); if (!st.info.revisions.length) stat(st.info.configured ? 'No revisions yet. GENERATE builds the first one.' : 'Not set up for this project yet. Use SETUP.'); }
  catch (e) { stat(e.message, true); }
  return root;
}
