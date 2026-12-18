// Biggy GUI Whiteboard (Workspace → Whiteboard) — local, Whimsical-style board editor.
// Boards are stored by /api/biggy/whiteboard (Build Docs/Whiteboard/boards on the Z share).
const API = '/api/biggy/whiteboard';
const NS = 'http://www.w3.org/2000/svg';
const XNS = 'http://www.w3.org/1999/xhtml';
const GRID = 8;

export const COLORS = {
  mint: '#3fd0b5', blue: '#4aa8ff', orange: '#f5a34b', purple: '#a66bff', gray: '#8a99a8',
  slate: '#617789', yellow: '#f2cf4a', red: '#ef5b6b', pink: '#e267c9', white: '#e6eef2',
};
const LEGEND = {
  mint: 'Mint — verified in current inspection', blue: 'Blue — established role / module',
  orange: 'Orange — migration or unresolved state', purple: 'Purple — requested target, not deployed',
  gray: 'Gray', slate: 'Slate', yellow: 'Yellow', red: 'Red', pink: 'Pink', white: 'White',
};
const DARK_TEXT_ON = new Set(['mint', 'orange', 'yellow', 'white', 'gray']);
const SIZE_PX = {s: 12, m: 14, l: 20, xl: 28};
const DEFAULTS = {
  rect: {w: 192, h: 96, color: 'blue'}, pill: {w: 176, h: 72, color: 'blue'},
  cylinder: {w: 176, h: 120, color: 'blue'}, diamond: {w: 144, h: 144, color: 'blue'},
  sticky: {w: 200, h: 200, color: 'yellow', fill: 'solid', size: 's', align: 'left'},
  text: {w: 220, h: 40, color: 'white', size: 'm', align: 'left'},
  section: {w: 640, h: 40, color: 'blue', size: 'l', align: 'left'},
  table: {w: 480, h: 160, color: 'slate'},
};
const CREATE_TOOLS = new Set(Object.keys(DEFAULTS));
const TOOL_KEYS = {v: 'select', h: 'hand', r: 'rect', p: 'pill', y: 'cylinder', d: 'diamond', s: 'sticky', t: 'text', e: 'section', b: 'table', c: 'connector'};

const $ = id => document.getElementById(id);
const svg = $('wb-svg'), world = $('wb-world'), gItems = $('wb-items'), gConns = $('wb-conns'), gOver = $('wb-overlay');
const stage = $('wb-stage'), ctxBar = $('wb-ctx'), pop = $('wb-pop');

const S = {
  board: {title: 'Untitled board', items: [], connectors: []}, id: null, rev: 0,
  sel: new Set(), tool: 'select', view: {k: 1, tx: 0, ty: 0},
  undo: [], redo: [], dirty: false, saving: false, saveAgain: false, conflictRev: null,
  hover: null, space: false, editing: null, clip: null, list: [], owner: false, doc: null,
};
const REVIEW = {draft: 'Draft', in_review: 'In review', approved: 'Approved', changes_requested: 'Changes requested', disputed: 'Disputed', stopped: 'Stopped'};
const REVIEW_SHORT = {draft: 'Draft', in_review: 'In review', approved: 'Approved', changes_requested: 'Changes', disputed: 'Disputed', stopped: 'Stopped'};
// Governance G3: Rick's four rulings on a disputed item (owner only; the server checks).
const RULINGS = [['uphold_builder', 'Uphold builder', 'Rule for the builder: the item is approved'], ['uphold_verifier', 'Uphold verifier', 'Rule for the verifier: changes are requested'],
  ['changes_requested', 'Changes…', 'Request changes (asks for a note)'], ['stop', 'Stop', 'Stop this work']];

// ---------- helpers ----------
const uid = p => p + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
const el = (tag, attrs = {}, parent) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (parent) parent.append(n); return n; };
const snap = v => Math.round(v / GRID) * GRID;
const itemById = id => S.board.items.find(i => i.id === id);
const connById = id => S.board.connectors.find(c => c.id === id);
const selItems = () => S.board.items.filter(i => S.sel.has(i.id));
const selConns = () => S.board.connectors.filter(c => S.sel.has(c.id));
const clone = o => JSON.parse(JSON.stringify(o));
function toWorld(ev) { const r = svg.getBoundingClientRect(); return {x: (ev.clientX - r.left - S.view.tx) / S.view.k, y: (ev.clientY - r.top - S.view.ty) / S.view.k}; }
function toScreen(x, y) { return {x: x * S.view.k + S.view.tx, y: y * S.view.k + S.view.ty}; }
function hexA(hex, a) { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; }
function bbox(items) {
  if (!items.length) return null;
  let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
  for (const i of items) { x1 = Math.min(x1, i.x); y1 = Math.min(y1, i.y); x2 = Math.max(x2, i.x + i.w); y2 = Math.max(y2, i.y + i.h); }
  return {x: x1, y: y1, w: x2 - x1, h: y2 - y1};
}
function csrfHeaders() {
  let token = '';
  try { token = window.parent?.__HERMES_CONFIG__?.csrfToken || window.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { /* cross-origin parent */ }
  return token ? {'X-Hermes-CSRF-Token': token} : {};
}
function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } return null; }

// ---------- undo ----------
let pending = null;
function begin() { pending = JSON.stringify(S.board); }
function commit() {
  if (pending === null) return;
  const now = JSON.stringify(S.board);
  if (now !== pending) { S.undo.push(pending); if (S.undo.length > 200) S.undo.shift(); S.redo = []; markDirty(); }
  pending = null; updateButtons();
}
function change(fn) { begin(); fn(); commit(); render(); }
function undo() { if (!S.undo.length) return; S.redo.push(JSON.stringify(S.board)); S.board = JSON.parse(S.undo.pop()); pruneSel(); markDirty(); render(); }
function redo() { if (!S.redo.length) return; S.undo.push(JSON.stringify(S.board)); S.board = JSON.parse(S.redo.pop()); pruneSel(); markDirty(); render(); }
function pruneSel() { for (const id of [...S.sel]) if (!itemById(id) && !connById(id)) S.sel.delete(id); }
function updateButtons() { $('wb-undo').disabled = !S.undo.length; $('wb-redo').disabled = !S.redo.length; }

// ---------- markers ----------
function marker(color) {
  const id = 'wb-arr-' + color;
  if (!document.getElementById(id)) {
    const m = el('marker', {id, viewBox: '0 0 10 10', refX: '9', refY: '5', markerWidth: '7', markerHeight: '7', orient: 'auto-start-reverse', markerUnits: 'strokeWidth'}, svg.querySelector('defs'));
    el('path', {d: 'M0 0L10 5L0 10z', fill: COLORS[color] || COLORS.gray}, m);
  }
  return `url(#${id})`;
}

