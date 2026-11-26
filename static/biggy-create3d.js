// Biggy Project Reviews — Create 3D pane (2026-11-25).
// Builds a 3D model of the project's steel from its 2D sheet drawing and reviews it here: orbit, zoom, shading,
// layers, click a member, section cut, measure. Only an approved revision is written out as a DWG.
// Data: /api/biggy/projects/create3d/* (api/biggy_create3d.py). Opened from the CREATE 3D button on a project page.
import * as THREE from '/static/vendor/three/0.170.0/three.module.min.js';

const CSS = `
.c3d{position:absolute;inset:0;z-index:6;display:flex;flex-direction:column;background:#050a0e;border-radius:8px;color:#d9f7ff;font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace}
.c3d [hidden]{display:none!important}
.c3d-head,.c3d-bar{display:flex;align-items:center;gap:6px;padding:7px 10px;border-bottom:1px solid rgba(78,204,163,.22);flex-wrap:wrap}
.c3d-head .bp-crumb{flex:1;min-width:120px;color:#75e5b8;font-weight:800;letter-spacing:.1em;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.c3d select,.c3d input[type=text]{background:#0b1520;color:#d9f7ff;border:1px solid rgba(98,219,255,.28);border-radius:4px;font:10px ui-monospace,monospace;padding:4px 5px}
.c3d-bar{padding:5px 10px;gap:4px}.c3d-bar .bp-btn{padding:5px 7px}.c3d .bp-btn.is-on{background:rgba(78,204,163,.2);border-color:#75e5b8;color:#e8fff6}
.c3d-sep{width:1px;align-self:stretch;background:rgba(98,219,255,.2);margin:0 4px}
.c3d-main{flex:1;min-height:0;display:grid;grid-template-columns:190px minmax(0,1fr) 300px}
.c3d-layers,.c3d-info{overflow:auto;padding:8px 10px;border-right:1px solid rgba(98,219,255,.14)}
.c3d-info{border-right:0;border-left:1px solid rgba(98,219,255,.14);display:flex;flex-direction:column;overflow:hidden;padding:0}
.c3d-facts{padding:8px 10px;overflow:auto;max-height:42%;flex:none}
.c3d-chat{flex:1;min-height:0;display:flex;flex-direction:column;border-top:1px solid rgba(98,219,255,.14)}
.c3d-chat h4{display:flex;align-items:center;gap:6px;margin:0;padding:6px 10px}.c3d-chat h4 select{margin-left:0}
.c3d-msgs{flex:1;min-height:0;overflow:auto;padding:0 10px 6px;display:flex;flex-direction:column;gap:6px}
.c3d-msg{overflow-wrap:anywhere;border-left:2px solid rgba(98,219,255,.3);padding:1px 0 1px 7px}
.c3d-msg span{white-space:pre-wrap}.c3d-msg.is-user{border-color:#75e5b8;color:#bff3df}.c3d-msg small{display:block;color:#7896a6;font-size:9px;letter-spacing:.08em}
.c3d-msg em{display:block;font-style:normal;color:#8eb4c8}.c3d-msg em.is-bad{color:#ff9b93}.c3d-msg em.is-warn{color:#ffcf6b}
.c3d-msg a{color:#75e5b8;cursor:pointer;text-decoration:underline}
.c3d-say{display:flex;gap:6px;padding:6px 10px 8px;align-items:flex-end}
.c3d-say textarea{flex:1;min-width:0;resize:none;background:#0b1520;color:#d9f7ff;border:1px solid rgba(98,219,255,.28);border-radius:4px;font:11px/1.35 ui-monospace,monospace;padding:5px 6px}
.c3d h4{margin:2px 0 6px;color:#8eb4c8;font-size:9px;letter-spacing:.14em}
.c3d-layer{display:flex;align-items:center;gap:6px;padding:2px 0;cursor:pointer;white-space:nowrap}
.c3d-layer input{margin:0;flex:none}.c3d-layer i{width:9px;height:9px;border-radius:2px;flex:none;border:1px solid rgba(255,255,255,.25)}
.c3d-layer span{overflow:hidden;text-overflow:ellipsis}.c3d-layer small{margin-left:auto;color:#7896a6}
.c3d-view{position:relative;min-width:0;min-height:0}.c3d-view canvas{display:block;width:100%;height:100%;outline:none;cursor:grab}
.c3d-stat{position:absolute;left:8px;bottom:6px;color:#7896a6;font-size:10px;pointer-events:none}
.c3d-stat.is-error{color:#ff9b93}
.c3d-kv{display:grid;grid-template-columns:62px 1fr;gap:2px 6px;margin-bottom:8px}.c3d-kv b{color:#8eb4c8;font-weight:400}.c3d-kv span{overflow-wrap:anywhere}
.c3d-note{color:#ffcf6b}
.c3d-setup{position:absolute;inset:0;z-index:3;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center}
.c3d-setup>div{width:min(560px,92%);background:#0a141c;border:1px solid rgba(78,204,163,.4);border-radius:8px;padding:12px 14px;display:grid;gap:6px}
.c3d-setup label{color:#8eb4c8;font-size:9px;letter-spacing:.1em}.c3d-setup select,.c3d-setup input{width:100%;box-sizing:border-box}
.c3d-setup footer{display:flex;justify-content:flex-end;gap:8px;margin-top:6px}
`;
let cssDone = false;
const ftin = (v) => { const neg = v < 0; v = Math.abs(v); let ft = Math.floor(v / 12); let inch = Math.round((v - ft * 12) * 16) / 16; if (inch >= 12) { ft += 1; inch = 0; } const w = Math.floor(inch); const f = Math.round((inch - w) * 16); const g = (a, b) => (b ? g(b, a % b) : a); const d = f ? g(f, 16) : 1; return `${neg ? '-' : ''}${ft}'-${w}${f ? ` ${f / d}/${16 / d}` : ''}"`; };