// ---------- geometry ----------
const SIDES = {top: [0.5, 0, 0, -1], bottom: [0.5, 1, 0, 1], left: [0, 0.5, -1, 0], right: [1, 0.5, 1, 0]};
function anchor(it, side) { const s = SIDES[side]; return {x: it.x + it.w * s[0], y: it.y + it.h * s[1], dx: s[2], dy: s[3]}; }
function autoSides(a, b) {
  const hgap = Math.max(b.x - (a.x + a.w), a.x - (b.x + b.w));
  const vgap = Math.max(b.y - (a.y + a.h), a.y - (b.y + b.h));
  const acx = a.x + a.w / 2, bcx = b.x + b.w / 2, acy = a.y + a.h / 2, bcy = b.y + b.h / 2;
  if (hgap >= vgap) return bcx >= acx ? ['right', 'left'] : ['left', 'right'];
  return bcy >= acy ? ['bottom', 'top'] : ['top', 'bottom'];
}
export function routeConnector(c, a, b) {
  const auto = autoSides(a, b);
  const sa = c.from.side || auto[0], sb = c.to.side || auto[1];
  const p = anchor(a, sa), q = anchor(b, sb);
  if (c.kind === 'straight') return [p, q];
  const off = 20, p2 = {x: p.x + p.dx * off, y: p.y + p.dy * off}, q2 = {x: q.x + q.dx * off, y: q.y + q.dy * off};
  const ph = p.dx !== 0, qh = q.dx !== 0;
  let mid;
  if (ph && qh) { const mx = (p2.x + q2.x) / 2; mid = [{x: mx, y: p2.y}, {x: mx, y: q2.y}]; }
  else if (!ph && !qh) { const my = (p2.y + q2.y) / 2; mid = [{x: p2.x, y: my}, {x: q2.x, y: my}]; }
  else if (ph) mid = [{x: q2.x, y: p2.y}];
  else mid = [{x: p2.x, y: q2.y}];
  const pts = [p, p2, ...mid, q2, q];
  const out = [];
  for (const pt of pts) {
    const last = out[out.length - 1], prev = out[out.length - 2];
    if (last && Math.abs(last.x - pt.x) < 0.5 && Math.abs(last.y - pt.y) < 0.5) continue;
    if (prev && ((Math.abs(prev.x - last.x) < 0.5 && Math.abs(last.x - pt.x) < 0.5) || (Math.abs(prev.y - last.y) < 0.5 && Math.abs(last.y - pt.y) < 0.5))) out.pop();
    out.push({x: pt.x, y: pt.y});
  }
  return out;
}
function midpoint(pts) {
  let total = 0; const segs = [];
  for (let i = 1; i < pts.length; i++) { const d = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y); segs.push(d); total += d; }
  let half = total / 2;
  for (let i = 0; i < segs.length; i++) {
    if (half <= segs[i] || i === segs.length - 1) { const t = segs[i] ? half / segs[i] : 0; return {x: pts[i].x + (pts[i + 1].x - pts[i].x) * t, y: pts[i].y + (pts[i + 1].y - pts[i].y) * t}; }
    half -= segs[i];
  }
  return pts[0];
}

// ---------- render ----------
function shapeEl(it, g) {
  const col = COLORS[it.color] || COLORS.blue, solid = it.fill === 'solid' || it.type === 'sticky';
  const style = {fill: solid ? hexA(col, 0.9) : hexA(col, 0.12), stroke: col, 'stroke-width': '2'};
  if (it.dash) style['stroke-dasharray'] = '7 5';
  const {w, h} = it;
  if (it.type === 'text' || it.type === 'section') return el('rect', {width: w, height: h, fill: 'rgba(0,0,0,0)'}, g);
  if (it.type === 'table') return el('rect', {width: w, height: h, rx: 4, fill: hexA(col, 0.1), stroke: col, 'stroke-width': '1.5', ...(it.dash ? {'stroke-dasharray': '7 5'} : {})}, g);
  if (it.type === 'pill') return el('rect', {width: w, height: h, rx: Math.min(h, w) / 2, ...style}, g);
  if (it.type === 'sticky') return el('rect', {width: w, height: h, rx: 3, ...style, stroke: hexA(col, 1)}, g);
  if (it.type === 'diamond') return el('polygon', {points: `${w / 2},0 ${w},${h / 2} ${w / 2},${h} 0,${h / 2}`, ...style}, g);
  if (it.type === 'cylinder') {
    const ry = Math.min(14, h / 6);
    const body = el('path', {d: `M0 ${ry}A${w / 2} ${ry} 0 0 1 ${w} ${ry}V${h - ry}A${w / 2} ${ry} 0 0 1 0 ${h - ry}Z`, ...style}, g);
    el('path', {d: `M0 ${ry}A${w / 2} ${ry} 0 0 0 ${w} ${ry}`, fill: 'none', stroke: col, 'stroke-width': '2', ...(it.dash ? {'stroke-dasharray': '7 5'} : {})}, g);
    return body;
  }
  return el('rect', {width: w, height: h, rx: 8, ...style}, g);
}
function textEl(it, g) {
  const ry = it.type === 'cylinder' ? Math.min(14, it.h / 6) * 2 : 0;
  const inset = it.type === 'diamond' ? it.w * 0.18 : 0;
  const fo = el('foreignObject', {x: inset, y: ry, width: Math.max(1, it.w - inset * 2), height: Math.max(1, it.h - ry)}, g);
  if (it.type === 'table') {
    const wrap = document.createElementNS(XNS, 'div'); wrap.className = 'fo-table';
    const table = document.createElementNS(XNS, 'table');
    (it.rows || []).forEach((row, ri) => { const tr = document.createElementNS(XNS, 'tr'); row.forEach(cell => { const td = document.createElementNS(XNS, ri === 0 ? 'th' : 'td'); td.textContent = cell; tr.append(td); }); table.append(tr); });
    wrap.append(table); fo.append(wrap); return;
  }
  const div = document.createElementNS(XNS, 'div');
  const align = it.align || (it.type === 'text' || it.type === 'section' || it.type === 'sticky' ? 'left' : 'center');
  const solid = it.fill === 'solid' || it.type === 'sticky';
  div.className = `fo-text al-${align}${solid && DARK_TEXT_ON.has(it.color) ? ' dark' : ''}`;
  div.style.fontSize = (SIZE_PX[it.size] || (it.type === 'section' ? 20 : 14)) + 'px';
  if (it.type === 'sticky') div.style.alignItems = 'flex-start';
  if ((it.type === 'text' || it.type === 'section') && it.color && it.color !== 'white') div.style.color = COLORS[it.color];
  div.textContent = it.text || '';
  fo.append(div);
}
// Link mark (top-right) opens the linked Build Docs file; review badge (bottom-left) shows its status.
function marks(it, g) {
  if (it.link) {
    const m = el('g', {class: 'wb-linkmark', 'data-link': it.id, transform: `translate(${it.w - 4},${-4})`}, g);
    const t = el('title', {}, m); t.textContent = 'Open Build Docs/' + it.link;
    el('circle', {r: 10}, m);
    el('path', {d: 'M-4 4L4 -4M-1 -4H4V1'}, m);
  }
  const rv = it.review;
  if (rv && REVIEW[rv.status]) {
    const label = REVIEW_SHORT[rv.status], w = label.length * 6.4 + 14;
    const b = el('g', {class: `wb-badge rv-${rv.status}`, transform: `translate(${12},${it.h - 9})`, ...(it.dissent ? {'data-dissent': it.id} : {})}, g);
    const t = el('title', {}, b); t.textContent = reviewText(rv);
    el('rect', {width: w, height: 18, rx: 9}, b);
    const tx = el('text', {x: w / 2, y: 9, 'text-anchor': 'middle', 'dominant-baseline': 'central'}, b); tx.textContent = label;
  }
}
function reviewText(rv) {
  if (!rv || !REVIEW[rv.status]) return 'Not reviewed';
  const t = new Date(rv.at), when = isNaN(t) ? '' : t.toLocaleDateString([], {month: 'short', day: 'numeric'}) + ' ' + t.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
  return REVIEW[rv.status] + (rv.by ? ' by ' + rv.by : '') + (when ? ' · ' + when : '') + (rv.note ? ' · ' + rv.note : '');
}
function render() {
  gItems.replaceChildren(); gConns.replaceChildren();
  for (const it of S.board.items) {
    const g = el('g', {class: `wb-item t-${it.type}`, 'data-id': it.id, transform: `translate(${it.x},${it.y})`}, gItems);
    shapeEl(it, g); textEl(it, g); marks(it, g);
  }
  for (const c of S.board.connectors) {
    const a = itemById(c.from.id), b = itemById(c.to.id); if (!a || !b) continue;
    const pts = routeConnector(c, a, b), d = 'M' + pts.map(p => `${p.x} ${p.y}`).join('L');
    const color = c.color || 'gray', g = el('g', {class: 'wb-conn', 'data-cid': c.id}, gConns);
    const line = el('path', {d, fill: 'none', stroke: COLORS[color] || COLORS.gray, 'stroke-width': S.sel.has(c.id) ? '3' : '2', 'stroke-linejoin': 'round'}, g);
    if (c.dash) line.setAttribute('stroke-dasharray', '7 5');
    if ((c.end ?? 'arrow') === 'arrow') line.setAttribute('marker-end', marker(color));
    if (c.start === 'arrow') line.setAttribute('marker-start', marker(color));
    el('path', {d, class: 'hit'}, g);
    if (c.label) {
      const m = midpoint(pts), lg = el('g', {class: 'lbl', transform: `translate(${m.x},${m.y})`}, g);
      const t = el('text', {'text-anchor': 'middle', 'dominant-baseline': 'central'}, lg); t.textContent = c.label;
      const w = c.label.length * 6.6 + 10; lg.insertBefore(el('rect', {x: -w / 2, y: -10, width: w, height: 20, rx: 3}), t);
    }
  }
  drawOverlay(); applyView(); updateButtons(); buildCtx(); positionCtx();
}
function drawOverlay() {
  gOver.replaceChildren();
  const k = S.view.k, items = selItems();
  for (const it of items) el('rect', {class: 'wb-sel', x: it.x - 3 / k, y: it.y - 3 / k, width: it.w + 6 / k, height: it.h + 6 / k, rx: 4 / k, 'stroke-width': 1.5 / k}, gOver);
  if (items.length === 1 && !S.editing && (S.tool === 'select' || S.tool === 'connector')) {
    const it = items[0], hs = 8 / k;
    for (const [name, fx, fy] of [['nw', 0, 0], ['n', .5, 0], ['ne', 1, 0], ['e', 1, .5], ['se', 1, 1], ['s', .5, 1], ['sw', 0, 1], ['w', 0, .5]]) {
      el('rect', {class: 'wb-handle', 'data-handle': name, x: it.x + it.w * fx - hs / 2, y: it.y + it.h * fy - hs / 2, width: hs, height: hs, 'stroke-width': 1.5 / k, style: `cursor:${name}-resize`}, gOver);
    }
  }
  const portItem = S.hover && itemById(S.hover);
  if (portItem && !S.editing && (S.tool === 'select' || S.tool === 'connector') && portItem.type !== 'section') {
    for (const side of Object.keys(SIDES)) {
      const a = anchor(portItem, side), gap = 14 / k;
      el('circle', {class: 'wb-port', 'data-port': side, 'data-pid': portItem.id, cx: a.x + a.dx * gap, cy: a.y + a.dy * gap, r: 5 / k}, gOver);
    }
  }
  positionCtx();
}
function applyView() {
  const {k, tx, ty} = S.view;
  world.setAttribute('transform', `translate(${tx},${ty}) scale(${k})`);
  $('wb-zoom').textContent = Math.round(k * 100) + '%';
  svg.classList.toggle('tool-hand', S.tool === 'hand' || S.space);
  svg.classList.toggle('tool-create', CREATE_TOOLS.has(S.tool) || S.tool === 'connector');
  positionCtx();
}

// ---------- view ----------
function zoomAt(f, sx, sy) {
  const k = Math.min(4, Math.max(0.1, S.view.k * f)), r = k / S.view.k;
  S.view.tx = sx - (sx - S.view.tx) * r; S.view.ty = sy - (sy - S.view.ty) * r; S.view.k = k; drawOverlay(); applyView();
}
function zoomCenter(f) { const r = svg.getBoundingClientRect(); zoomAt(f, r.width / 2, r.height / 2); }
// Boards open at 60%, top-left of the content in view (Rick, 2026-12-03). Fit stays on its button.
const OPEN_ZOOM = 0.6;
function openView() {
  const b = bbox(S.board.items), r = svg.getBoundingClientRect();
  if (!b) { S.view = {k: OPEN_ZOOM, tx: r.width / 2, ty: r.height / 2}; }
  else S.view = {k: OPEN_ZOOM, tx: 40 - b.x * OPEN_ZOOM, ty: 30 - b.y * OPEN_ZOOM};
  drawOverlay(); applyView();
}
function fit() {
  const b = bbox(S.board.items), r = svg.getBoundingClientRect();
  if (!b || !r.width) { S.view = {k: 1, tx: r.width / 2, ty: r.height / 2}; applyView(); return; }
  const k = Math.min(1.5, Math.max(0.1, Math.min((r.width - 60) / b.w, (r.height - 60) / b.h)));
  S.view = {k, tx: (r.width - b.w * k) / 2 - b.x * k, ty: (r.height - b.h * k) / 2 - b.y * k};
  drawOverlay(); applyView();
}

// ---------- tools ----------
function setTool(t) {
  S.tool = t;
  for (const b of document.querySelectorAll('[data-tool]')) b.setAttribute('aria-pressed', String(b.dataset.tool === t));
  drawOverlay(); applyView();
}
function newItem(type, x, y, w, h) {
  const d = DEFAULTS[type];
  const it = {id: uid('i'), type, x: snap(x), y: snap(y), w: w || d.w, h: h || d.h, text: '', color: d.color, fill: d.fill || 'outline', dash: false};
  if (d.size) it.size = d.size;
  if (d.align) it.align = d.align;
  if (type === 'table') it.rows = [['Column', 'Column', 'Column'], ['', '', ''], ['', '', '']];
  if (type === 'section') it.text = 'SECTION';
  return it;
}