export async function openCreate3D({ pane, rel, get, post, esc }) {
  if (!cssDone) { const s = document.createElement('style'); s.textContent = CSS; document.head.append(s); cssDone = true; }
  pane.querySelector('.c3d')?.remove();
  const root = document.createElement('div'); root.className = 'c3d';
  const name = rel.split('/').pop();
  root.innerHTML = `<div class="c3d-head"><div class="bp-crumb">PROJECTS / ${esc(name)} / CREATE 3D</div>
      <select data-c3="rev" title="Revision"></select>
      <button class="bp-btn is-primary" data-c3="generate" title="Build a new revision from the sheet drawing">GENERATE</button>
      <button class="bp-btn" data-c3="approve" title="Write this revision to a DWG in the project drawing folder (never overwrites)">APPROVE</button>
      <button class="bp-btn" data-c3="setup" title="Sheet drawing and output folder">SETUP</button>
      <button class="bp-x" data-c3="close" aria-label="Close Create 3D">×</button></div>
    <div class="c3d-bar">
      ${['TOP', 'N', 'S', 'E', 'W'].map((v) => `<button class="bp-btn" data-view="${v}">${v}</button>`).join('')}<span class="c3d-sep"></span>
      ${['SW', 'SE', 'NE', 'NW'].map((v) => `<button class="bp-btn" data-view="${v}" title="${v} isometric">${v}</button>`).join('')}<span class="c3d-sep"></span>
      <button class="bp-btn is-on" data-shade="shaded">SHADED</button><button class="bp-btn" data-shade="edges">EDGES</button><button class="bp-btn" data-shade="wire">WIRE</button><span class="c3d-sep"></span>
      <button class="bp-btn" data-c3="fit">FIT</button><span class="c3d-sep"></span>
      <button class="bp-btn" data-c3="section" title="Cut the model at a height or a grid position">SECTION</button>
      <select data-c3="sec-axis" hidden><option value="z">HEIGHT</option><option value="x">X</option><option value="y">Y</option></select>
      <input type="range" data-c3="sec-pos" min="0" max="1000" value="1000" hidden style="width:150px"><span data-c3="sec-val" class="bp-note" hidden></span><span class="c3d-sep"></span>
      <button class="bp-btn" data-c3="measure" title="Click two points">MEASURE</button><span data-c3="meas-val" class="bp-note"></span>
    </div>
    <div class="c3d-main"><div class="c3d-layers"><h4>LAYERS</h4><div class="c3d-bar" style="padding:0 0 6px;border:0"><button class="bp-btn" data-c3="all">ALL</button><button class="bp-btn" data-c3="none">NONE</button></div><div data-c3="layers"></div></div>
      <div class="c3d-view"><canvas tabindex="0"></canvas><div class="c3d-stat"></div></div>
      <div class="c3d-info"><div class="c3d-facts"><h4>SELECTED</h4><div data-c3="sel" class="bp-note">Click a member.</div><h4 style="margin-top:12px">REVISION</h4><div data-c3="revinfo" class="bp-note"></div></div>
        <div class="c3d-chat"><h4>DIALOG<button class="bp-btn" data-c3="voice" title="While lit, pedal, PTT and Biggy Voice go to this dialog instead of Biggy" style="margin-left:auto;padding:4px 7px">VOICE</button><select data-c3="model" title="Who answers"></select></h4><div class="c3d-msgs" data-c3="msgs"></div>
          <div class="c3d-say"><textarea data-c3="say" rows="2" placeholder="Ask or direct"></textarea><button class="bp-btn is-primary" data-c3="send">SEND</button></div></div></div></div>`;
  pane.append(root);
  const $ = (k) => root.querySelector(`[data-c3="${k}"]`);
  const canvas = root.querySelector('canvas'); const statEl = root.querySelector('.c3d-stat');
  const stat = (m, err) => { statEl.textContent = m || ''; statEl.classList.toggle('is-error', !!err); };
  const st = { info: null, rev: null, data: null, shade: 'shaded', measure: null, sec: false, alive: true, picked: null, chat: null, chatTimer: null, voice: false };

  // ---------- three ----------
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true }); renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.setClearColor(0x0b131a); renderer.localClippingEnabled = true;
  const scene = new THREE.Scene(); const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, -1e6, 1e6); cam.up.set(0, 0, 1);
  scene.add(new THREE.AmbientLight(0xffffff, 1.5)); const sun = new THREE.DirectionalLight(0xffffff, 1.6); scene.add(sun);
  const model = new THREE.Group(), edges = new THREE.Group(), marks = new THREE.Group(); scene.add(model, edges, marks);
  const clip = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1e9);
  const orbit = { target: new THREE.Vector3(), az: -2.2, el: 0.6, half: 500 }; const box = new THREE.Box3();
  let dirty = true;
  function frame() {
    if (!st.alive) return;
    if (dirty) {
      dirty = false;
      const w = canvas.clientWidth || 1, h = canvas.clientHeight || 1;
      if (canvas.width !== Math.floor(w * renderer.getPixelRatio()) || canvas.height !== Math.floor(h * renderer.getPixelRatio())) renderer.setSize(w, h, false);
      const a = w / h; cam.left = -orbit.half * a; cam.right = orbit.half * a; cam.top = orbit.half; cam.bottom = -orbit.half;
      const el = Math.max(-1.5607, Math.min(1.5607, orbit.el));
      const dir = new THREE.Vector3(Math.cos(el) * Math.cos(orbit.az), Math.cos(el) * Math.sin(orbit.az), Math.sin(el));
      cam.position.copy(orbit.target).addScaledVector(dir, 5000); cam.up.set(0, 0, 1);
      if (Math.abs(el) > 1.55) cam.up.set(0, 1, 0);
      cam.lookAt(orbit.target); cam.updateProjectionMatrix();
      sun.position.copy(cam.position).add(new THREE.Vector3(300, 200, 800));
      renderer.render(scene, cam);
    }
    requestAnimationFrame(frame);
  }
  const redraw = () => { dirty = true; };
  new ResizeObserver(redraw).observe(canvas);
  function fit() { if (box.isEmpty()) return; const s = box.getSize(new THREE.Vector3()); box.getCenter(orbit.target); orbit.half = Math.max(s.x, s.y, s.z) * 0.62; redraw(); }
  const VIEWS = { TOP: [-Math.PI / 2, Math.PI / 2], N: [Math.PI / 2, 0], S: [-Math.PI / 2, 0], E: [0, 0], W: [Math.PI, 0], SW: [-2.356, 0.615], SE: [-0.785, 0.615], NE: [0.785, 0.615], NW: [2.356, 0.615] };

  // ---------- pointer: left drag orbit, right or shift drag pan, wheel zoom, click select ----------
  let drag = null;
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => { canvas.setPointerCapture(e.pointerId); drag = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, pan: e.button !== 0 || e.shiftKey }; });
  canvas.addEventListener('pointermove', (e) => {
    if (!drag) return; const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY;
    if (drag.pan) {
      const k = (2 * orbit.half) / (canvas.clientHeight || 1); const right = new THREE.Vector3(), up = new THREE.Vector3();
      cam.matrixWorld.extractBasis(right, up, new THREE.Vector3()); orbit.target.addScaledVector(right, -dx * k).addScaledVector(up, dy * k);
    } else { orbit.az -= dx * 0.008; orbit.el += dy * 0.008; }
    redraw();
  });
  canvas.addEventListener('pointerup', (e) => { const d = drag; drag = null; if (d && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 4 && e.button === 0) click(e); });
  canvas.addEventListener('wheel', (e) => { e.preventDefault(); orbit.half = Math.max(6, Math.min(50000, orbit.half * (e.deltaY > 0 ? 1.15 : 0.87))); redraw(); }, { passive: false });
  const ray = new THREE.Raycaster();
  function hit(e) {
    const r = canvas.getBoundingClientRect(); const p = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(p, cam);
    return ray.intersectObjects(model.children.filter((m) => m.visible), false).find((h) => !st.sec || clip.distanceToPoint(h.point) >= 0);
  }
  function click(e) {
    const h = hit(e);
    if (st.measure) {
      if (!h) return;
      if (st.measure.length === 2) st.measure = [];
      st.measure.push(h.point.clone()); drawMeasure(); return;
    }
    select(h ? h.object : null);
  }
  function drawMeasure() {
    marks.children.filter((c) => c.userData.meas).forEach((c) => marks.remove(c));
    const pts = st.measure || [];
    if (pts.length === 2) {
      const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0xffcf6b, depthTest: false })); l.userData.meas = true; l.renderOrder = 9; marks.add(l);
      const d = pts[0].distanceTo(pts[1]); const v = pts[1].clone().sub(pts[0]);
      $('meas-val').textContent = `${ftin(d)}  (dx ${ftin(Math.abs(v.x))}, dy ${ftin(Math.abs(v.y))}, dz ${ftin(Math.abs(v.z))})`;
    } else $('meas-val').textContent = pts.length === 1 ? 'second point…' : (st.measure ? 'first point…' : '');
    redraw();
  }
  function select(mesh) {
    marks.children.filter((c) => c.userData.sel).forEach((c) => marks.remove(c));
    const s = $('sel');
    if (!mesh) { st.picked = null; s.className = 'bp-note'; s.textContent = 'Click a member.'; redraw(); return; }
    const o = mesh.userData.o; const hl = new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry, 20), new THREE.LineBasicMaterial({ color: 0xffff66, depthTest: false, clippingPlanes: st.sec ? [clip] : [] })); hl.userData.sel = true; hl.renderOrder = 8; marks.add(hl);
    mesh.geometry.computeBoundingBox(); const b = mesh.geometry.boundingBox; const z = b.getSize(new THREE.Vector3());
    st.picked = { id: o.id, label: o.label, mark: o.mark, size: o.size, layer: o.layer, source: o.source, note: o.note, extent: `${ftin(z.x)} x ${ftin(z.y)} x ${ftin(z.z)}`, top_el: ftin(b.max.z), bot_el: ftin(b.min.z) };
    const row = (k, v) => (v ? `<b>${k}</b><span>${esc(v)}</span>` : '');
    s.className = ''; s.innerHTML = `<div class="c3d-kv">${row('ITEM', o.label)}${row('MARK', o.mark)}${row('SIZE', o.size)}${row('LAYER', o.layer)}${row('SOURCE', o.source)}
      ${row('EXTENT', `${ftin(z.x)} x ${ftin(z.y)} x ${ftin(z.z)}`)}${row('TOP EL', ftin(b.max.z))}${row('BOT EL', ftin(b.min.z))}</div>${o.note ? `<div class="c3d-note">${esc(o.note)}</div>` : ''}`;
    redraw();
  }

  // ---------- model ----------
  const mats = {};
  function clear() { for (const g of [model, edges, marks]) { g.children.slice().forEach((c) => { c.geometry?.dispose(); g.remove(c); }); } box.makeEmpty(); }
  function load(data) {
    clear(); st.data = data; select(null);
    for (const l of data.layers) {
      const c = new THREE.Color(l.rgb[0] / 255, l.rgb[1] / 255, l.rgb[2] / 255);
      mats[l.name] = new THREE.MeshLambertMaterial({ color: c, flatShading: true, side: THREE.DoubleSide, clippingPlanes: [] });
    }
    for (const o of data.objects) {
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(o.v, 3)); g.setIndex(o.f); const flat = g.toNonIndexed(); flat.computeVertexNormals(); g.dispose();
      const m = new THREE.Mesh(flat, mats[o.layer]); m.userData.o = o; model.add(m);
    }
    box.setFromObject(model);
    // grid lines and level marks for orientation
    const gm = new THREE.LineBasicMaterial({ color: 0x35505e }); const z0 = data.base_z; const xs = Object.values(data.grids.x), ys = Object.values(data.grids.y);
    const seg = (a, b) => { const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...a), new THREE.Vector3(...b)]), gm); l.userData.grid = true; marks.add(l); };
    xs.forEach((x) => seg([x, Math.min(...ys) - 72, z0], [x, Math.max(...ys) + 72, z0])); ys.forEach((y) => seg([Math.min(...xs) - 72, y, z0], [Math.max(...xs) + 72, y, z0]));
    $('layers').innerHTML = data.layers.map((l) => `<label class="c3d-layer" title="${esc(l.name)}"><input type="checkbox" checked data-layer="${esc(l.name)}"><i style="background:rgb(${l.rgb.join(',')})"></i><span>${esc(l.name)}</span><small>${l.count}</small></label>`).join('');
    setShade(st.shade); setSection(); fit();
  }
  function layerVis() {
    const on = new Set([...root.querySelectorAll('[data-layer]')].filter((x) => x.checked).map((x) => x.dataset.layer));
    model.children.forEach((m) => { m.visible = on.has(m.userData.o.layer); }); edges.children.forEach((e) => { e.visible = on.has(e.userData.layer); }); redraw();
  }
  function setShade(mode) {
    st.shade = mode; root.querySelectorAll('[data-shade]').forEach((b) => b.classList.toggle('is-on', b.dataset.shade === mode));
    Object.values(mats).forEach((m) => { m.wireframe = mode === 'wire'; });
    if (mode === 'edges' && !edges.children.length) {
      const em = new THREE.LineBasicMaterial({ color: 0x0a1014, clippingPlanes: st.sec ? [clip] : [] }); edges.userData.mat = em;
      model.children.forEach((m) => { const e = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 20), em); e.userData.layer = m.userData.o.layer; e.visible = m.visible; edges.add(e); });
    }
    edges.visible = mode === 'edges'; redraw();
  }
  function setSection() {
    const on = st.sec; ['sec-axis', 'sec-pos', 'sec-val'].forEach((k) => { $(k).hidden = !on; }); $('section').classList.toggle('is-on', on);
    const planes = on ? [clip] : []; Object.values(mats).forEach((m) => { m.clippingPlanes = planes; m.needsUpdate = true; }); if (edges.userData.mat) { edges.userData.mat.clippingPlanes = planes; edges.userData.mat.needsUpdate = true; } marks.children.filter((c) => c.userData.sel).forEach((c) => { c.material.clippingPlanes = planes; c.material.needsUpdate = true; });
    if (on && !box.isEmpty()) {
      const ax = $('sec-axis').value; const lo = box.min[ax], hi = box.max[ax]; const v = lo + (hi - lo) * (Number($('sec-pos').value) / 1000);
      clip.normal.set(ax === 'x' ? -1 : 0, ax === 'y' ? -1 : 0, ax === 'z' ? -1 : 0); clip.constant = v; $('sec-val').textContent = ftin(v);
    }
    redraw();
  }

  // ---------- data ----------
  function revList() {
    const revs = st.info.revisions; $('rev').innerHTML = revs.length ? revs.slice().reverse().map((r) => `<option value="${esc(r.rev)}"${r.rev === st.rev ? ' selected' : ''}>${esc(r.rev.toUpperCase())}${r.approved ? ' · APPROVED' : ''}${r.routine ? ' · WORK' : ''}</option>`).join('') : '<option value="">no revisions</option>';
    const r = revs.find((x) => x.rev === st.rev); $('approve').disabled = !st.rev || !!(r && r.routine); $('approve').title = r && r.routine ? 'Built with routine changes that are not accepted yet' : 'Write this revision to a DWG in the project drawing folder (never overwrites)';
    $('revinfo').innerHTML = r ? `<div class="c3d-kv"><b>BUILT</b><span>${esc(r.built || '')}</span><b>SOLIDS</b><span>${r.solids}${r.bad ? ` · ${r.bad} failed the solid check` : ' · all pass the solid check'}</span><b>MEMBERS</b><span>${r.members}</span><b>TO CHECK</b><span>${r.to_check}</span>${r.routine ? '<b>ROUTINE</b><span class="c3d-note">work copy, not accepted</span>' : ''}${r.approved ? `<b>APPROVED</b><span title="${esc(r.approved.dwg)}">${esc(r.approved.dwg.split('/').pop())}</span>` : ''}</div>` : '';
  }
  async function showRev(rev) {
    st.rev = rev; revList(); if (!rev) { clear(); redraw(); return; }
    stat('Loading…');
    try { const r = await fetch(`/api/biggy/projects/create3d/viewer?rel=${encodeURIComponent(rel)}&rev=${encodeURIComponent(rev)}`, { credentials: 'same-origin', cache: 'no-store' }); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`); load(await r.json()); stat(''); }
    catch (e) { stat(e.message, true); }
  }
  async function refresh(pick) { st.info = await get('/create3d/info?rel=' + encodeURIComponent(rel)); const revs = st.info.revisions; await showRev(pick || (revs.length ? revs[revs.length - 1].rev : null)); if (st.info.running) poll(st.info.running); }
  function poll(job) {
    $('generate').disabled = true;
    const tick = async () => {
      if (!st.alive) return;
      let s; try { s = await get('/create3d/status?job=' + encodeURIComponent(job)); } catch (e) { $('generate').disabled = false; return stat(e.message, true); }
      if (s.state === 'running') { stat(`Building ${s.rev} · ${s.elapsed}s`); return setTimeout(tick, 2000); }
      $('generate').disabled = false;
      if (s.state === 'failed') return stat(`Build failed: ${s.result?.error || 'see the generator'}`, true);
      stat(''); await refresh(s.rev);
    };
    tick();
  }
  // ---------- dialog ----------
  function viewText() {
    const deg = (r) => Math.round((r * 180) / Math.PI); const on = [...root.querySelectorAll('[data-layer]')]; const off = on.filter((x) => !x.checked).length;
    return `azimuth ${deg(orbit.az)}, elevation ${deg(orbit.el)}, ${st.shade}${st.sec ? `, section at ${$('sec-axis').value.toUpperCase()} ${$('sec-val').textContent}` : ''}${off ? `, ${off} of ${on.length} layers off` : ''}`;
  }
  function drawChat() {
    const c = st.chat; if (!c) return; const box2 = $('msgs'); const stick = box2.scrollHeight - box2.scrollTop - box2.clientHeight < 40;
    if (!$('model').options.length) $('model').innerHTML = c.models.map((m) => `<option value="${esc(m.id)}"${m.id === c.model ? ' selected' : ''}>${esc(m.label)}</option>`).join('');
    const who = (m) => (m.role === 'user' ? 'RICK' : (c.models.find((x) => x.id === m.model)?.label || 'ASSISTANT'));
    box2.innerHTML = c.messages.map((m) => `<div class="c3d-msg${m.role === 'user' ? ' is-user' : ''}"><small>${who(m)} · ${esc((m.at || '').slice(11, 16))}${m.about ? ` · ${esc(m.about)}` : ''}</small><span>${esc(m.text || '')}</span>${(m.changed || []).map((x) => `<em>changed ${esc(x)}</em>`).join('')}${(m.refused || []).map((x) => `<em class="is-warn">not changed: ${esc(x)}</em>`).join('')}${m.rev && m.role !== 'user' ? `<em>built <a data-show-rev="${esc(m.rev)}">${esc(m.rev.toUpperCase())}</a>: ${esc(m.built || '')}${m.routine ? ' · work copy' : ''}</em>` : ''}${m.build_error ? `<em class="is-bad">build failed: ${esc(m.build_error)}</em>` : ''}${m.error ? `<em class="is-bad">${esc(m.error)}</em>` : ''}</div>`).join('')
      + (c.busy ? `<div class="c3d-msg"><small>${esc(c.busy.stage.toUpperCase())} · ${c.busy.elapsed}s</small></div>` : '');
    if (stick) box2.scrollTop = box2.scrollHeight;
    $('send').disabled = !!c.busy;
  }
  async function loadChat() {
    if (!st.alive) return; clearTimeout(st.chatTimer);
    const was = !!st.chat?.busy; const n = st.chat?.messages.length || 0;
    try { st.chat = await get('/create3d/chat?rel=' + encodeURIComponent(rel)); } catch (e) { return; }
    drawChat();
    if (st.chat.busy) st.chatTimer = setTimeout(loadChat, 2000);
    else if (was) { const last = st.chat.messages[st.chat.messages.length - 1]; if (last && last.rev && st.chat.messages.length > n - 1) await refresh(last.rev); }
  }
  async function sendChat(spoken) {
    const ta = $('say'); const text = (typeof spoken === 'string' ? spoken : ta.value).trim(); if (!text) return { ok: false, detail: 'nothing was heard' };
    if (st.chat?.busy) return { ok: false, detail: 'it is still working on the last message' };
    try { st.chat = await post('/create3d/chat', { rel, text, model: $('model').value, context: { rev: st.rev, selected: st.picked, view: viewText() } }); if (typeof spoken !== 'string') ta.value = ''; drawChat(); $('msgs').scrollTop = $('msgs').scrollHeight; st.chatTimer = setTimeout(loadChat, 1500); return { ok: true, detail: '' }; }
    catch (e) { stat(e.message, true); return { ok: false, detail: String(e.message || e).slice(0, 160) }; }
  }
  // Voice: while VOICE is lit the voice service hands this pane what Rick said (static/voicemodule-glue.js).
  const voiceApi = { armed: () => st.alive && st.voice && root.isConnected, say: (text) => sendChat(String(text || '')) };
  window.__biggyCreate3d = voiceApi;
  function setup() {
    const c = st.info.config; const d = document.createElement('div'); d.className = 'c3d-setup';
    d.innerHTML = `<div><label>STEEL SHEET DRAWING</label><select data-s="sheet_drawing"><option value=""></option>${st.info.dwgs.map((f) => `<option${f === c.sheet_drawing ? ' selected' : ''}>${esc(f)}</option>`).join('')}</select>
      <label>SAVE THE APPROVED DRAWING IN (project folder path)</label><input type="text" data-s="output_dir" value="${esc(c.output_dir || '')}">
      <label>DRAWING NAME (before APPROVED)</label><input type="text" data-s="base_name" value="${esc(c.base_name || '')}">
      <footer><span class="bp-status" style="flex:1"></span><button class="bp-btn" data-s-act="cancel">CANCEL</button><button class="bp-btn is-primary" data-s-act="save">SAVE</button></footer></div>`;
    d.addEventListener('click', async (e) => {
      const a = e.target.dataset.sAct; if (!a) return; if (a === 'cancel') return d.remove();
      const out = {}; d.querySelectorAll('[data-s]').forEach((x) => { out[x.dataset.s] = x.value; });
      try { st.info = await post('/create3d/config', { rel, config: out }); d.remove(); revList(); } catch (err) { d.querySelector('.bp-status').textContent = err.message; }
    });
    root.append(d);
  }
  root.addEventListener('click', async (e) => {
    if (e.target.dataset.showRev) return showRev(e.target.dataset.showRev);
    const t = e.target.closest('[data-c3],[data-view],[data-shade]'); if (!t || t.tagName === 'SELECT' || t.tagName === 'INPUT' || t.tagName === 'TEXTAREA') return;
    try {
      if (t.dataset.view) { [orbit.az, orbit.el] = VIEWS[t.dataset.view]; return redraw(); }
      if (t.dataset.shade) return setShade(t.dataset.shade);
      switch (t.dataset.c3) {
        case 'voice': st.voice = !st.voice; return t.classList.toggle('is-on', st.voice);
        case 'close': st.alive = false; if (window.__biggyCreate3d === voiceApi) delete window.__biggyCreate3d; clearTimeout(st.chatTimer); renderer.dispose(); return root.remove();
        case 'send': return sendChat();
        case 'fit': return fit();
        case 'all': case 'none': root.querySelectorAll('[data-layer]').forEach((x) => { x.checked = t.dataset.c3 === 'all'; }); return layerVis();
        case 'section': st.sec = !st.sec; return setSection();
        case 'measure': st.measure = st.measure ? null : []; t.classList.toggle('is-on', !!st.measure); return drawMeasure();
        case 'setup': return setup();
        case 'generate': { if (!st.info.saved) { stat('Check SETUP once for this project, then generate.'); return setup(); } const r = await post('/create3d/start', { rel }); return poll(r.job); }
        case 'approve': {
          if (t.dataset.armed !== '1') { t.dataset.armed = '1'; t.textContent = 'CONFIRM APPROVE'; setTimeout(() => { t.dataset.armed = ''; t.textContent = 'APPROVE'; }, 6000); return; }
          t.dataset.armed = ''; t.textContent = 'APPROVE'; t.disabled = true; stat('Writing the drawing…');
          try { const r = await post('/create3d/approve', { rel, rev: st.rev }); st.info.revisions = r.revisions; revList(); stat(`Saved ${r.dwg.split('/').pop()} · ${r.solids_read_back} solids read back`); } finally { t.disabled = false; }
          return;
        }
      }
    } catch (err) { stat(err.message, true); }
  });
  root.addEventListener('change', (e) => {
    if (e.target.dataset.layer) return layerVis();
    if (e.target.dataset.c3 === 'rev') return showRev(e.target.value);
    if (e.target.dataset.c3 === 'sec-axis') return setSection();
  });
  root.addEventListener('input', (e) => { if (e.target.dataset.c3 === 'sec-pos') setSection(); });
  root.addEventListener('keydown', (e) => {
    if (e.target.dataset.c3 === 'say') { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); } else if (e.key === 'Escape') { e.stopPropagation(); e.target.blur(); } return; }
    if (e.key === 'Escape') { e.stopPropagation(); if (root.querySelector('.c3d-setup')) root.querySelector('.c3d-setup').remove(); else $('close').click(); } });
  frame(); loadChat();
  try { await refresh(); if (!st.info.revisions.length) stat(st.info.job_file ? 'No revisions yet. GENERATE builds the first one.' : 'This project has no job file yet (grids, levels, view map).', !st.info.job_file); }
  catch (e) { stat(e.message, true); }
  return root;
}