// ---------- pointer ----------
let drag = null;
svg.addEventListener('contextmenu', e => e.preventDefault());
svg.addEventListener('pointerdown', ev => {
  if (S.editing) finishEdit();
  closePop();
  svg.focus({preventScroll: true});
  const pt = toWorld(ev), t = ev.target;
  svg.setPointerCapture(ev.pointerId);
  if (ev.button === 1 || ev.button === 2 || S.space || S.tool === 'hand') {
    drag = {mode: 'pan', sx: ev.clientX, sy: ev.clientY, tx: S.view.tx, ty: S.view.ty}; svg.classList.add('panning'); return;
  }
  if (ev.button !== 0) return;
  const linkMark = t.closest?.('.wb-linkmark');
  if (linkMark) { openDoc(itemById(linkMark.dataset.link)); return; }
  const dissentMark = t.closest?.('[data-dissent]');
  if (dissentMark) { openDoc(itemById(dissentMark.dataset.dissent)); return; }
  const handle = t.closest?.('[data-handle]'), port = t.closest?.('[data-port]');
  const itemG = t.closest?.('.wb-item'), connG = t.closest?.('.wb-conn');
  if (handle) { const it = selItems()[0]; begin(); drag = {mode: 'resize', dir: handle.dataset.handle, start: pt, orig: {...it}, it}; return; }
  if (port) { drag = {mode: 'connect', from: port.dataset.pid, side: port.dataset.port, pt}; return; }
  if (CREATE_TOOLS.has(S.tool)) { drag = {mode: 'create', start: pt, cur: pt}; return; }
  if (itemG) {
    const id = itemG.dataset.id;
    if (S.tool === 'connector') { drag = {mode: 'connect', from: id, side: null, pt}; return; }
    if (ev.shiftKey) { S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id); drawOverlay(); render(); return; }
    if (!S.sel.has(id)) { S.sel = new Set([id]); render(); }
    begin();
    drag = {mode: 'move', start: pt, orig: new Map(selItems().map(i => [i.id, {x: i.x, y: i.y}])), moved: false};
    return;
  }
  if (connG) {
    const id = connG.dataset.cid;
    if (ev.shiftKey) S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id); else S.sel = new Set([id]);
    render(); return;
  }
  if (!ev.shiftKey) S.sel.clear();
  drag = {mode: 'marquee', start: pt, cur: pt, base: new Set(S.sel)};
  render();
});
svg.addEventListener('pointermove', ev => {
  const pt = toWorld(ev);
  if (!drag) {
    const g = ev.target.closest?.('.wb-item'), port = ev.target.closest?.('[data-port]');
    const hov = port ? port.dataset.pid : g ? g.dataset.id : null;
    if (hov !== S.hover && !(S.hover && !hov && nearItem(S.hover, pt))) { S.hover = hov; drawOverlay(); }
    return;
  }
  if (drag.mode === 'pan') { S.view.tx = drag.tx + ev.clientX - drag.sx; S.view.ty = drag.ty + ev.clientY - drag.sy; applyView(); return; }
  if (drag.mode === 'move') {
    let dx = pt.x - drag.start.x, dy = pt.y - drag.start.y;
    if (!drag.moved && Math.hypot(dx, dy) * S.view.k < 3) return;
    drag.moved = true;
    const moving = selItems(), ob = bbox(moving.map(i => ({...i, ...drag.orig.get(i.id)})));
    const g = ev.altKey ? {dx: 0, dy: 0, lines: []} : guides({...ob, x: ob.x + dx, y: ob.y + dy}, new Set(moving.map(i => i.id)));
    if (g.snappedX) dx += g.dx; else if (!ev.altKey) dx = snap(ob.x + dx) - ob.x;
    if (g.snappedY) dy += g.dy; else if (!ev.altKey) dy = snap(ob.y + dy) - ob.y;
    for (const i of moving) { const o = drag.orig.get(i.id); i.x = o.x + dx; i.y = o.y + dy; }
    render(); drawGuides(g.lines); return;
  }
  if (drag.mode === 'resize') { resizeTo(drag, pt, ev.altKey); render(); return; }
  if (drag.mode === 'create' || drag.mode === 'marquee') {
    drag.cur = pt; drawOverlay();
    const x = Math.min(drag.start.x, pt.x), y = Math.min(drag.start.y, pt.y), w = Math.abs(pt.x - drag.start.x), h = Math.abs(pt.y - drag.start.y);
    if (drag.mode === 'marquee') {
      S.sel = new Set(drag.base);
      for (const i of S.board.items) if (i.x >= x && i.y >= y && i.x + i.w <= x + w && i.y + i.h <= y + h) S.sel.add(i.id);
      drawOverlay();
      el('rect', {class: 'wb-marquee', x, y, width: w, height: h, 'stroke-width': 1 / S.view.k}, gOver);
    } else el('rect', {class: 'wb-ghost', x, y, width: w, height: h, 'stroke-width': 1.5 / S.view.k}, gOver);
    return;
  }
  if (drag.mode === 'connect') {
    drag.cur = pt; const src = itemById(drag.from); if (!src) return;
    S.hover = ev.target.closest?.('.wb-item')?.dataset.id || null; drawOverlay();
    const a = drag.side ? anchor(src, drag.side) : {x: src.x + src.w / 2, y: src.y + src.h / 2};
    el('path', {class: 'wb-ghost', d: `M${a.x} ${a.y}L${pt.x} ${pt.y}`, 'stroke-width': 1.5 / S.view.k}, gOver);
  }
});
svg.addEventListener('pointerup', ev => {
  const d = drag; drag = null; svg.classList.remove('panning');
  if (!d) return;
  const pt = toWorld(ev);
  if (d.mode === 'move') { commit(); render(); return; }
  if (d.mode === 'resize') { commit(); render(); return; }
  if (d.mode === 'marquee') { render(); return; }
  if (d.mode === 'create') {
    const w = Math.abs(pt.x - d.start.x), h = Math.abs(pt.y - d.start.y), big = w * S.view.k > 12 && h * S.view.k > 12;
    const def = DEFAULTS[S.tool];
    const it = big ? newItem(S.tool, Math.min(pt.x, d.start.x), Math.min(pt.y, d.start.y), snap(Math.max(24, w)), snap(Math.max(24, h)))
      : newItem(S.tool, d.start.x - def.w / 2, d.start.y - def.h / 2);
    change(() => S.board.items.push(it));
    S.sel = new Set([it.id]); setTool('select'); render(); startEdit(it);
    return;
  }
  if (d.mode === 'connect') {
    const targetG = document.elementsFromPoint(ev.clientX, ev.clientY).map(n => n.closest?.('.wb-item')).find(Boolean);
    const portN = document.elementsFromPoint(ev.clientX, ev.clientY).map(n => n.closest?.('[data-port]')).find(Boolean);
    const toId = portN ? portN.dataset.pid : targetG?.dataset.id;
    const src = itemById(d.from);
    if (src && toId && toId !== d.from) {
      const c = {id: uid('c'), from: {id: d.from, ...(d.side ? {side: d.side} : {})}, to: {id: toId, ...(portN ? {side: portN.dataset.port} : {})}, kind: 'elbow', end: 'arrow', start: 'none', dash: false, color: 'gray', label: ''};
      change(() => S.board.connectors.push(c)); S.sel = new Set([c.id]);
    } else if (src && !toId && Math.hypot(pt.x - d.pt.x, pt.y - d.pt.y) * S.view.k > 30) {
      // Dropped on empty canvas: make a matching shape there and connect to it (Whimsical behaviour).
      const type = ['text', 'section', 'table', 'sticky'].includes(src.type) ? 'rect' : src.type;
      const it = {...newItem(type, pt.x - src.w / 2, pt.y - src.h / 2, src.w, src.h), color: src.color, fill: src.fill, dash: src.dash};
      const c = {id: uid('c'), from: {id: d.from, ...(d.side ? {side: d.side} : {})}, to: {id: it.id}, kind: 'elbow', end: 'arrow', start: 'none', dash: !!src.dash, color: 'gray', label: ''};
      change(() => { S.board.items.push(it); S.board.connectors.push(c); });
      S.sel = new Set([it.id]); render(); startEdit(it); return;
    }
    if (S.tool === 'connector') setTool('select');
    render();
  }
});
function nearItem(id, pt) { const it = itemById(id); if (!it) return false; const m = 26 / S.view.k; return pt.x > it.x - m && pt.x < it.x + it.w + m && pt.y > it.y - m && pt.y < it.y + it.h + m; }
function resizeTo(d, pt, free) {
  const o = d.orig, it = d.it, dx = pt.x - d.start.x, dy = pt.y - d.start.y, min = 24;
  let {x, y, w, h} = o;
  if (d.dir.includes('e')) w = o.w + dx;
  if (d.dir.includes('s')) h = o.h + dy;
  if (d.dir.includes('w')) { w = o.w - dx; x = o.x + dx; }
  if (d.dir.includes('n')) { h = o.h - dy; y = o.y + dy; }
  if (!free) { const x2 = snap(x + w), y2 = snap(y + h); if (d.dir.includes('w')) x = snap(x); if (d.dir.includes('n')) y = snap(y); w = (d.dir.includes('e') ? x2 : o.x + o.w) - x; h = (d.dir.includes('s') ? y2 : o.y + o.h) - y; }
  if (w < min) { if (d.dir.includes('w')) x = o.x + o.w - min; w = min; }
  if (h < min) { if (d.dir.includes('n')) y = o.y + o.h - min; h = min; }
  Object.assign(it, {x, y, w, h});
}
function guides(b, skip) {
  const th = 6 / S.view.k, xs = [b.x, b.x + b.w / 2, b.x + b.w], ys = [b.y, b.y + b.h / 2, b.y + b.h];
  let bx = null, by = null;
  for (const o of S.board.items) {
    if (skip.has(o.id)) continue;
    for (const ox of [o.x, o.x + o.w / 2, o.x + o.w]) for (const x of xs) { const d = ox - x; if (Math.abs(d) < th && (!bx || Math.abs(d) < Math.abs(bx.d))) bx = {d, x: ox, o}; }
    for (const oy of [o.y, o.y + o.h / 2, o.y + o.h]) for (const y of ys) { const d = oy - y; if (Math.abs(d) < th && (!by || Math.abs(d) < Math.abs(by.d))) by = {d, y: oy, o}; }
  }
  const lines = [];
  if (bx) lines.push({x1: bx.x, y1: Math.min(b.y, bx.o.y) - 20, x2: bx.x, y2: Math.max(b.y + b.h, bx.o.y + bx.o.h) + 20});
  if (by) lines.push({x1: Math.min(b.x, by.o.x) - 20, y1: by.y, x2: Math.max(b.x + b.w, by.o.x + by.o.w) + 20, y2: by.y});
  return {dx: bx ? bx.d : 0, dy: by ? by.d : 0, snappedX: !!bx, snappedY: !!by, lines};
}
function drawGuides(lines) { for (const l of lines) el('line', {class: 'wb-guide', ...l, 'stroke-width': 1 / S.view.k}, gOver); }
svg.addEventListener('pointerleave', () => { if (!drag && S.hover) { S.hover = null; drawOverlay(); } });
svg.addEventListener('wheel', ev => {
  ev.preventDefault();
  // Wheel scrolls the board (Shift = sideways); ⌘/Ctrl + wheel or trackpad pinch zooms at the cursor.
  if (ev.ctrlKey || ev.metaKey) {
    const r = svg.getBoundingClientRect();
    zoomAt(Math.exp(-ev.deltaY * (ev.ctrlKey && !ev.metaKey && Math.abs(ev.deltaY) < 20 ? 0.01 : 0.0015)), ev.clientX - r.left, ev.clientY - r.top);
    return;
  }
  const unit = ev.deltaMode === 1 ? 32 : ev.deltaMode === 2 ? svg.clientHeight : 1;
  if (ev.shiftKey && !ev.deltaX) S.view.tx -= ev.deltaY * unit;
  else { S.view.tx -= ev.deltaX * unit; S.view.ty -= ev.deltaY * unit; }
  drawOverlay(); applyView();
}, {passive: false});
svg.addEventListener('dblclick', ev => {
  const g = ev.target.closest?.('.wb-item'), c = ev.target.closest?.('.wb-conn');
  if (g) { const it = itemById(g.dataset.id); S.sel = new Set([it.id]); startEdit(it); return; }
  if (c) { S.sel = new Set([c.dataset.cid]); editLabel(connById(c.dataset.cid)); return; }
  if (S.tool === 'select') {
    const pt = toWorld(ev), it = newItem('text', pt.x - 10, pt.y - 20);
    change(() => S.board.items.push(it)); S.sel = new Set([it.id]); render(); startEdit(it);
  }
});

// ---------- text editing ----------
function startEdit(it) {
  if (!it) return;
  finishEdit();
  const ta = document.createElement('textarea'); ta.className = 'wb-edit'; ta.setAttribute('data-testid', 'wb-text-editor');
  const p = toScreen(it.x, it.y), k = S.view.k;
  Object.assign(ta.style, {left: p.x + 'px', top: p.y + 'px', width: Math.max(120, it.w * k) + 'px', height: Math.max(40, it.h * k) + 'px', fontSize: ((SIZE_PX[it.size] || 14) * k) + 'px'});
  if (it.type === 'table') { ta.value = (it.rows || []).map(r => r.join(' | ')).join('\n'); ta.title = 'One row per line · cells separated by |'; ta.style.fontSize = 13 + 'px'; }
  else ta.value = it.text || '';
  stage.append(ta); S.editing = {it: it.id, ta, kind: 'item'}; drawOverlay();
  ta.focus(); ta.select();
  ta.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Escape' || (e.key === 'Enter' && (e.metaKey || e.ctrlKey))) { e.preventDefault(); finishEdit(); } });
  ta.addEventListener('blur', () => finishEdit());
}
function editLabel(c) {
  if (!c) return;
  finishEdit();
  const a = itemById(c.from.id), b = itemById(c.to.id); if (!a || !b) return;
  const m = midpoint(routeConnector(c, a, b)), p = toScreen(m.x, m.y);
  const ta = document.createElement('textarea'); ta.className = 'wb-edit'; ta.rows = 1;
  Object.assign(ta.style, {left: (p.x - 80) + 'px', top: (p.y - 16) + 'px', width: '160px', height: '32px', fontSize: '12px', padding: '6px'});
  ta.value = c.label || ''; stage.append(ta); S.editing = {cid: c.id, ta, kind: 'label'};
  ta.focus(); ta.select();
  ta.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); finishEdit(); } });
  ta.addEventListener('blur', () => finishEdit());
}
function finishEdit() {
  const ed = S.editing; if (!ed) return;
  S.editing = null;
  const v = ed.ta.value; ed.ta.remove();
  if (ed.kind === 'label') { const c = connById(ed.cid); if (c && c.label !== v.trim()) change(() => { c.label = v.trim(); }); else render(); }
  else {
    const it = itemById(ed.it);
    if (it) {
      if (it.type === 'table') {
        const rows = v.split('\n').filter(l => l.trim()).map(l => l.split('|').map(s => s.trim()));
        const cols = Math.max(1, ...rows.map(r => r.length));
        const norm = rows.map(r => [...r, ...Array(cols - r.length).fill('')]);
        if (JSON.stringify(norm) !== JSON.stringify(it.rows)) change(() => { it.rows = norm.length ? norm : [['']]; });
      } else if (v !== it.text) change(() => { it.text = v; });
    }
    render();
  }
  svg.focus({preventScroll: true});
}

// ---------- context bar ----------
function btn(label, title, on, pressed) {
  const b = document.createElement('button'); b.type = 'button'; b.textContent = label; b.title = title; b.setAttribute('aria-label', title);
  if (pressed !== undefined) b.setAttribute('aria-pressed', String(!!pressed));
  b.addEventListener('pointerdown', e => e.stopPropagation());
  b.addEventListener('click', e => { e.stopPropagation(); on(b); });
  return b;
}
function sep() { const s = document.createElement('span'); s.className = 'sep'; return s; }
function colorBtn(current, apply) {
  const b = btn('', 'Color · ' + (LEGEND[current] || 'mixed'), () => openPalette(b, apply));
  b.className = 'sw'; b.style.background = COLORS[current] || 'transparent'; return b;
}
function openPalette(anchorBtn, apply) {
  pop.replaceChildren(); pop.classList.remove('links');
  for (const [name, hex] of Object.entries(COLORS)) {
    const s = btn('', LEGEND[name], () => { apply(name); closePop(); }); s.className = 'sw'; s.style.background = hex; pop.append(s);
  }
  const r = anchorBtn.getBoundingClientRect(), sr = stage.getBoundingClientRect();
  pop.hidden = false; pop.style.left = Math.min(sr.width - 160, r.left - sr.left) + 'px'; pop.style.top = (r.bottom - sr.top + 6) + 'px';
}
function closePop() { pop.hidden = true; pop.classList.remove('links'); }
const common = (list, key) => { const v = new Set(list.map(o => o[key])); return v.size === 1 ? [...v][0] : undefined; };
function buildCtx() {
  ctxBar.replaceChildren();
  const items = selItems(), conns = selConns();
  if (!items.length && !conns.length) { ctxBar.hidden = true; return; }
  const all = [...items, ...conns];
  const setAll = (list, key, val) => change(() => { for (const o of list) o[key] = val; });
  ctxBar.append(colorBtn(common(all, 'color'), name => setAll(all, 'color', name)));
  const shapes = items.filter(i => !['text', 'section', 'table'].includes(i.type));
  if (shapes.length) ctxBar.append(btn('◼', 'Fill: solid / outline', () => setAll(shapes, 'fill', shapes.every(i => i.fill === 'solid') ? 'outline' : 'solid'), shapes.every(i => i.fill === 'solid')));
  ctxBar.append(btn('┄', 'Dashed (target, not built)', () => setAll(all, 'dash', !all.every(o => o.dash)), all.every(o => o.dash)));
  const texty = items.filter(i => i.type !== 'table');
  if (texty.length) {
    const sz = document.createElement('select'); sz.title = 'Text size'; sz.setAttribute('aria-label', 'Text size');
    for (const [v, l] of [['s', 'S'], ['m', 'M'], ['l', 'L'], ['xl', 'XL']]) sz.append(new Option(l, v));
    sz.value = common(texty, 'size') || 'm';
    sz.addEventListener('pointerdown', e => e.stopPropagation());
    sz.addEventListener('change', () => setAll(texty, 'size', sz.value));
    const al = common(texty, 'align') || 'center', next = {left: 'center', center: 'right', right: 'left'};
    ctxBar.append(sz, btn({left: '⇤', center: '↔', right: '⇥'}[al] || '↔', 'Text align: ' + al, () => setAll(texty, 'align', next[al] || 'left')));
  }
  if (conns.length) {
    ctxBar.append(sep());
    const kind = common(conns, 'kind') || 'elbow';
    ctxBar.append(btn(kind === 'straight' ? '╱' : '⌐', 'Line: ' + kind + ' (click to switch)', () => setAll(conns, 'kind', kind === 'straight' ? 'elbow' : 'straight')));
    const ends = c => (c.start === 'arrow' ? 'both' : (c.end ?? 'arrow') === 'arrow' ? 'end' : 'none');
    const cur = common(conns.map(c => ({e: ends(c)})), 'e') || 'end', nxt = {end: 'both', both: 'none', none: 'end'};
    ctxBar.append(btn({end: '→', both: '↔', none: '—'}[cur], 'Arrowheads: ' + cur, () => change(() => { const n = nxt[cur]; for (const c of conns) { c.end = n === 'none' ? 'none' : 'arrow'; c.start = n === 'both' ? 'arrow' : 'none'; } })));
    if (conns.length === 1) ctxBar.append(btn('T', 'Label', () => editLabel(conns[0])));
  }
  if (items.length === 1 && conns.length === 0) {
    const it = items[0];
    ctxBar.append(sep(), btn(it.link ? '↗' : '🔗', it.link ? 'Linked: Build Docs/' + it.link + ' · click to change' : 'Link a Build Docs file', b => openLinkPicker(b, it)));
    if (it.link) ctxBar.append(btn('Doc', 'Open the linked document', () => openDoc(it)));
    else if (it.dissent) ctxBar.append(btn('Dispute', 'Open the dispute: both positions' + (it.dissent.ruling ? ' and the ruling' : ''), () => openDoc(it)));
    const rv = document.createElement('select'); rv.title = 'Review: ' + reviewText(it.review); rv.setAttribute('aria-label', 'Review status');
    rv.setAttribute('data-testid', 'wb-review-select');
    rv.append(new Option(it.review ? REVIEW_SHORT[it.review.status] || 'Review' : 'Review…', ''));
    const isDisputed = it.review?.status === 'disputed';   // a disputed item moves only by Rick's ruling
    if (isDisputed) { rv.disabled = true; rv.title = 'Disputed: waits for Rick\'s ruling'; }
    else if (((it.review || {}).status === 'stopped') && !S.owner) { rv.disabled = true; rv.title = 'Stopped by Rick: only Rick can reopen it'; }
    for (const k of isDisputed ? [] : ['draft', 'in_review', ...(S.owner ? ['approved', 'changes_requested'] : [])]) if (!it.review || it.review.status !== k) rv.append(new Option(REVIEW[k], k));
    rv.addEventListener('pointerdown', e => e.stopPropagation());
    rv.addEventListener('change', () => { const v = rv.value; rv.value = ''; if (v) setReview(it, v); });
    ctxBar.append(rv);
  }
  if (items.length > 1) {
    ctxBar.append(sep());
    [['⫷', 'Align left'], ['⫼', 'Align centers'], ['⫸', 'Align right'], ['⊤', 'Align top'], ['⊝', 'Align middles'], ['⊥', 'Align bottom']]
      .forEach(([g, t], idx) => ctxBar.append(btn(g, t, () => alignItems(idx))));
  }
  if (items.length) ctxBar.append(sep(), btn('⤒', 'Bring to front', () => restack(true)), btn('⤓', 'Send to back', () => restack(false)));
  ctxBar.append(sep(), btn('⧉', 'Duplicate (⌘D)', duplicate), btn('✕', 'Delete', del));
  ctxBar.hidden = false;
}
function positionCtx() {
  if (ctxBar.hidden || S.editing || drag) { if (S.editing || drag) ctxBar.style.visibility = 'hidden'; return; }
  ctxBar.style.visibility = '';
  const items = selItems(), conns = selConns();
  let b = bbox(items);
  if (!b && conns.length) {
    const pts = conns.flatMap(c => { const a = itemById(c.from.id), d = itemById(c.to.id); return a && d ? routeConnector(c, a, d) : []; });
    if (pts.length) { const xs = pts.map(p => p.x), ys = pts.map(p => p.y); b = {x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys)}; }
  }
  if (!b) return;
  const p = toScreen(b.x + b.w / 2, b.y), q = toScreen(b.x, b.y + b.h), sr = stage.getBoundingClientRect();
  const w = ctxBar.offsetWidth, h = ctxBar.offsetHeight;
  let top = p.y - h - 14; if (top < 6) top = Math.min(sr.height - h - 6, q.y + 14);
  ctxBar.style.left = Math.max(6, Math.min(sr.width - w - 6, p.x - w / 2)) + 'px';
  ctxBar.style.top = Math.max(6, top) + 'px';
}
function alignItems(op) {
  const items = selItems(), b = bbox(items);
  change(() => { for (const i of items) {
    if (op === 0) i.x = b.x; if (op === 1) i.x = b.x + b.w / 2 - i.w / 2; if (op === 2) i.x = b.x + b.w - i.w;
    if (op === 3) i.y = b.y; if (op === 4) i.y = b.y + b.h / 2 - i.h / 2; if (op === 5) i.y = b.y + b.h - i.h;
  } });
}
function restack(front) {
  change(() => { const sel = S.board.items.filter(i => S.sel.has(i.id)), rest = S.board.items.filter(i => !S.sel.has(i.id)); S.board.items = front ? [...rest, ...sel] : [...sel, ...rest]; });
}
function del() {
  if (!S.sel.size) return;
  // A disputed item waits for Rick's ruling and cannot be deleted (the server refuses it too).
  const held = S.board.items.filter(i => S.sel.has(i.id) && i.review?.status === 'disputed');
  for (const i of held) S.sel.delete(i.id);
  if (held.length) status('Disputed items stay until Rick rules', true);
  if (!S.sel.size) { render(); return; }
  change(() => {
    S.board.items = S.board.items.filter(i => !S.sel.has(i.id));
    const live = new Set(S.board.items.map(i => i.id));
    S.board.connectors = S.board.connectors.filter(c => !S.sel.has(c.id) && live.has(c.from.id) && live.has(c.to.id));
  });
  S.sel.clear(); render();
}
function copySel() {
  const items = selItems(), ids = new Set(items.map(i => i.id));
  if (!items.length) return null;
  return {items: clone(items), connectors: clone(S.board.connectors.filter(c => ids.has(c.from.id) && ids.has(c.to.id)))};
}
function paste(data, offset = 24) {
  if (!data?.items?.length) return;
  const map = new Map(), items = data.items.map(i => { const n = {...clone(i), id: uid('i'), x: i.x + offset, y: i.y + offset}; map.set(i.id, n.id); return n; });
  const conns = data.connectors.map(c => ({...clone(c), id: uid('c'), from: {...c.from, id: map.get(c.from.id)}, to: {...c.to, id: map.get(c.to.id)}}));
  change(() => { S.board.items.push(...items); S.board.connectors.push(...conns); });
  S.sel = new Set(items.map(i => i.id)); S.clip = {items: clone(items), connectors: clone(conns)}; render();
}
function duplicate() { paste(copySel()); }

// ---------- links, review, document viewer (Rick 2026-12-04) ----------
function openLinkPicker(anchorBtn, it) {
  pop.replaceChildren(); pop.classList.add('links');
  const inp = document.createElement('input'); inp.placeholder = 'Search Build Docs (.md)'; inp.value = it.link || ''; inp.setAttribute('data-testid', 'wb-link-search');
  const list = document.createElement('div'); list.className = 'wb-link-list';
  const pick = rel => { closePop(); if ((rel || '') !== (it.link || '')) change(() => { if (rel) it.link = rel; else delete it.link; }); };
  let timer = 0;
  const search = async () => {
    try {
      const r = await api('/docs?q=' + encodeURIComponent(inp.value.trim()));
      list.replaceChildren(...(r.docs || []).map(rel => btn(rel, 'Link Build Docs/' + rel, () => pick(rel))));
      if (!(r.docs || []).length) list.textContent = 'No matching .md files';
    } catch (e) { list.textContent = 'Search failed: ' + e.message; }
  };
  inp.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(search, 220); });
  inp.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Escape') closePop(); });
  inp.addEventListener('pointerdown', e => e.stopPropagation());
  pop.append(inp, list);
  if (it.link) pop.append(btn('Remove link', 'Remove the link from this item', () => pick('')));
  const r = anchorBtn.getBoundingClientRect(), sr = stage.getBoundingClientRect();
  pop.hidden = false; pop.style.left = Math.max(6, Math.min(sr.width - 430, r.left - sr.left)) + 'px'; pop.style.top = (r.bottom - sr.top + 6) + 'px';
  inp.focus(); search();
}
async function setReview(it, status, note) {
  if (status === 'changes_requested' && !note) {
    note = (window.prompt('What needs to change?') || '').trim();
    if (!note) return;
  }
  try {
    if (S.dirty) await save(true);
    if (S.conflictRev !== null || !S.id) { setStatusLine('Save the board first', true); return; }
    const r = await api('/review', {id: S.id, item_id: it.id, status, ...(note ? {note} : {})});
    it.review = r.review; S.rev = r.rev;
    setStatusLine(REVIEW[status] + (it.link ? ' · stamped in ' + it.link.split('/').pop() : ''));
    render();
    if (S.doc && S.doc.id === it.id) openDoc(it);
  } catch (e) { setStatusLine('Review not saved: ' + e.message, true); }
}
async function setRuling(it, ruling) {
  let note = '';
  if (ruling === 'changes_requested') {
    note = (window.prompt('What needs to change?') || '').trim();
    if (!note) return;
  }
  try {
    if (S.dirty) await save(true);
    if (S.conflictRev !== null || !S.id) { setStatusLine('Save the board first', true); return; }
    const r = await api('/ruling', {id: S.id, item_id: it.id, ruling, ...(note ? {note} : {})});
    it.review = r.review; it.dissent = r.dissent; S.rev = r.rev;
    setStatusLine(r.warning || ('Ruling: ' + r.dissent.ruling.label), !!r.warning);
    render();
    if (S.doc && S.doc.id === it.id) openDoc(it);
  } catch (e) { setStatusLine('Ruling not saved: ' + e.message, true); }
}
// Both positions side by side, with their evidence, and the ruling once Rick has made it.
function dissentView(it) {
  const box = $('wb-doc-dissent'), ds = it.dissent;
  box.replaceChildren(); box.hidden = !ds;
  if (!ds) return;
  const add = (parent, cls, text) => { const d = document.createElement('div'); d.className = cls; d.textContent = text; parent.append(d); return d; };
  add(box, 'wb-dissent-work', 'Dispute over ' + (ds.work || 'this item'));
  const row = add(box, 'wb-dissent-sides', '');
  for (const p of ds.positions || []) {
    const col = add(row, 'wb-dissent-side side-' + p.side, '');
    add(col, 'wb-dissent-who', (p.side === 'builder' ? 'Builder' : 'Verifier') + ' · ' + p.identity + (p.verdict ? ' · ' + p.verdict : ''));
    add(col, 'wb-dissent-text', p.position);
    if (p.evidence) add(col, 'wb-dissent-evidence', 'Evidence: ' + p.evidence);
  }
  if (ds.ruling) add(box, 'wb-dissent-ruling', 'Ruling by ' + ds.ruling.by + ': ' + ds.ruling.label + (ds.ruling.note ? ' · ' + ds.ruling.note : ''));
}
function setStatusLine(text, err) { status(text, err); }
function mdInline(t) {
  return t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/(^|[^*])\*([^*]+)\*/g, '$1<i>$2</i>').replace(/~~([^~]+)~~/g, '<s>$1</s>');
}
function mdHtml(src) {
  const out = [], lines = src.replace(/\r/g, '').split('\n');
  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    if (ln.startsWith('```')) { const buf = []; i++; while (i < lines.length && !lines[i].startsWith('```')) buf.push(lines[i++]); out.push('<pre>' + mdInline(buf.join('\n')).replace(/<\/?(b|i|s|code)>/g, '') + '</pre>'); continue; }
    const h = ln.match(/^(#{1,4})\s+(.*)/); if (h) { out.push(`<h${h[1].length}>${mdInline(h[2])}</h${h[1].length}>`); continue; }
    if (/^\s*\|/.test(ln)) {
      const rows = []; while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]); i--;
      const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => mdInline(c.trim()));
      const body = rows.filter(r => !/^\s*\|[\s:|-]+\|\s*$/.test(r));
      out.push('<table>' + body.map((r, ri) => '<tr>' + cells(r).map(c => ri === 0 ? `<th>${c}</th>` : `<td>${c}</td>`).join('') + '</tr>').join('') + '</table>'); continue;
    }
    const li = ln.match(/^(\s*)([-*]|\d+\.)\s+(.*)/); if (li) { out.push(`<div class="li" style="margin-left:${li[1].length * 7 + 4}px">${/\d/.test(li[2]) ? li[2] : '•'} ${mdInline(li[3])}</div>`); continue; }
    if (ln.startsWith('>')) { out.push('<blockquote>' + mdInline(ln.replace(/^>\s?/, '')) + '</blockquote>'); continue; }
    if (/^\s*(---|\*\*\*)\s*$/.test(ln)) { out.push('<hr>'); continue; }
    out.push(ln.trim() ? '<p>' + mdInline(ln) + '</p>' : '');
  }
  return out.join('\n');
}
async function openDoc(it) {
  if (!it?.link && !it?.dissent) return;
  const pane = $('wb-doc');
  S.doc = {id: it.id};
  $('wb-doc-path').textContent = it.link || 'Dispute'; $('wb-doc-path').title = it.link ? 'Build Docs/' + it.link : 'No linked document';
  dissentView(it);
  $('wb-doc-review').textContent = reviewText(it.review);
  $('wb-doc-review').className = 'wb-doc-review rv-' + (it.review?.status || 'none');
  const acts = $('wb-doc-actions'); acts.replaceChildren();
  if (it.review?.status === 'disputed') {
    if (S.owner) for (const [key, label, title] of RULINGS) { const b = btn(label, title, () => setRuling(it, key)); b.setAttribute('data-testid', 'wb-ruling-' + key); acts.append(b); }
  } else {
    if (S.owner) acts.append(btn('Approve', 'Approve this item and its document', () => setReview(it, 'approved')), btn('Changes…', 'Request changes (asks for a note)', () => setReview(it, 'changes_requested')));
    if (!it.review || it.review.status === 'draft') acts.append(btn('In review', 'Mark as ready for review', () => setReview(it, 'in_review')));
  }
  pane.hidden = false;
  if (!it.link) { $('wb-doc-body').textContent = ''; return; }
  $('wb-doc-body').textContent = 'Loading…';
  try {
    const r = await api('/doc?path=' + encodeURIComponent(it.link));
    if (!S.doc || S.doc.id !== it.id) return;
    $('wb-doc-body').innerHTML = mdHtml(r.text);
  } catch (e) { $('wb-doc-body').textContent = 'Could not open the document: ' + e.message; }
}
function closeDoc() { S.doc = null; $('wb-doc').hidden = true; }

// ---------- keyboard ----------
document.addEventListener('keydown', ev => {
  const tag = ev.target?.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
    if (ev.target.id === 'wb-title' && ev.key === 'Enter') ev.target.blur();
    return;
  }
  const mod = ev.metaKey || ev.ctrlKey, key = ev.key.toLowerCase();
  if (mod && key === 'z') { ev.preventDefault(); ev.shiftKey ? redo() : undo(); return; }
  if (mod && key === 'y') { ev.preventDefault(); redo(); return; }
  if (mod && key === 's') { ev.preventDefault(); save(true); return; }
  if (mod && key === 'c') { const d = copySel(); if (d) { S.clip = d; ev.preventDefault(); } return; }
  if (mod && key === 'x') { const d = copySel(); if (d) { S.clip = d; del(); ev.preventDefault(); } return; }
  if (mod && key === 'v') { if (S.clip) { ev.preventDefault(); paste(S.clip); } return; }
  if (mod && key === 'd') { ev.preventDefault(); duplicate(); return; }
  if (mod && key === 'a') { ev.preventDefault(); S.sel = new Set(S.board.items.map(i => i.id)); render(); return; }
  if (mod && (key === '=' || key === '+')) { ev.preventDefault(); zoomCenter(1.2); return; }
  if (mod && key === '-') { ev.preventDefault(); zoomCenter(1 / 1.2); return; }
  if (mod && key === '0') { ev.preventDefault(); zoomCenter(1 / S.view.k); return; }
  if (mod) return;
  if (ev.key === ' ') { if (!S.space) { S.space = true; applyView(); } ev.preventDefault(); return; }
  if (ev.key === 'Delete' || ev.key === 'Backspace') { ev.preventDefault(); del(); return; }
  if (ev.key === 'Escape') {
    ev.preventDefault();
    if (S.doc) { closeDoc(); return; }
    if (S.tool !== 'select') { setTool('select'); return; }
    if (S.sel.size) { S.sel.clear(); render(); return; }
    window.parent?.postMessage({type: 'argus-close-whiteboard'}, location.origin);
    return;
  }
  if (ev.key === 'Enter') { const it = selItems(); if (it.length === 1) { ev.preventDefault(); startEdit(it[0]); } return; }
  if (ev.key === '!' || (ev.shiftKey && ev.code === 'Digit1')) { ev.preventDefault(); fit(); return; }
  if (ev.key.startsWith('Arrow') && S.sel.size) {
    ev.preventDefault(); const st = ev.shiftKey ? GRID : 1, items = selItems();
    const d = {ArrowLeft: [-st, 0], ArrowRight: [st, 0], ArrowUp: [0, -st], ArrowDown: [0, st]}[ev.key];
    change(() => { for (const i of items) { i.x += d[0]; i.y += d[1]; } }); return;
  }
  if (TOOL_KEYS[key] && !ev.altKey) { setTool(TOOL_KEYS[key]); }
});
document.addEventListener('keyup', ev => { if (ev.key === ' ') { S.space = false; applyView(); } });

// ---------- persistence ----------
let saveTimer = 0;
function status(text, err) { const s = $('wb-status'); s.textContent = text; s.classList.toggle('err', !!err); }
function markDirty() { S.dirty = true; status('Unsaved'); clearTimeout(saveTimer); if (S.conflictRev === null) saveTimer = setTimeout(() => save(false), 1200); }
async function api(path, body) {
  const opt = body ? {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', ...csrfHeaders()}, body: JSON.stringify(body)} : {credentials: 'same-origin'};
  const r = await fetch(API + path, opt);
  let data = {};
  try { data = await r.json(); } catch (_) { /* empty */ }
  if (!r.ok) { const e = new Error(data.error || ('HTTP ' + r.status)); e.status = r.status; e.data = data; throw e; }
  return data;
}
async function save(force) {
  clearTimeout(saveTimer);
  if (S.saving) { S.saveAgain = true; return; }
  if (!S.dirty && !force) return;
  if (S.conflictRev !== null && !force) return;
  S.saving = true; status('Saving…');
  const rev = S.conflictRev !== null ? S.conflictRev : S.rev;
  try {
    const sent = JSON.stringify(S.board);
    const r = await api('/save', {id: S.id, rev, board: {...S.board, title: S.board.title.trim() || 'Untitled board'}});
    const created = !S.id;
    S.id = r.id; S.rev = r.rev; S.conflictRev = null;
    if (JSON.stringify(S.board) === sent) S.dirty = false;
    store('biggy.whiteboard.last', S.id);
    const t = new Date(r.updated);
    status(S.dirty ? 'Unsaved' : 'Saved ' + (isNaN(t) ? '' : t.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})));
    if (created || !S.list.some(b => b.id === S.id && b.title === S.board.title)) await refreshList();
  } catch (e) {
    if (e.status === 409) { S.conflictRev = e.data?.rev ?? null; status('Changed elsewhere · Save overwrites · reopen to reload', true); }
    else if (e.status === 410) { S.id = null; S.rev = 0; S.conflictRev = 0; status('Board was removed · Save keeps this copy as a new board', true); refreshList(); }
    else status('Save failed: ' + e.message, true);
  } finally {
    S.saving = false;
    if (S.saveAgain) { S.saveAgain = false; if (S.dirty) save(false); }
    else if (S.dirty && S.conflictRev === null) saveTimer = setTimeout(() => save(false), 1200);
  }
}
async function refreshList() {
  try { S.list = (await api('/boards')).boards || []; } catch (e) { status('Boards unavailable: ' + e.message, true); S.list = []; }
  const pick = $('wb-board'); pick.replaceChildren();
  if (!S.id) pick.append(new Option(S.board.title + ' (unsaved)', ''));
  for (const b of S.list) pick.append(new Option(b.title, b.id));
  pick.value = S.id || '';
}
async function openBoard(id) {
  if (S.dirty) await save(true);
  try {
    const r = await api('/board?id=' + encodeURIComponent(id));
    S.board = {title: r.board.title, items: r.board.items || [], connectors: r.board.connectors || []};
    S.id = id; S.rev = r.rev; S.conflictRev = null; S.dirty = false; S.undo = []; S.redo = []; S.sel.clear(); closeDoc();
    $('wb-title').value = S.board.title; store('biggy.whiteboard.last', id);
    const t = new Date(r.board.updated); status(isNaN(t) ? '' : 'Saved ' + t.toLocaleDateString([], {month: 'short', day: 'numeric'}) + ' ' + t.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}));
    render(); openView(); $('wb-board').value = id;
  } catch (e) { status('Open failed: ' + e.message, true); }
}
async function newBoard() {
  if (S.dirty) await save(true);
  S.board = {title: 'New board', items: [], connectors: []}; S.id = null; S.rev = 0; S.undo = []; S.redo = []; S.sel.clear(); S.conflictRev = null;
  $('wb-title').value = S.board.title; render(); openView();
  S.dirty = true; await save(true);
  $('wb-title').focus(); $('wb-title').select();
}

// ---------- wiring ----------
for (const b of document.querySelectorAll('[data-tool]')) { b.type = 'button'; b.addEventListener('click', () => setTool(b.dataset.tool)); }
$('wb-undo').addEventListener('click', undo);
$('wb-redo').addEventListener('click', redo);
$('wb-save').addEventListener('click', () => save(true));
$('wb-zoom-in').addEventListener('click', () => zoomCenter(1.2));
$('wb-zoom-out').addEventListener('click', () => zoomCenter(1 / 1.2));
$('wb-zoom').addEventListener('click', () => zoomCenter(1 / S.view.k));
$('wb-fit').addEventListener('click', fit);
$('wb-doc-close').addEventListener('click', closeDoc);
$('wb-new').addEventListener('click', newBoard);
$('wb-board').addEventListener('change', e => { if (e.target.value) openBoard(e.target.value); });
$('wb-title').addEventListener('change', e => { const v = e.target.value.trim() || 'Untitled board'; if (v !== S.board.title) change(() => { S.board.title = v; }); e.target.value = v; });
new ResizeObserver(() => positionCtx()).observe(stage);
window.addEventListener('pagehide', () => {
  if (!S.dirty || !S.id) return;
  try { fetch(API + '/save', {method: 'POST', keepalive: true, credentials: 'same-origin', headers: {'Content-Type': 'application/json', ...csrfHeaders()}, body: JSON.stringify({id: S.id, rev: S.rev, board: S.board})}); } catch (_) { /* best effort */ }
});
(async function init() {
  setTool('select');
  try { S.owner = !!(await api('/whoami')).owner; } catch (_) { S.owner = false; }
  await refreshList();
  const last = store('biggy.whiteboard.last');
  const first = (last && S.list.find(b => b.id === last)) || S.list[0];
  if (first) await openBoard(first.id);
  else { $('wb-title').value = S.board.title; render(); openView(); status('New board'); }
})();
window.__biggyWhiteboard = {state: S, render, save, fit};
