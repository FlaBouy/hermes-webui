// Purple Rain — Biggy GUI engineering PDF review workspace (Rick 2026-12-17).
// One module, two entry points: Tools > PROJECTS > PURPLE RAIN, and the Purple Rain menus on Project Review panes.
// Both call window.PurpleRain.open({project, file, page, mode, origin}) and share this state, store and permissions.
import * as G from './pr-geometry.js?v=34b2e8dc913e';
import { createViewer, defaultStyle, MEASURE_TOOLS } from './pr-viewer.js?v=245de9c6e130';
import { buildDerivative, toXFDF, fromXFDF, WATERMARK, measureLabel } from './pr-export.js?v=9b19fe64d335';
import * as CMP from './pr-compare.js?v=2c5b65da4395';

const VERSION = 'purple-rain-1.0.0';
const API = '/api/purple-rain';
const PDFJS = '/static/vendor/pdfjs-6.5.438/';
const csrf = () => window.__HERMES_CONFIG__?.csrfToken || window.parent?.__HERMES_CONFIG__?.csrfToken || '';
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const closePdf = async (pdf) => { try { await (pdf?.loadingTask?.destroy ? pdf.loadingTask.destroy() : pdf?.destroy?.()); } catch { /* already closed */ } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, body) {
  const init = body === undefined ? { credentials: 'same-origin', cache: 'no-store' }
    : { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf() }, body: JSON.stringify(body) };
  const r = await fetch(API + path, init);
  const v = await r.json().catch(() => ({}));
  if (r.status === 404 && (!v.error || v.error === 'not found')) v.error = 'service_not_loaded';   // the GUI's own 404: route not registered
  if (!r.ok) { const e = new Error(humanError(v.error, v.detail) || `HTTP ${r.status}`); e.code = v.error; e.detail = v.detail; e.status = r.status; throw e; }
  return v;
}
function humanError(code, detail) {
  const m = { not_a_pdf: 'That file is not a PDF.', pdf_encrypted: 'Encrypted or password-protected PDFs are refused (Purple Rain never bypasses passwords).', pdf_too_large: 'The PDF is larger than the 250 MB limit.',
    document_not_in_project: 'That document is not in this project.', project_not_set_up: 'That folder is not set up as a project.', stale_version: 'The markups changed since you opened them.',
    original_changed: 'The original file changed on disk; import it again as a new revision.', calibration_region_mismatch: 'The measurement crosses two scale regions; measure inside one region.',
    calibration_zero_baseline: 'The two calibration points are the same point.', calibration_length_invalid: 'Enter a positive length.', polygon_self_intersects: 'The outline crosses itself; redraw it.',
    page_not_indexed: 'Index this page first (Search panel).', service_not_loaded: 'The Purple Rain service is not loaded in the running GUI. Restart the GUI to load it.', model_unavailable: 'The assistant did not answer. Viewer, markups and measurements still work.' };
  return code ? (m[code] || code.replace(/_/g, ' ')) + (detail && typeof detail === 'string' && !m[code] ? ` — ${detail}` : '') : '';
}

// ---------------------------------------------------------------- tools and icons (original line icons)
const I = {
  select: '<path d="M5 3l12 8-6 1 3 7-2 1-3-7-4 4z"/>', pan: '<path d="M8 11V5a1.5 1.5 0 013 0v5M11 10V4a1.5 1.5 0 013 0v6M14 10V6a1.5 1.5 0 013 0v7c0 4-3 7-6 7s-5-2-7-5l-1-2a1.5 1.5 0 012.5-1.5L8 13"/>',
  text: '<path d="M5 5h14M12 5v14M9 19h6"/>', zoom: '<circle cx="10" cy="10" r="6"/><path d="M15 15l5 5M8 10h4M10 8v4"/>', snapshot: '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/><circle cx="12" cy="12" r="3"/>',
  textbox: '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M7 9h10M12 9v7"/>', callout: '<rect x="9" y="3" width="12" height="9"/><path d="M9 10L3 20M3 20l1-4M3 20l4-1"/>',
  typewriter: '<path d="M6 18L11 5h2l5 13M8 13h8"/>', note: '<path d="M5 4h14v12l-4 4H5z"/><path d="M15 20v-4h4M8 9h8M8 12h6"/>', pen: '<path d="M4 20c3-6 5-2 8-8s5-6 8-8"/>',
  highlight: '<path d="M4 20h16"/><rect x="5" y="8" width="14" height="8" fill="currentColor" fill-opacity=".3"/>', line: '<path d="M4 20L20 4"/>', arrow: '<path d="M4 20L20 4M20 4h-7M20 4v7"/>',
  polyline: '<path d="M3 18l6-9 5 6 7-11"/>', polygon: '<path d="M12 3l9 7-4 11H7L3 10z"/>', rectangle: '<rect x="4" y="6" width="16" height="12"/>', ellipse: '<ellipse cx="12" cy="12" rx="9" ry="6"/>',
  cloud: '<path d="M6 17a3 3 0 010-6 4 4 0 017-3 3.5 3.5 0 015 3 3 3 0 010 6z"/>', cloudplus: '<path d="M4 14a2.5 2.5 0 010-5 3.5 3.5 0 016-2.5 3 3 0 014 2.5 2.5 2.5 0 010 5z"/><path d="M10 14l3 5h8v-4h-6"/>',
  dimension: '<path d="M4 8v8M20 8v8M4 12h16M7 10l-3 2 3 2M17 10l3 2-3 2"/>', stamp: '<path d="M9 4h6v6l3 3v3H6v-3l3-3zM5 20h14"/>',
  length: '<path d="M3 17L17 3l4 4L7 21z"/><path d="M7 13l2 2M10 10l2 2M13 7l2 2"/>', polylength: '<path d="M3 18l6-8 5 5 7-10"/><circle cx="3" cy="18" r="1.5"/><circle cx="21" cy="5" r="1.5"/>',
  area: '<path d="M4 6l12-2 4 10-9 6-7-4z" fill="currentColor" fill-opacity=".25"/>', perimeter: '<path d="M4 6l12-2 4 10-9 6-7-4z" stroke-dasharray="3 2"/>',
  angle: '<path d="M4 20L20 6M4 20h16"/><path d="M11 20a7 7 0 00-2-5"/>', count: '<circle cx="7" cy="8" r="2.5"/><circle cx="17" cy="8" r="2.5"/><circle cx="12" cy="17" r="2.5"/>',
  diameter: '<circle cx="12" cy="12" r="8"/><path d="M6 18L18 6"/>', radius: '<circle cx="12" cy="12" r="8"/><path d="M12 12l6-6"/>', calibrate: '<path d="M3 15h18v5H3z"/><path d="M6 15v-3M9 15v-2M12 15v-3M15 15v-2M18 15v-3M5 5h14M5 5l2-2M5 5l2 2M19 5l-2-2M19 5l-2 2"/>',
  undo: '<path d="M9 7L4 12l5 5M4 12h11a5 5 0 010 10h-3"/>', redo: '<path d="M15 7l5 5-5 5M20 12H9a5 5 0 000 10h3"/>', save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
  fitpage: '<rect x="6" y="3" width="12" height="18"/><path d="M3 8V3h3M21 8V3h-3M3 16v5h3M21 16v5h-3"/>', fitwidth: '<rect x="5" y="6" width="14" height="12"/><path d="M2 12h3M19 12h3M4 10l-2 2 2 2M20 10l2 2-2 2"/>',
  rotate: '<path d="M20 11a8 8 0 10-2.3 5.7M20 4v7h-7"/>', zoomin: '<circle cx="10" cy="10" r="6"/><path d="M15 15l5 5M8 10h4M10 8v4"/>', zoomout: '<circle cx="10" cy="10" r="6"/><path d="M15 15l5 5M8 10h4"/>',
};
const ico = (k) => `<svg viewBox="0 0 24 24" aria-hidden="true">${I[k] || I.select}</svg>`;
const TOOLS = [
  ['select', 'Select', 'V', 'nav'], ['pan', 'Pan', 'Shift+V', 'nav'], ['text', 'Select Text', 'Shift+T', 'nav'], ['zoom', 'Zoom', 'Z', 'nav'], ['snapshot', 'Snapshot', 'G', 'nav'],
  ['textbox', 'Text Box', 'T', 'markup'], ['callout', 'Callout', 'Q', 'markup'], ['typewriter', 'Typewriter', 'W', 'markup'], ['note', 'Note', 'N', 'markup'], ['pen', 'Pen', 'P', 'markup'],
  ['highlight', 'Highlight', 'H', 'markup'], ['line', 'Line', 'L', 'markup'], ['arrow', 'Arrow', 'A', 'markup'], ['polyline', 'Polyline', 'Shift+N', 'markup'], ['polygon', 'Polygon', 'Shift+P', 'markup'],
  ['rectangle', 'Rectangle', 'R', 'markup'], ['ellipse', 'Ellipse', 'E', 'markup'], ['cloud', 'Cloud', 'C', 'markup'], ['cloudplus', 'Cloud+', 'K', 'markup'], ['dimension', 'Dimension', 'Shift+D', 'markup'], ['stamp', 'Stamp', 'S', 'markup'],
  ['calibrate', 'Calibrate', 'Shift+Alt+K', 'measure'], ['length', 'Length', 'Shift+Alt+L', 'measure'], ['polylength', 'Polylength', 'Shift+Alt+N', 'measure'], ['area', 'Area', 'Shift+Alt+A', 'measure'],
  ['perimeter', 'Perimeter', 'Shift+Alt+P', 'measure'], ['angle', 'Angle', 'Shift+Alt+G', 'measure'], ['count', 'Count', 'Shift+Alt+C', 'measure'], ['diameter', 'Diameter', 'Shift+Alt+D', 'measure'], ['radius', 'Radius', 'Shift+Alt+R', 'measure'],
];
const TOOL = Object.fromEntries(TOOLS.map(([id, label, key, group]) => [id, { id, label, key, group }]));
const HINT = { select: 'Click a markup to select; drag to move; drag a handle to reshape; double-click to edit text.', pan: 'Drag to pan (Space-drag or middle button works with any tool).', text: 'Drag across drawing text to select and copy it.',
  zoom: 'Click to zoom in, Alt-click to zoom out, drag a box to zoom to it.', snapshot: 'Drag a box to capture an evidence image.', polyline: 'Click points; double-click or Enter to finish; Backspace removes the last point; Esc cancels.',
  calibrate: 'Click the two ends of a known dimension.', count: 'Click each item; Enter to finish the count.', angle: 'Click the first point, the vertex, then the second point.', callout: 'Click the arrow tip, then drag the comment box.', cloudplus: 'Click the cloud outline points, Enter, then drag the comment box.' };
for (const k of ['polygon', 'cloud', 'polylength', 'area', 'perimeter']) HINT[k] = HINT.polyline;
const STAMPS = ['REVIEWED', 'SEE COMMENTS', 'FIELD VERIFY', 'REVISE AND RESUBMIT', 'INFORMATION ONLY', 'VOID'];
const STATUSES = ['None', 'Accepted', 'Rejected', 'Cancelled', 'Completed'];
const SCALES = [['1:1', 1, 'mm', 1, 'mm'], ['1:2', 1, 'mm', 2, 'mm'], ['1:5', 1, 'mm', 5, 'mm'], ['1:10', 1, 'mm', 10, 'mm'], ['1:20', 1, 'mm', 20, 'mm'], ['1:50', 1, 'mm', 50, 'mm'], ['1:100', 1, 'mm', 100, 'mm'], ['1:200', 1, 'mm', 200, 'mm'], ['1:500', 1, 'mm', 500, 'mm'],
  ['1/16" = 1\'-0"', 1 / 16, 'in', 1, 'ft'], ['1/8" = 1\'-0"', 1 / 8, 'in', 1, 'ft'], ['3/16" = 1\'-0"', 3 / 16, 'in', 1, 'ft'], ['1/4" = 1\'-0"', 1 / 4, 'in', 1, 'ft'], ['3/8" = 1\'-0"', 3 / 8, 'in', 1, 'ft'], ['1/2" = 1\'-0"', 1 / 2, 'in', 1, 'ft'],
  ['3/4" = 1\'-0"', 3 / 4, 'in', 1, 'ft'], ['1" = 1\'-0"', 1, 'in', 1, 'ft'], ['1-1/2" = 1\'-0"', 1.5, 'in', 1, 'ft'], ['3" = 1\'-0"', 3, 'in', 1, 'ft'], ['1" = 10\'', 1, 'in', 10, 'ft'], ['1" = 20\'', 1, 'in', 20, 'ft'], ['1" = 50\'', 1, 'in', 50, 'ft'], ['1" = 100\'', 1, 'in', 100, 'ft']];
const BUILTIN_CHEST = [
  { name: 'Revise — red cloud', tool: 'cloud', style: { color: '#d0021b', width: 1.5 }, subject: 'Revise' },
  { name: 'Field verify — text box', tool: 'textbox', style: { color: '#c06000', width: 1 }, subject: 'Field verify' },
  { name: 'Question — callout', tool: 'callout', style: { color: '#0a64c8', width: 1 }, subject: 'Question' },
  { name: 'Delete — strike line', tool: 'line', style: { color: '#d0021b', width: 2.5 }, subject: 'Delete' },
  { name: 'Add — green cloud', tool: 'cloud', style: { color: '#0a8f5a', width: 1.5 }, subject: 'Add' },
  { name: 'Count — devices', tool: 'count', style: { color: '#0a7cff', width: 1.5 }, subject: 'Device count' },
  { name: 'Conduit run — polylength', tool: 'polylength', style: { color: '#7c5cff', width: 2 }, subject: 'Conduit run' },
  { name: 'Room area', tool: 'area', style: { color: '#0a8f5a', width: 1 }, subject: 'Room area' },
];

// ---------------------------------------------------------------- state
const prefs = (() => { try { return JSON.parse(localStorage.getItem('purpleRain.prefs') || '{}'); } catch { return {}; } })();
const savePrefs = () => { try { localStorage.setItem('purpleRain.prefs', JSON.stringify(prefs)); } catch { /* private mode */ } };
prefs.left ??= 'files'; prefs.right ??= 'props'; prefs.list ??= true; prefs.unit ??= 'auto'; prefs.keys ??= {}; prefs.styles ??= {};

const S = {
  open: false, lib: null, root: null, tabs: [], tab: null, tool: 'select', project: null, projects: [], projectDocs: null, projectError: '',
  origin: null, jobs: { render: 0, index: 0, ocr: 0 }, hideMarkups: false, showRegions: true, find: null, cmp: null, issues: [], toolSets: [], status: null,
  listFilter: { q: '', type: '', status: '', author: '' }, listSort: ['page', 1], clip: null, filterFn: () => true, calPending: null, fid: null, assist: null, checks: null,
  styleFor: (tool) => ({ ...defaultStyle(tool), ...(prefs.styles[tool] || {}), ...(S.chestStyle?.tool === tool ? S.chestStyle.style : {}) }),
};
S.filterFn = (m) => listMatch(m);
let V;                                       // viewer
let R = {};                                  // DOM references

async function lib() {
  if (!S.lib) { S.lib = await import(PDFJS + 'pdf.min.js'); S.lib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.js'; }
  return S.lib;
}

// ---------------------------------------------------------------- small UI helpers
function toast(msg, err) {
  const t = document.createElement('div'); t.className = 'pr-toast' + (err ? ' is-error' : ''); t.textContent = msg; t.setAttribute('role', err ? 'alert' : 'status');
  const live = [...document.querySelectorAll('.pr-toast')]; if (live.length >= 4) live[0].remove();
  document.body.append(t);
  const restack = () => [...document.querySelectorAll('.pr-toast')].reverse().forEach((el, k) => { el.style.transform = `translateX(-50%) translateY(${-k * 40}px)`; });
  restack(); setTimeout(() => { t.remove(); restack(); }, err ? 6000 : 3200);
}
function dialog(title, bodyHTML, buttons, opts = {}) {
  return new Promise((resolve) => {
    const m = document.createElement('div'); m.className = 'pr-modal';
    m.innerHTML = `<div class="pr-dialog${opts.wide ? ' wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><header><b>${esc(title)}</b><button class="pr-btn" data-x aria-label="Close dialog">×</button></header><div class="body">${bodyHTML}</div><footer><span class="pr-note">${opts.note || ''}</span>${buttons.map((b, k) => `<button class="pr-btn${b.primary ? ' is-primary' : ''}${b.danger ? ' is-danger' : ''}" data-b="${k}">${esc(b.label)}</button>`).join('')}</footer></div>`;
    document.body.append(m);
    const close = (v) => { m.remove(); document.removeEventListener('keydown', key, true); resolve(v); };
    const key = (e) => { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(null); } if (e.key === 'Enter' && !e.shiftKey && e.target.tagName !== 'TEXTAREA') { const p = buttons.findIndex((b) => b.primary); if (p >= 0) { e.preventDefault(); e.stopPropagation(); m.querySelector(`[data-b="${p}"]`).click(); } } };
    document.addEventListener('keydown', key, true);
    m.querySelector('[data-x]').onclick = () => close(null);
    m.querySelectorAll('[data-b]').forEach((b) => b.onclick = async () => {
      const spec = buttons[+b.dataset.b];
      if (spec.run) { try { const v = await spec.run(m.querySelector('.body')); if (v === false) return; close(v === undefined ? spec.value ?? spec.label : v); } catch (e) { toast(e.message, true); } }
      else close(spec.value ?? spec.label);
    });
    opts.onMount?.(m.querySelector('.body'), close);
    setTimeout(() => (m.querySelector('.body input, .body textarea, .body select') || m.querySelector('[data-b]'))?.focus(), 0);
  });
}
const fieldVal = (root, k) => root.querySelector(`[data-f="${k}"]`)?.value;
const b64 = (bytes) => { let s = ''; const c = 0x8000; for (let i = 0; i < bytes.length; i += c) s += String.fromCharCode.apply(null, bytes.subarray(i, i + c)); return btoa(s); };
function download(name, data, type) { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([data], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); }

// ---------------------------------------------------------------- build the workspace
function build() {
  if (S.root) return;
  if (!document.querySelector('link[data-purple-rain]')) {
    const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = '/static/purple-rain/purple-rain.css?v=4ca1ae91b70e'; l.dataset.purpleRain = '1'; document.head.append(l);
  }
  const root = document.createElement('section');
  root.className = 'prw'; root.id = 'purpleRain'; root.hidden = true; root.setAttribute('aria-label', 'Purple Rain');
  const menus = ['File', 'Edit', 'View', 'Document', 'Markup', 'Measure', 'Tools', 'Window', 'Help'];
  const tb = (id, title) => `<button class="pr-tb" data-tool="${id}" title="${esc(title)}" aria-label="${esc(title)}">${ico(id)}</button>`;
  const cmd = (id, k, title) => `<button class="pr-tb" data-cmd="${id}" title="${esc(title)}" aria-label="${esc(title)}">${ico(k)}</button>`;
  root.innerHTML = `
  <div class="pr-title">
    <div class="pr-brand"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2C9 7 6 10.5 6 14a6 6 0 0012 0c0-3.5-3-7-6-12z" fill="#6c3fd8" stroke="#c9b1ff" stroke-width="1.2"/><path d="M9.5 13v5M12 11.5v7.5M14.5 13v5" stroke="#efe7ff" stroke-width="1.2" stroke-linecap="round"/></svg>PURPLE RAIN</div>
    <nav class="pr-menubar" role="menubar">${menus.map((m) => `<button role="menuitem" aria-haspopup="true" aria-expanded="false" data-menu="${m}">${m}</button>`).join('')}</nav>
    <div class="pr-crumb" data-r="crumb"></div>
    <span class="pr-chip" data-r="biggy" title="Local model status for Biggy features">BIGGY</span>
    <button class="pr-close" data-cmd="close" title="Close Purple Rain" aria-label="Close Purple Rain">×</button>
  </div>
  <div class="pr-toolbar" role="toolbar" aria-label="Tools">
    ${cmd('save', 'save', 'Save markups (Ctrl+S)')}${cmd('undo', 'undo', 'Undo (Ctrl+Z)')}${cmd('redo', 'redo', 'Redo (Ctrl+Y)')}<span class="pr-sep"></span>
    ${TOOLS.filter((t) => t[3] === 'nav').map((t) => tb(t[0], `${t[1]} (${t[2]})`)).join('')}<span class="pr-sep"></span>
    ${TOOLS.filter((t) => t[3] === 'markup').map((t) => tb(t[0], `${t[1]} (${t[2]})`)).join('')}<span class="pr-sep"></span>
    ${TOOLS.filter((t) => t[3] === 'measure').map((t) => tb(t[0], `${t[1]} (${t[2]})`)).join('')}<span class="pr-sp"></span>
    ${cmd('zoomout', 'zoomout', 'Zoom out (Ctrl+-)')}<input class="pr-zoom pr-mono" data-r="zoom" aria-label="Zoom percent">${cmd('zoomin', 'zoomin', 'Zoom in (Ctrl+=)')}
    ${cmd('fitpage', 'fitpage', 'Fit page (Ctrl+0)')}${cmd('fitwidth', 'fitwidth', 'Fit width (Ctrl+2)')}${cmd('rotate', 'rotate', 'Rotate view clockwise (Shift+Ctrl+=)')}
  </div>
  <div class="pr-tabs" data-r="tabs"></div>
  <div class="pr-main" data-r="main">
    <div class="pr-strip" data-r="lstrip">${[['files', 'FILES'], ['thumbs', 'THUMBNAILS'], ['bookmarks', 'BOOKMARKS'], ['search', 'SEARCH']].map(([k, l]) => `<button data-left="${k}" title="${l}">${l}</button>`).join('')}</div>
    <div class="pr-panel" data-r="left"><div class="pr-ph"><span data-r="ltitle"></span><button class="pr-btn" data-cmd="hideleft" title="Hide panel" aria-label="Hide left panel">‹</button></div><div class="pr-pb" data-r="lbody"></div></div>
    <div class="pr-center"><div class="pr-scroll" data-r="scroll" tabindex="0" aria-label="Drawing"></div>
      <div class="pr-mlist" data-r="mlist"><div class="pr-ph"><span>MARKUPS LIST</span><input type="search" data-r="mq" placeholder="Filter markups" aria-label="Filter markups">
        <select data-r="mtype" aria-label="Filter by type"><option value="">All types</option></select><select data-r="mstatus" aria-label="Filter by status"><option value="">All statuses</option>${STATUSES.map((s) => `<option>${s}</option>`).join('')}<option value="proposed">Biggy proposals</option></select>
        <button class="pr-btn" data-cmd="exportcsv">CSV</button><button class="pr-btn" data-cmd="togglelist" aria-label="Hide markups list">×</button></div><div class="pr-table-wrap" data-r="mtable"></div></div></div>
    <div class="pr-panel right" data-r="right"><div class="pr-ph"><span data-r="rtitle"></span><button class="pr-btn" data-cmd="hideright" title="Hide panel" aria-label="Hide right panel">›</button></div><div class="pr-pb" data-r="rbody"></div></div>
    <div class="pr-strip right" data-r="rstrip">${[['props', 'PROPERTIES'], ['measure', 'MEASUREMENTS'], ['chest', 'TOOL CHEST'], ['issues', 'ISSUES'], ['compare', 'COMPARE'], ['biggy', 'BIGGY']].map(([k, l]) => `<button data-right="${k}" title="${l}">${l}</button>`).join('')}</div>
  </div>
  <div class="pr-status" data-r="status"></div>`;
  document.body.append(root);
  S.root = root;
  root.querySelectorAll('[data-r]').forEach((e) => { R[e.dataset.r] = e; });
  V = createViewer(S, viewerHooks());
  V.mount(R.scroll);
  root.addEventListener('click', onClick);
  R.zoom.addEventListener('change', () => { const v = parseFloat(R.zoom.value); if (v > 0) V.setScale(v / 100); });
  R.mq.addEventListener('input', () => { S.listFilter.q = R.mq.value; renderList(); V.redrawAll(); });
  R.mtype.addEventListener('change', () => { S.listFilter.type = R.mtype.value; renderList(); V.redrawAll(); });
  R.mstatus.addEventListener('change', () => { S.listFilter.status = R.mstatus.value; renderList(); V.redrawAll(); });
  document.addEventListener('keydown', onKey, true);
  window.addEventListener('beforeunload', (e) => { if (S.open && S.tabs.some(dirty)) { e.preventDefault(); e.returnValue = ''; } });
}

function viewerHooks() {
  return {
    onScroll: () => renderStatus(), onStatus: (err) => renderStatus(err), toast, snapshot, commit, measureFor, remeasure,
    onSelect: () => { renderProps(); renderList(); },
    create: createMarkup, editText, calibratePicked, regionPicked, snapshotTaken, fiducialPicked,
  };
}

// ---------------------------------------------------------------- open / close (shared by both entry points)
export async function open(ctx = {}) {
  build();
  await lib();
  const wasOpen = S.open;
  S.root.hidden = false; S.open = true;
  S.origin = ctx.origin || S.origin || null;
  document.documentElement.style.overflow = 'hidden';
  if (!wasOpen) { refreshStatus(); loadToolSets(); }
  let project = ctx.project ?? (wasOpen ? S.project?.rel : null);
  if (project == null) { try { project = window.BiggyProjectReviewContext?.()?.rel || null; } catch { project = null; } }
  if (project && project !== S.project?.rel) {
    const others = S.tabs.filter((t) => dirty(t) && t.rev.project_rel !== project);
    if (others.length) {
      const v = await dialog('Unsaved markups', `<p>${others.length} open document(s) in <b>${esc(S.project?.title || 'another project')}</b> have unsaved markups.</p><p class="pr-note">Switching project keeps those tabs open; nothing is lost. Save now?</p>`,
        [{ label: 'Cancel', value: 'cancel' }, { label: 'Keep unsaved', value: 'keep' }, { label: 'Save all', value: 'save', primary: true }]);
      if (!v || v === 'cancel') { render(); return api_state(); }
      if (v === 'save') for (const t of others) await save(t);
    }
    await selectProject(project);
  } else if (!project && !S.project) { await selectProject(null); }
  if (ctx.file && S.project) {
    try { await openProjectFile(ctx.file, { page: ctx.page }); } catch (e) { toast(e.message, true); }
  }
  applyMode(ctx.mode);
  render();
  R.scroll.focus({ preventScroll: true });
  return api_state();
}

function applyMode(mode) {
  if (!mode) return;
  if (mode === 'markup') { setRight('props'); prefs.list = true; if (S.tab) setTool('cloud'); }
  if (mode === 'measure') { setRight('measure'); if (S.tab) setTool(S.tab.cal.some((c) => c.page === V.currentPage() && !c.superseded && c.status !== 'check_failed') ? 'length' : 'calibrate'); }
  if (mode === 'compare') setRight('compare');
  if (mode === 'issues') setRight('issues');
  if (mode === 'open' || mode === 'files') setLeft('files');
  savePrefs();
}

export async function close(force) {
  if (!S.open) return true;
  const d = S.tabs.filter(dirty);
  if (d.length && !force) {
    const v = await dialog('Close Purple Rain', `<p>${d.length} document(s) have unsaved markup changes:</p><ul>${d.map((t) => `<li>${esc(t.rev.display_name)} · ${esc(t.rev.label)}</li>`).join('')}</ul>`,
      [{ label: 'Cancel', value: 'cancel' }, { label: 'Discard changes', value: 'discard', danger: true }, { label: 'Save all and close', value: 'save', primary: true }]);
    if (!v || v === 'cancel') return false;
    if (v === 'save') { for (const t of d) if (!(await save(t))) return false; }
    if (v === 'discard') for (const t of d) revertTab(t);
  }
  S.root.hidden = true; S.open = false; closeMenu();
  document.documentElement.style.overflow = '';
  const o = S.origin; S.origin = null;
  try { if (o?.focus?.isConnected) o.focus.focus(); o?.onClose?.(); } catch { /* origin gone */ }
  return true;
}

function api_state() {
  const t = S.tab;
  return { open: S.open, project: S.project?.rel || null, rev: t?.rev.id || null, document: t?.rev.display_name || null, page: t ? V.currentPage() : null,
    tabs: S.tabs.map((x) => ({ rev: x.rev.id, name: x.rev.display_name, dirty: dirty(x) })), tool: S.tool };
}

async function selectProject(rel) {
  S.project = null; S.projectDocs = null; S.projectError = '';
  if (!rel) { try { S.projects = (await api('/projects')).projects; } catch (e) { S.projectError = e.message; } await loadLocalDocs(); renderLeft(); return; }
  try {
    const d = await api('/documents?project=' + encodeURIComponent(rel));
    S.project = { rel: d.rel, title: d.title }; S.projectDocs = d.documents;
    loadIssues();
  } catch (e) { S.projectError = `Project not available: ${e.message}`; S.project = null; toast(S.projectError, true); }
  if (!S.projects.length) { try { S.projects = (await api('/projects')).projects; } catch { /* listed later */ } }
  await loadLocalDocs();
  renderLeft();
}
async function loadLocalDocs() { try { S.localDocs = (await api('/documents')).documents; } catch { S.localDocs = []; } }

// ---------------------------------------------------------------- documents and tabs
async function openProjectFile(name, opt = {}) {
  if (!S.project) throw new Error('Choose a project first.');
  const r = await api('/import', { project: S.project.rel, name });
  if (r.new_revision && r.replaced_content_of) toast(`${name}: the file changed since it was last opened — recorded as ${r.revision.label}. Earlier revisions are kept.`);
  await openRevision(r.revision.id, opt);
  S.projectDocs = (await api('/documents?project=' + encodeURIComponent(S.project.rel))).documents;
  renderLeft();
}

async function openRevision(revId, opt = {}) {
  const existing = S.tabs.find((t) => t.rev.id === revId);
  if (existing) { await activate(existing); if (opt.page != null) V.goto(opt.page); return existing; }
  const { revision: rev } = await api('/revision?rev=' + encodeURIComponent(revId));
  const L = await lib();
  let pdf;
  try {
    pdf = await L.getDocument({ url: `${API}/file?rev=${encodeURIComponent(revId)}`, withCredentials: true, isEvalSupported: false, enableXfa: false,
      cMapUrl: PDFJS + 'cmaps/', cMapPacked: true, standardFontDataUrl: PDFJS + 'standard_fonts/', stopAtErrors: false }).promise;
  } catch (e) { throw new Error(`${rev.display_name} could not be opened safely: ${e.message}`); }
  const pages = [];
  for (let i = 0; i < pdf.numPages; i++) {
    const p = await pdf.getPage(i + 1);
    pages.push({ index: i, proxy: p, view: p.view.slice(), rotate: p.rotate, user_unit: p.userUnit || 1 });
  }
  let labels = null; try { labels = await pdf.getPageLabels(); } catch { /* none */ }
  if (labels) pages.forEach((p, k) => { p.label = labels[k] || ''; });
  if (!rev.page_count) { try { await api('/pages', { rev: rev.id, pages: pages.map((p) => ({ index: p.index, view: p.view, rotate: p.rotate, user_unit: p.user_unit, label: p.label })) }); } catch (e) { toast(e.message, true); } }
  const t = { rev, pdf, pages, markups: new Map(), base: new Map(), cal: [], sel: new Set(), hidden: new Set(), undo: [], redo: [], scale: 1, rot: 0, text: new Map(), indexed: new Set() };
  await reloadMarkups(t);
  await reloadCal(t);
  S.tabs.push(t);
  await activate(t);
  await V.fit('page');
  if (opt.page != null) V.goto(opt.page);
  indexInBackground(t);
  checkCurrent(t);
  return t;
}
async function checkCurrent(t) { try { const c = await api('/revision/current?rev=' + t.rev.id); t.notCurrent = !c.current; renderStatus(); } catch { /* informational */ } }

async function activate(t) {
  if (V.isDrawing()) V.cancel();
  S.tab = t; S.cmp = null; S.find = null;
  await V.layout();
  render();
}

async function closeTab(t) {
  if (dirty(t)) {
    const v = await dialog('Close document', `<p><b>${esc(t.rev.display_name)}</b> has unsaved markup changes.</p>`, [{ label: 'Cancel', value: 'cancel' }, { label: 'Discard', value: 'discard', danger: true }, { label: 'Save', value: 'save', primary: true }]);
    if (!v || v === 'cancel') return false;
    if (v === 'save' && !(await save(t))) return false;
  }
  const k = S.tabs.indexOf(t); S.tabs.splice(k, 1);
  try { await closePdf(t.pdf); } catch { /* already gone */ }
  if (S.tab === t) { S.tab = S.tabs[Math.min(k, S.tabs.length - 1)] || null; await V.layout(); }
  render(); return true;
}

const canon = (m) => JSON.stringify({ page: m.page, type: m.type, geometry: m.geometry, style: m.style, text: m.text || '', subject: m.subject || '', label: m.label || '', layer: m.layer || '', status: m.status || 'None', review_state: m.review_state, issue_id: m.issue_id || null });
function dirty(t) {
  if (!t) return false;
  if (t.markups.size !== t.base.size) return true;
  for (const [id, m] of t.markups) { const b = t.base.get(id); if (!b || b.canon !== canon(m)) return true; }
  return false;
}
// The store keeps {server, client, agree}; the workspace works with the client value plus the server's verdict.
function normMeasure(m) {
  const ms = m.measure;
  if (ms && ms.server && ms.client !== undefined) m.measure = { ...(ms.client || {}), server: ms.server, agree: ms.agree, calibration_id: ms.calibration_id, calibration_status: ms.calibration_status, checked: ms.checked };
  return m;
}
async function reloadMarkups(t) {
  const markups = (await api('/markups?rev=' + t.rev.id)).markups.map(normMeasure);
  t.markups = new Map(markups.map((m) => [m.id, m]));
  t.base = new Map(markups.map((m) => [m.id, { version: m.version, canon: canon(m) }]));
  for (const id of [...t.sel]) if (!t.markups.has(id)) t.sel.delete(id);
}
async function reloadCal(t) { t.cal = (await api('/calibrations?rev=' + t.rev.id)).calibrations; }
function revertTab(t) { t.undo = []; t.redo = []; reloadMarkups(t).then(() => { if (t === S.tab) { V.redrawAll(); render(); } }); }

async function save(t = S.tab) {
  if (!t) return true;
  if (!dirty(t)) { toast('Nothing to save.'); return true; }
  const upserts = [], deletes = [];
  const out = (m, version) => { const o = { ...m, version }; if (o.measure) { const { server, agree, checked, ...client } = o.measure; o.measure = client; } return o; };
  for (const [id, m] of t.markups) { const b = t.base.get(id); if (!b) upserts.push(out(m, 0)); else if (b.canon !== canon(m)) upserts.push(out(m, b.version)); }
  for (const [id, b] of t.base) if (!t.markups.has(id)) deletes.push({ id, version: b.version });
  try {
    const r = await api('/markups/save', { rev: t.rev.id, upserts, deletes, idempotency_key: G.uuid() });
    r.markups.forEach(normMeasure);
    t.markups = new Map(r.markups.map((m) => [m.id, m]));
    t.base = new Map(r.markups.map((m) => [m.id, { version: m.version, canon: canon(m) }]));
    const dis = r.markups.filter((m) => m.measure && m.measure.agree === false).length;
    toast(`Saved ${upserts.length} change(s), ${deletes.length} removal(s).` + (dis ? ` ${dis} measurement(s) disagree with the independent check — see Properties.` : ''), !!dis);
    if (t === S.tab) { V.redrawAll(); render(); }
    return true;
  } catch (e) {
    if (e.code === 'stale_version') {
      const v = await dialog('Markups changed elsewhere', `<p>Some markups on <b>${esc(t.rev.display_name)}</b> were changed or removed since this tab loaded them (another tab, or a Biggy proposal was confirmed elsewhere).</p><p class="pr-note">Nothing was saved. Reload to see the stored state (your unsaved edits on this revision are discarded), or keep editing.</p>`,
        [{ label: 'Keep editing', value: 'keep' }, { label: 'Reload stored markups', value: 'reload', danger: true }]);
      if (v === 'reload') { await reloadMarkups(t); t.undo = []; t.redo = []; V.redrawAll(); render(); }
      return false;
    }
    toast('Save failed: ' + e.message, true); return false;
  }
}

// ---------------------------------------------------------------- markups: create / edit / undo
function snapshot() { return JSON.stringify([...S.tab.markups.values()]); }
function restore(js) { const t = S.tab; t.markups = new Map(JSON.parse(js).map((m) => [m.id, m])); for (const id of [...t.sel]) if (!t.markups.has(id)) t.sel.delete(id); }
function commit(before, label) {
  const t = S.tab; t.undo.push({ js: before, label }); if (t.undo.length > 200) t.undo.shift(); t.redo = [];
  V.redrawAll(); render();
}
function undo() { const t = S.tab; if (!t?.undo.length) return; const u = t.undo.pop(); t.redo.push({ js: snapshot(), label: u.label }); restore(u.js); V.redrawAll(); render(); }
function redo() { const t = S.tab; if (!t?.redo.length) return; const u = t.redo.pop(); t.undo.push({ js: snapshot(), label: u.label }); restore(u.js); V.redrawAll(); render(); }

function activeCals(t, page) { return t.cal.filter((c) => c.page === page && !c.superseded && c.status !== 'check_failed'); }
function measureFor(type, page, pts) {
  const kind = type === 'dimension' ? 'length' : type;
  const t = S.tab;
  const cal = ['count', 'angle'].includes(kind) ? null : G.governingCalibration(activeCals(t, page), pts);
  const unit = prefs.unit !== 'auto' ? prefs.unit : cal?.unit;
  const r = G.measure(kind, pts, cal, unit);
  return { value: r.value, unit: r.unit, display_unit: cal ? (unit || cal.unit) : null, calibrated: r.calibrated, calibration_id: cal?.id || null, calibration_status: cal?.status || 'uncalibrated', raw: r.raw, raw_unit: r.rawUnit };
}
function remeasure(m) {
  if (!m || !MEASURE_TOOLS.has(m.type)) return;
  try { m.measure = measureFor(m.type, m.page, m.geometry.points); m.calibration_id = m.measure.calibration_id; }
  catch (e) { m.measure = { error: e.message }; toast(humanError(e.message) || e.message, true); }
}
function createMarkup(tool, page, points, textBox) {
  const t = S.tab; const before = snapshot();
  const st = S.styleFor(tool);
  const m = { id: G.uuid(), version: 0, page, type: tool, geometry: { points: points.map((p) => [p[0], p[1]]) }, style: st, text: '', subject: S.chestStyle?.tool === tool && S.chestStyle.subject ? S.chestStyle.subject : TOOL[tool]?.label || tool,
    label: '', layer: '', status: 'None', review_state: 'draft', origin: 'owner', author: 'Rick', created: new Date().toISOString(), updated: new Date().toISOString() };
  if (textBox) m.geometry.text_box = textBox.map((p) => [p[0], p[1]]);
  if (tool === 'stamp') m.text = prefs.stamp || STAMPS[0];
  if (MEASURE_TOOLS.has(tool)) {
    try { m.measure = measureFor(tool, page, m.geometry.points); m.calibration_id = m.measure.calibration_id; }
    catch (e) { toast(humanError(e.message) || e.message, true); return; }
    if (!m.measure.calibrated && !['count', 'angle'].includes(tool)) toast('This page is not calibrated: the value is in PDF points, not real units. Measure > Calibrate first.', true);
  }
  t.markups.set(m.id, m); t.sel = new Set([m.id]);
  commit(before, 'create ' + tool);
  if (['textbox', 'callout', 'typewriter', 'cloudplus', 'note'].includes(tool)) setTimeout(() => editText(m.id), 30);
  if (!e_sticky()) setTool('select');
}
const e_sticky = () => !!prefs.sticky;

function editText(id) {
  const t = S.tab; const m = t.markups.get(id); if (!m) return;
  if (m.type === 'note' || !['textbox', 'callout', 'typewriter', 'cloudplus', 'stamp'].includes(m.type)) { setRight('props'); setTimeout(() => R.rbody.querySelector('[data-p="text"]')?.focus(), 30); return; }
  const el = R.scroll.querySelector(`.pr-page[data-i="${m.page}"]`); if (!el) return;
  const vp = V.vpOf(m.page);
  const box = m.type === 'callout' || m.type === 'cloudplus' ? m.geometry.text_box : m.type === 'typewriter' ? [m.geometry.points[0], [m.geometry.points[0][0] + 220, m.geometry.points[0][1] - 40]] : m.geometry.points.slice(0, 2);
  const a = vp.convertToViewportPoint(...box[0]), b = vp.convertToViewportPoint(...box[1]);
  const ta = document.createElement('textarea'); ta.className = 'pr-editor'; ta.value = m.text || '';
  ta.style.left = Math.min(a[0], b[0]) + 'px'; ta.style.top = Math.min(a[1], b[1]) + 'px';
  ta.style.width = Math.max(140, Math.abs(b[0] - a[0])) + 'px'; ta.style.height = Math.max(44, Math.abs(b[1] - a[1])) + 'px';
  ta.setAttribute('aria-label', 'Markup text');
  el.append(ta); ta.focus();
  const done = (keep) => { if (!ta.isConnected) return; const v = ta.value; ta.remove(); if (keep && v !== (m.text || '')) { const before = snapshot(); m.text = v; commit(before, 'edit text'); } };
  ta.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') done(false); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) done(true); });
  ta.addEventListener('blur', () => done(true));
}

function deleteSelected() {
  const t = S.tab; if (!t?.sel.size) return;
  const before = snapshot(); for (const id of t.sel) t.markups.delete(id); t.sel.clear(); commit(before, 'delete');
}
function copySel(cut) { const t = S.tab; if (!t?.sel.size) return; S.clip = [...t.sel].map((id) => JSON.parse(JSON.stringify(t.markups.get(id)))); if (cut) deleteSelected(); toast(`${S.clip.length} markup(s) copied`); }
function paste(dup) {
  const t = S.tab; const src = dup ? [...t.sel].map((id) => JSON.parse(JSON.stringify(t.markups.get(id)))) : S.clip; if (!t || !src?.length) return;
  const before = snapshot(); const page = dup ? null : V.currentPage(); t.sel.clear();
  for (const o of src) { const m = { ...o, id: G.uuid(), version: 0, page: page ?? o.page, review_state: 'draft', origin: 'owner', author: 'Rick', status: 'None', created: new Date().toISOString() };
    m.geometry = { ...o.geometry, points: o.geometry.points.map((p) => [p[0] + 12, p[1] - 12]), ...(o.geometry.text_box ? { text_box: o.geometry.text_box.map((p) => [p[0] + 12, p[1] - 12]) } : {}) };
    if (page != null && page !== o.page && t.pages[page]) { /* keep coordinates; pages share user space conventions */ }
    remeasure(m); t.markups.set(m.id, m); t.sel.add(m.id); }
  commit(before, 'paste');
}
function nudge(dx, dy) { const t = S.tab; if (!t?.sel.size) return; const before = snapshot(); for (const id of t.sel) { const m = t.markups.get(id); m.geometry.points = m.geometry.points.map((p) => [p[0] + dx, p[1] + dy]); if (m.geometry.text_box) m.geometry.text_box = m.geometry.text_box.map((p) => [p[0] + dx, p[1] + dy]); remeasure(m); } commit(before, 'nudge'); }
function setStatus(st) { const t = S.tab; if (!t?.sel.size) return; const before = snapshot(); for (const id of t.sel) t.markups.get(id).status = st; commit(before, 'status'); }
function confirmProposals(ids) {
  const t = S.tab; const before = snapshot(); let n = 0;
  for (const id of ids) { const m = t.markups.get(id); if (m && m.review_state === 'proposed') { m.review_state = 'confirmed'; n++; } }
  if (n) { commit(before, 'confirm'); toast(`${n} Biggy proposal(s) confirmed — Save (Ctrl+S) to record it.`); }
}

// ---------------------------------------------------------------- calibration
async function calibratePicked(page, pts) {
  const pend = S.calPending;
  if (pend?.awaitCheck) { pend.check = { p1: pts[0], p2: pts[1] }; pend.awaitCheck = false; return calibrateDialog(); }
  S.calPending = { page, p1: pts[0], p2: pts[1], unit: prefs.calUnit || 'mm', length: '', region: null };
  calibrateDialog();
}
function regionPicked(page, pts) { if (S.calPending) { S.calPending.region = [pts[0][0], pts[0][1], pts[1][0], pts[1][1]]; S.calPending.regionPage = page; } calibrateDialog(); }
async function calibrateDialog() {
  const p = S.calPending; if (!p) return;
  const d = G.dist(p.p1, p.p2);
  const units = Object.keys(G.UNITS).map((u) => `<option${u === p.unit ? ' selected' : ''}>${u}</option>`).join('');
  const v = await dialog('Calibrate', `
    <p class="pr-note">Page ${p.page + 1}. Distance picked: ${d.toFixed(3)} PDF points (${(d / 72).toFixed(4)} in on paper). Enter its real length from a dimensioned value on the drawing — never from a scale bar alone.</p>
    <div class="pr-row"><label class="pr-field" style="flex:1"><span>KNOWN LENGTH</span><input data-f="len" type="number" step="any" min="0" value="${esc(p.length)}"></label><label class="pr-field"><span>UNIT</span><select data-f="unit">${units}</select></label></div>
    <div class="pr-field"><span>APPLIES TO</span><div class="pr-row"><label><input type="radio" name="reg" value="page"${p.region ? '' : ' checked'}> whole page</label><label><input type="radio" name="reg" value="region"${p.region ? ' checked' : ''}> a region (viewport) ${p.region ? '— set' : ''}</label><button class="pr-btn" data-act="pickreg">DRAW REGION…</button></div></div>
    <div class="pr-field"><span>INDEPENDENT CHECK (recommended)</span><div class="pr-row">${p.check ? `<span class="pr-good">Check points picked (${G.dist(p.check.p1, p.check.p2).toFixed(2)} pt)</span>` : '<span class="pr-note">None — the calibration is recorded as unconfirmed.</span>'}<button class="pr-btn" data-act="pickcheck">PICK CHECK DIMENSION…</button></div>
      <div class="pr-row"><label class="pr-field" style="flex:1"><span>CHECK LENGTH</span><input data-f="clen" type="number" step="any" min="0" value="${esc(p.checkLen || '')}"></label><label class="pr-field"><span>UNIT</span><select data-f="cunit">${Object.keys(G.UNITS).map((u) => `<option${u === (p.checkUnit || p.unit) ? ' selected' : ''}>${u}</option>`).join('')}</select></label></div></div>`,
  [{ label: 'Cancel', value: null }, { label: 'Calibrate', primary: true, run: async (b) => {
    const len = parseFloat(fieldVal(b, 'len')), unit = fieldVal(b, 'unit');
    const useRegion = b.querySelector('input[name=reg]:checked').value === 'region';
    if (useRegion && !p.region) throw new Error('Draw the region first, or choose whole page.');
    const body = { rev: S.tab.rev.id, page: p.page, p1: p.p1, p2: p.p2, length: len, unit, region: useRegion ? p.region : null };
    const cl = parseFloat(fieldVal(b, 'clen'));
    if (p.check && cl > 0) body.check = { p1: p.check.p1, p2: p.check.p2, length: cl, unit: fieldVal(b, 'cunit') };
    const r = await api('/calibrations', body);
    prefs.calUnit = unit; savePrefs();
    return r.calibration;
  } }], {
    onMount: (b, closeIt) => {
      const keep = () => { p.length = fieldVal(b, 'len'); p.unit = fieldVal(b, 'unit'); p.checkLen = fieldVal(b, 'clen'); p.checkUnit = fieldVal(b, 'cunit'); };
      b.querySelector('[data-act=pickreg]').onclick = () => { keep(); closeIt('__pick'); setTool('region'); toast('Drag the scale region (the area this scale applies to).'); };
      b.querySelector('[data-act=pickcheck]').onclick = () => { keep(); p.awaitCheck = true; closeIt('__pick'); setTool('calibrate'); toast('Click both ends of a second, independently dimensioned length.'); };
    },
  });
  if (v === '__pick') return;
  S.calPending = null; setTool('select');
  if (!v) return;
  await reloadCal(S.tab);
  const t = S.tab; const before = snapshot(); let n = 0;
  for (const m of t.markups.values()) if (m.page === v.page && MEASURE_TOOLS.has(m.type)) { remeasure(m); n++; }
  if (n) commit(before, 'recalibrate');
  const msg = v.status === 'confirmed' ? `Calibrated and confirmed by the check (error ${v.check_json.error_mm.toFixed(3)} mm, tolerance ${v.check_json.tolerance_mm.toFixed(3)} mm).`
    : v.status === 'check_failed' ? `CHECK FAILED: measured ${v.check_json.measured_mm.toFixed(2)} mm vs ${v.check_json.expected_mm.toFixed(2)} mm. The calibration was NOT applied.` : 'Calibrated (unconfirmed — no independent check).';
  toast(msg + (n ? ` ${n} measurement(s) on this page recomputed.` : ''), v.status === 'check_failed');
  setRight('measure'); render();
}
async function scaleDialog() {
  if (!S.tab) return;
  const page = V.currentPage();
  const v = await dialog('Scale', `<p class="pr-note">Set the scale for page ${page + 1} from the drawing's stated scale. Prefer Calibrate with a dimensioned length; a stated scale is only valid if the sheet was printed to scale.</p>
    <label class="pr-field"><span>PRESET</span><select data-f="preset">${SCALES.map((s, k) => `<option value="${k}">${esc(s[0])}</option>`).join('')}</select></label>
    <label class="pr-field"><span>DISPLAY UNIT</span><select data-f="unit">${Object.keys(G.UNITS).map((u) => `<option>${u}</option>`).join('')}</select></label>`,
  [{ label: 'Cancel', value: null }, { label: 'Apply', primary: true, run: async (b) => {
    const s = SCALES[+fieldVal(b, 'preset')];
    return (await api('/calibrations', { rev: S.tab.rev.id, page, method: 'ratio', paper: s[1], paper_unit: s[2], real: s[3], real_unit: s[4], unit: fieldVal(b, 'unit'), p1: [0, 0], p2: [72, 0] })).calibration;
  } }]);
  if (!v) return;
  await reloadCal(S.tab); const t = S.tab; const before = snapshot(); let n = 0;
  for (const m of t.markups.values()) if (m.page === page && MEASURE_TOOLS.has(m.type)) { remeasure(m); n++; }
  if (n) commit(before, 'scale');
  toast(`Scale set (unconfirmed). ${n} measurement(s) recomputed.`); render();
}

// ---------------------------------------------------------------- snapshot (evidence image)
async function snapshotTaken(page, pts, vp) {
  const t = S.tab;
  const k = 2; const pv = t.pages[page].proxy.getViewport({ scale: vp.scale * k, rotation: vp.rotation });
  const c = document.createElement('canvas'); c.width = Math.ceil(pv.width); c.height = Math.ceil(pv.height);
  await t.pages[page].proxy.render({ canvasContext: c.getContext('2d'), viewport: pv, annotationMode: 0 }).promise;
  const a = pv.convertToViewportPoint(...pts[0]), b = pv.convertToViewportPoint(...pts[1]);
  const crop = CMP.crop(c, [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])], 0);
  const blob = await new Promise((r) => crop.toBlob(r, 'image/png'));
  let copied = false; try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]); copied = true; } catch { /* clipboard not allowed */ }
  const name = `${t.rev.display_name.replace(/\.pdf$/i, '')} p${page + 1} snapshot.png`;
  const v = await dialog('Snapshot', `<img class="pr-crop" src="${crop.toDataURL()}" alt="Snapshot"><div class="pr-kv"><span>Source</span><span>${esc(t.rev.display_name)} · ${esc(t.rev.label)} · page ${page + 1}</span><span>sha256</span><span>${esc(t.rev.sha256)}</span><span>Region (pt)</span><span>${pts.map((p) => p.map((x) => x.toFixed(1)).join(', ')).join(' → ')}</span></div><p class="pr-note">${copied ? 'Copied to the clipboard.' : 'Clipboard not available; use Save image.'}</p>`,
    [{ label: 'Close', value: null }, { label: 'Save image', value: 'save' }, { label: 'Keep as snapshot markup', value: 'mark', primary: true }]);
  if (v === 'save') download(name, blob, 'image/png');
  if (v === 'mark') { S.tool = 'snapshot'; createMarkup('snapshot', page, pts); const m = [...S.tab.sel].map((id) => S.tab.markups.get(id))[0]; if (m) m.text = `Evidence snapshot p${page + 1}`; }
}

// ---------------------------------------------------------------- export
async function exportPackage() {
  const t = S.tab; if (!t) return;
  if (dirty(t)) { const v = await dialog('Export', '<p>Unsaved markups must be saved before export so the package matches the store.</p>', [{ label: 'Cancel', value: null }, { label: 'Save and continue', value: 'save', primary: true }]); if (v !== 'save' || !(await save(t))) return; }
  const list = [...t.markups.values()];
  const v = await dialog('Export Review Package', `<p>Builds a derivative review PDF with ${list.length} markup(s), a markups summary, CSV, JSON and a manifest with original and derivative SHA-256. The original is not changed.</p>
    <label class="pr-row"><input type="checkbox" data-f="vis" checked> Only markups visible with the current filter (${list.filter(listMatch).length})</label>
    <label class="pr-row"><input type="checkbox" data-f="sum" checked> Append a Markups Summary</label>
    <label class="pr-row"><input type="checkbox" data-f="proj"${t.rev.project_rel ? ' checked' : ' disabled'}> Also save the review PDF in the project's Outputs folder (never overwrites)</label>
    <p class="pr-note">Every page is labelled “${esc(WATERMARK)}”. Biggy proposals that are not confirmed are drawn dashed.</p>`,
  [{ label: 'Cancel', value: null }, { label: 'Export', primary: true, run: (b) => ({ vis: b.querySelector('[data-f=vis]').checked, sum: b.querySelector('[data-f=sum]').checked, proj: b.querySelector('[data-f=proj]').checked }) }]);
  if (!v) return;
  const sel = v.vis ? list.filter(listMatch) : list;
  toast('Building the review copy…');
  try {
    const orig = new Uint8Array(await (await fetch(`${API}/file?rev=${t.rev.id}`, { credentials: 'same-origin', cache: 'no-store' })).arrayBuffer());
    const { bytes, summaryPages } = await buildDerivative({ original: orig, markups: sel, rev: t.rev, summary: v.sum });
    const r = await api('/exports', { rev: t.rev.id, pdf_b64: b64(bytes), markup_ids: sel.map((m) => m.id), markup_versions: Object.fromEntries(sel.map((m) => [m.id, m.version])), save_to_project: v.proj, watermark: WATERMARK });
    const ex = r.export;
    const val = await validateExport(ex, t, summaryPages, sel);
    const files = ['pdf', 'csv', 'json', 'manifest'];
    await dialog('Review package', `<div class="pr-kv"><span>State</span><span class="${val.state === 'validated' ? 'pr-good' : 'pr-bad'}">${esc(val.state)} — draft, not released</span>
      <span>Original sha256</span><span>${esc(ex.manifest.original.sha256)} (unchanged: ${ex.manifest.original.unchanged})</span><span>Review PDF sha256</span><span>${esc(ex.manifest.derivative.sha256)}</span>
      ${Object.entries(val.checks).map(([k, ok]) => `<span>${esc(k.replace(/_/g, ' '))}</span><span class="${ok ? 'pr-good' : 'pr-bad'}">${ok ? 'pass' : 'FAIL'}</span>`).join('')}
      ${ex.project_copy ? `<span>Project copy</span><span>${esc(ex.project_copy)}</span>` : ''}</div>
      <div class="pr-row">${files.map((k) => `<a class="pr-btn" href="${API}/exports/file?id=${ex.id}&kind=${k}&download=1">${k.toUpperCase()}</a>`).join('')}</div>`, [{ label: 'Close', value: null, primary: true }]);
  } catch (e) { toast('Export failed: ' + e.message, true); }
}
async function validateExport(ex, t, summaryPages, sel) {
  // Reopen the derivative with PDF.js (a different library from the one that wrote it) and check what is on the page.
  const L = await lib();
  const d = await L.getDocument({ url: `${API}/exports/file?id=${ex.id}&kind=pdf`, withCredentials: true, isEvalSupported: false }).promise;
  const pageCount = d.numPages - summaryPages;
  let watermark = false, marks = sel.length === 0;
  const p1 = await d.getPage(1); const tc = await p1.getTextContent(); watermark = tc.items.some((i) => i.str.includes('REVIEW COPY'));
  const m = sel.find((x) => x.type !== 'note' && x.geometry.points.length >= 2);
  if (m) {
    const dp = await d.getPage(m.page + 1), op = t.pages[m.page].proxy;
    const render = async (pg) => { const vp = pg.getViewport({ scale: 2 }); const c = document.createElement('canvas'); c.width = vp.width; c.height = vp.height; const x = c.getContext('2d', { willReadFrequently: true }); x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); await pg.render({ canvasContext: x, viewport: vp, annotationMode: 0 }).promise; return { c, vp }; };
    const A = await render(op), B = await render(dp);
    const bb = G.bbox(m.geometry.points); const a = A.vp.convertToViewportPoint(bb[0], bb[1]), b = A.vp.convertToViewportPoint(bb[2], bb[3]);
    const x0 = Math.max(0, Math.floor(Math.min(a[0], b[0])) - 4), y0 = Math.max(0, Math.floor(Math.min(a[1], b[1])) - 4), w = Math.max(8, Math.ceil(Math.abs(b[0] - a[0])) + 8), h = Math.max(8, Math.ceil(Math.abs(b[1] - a[1])) + 8);
    const da = A.c.getContext('2d').getImageData(x0, y0, w, h).data, db = B.c.getContext('2d').getImageData(x0, y0, w, h).data;
    let diff = 0; for (let i = 0; i < da.length; i += 4) if (Math.abs(da[i] - db[i]) + Math.abs(da[i + 1] - db[i + 1]) + Math.abs(da[i + 2] - db[i + 2]) > 90) diff++;
    marks = diff > 20;
  }
  await closePdf(d);
  return api('/exports/validate', { id: ex.id, client: { page_count: pageCount, marks_visible: marks, watermark_found: watermark, checked_with: 'pdf.js 6.5.438 reopen', probe_markup: m?.id || null } });
}
function exportCSV() {
  const t = S.tab; if (!t) return;
  const rows = [['id', 'page', 'type', 'subject', 'label', 'comment', 'status', 'review_state', 'origin', 'author', 'value', 'unit', 'calibrated', 'server_agrees', 'created', 'updated']];
  for (const m of sortedList()) { const s = m.measure?.server || m.measure || {}; rows.push([m.id, m.page + 1, m.type, m.subject, m.label, m.text, m.status, m.review_state, m.origin, m.author, s.value ?? '', s.unit ?? '', s.calibrated ?? '', m.measure?.agree ?? '', m.created, m.updated]); }
  download(t.rev.display_name.replace(/\.pdf$/i, '') + ' - markups.csv', '﻿' + rows.map((r) => r.map(G.csvCell).join(',')).join('\r\n'), 'text/csv');
}
function exportXFDF() { const t = S.tab; if (!t) return; download(t.rev.display_name.replace(/\.pdf$/i, '') + '.xfdf', toXFDF([...t.markups.values()], t.rev.display_name), 'application/vnd.adobe.xfdf'); toast('XFDF written with standard annotation types; Purple Rain status/review fields are carried as comments.'); }
function importXFDF() {
  const t = S.tab; if (!t) return;
  const inp = document.createElement('input'); inp.type = 'file'; inp.accept = '.xfdf,.xml';
  inp.onchange = async () => {
    const f = inp.files[0]; if (!f) return;
    try {
      const { markups, skipped } = fromXFDF(await f.text(), t.pages.length);
      const before = snapshot();
      for (const o of markups) { const m = { id: G.uuid(), version: 0, ...o, label: '', layer: 'Imported', status: 'None', review_state: 'draft', origin: 'owner', author: 'Rick', created: new Date().toISOString() }; t.markups.set(m.id, m); }
      commit(before, 'import xfdf');
      toast(`Imported ${markups.length} markup(s) as drafts${skipped.length ? `, skipped ${skipped.length} (${[...new Set(skipped)].join('; ')})` : ''}.`);
    } catch (e) { toast(e.message, true); }
  };
  inp.click();
}
async function importPdfAnnotations() {
  const t = S.tab; if (!t) return;
  const before = snapshot(); let n = 0, skipped = 0;
  const col = (c) => c && c.length === 3 ? '#' + [...c].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('') : '#d0021b';
  for (const pg of t.pages) {
    for (const a of await pg.proxy.getAnnotations({ intent: 'display' })) {
      const r = a.rect; let m = null;
      const base = { page: pg.index, text: a.contentsObj?.str || '', subject: a.subject || a.subtype, style: { color: col(a.color), width: a.borderStyle?.width || 1 } };
      if (a.subtype === 'Square') m = { type: 'rectangle', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
      else if (a.subtype === 'Circle') m = { type: 'ellipse', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
      else if (a.subtype === 'Line' && a.lineCoordinates) m = { type: 'line', geometry: { points: [[a.lineCoordinates[0], a.lineCoordinates[1]], [a.lineCoordinates[2], a.lineCoordinates[3]]] } };
      else if ((a.subtype === 'Polygon' || a.subtype === 'PolyLine') && a.vertices) { const v = a.vertices; const pts = Array.isArray(v[0]) || typeof v[0] === 'object' ? v.map((p) => [p.x ?? p[0], p.y ?? p[1]]) : (() => { const o = []; for (let i = 0; i + 1 < v.length; i += 2) o.push([v[i], v[i + 1]]); return o; })(); m = { type: a.subtype === 'Polygon' ? 'polygon' : 'polyline', geometry: { points: pts } }; }
      else if (a.subtype === 'FreeText') m = { type: 'textbox', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
      else if (a.subtype === 'Text') m = { type: 'note', geometry: { points: [[r[0], r[3]]] } };
      else if (a.subtype === 'Highlight') m = { type: 'highlight', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
      else if (a.subtype === 'Ink' && a.inkLists?.[0]) { const v = a.inkLists[0]; const pts = typeof v[0] === 'object' ? v.map((p) => [p.x ?? p[0], p.y ?? p[1]]) : (() => { const o = []; for (let i = 0; i + 1 < v.length; i += 2) o.push([v[i], v[i + 1]]); return o; })(); m = { type: 'pen', geometry: { points: pts } }; }
      if (!m) { if (a.subtype !== 'Link' && a.subtype !== 'Widget') skipped++; continue; }
      const mk = { id: G.uuid(), version: 0, ...base, ...m, label: a.titleObj?.str ? `from ${a.titleObj.str}` : '', layer: 'PDF annotations', status: 'None', review_state: 'draft', origin: 'owner', author: 'Rick', created: new Date().toISOString() };
      t.markups.set(mk.id, mk); n++;
    }
  }
  if (n) commit(before, 'import annotations');
  toast(`${n} PDF annotation(s) brought in as draft markups${skipped ? `; ${skipped} unsupported type(s) skipped` : ''}. Links are never followed.`);
}
async function showLinks() {
  const t = S.tab; if (!t) return;
  const rows = [];
  for (const pg of t.pages) for (const a of await pg.proxy.getAnnotations()) if (a.subtype === 'Link') rows.push({ page: pg.index + 1, url: a.url || a.unsafeUrl || '', action: a.action || (a.dest ? 'internal destination' : a.url ? 'URI' : 'other action'), raw: a });
  let js = false; try { js = !!(await t.pdf.getJSActions()); } catch { /* none */ }
  let oa = null; try { oa = await t.pdf.getOpenAction(); } catch { /* none */ }
  await dialog('Links and actions in this document', `<p class="pr-note">Purple Rain never runs document JavaScript and never follows links or launch actions. Destinations are shown so you can judge them.</p>
    <div class="pr-kv"><span>Document JavaScript</span><span class="${js ? 'pr-warn' : ''}">${js ? 'present — not run' : 'none'}</span><span>Open action</span><span>${oa ? 'present — not run' : 'none'}</span></div>
    <table class="pr-table"><tr><th>PAGE</th><th>KIND</th><th>DESTINATION (not followed)</th></tr>${rows.map((r) => `<tr><td>${r.page}</td><td>${esc(r.action)}</td><td class="pr-mono">${esc(r.url || '—')}</td></tr>`).join('') || '<tr><td colspan="3">No links.</td></tr>'}</table>`, [{ label: 'Close', value: null, primary: true }], { wide: true });
}

// ---------------------------------------------------------------- import from disk
function openFromDisk(asRevisionOf) {
  const inp = document.createElement('input'); inp.type = 'file'; inp.accept = 'application/pdf,.pdf';
  inp.onchange = async () => {
    const f = inp.files[0]; if (!f) return;
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      const name = asRevisionOf ? asRevisionOf.rel_name : f.name;
      if (asRevisionOf && asRevisionOf.source !== 'local') throw new Error('Project documents get new revisions when the file in the project folder changes. Replace it there, then open it again.');
      const r = await api('/import', { b64: b64(bytes), filename: name, project: S.project?.rel || '' });
      toast(r.new_revision ? `Imported ${f.name} (${r.revision.label}, sha256 ${r.revision.sha256.slice(0, 12)}…)` : `${f.name} is already imported (same content).`);
      await openRevision(r.revision.id); await loadLocalDocs(); renderLeft();
    } catch (e) { toast(e.message, true); }
  };
  inp.click();
}

// ---------------------------------------------------------------- search, text index, OCR
async function pageText(t, i) {
  if (t.text.has(i)) return t.text.get(i);
  const tc = await t.pages[i].proxy.getTextContent();
  const items = tc.items.filter((x) => x.str && x.str.trim()).map((x) => { const [a, b, , d, e, f] = x.transform; const h = Math.hypot(b, d) || x.height || 8; const w = x.width || x.str.length * h * 0.5; return { str: x.str, bbox: [e, f, e + (Math.abs(a) >= Math.abs(b) ? w : 0) + (Math.abs(a) < Math.abs(b) ? h : 0), f + (Math.abs(a) >= Math.abs(b) ? h : w)] }; });
  t.text.set(i, items); return items;
}
async function indexInBackground(t) {
  S.jobs.index++; renderStatus();
  try { for (const pg of t.pages) { if (!S.tabs.includes(t)) break; const items = await pageText(t, pg.index); await api('/index/text', { rev: t.rev.id, page: pg.index, items }); t.indexed.add(pg.index); if (pg.index % 10 === 9) await sleep(10); } }
  catch (e) { console.warn('[purple rain] index', e); } finally { S.jobs.index--; renderStatus(); if (S.left === 'search') renderLeft(); }
}
async function findInDoc(q, opts) {
  const t = S.tab; if (!t || !q) return [];
  const out = []; const qq = opts.case ? q : q.toLowerCase();
  for (const pg of t.pages) for (const it of await pageText(t, pg.index)) {
    const s = opts.case ? it.str : it.str.toLowerCase();
    const ok = opts.word ? new RegExp(`(^|\\W)${qq.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(\\W|$)`).test(s) : s.includes(qq);
    if (ok) out.push({ page: pg.index, bbox: it.bbox, text: it.str, source: 'text' });
  }
  return out;
}
async function ocrPage(i = V.currentPage()) {
  const t = S.tab; if (!t) return;
  S.jobs.ocr++; renderStatus();
  try {
    const pg = t.pages[i].proxy; const scale = Math.min(300 / 72, Math.sqrt(12e6 / (pg.view[2] * pg.view[3])));
    const vp = pg.getViewport({ scale, rotation: 0 });
    const c = document.createElement('canvas'); c.width = Math.ceil(vp.width); c.height = Math.ceil(vp.height);
    const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height);
    await pg.render({ canvasContext: x, viewport: vp, annotationMode: 0 }).promise;
    const png = c.toDataURL('image/png').split(',')[1];
    const r = await api('/ocr', { rev: t.rev.id, page: i, png_b64: png, inverse: G.invert(vp.transform) });
    toast(`OCR page ${i + 1}: ${r.words} words, ${r.low_confidence} below 60% confidence (flagged in results).`, r.low_confidence > 0);
    return r;
  } catch (e) { toast('OCR failed: ' + e.message, true); } finally { S.jobs.ocr--; renderStatus(); }
}

// ---------------------------------------------------------------- issues
async function loadIssues() { try { S.issues = (await api('/issues?project=' + encodeURIComponent(S.project?.rel || ''))).issues; } catch { S.issues = []; } if (S.right === 'issues') renderRight(); }
async function issueDialog(issue) {
  const t = S.tab; const sel = t ? [...t.sel].map((id) => t.markups.get(id)).filter(Boolean) : [];
  const i = issue || { version: 0, title: sel[0] ? `${sel[0].subject}${sel[0].text ? ': ' + sel[0].text.slice(0, 80) : ''}` : '', severity: 'Medium', status: 'Open', category: '', assignee: '', due: '', disposition: '', requirement: '', notes: '',
    rev: t?.rev.id, page: sel[0]?.page ?? (t ? V.currentPage() : null), region: sel[0] ? G.bbox(sel[0].geometry.points) : null,
    evidence: sel.map((m) => ({ markup: m.id, rev: t.rev.id, page: m.page, bbox: G.bbox(m.geometry.points), sha256: t.rev.sha256 })) };
  const opt = (list, v) => list.map((x) => `<option${x === v ? ' selected' : ''}>${esc(x)}</option>`).join('');
  const v = await dialog(issue ? 'Issue' : 'New issue', `${i.origin === 'biggy' ? '<p class="pr-warn">Proposed by Biggy — the disposition is yours.</p>' : ''}
    <label class="pr-field"><span>TITLE</span><input data-f="title" value="${esc(i.title)}"></label>
    <div class="pr-row"><label class="pr-field"><span>SEVERITY</span><select data-f="severity">${opt(['Low', 'Medium', 'High', 'Critical'], i.severity)}</select></label><label class="pr-field"><span>STATUS</span><select data-f="status">${opt(['Open', 'In Progress', 'Resolved', 'Closed', 'Void'], i.status)}</select></label>
      <label class="pr-field"><span>DISPOSITION</span><select data-f="disposition">${opt(['', 'accepted change', 'discrepancy', 'non-issue', 'needs review'], i.disposition)}</select></label></div>
    <div class="pr-row"><label class="pr-field" style="flex:1"><span>CATEGORY</span><input data-f="category" value="${esc(i.category)}" placeholder="e.g. Wiring, Scheduling, Title block"></label><label class="pr-field"><span>ASSIGNEE</span><input data-f="assignee" value="${esc(i.assignee)}"></label><label class="pr-field"><span>DUE</span><input type="date" data-f="due" value="${esc(i.due)}"></label></div>
    <label class="pr-field"><span>REQUIREMENT / REFERENCE</span><textarea data-f="requirement" rows="2">${esc(i.requirement)}</textarea></label>
    <label class="pr-field"><span>NOTES</span><textarea data-f="notes" rows="3">${esc(i.notes)}</textarea></label>
    <p class="pr-note">Evidence: ${(i.evidence || []).length} item(s) ${(i.evidence || []).map((e) => `p${(e.page ?? 0) + 1}${e.text ? ' “' + esc(e.text) + '”' : ''}`).join(', ')}</p>`,
  [{ label: 'Cancel', value: null }, { label: 'Save issue', primary: true, run: async (b) => (await api('/issues/save', { ...i, id: i.id, version: i.version, title: fieldVal(b, 'title'), severity: fieldVal(b, 'severity'), status: fieldVal(b, 'status'), disposition: fieldVal(b, 'disposition'), category: fieldVal(b, 'category'), assignee: fieldVal(b, 'assignee'), due: fieldVal(b, 'due'), requirement: fieldVal(b, 'requirement'), notes: fieldVal(b, 'notes'), project: S.project?.rel || t?.rev.project_rel || '' })).issue }], { wide: true });
  if (!v) return;
  if (!issue && sel.length) { const before = snapshot(); for (const m of sel) m.issue_id = v.id; commit(before, 'link issue'); }
  await loadIssues(); setRight('issues'); toast('Issue saved.');
}

// ---------------------------------------------------------------- compare
async function runCompare(cfg) {
  const t = S.tab; if (!t) return;
  const base = cfg.baseTab;
  toast('Comparing…');
  try {
    const bp = base.pages[cfg.basePage].proxy, cp = t.pages[cfg.page].proxy;
    let transform = null;
    if (cfg.reg === 'auto') transform = { kind: 'auto' };
    if (cfg.reg === 'manual') {
      const pairs = (S.fid?.pairs || []).filter((p) => p[0] && p[1]);
      if (pairs.length < 2) throw new Error('Pick at least two fiducial pairs (three to verify) in Side by Side.');
      const sim = CMP.similarityFrom(pairs); transform = { kind: 'similarity', matrix: sim.matrix, residual: sim.residual, sim };
    }
    const r = await CMP.compare(bp, cp, { transform, dpi: cfg.dpi || 110 });
    S.cmp = { page: cfg.page, regions: r.regions, overlay: r.overlay, show: true, opacity: 0.85, registration: r.registration, params: r.params, base: { rev: base.rev, page: cfg.basePage }, baseCanvas: r.baseCanvas, candCanvas: r.candCanvas, totals: r.totals, transform };
    V.goto(cfg.page); V.redrawAll(); renderRight();
    toast(`${r.regions.length} difference region(s). ${r.registration.registered ? 'Registered.' : 'UNREGISTERED — treat results as unverified.'}`, !r.registration.registered);
  } catch (e) { toast('Compare failed: ' + e.message, true); }
}
async function saveComparison() {
  const c = S.cmp, t = S.tab; if (!c) return;
  const r = await api('/comparisons', { id: c.id, version: c.version || 0, base_rev: c.base.rev.id, new_rev: t.rev.id, pairing: { base_page: c.base.page, new_page: c.page },
    transform: c.transform ? { kind: c.transform.kind, matrix: c.transform.matrix || null } : null, params: c.params, residual: c.registration.residualPt ?? (c.registration.overlap != null ? 1 - c.registration.overlap : null),
    registered: c.registration.registered, regions: c.regions.map(({ kind, source, classification, text, pixels, bbox_pdf, disposition }) => ({ kind, source, classification, text, pixels, bbox_pdf, disposition })), summary: { ...c.totals, registration: c.registration } });
  c.id = r.comparison.id; c.version = r.comparison.version; toast('Comparison saved with its settings and dispositions.');
}
function cloudRegions() {
  const c = S.cmp, t = S.tab; if (!c) return;
  const before = snapshot(); let n = 0;
  for (const [k, r] of c.regions.entries()) { if (r.disposition === 'non-issue') continue; const [x0, y0, x1, y1] = r.bbox_pdf; const m = { id: G.uuid(), version: 0, page: c.page, type: 'cloud', geometry: { points: [[x0 - 4, y0 - 4], [x1 + 4, y0 - 4], [x1 + 4, y1 + 4], [x0 - 4, y1 + 4]] }, style: { color: '#e08a00', width: 1.5 }, text: `Revision change ${k + 1}: ${r.classification}${r.disposition ? ' — ' + r.disposition : ''}`, subject: 'Revision change', label: `vs ${c.base.rev.label}`, layer: 'Compare', status: 'None', review_state: 'draft', origin: 'owner', author: 'Rick', created: new Date().toISOString() }; t.markups.set(m.id, m); n++; }
  commit(before, 'cloud changes'); toast(`${n} cloud(s) added as draft markups.`);
}
async function sideBySide(cfg) {
  const t = S.tab; if (!t) return;
  R.scroll.querySelector('.pr-split')?.remove();
  const box = document.createElement('div'); box.className = 'pr-split';
  box.innerHTML = `<div data-s="a"><div class="cap">BASELINE · ${esc(cfg.baseTab.rev.display_name)} · ${esc(cfg.baseTab.rev.label)} · p${cfg.basePage + 1} <button class="pr-btn" data-x>CLOSE SIDE BY SIDE</button></div></div><div data-s="b"><div class="cap">CURRENT · ${esc(t.rev.display_name)} · ${esc(t.rev.label)} · p${cfg.page + 1} <span data-fidnote></span></div></div>`;
  R.scroll.append(box); R.scroll.scrollTop = 0;
  const scale = t.scale;
  const draw = async (pg, host, side) => {
    const vp = pg.getViewport({ scale, rotation: 0 }); const wrap = document.createElement('div'); wrap.className = 'pr-page'; wrap.style.width = vp.width + 'px'; wrap.style.height = vp.height + 'px'; wrap.style.margin = '12px';
    const c = document.createElement('canvas'); c.width = vp.width; c.height = vp.height; wrap.append(c); host.append(wrap);
    await pg.render({ canvasContext: c.getContext('2d'), viewport: vp, annotationMode: 0 }).promise;
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('class', 'pr-ov'); svg.setAttribute('width', vp.width); svg.setAttribute('height', vp.height); wrap.append(svg);
    wrap.addEventListener('click', (e) => {
      if (!S.fid?.on) return;
      const r = wrap.getBoundingClientRect(); const p = vp.convertToPdfPoint(e.clientX - r.left, e.clientY - r.top);
      const pairs = S.fid.pairs; let last = pairs[pairs.length - 1];
      if (side === 'a') { if (!last || last[0]) { pairs.push([p, null]); } else last[0] = p; } else { if (!last || last[1]) pairs.push([null, p]); else last[1] = p; }
      paintFid(); renderRight();
    });
    return { vp, svg };
  };
  const A = await draw(cfg.baseTab.pages[cfg.basePage].proxy, box.querySelector('[data-s=a]'), 'a');
  const B = await draw(t.pages[cfg.page].proxy, box.querySelector('[data-s=b]'), 'b');
  const paintFid = () => {
    for (const [side, X] of [[0, A], [1, B]]) X.svg.innerHTML = (S.fid?.pairs || []).map((pr, k) => pr[side] ? (() => { const q = X.vp.convertToViewportPoint(...pr[side]); return `<circle cx="${q[0]}" cy="${q[1]}" r="6" fill="none" stroke="#e08a00" stroke-width="2"/><text class="lbl" x="${q[0] + 8}" y="${q[1] - 8}" fill="#e08a00">${k + 1}</text>`; })() : '').join('');
    box.querySelector('[data-fidnote]').textContent = S.fid?.on ? `· picking fiducials: click a point on the baseline, then the same point here (${S.fid.pairs.length} pair(s))` : '';
  };
  S.fidPaint = paintFid; paintFid();
  const [pa, pb] = [box.querySelector('[data-s=a]'), box.querySelector('[data-s=b]')];
  let lock = false; const sync = (from, to) => () => { if (lock) return; lock = true; to.scrollTop = from.scrollTop; to.scrollLeft = from.scrollLeft; requestAnimationFrame(() => { lock = false; }); };
  pa.addEventListener('scroll', sync(pa, pb)); pb.addEventListener('scroll', sync(pb, pa));
  box.querySelector('[data-x]').onclick = () => { box.remove(); if (S.fid) S.fid.on = false; renderRight(); };
}
function fiducialPicked() { /* fiducials are picked in the side-by-side view */ }

// ---------------------------------------------------------------- Biggy (bounded)
async function refreshStatus() {
  try { S.status = await api('/status'); } catch (e) { S.status = { error: e.message }; }
  if (R.biggy) {
    // Two separate facts: is the Purple Rain service loaded, and does Biggy's local model answer.
    const st = S.status || {};
    const [txt, ok, tip] = st.error ? ['SERVICE · NOT LOADED', false, st.error]
      : st.model === false ? ['BIGGY · OFFLINE', false, `Biggy's local model did not answer (${st.model_url || 'local model'}). Viewer, markups and measurements still work.`]
      : ['BIGGY · LOCAL', true, `Biggy local model answering · store ${st.home} · audit chain ${st.audit?.ok ? 'intact' : 'BROKEN'} · OCR ${st.ocr ? 'available' : 'missing'}`];
    R.biggy.textContent = txt; R.biggy.className = 'pr-chip ' + (ok ? 'is-ok' : 'is-warn'); R.biggy.title = tip;
  }
}
async function loadToolSets() { try { S.toolSets = (await api('/tool-sets')).tools; } catch { S.toolSets = []; } if (S.right === 'chest') renderRight(); }

// ---------------------------------------------------------------- menus
function menuDefs() {
  const t = S.tab, has = !!t, sel = t?.sel.size || 0;
  const need = (c, why) => (c ? true : why);
  const doc = need(has, 'Open a document first');
  const toolItem = (id) => ({ label: TOOL[id].label, key: keyOf('tool:' + id), on: S.tool === id, act: () => setTool(id), en: id === 'select' || id === 'pan' || id === 'zoom' ? true : doc });
  return {
    File: [
      { label: 'Open from Project…', key: keyOf('open'), act: () => { setLeft('files'); }, en: true },
      { label: 'Open from Disk…', key: keyOf('opendisk'), act: () => openFromDisk(), en: true },
      { label: 'Import New Revision (disk copy)…', act: () => openFromDisk(t?.rev), en: need(has && t.rev.source === 'local', 'Only for documents opened from disk; project files get new revisions when the project file changes') },
      '-',
      { label: 'Save', key: keyOf('save'), act: () => save(), en: need(dirty(t), 'No unsaved changes') },
      { label: 'Save All', key: keyOf('saveall'), act: async () => { for (const x of S.tabs) if (dirty(x)) await save(x); }, en: need(S.tabs.some(dirty), 'No unsaved changes') },
      { label: 'Revert to Saved', act: () => revertTab(t), en: need(dirty(t), 'No unsaved changes') },
      '-',
      { label: 'Export Review Package (PDF + CSV + JSON + manifest)…', key: keyOf('export'), act: exportPackage, en: doc },
      { label: 'Export Markups Summary (CSV)', act: exportCSV, en: doc },
      { label: 'Export Markups (XFDF)', act: exportXFDF, en: doc },
      { label: 'Import Markups (XFDF)…', act: importXFDF, en: doc },
      '-',
      { label: 'Close Document', key: keyOf('closetab'), act: () => closeTab(t), en: doc },
      { label: 'Close Purple Rain', act: () => close(), en: true },
    ],
    Edit: [
      { label: 'Undo' + (t?.undo.length ? ' ' + t.undo[t.undo.length - 1].label : ''), key: keyOf('undo'), act: undo, en: need(t?.undo.length, 'Nothing to undo') },
      { label: 'Redo', key: keyOf('redo'), act: redo, en: need(t?.redo.length, 'Nothing to redo') },
      '-',
      { label: 'Cut', key: keyOf('cut'), act: () => copySel(true), en: need(sel, 'Select a markup') },
      { label: 'Copy', key: keyOf('copy'), act: () => copySel(false), en: need(sel, 'Select a markup') },
      { label: 'Paste', key: keyOf('paste'), act: () => paste(false), en: need(has && S.clip?.length, 'Clipboard is empty') },
      { label: 'Duplicate', key: keyOf('dup'), act: () => paste(true), en: need(sel, 'Select a markup') },
      { label: 'Delete', key: 'Del', act: deleteSelected, en: need(sel, 'Select a markup') },
      '-',
      { label: 'Select All Markups', key: keyOf('selall'), act: () => { t.sel = new Set([...t.markups.values()].filter(listMatch).map((m) => m.id)); V.redrawAll(); render(); }, en: doc },
      { label: 'Deselect', act: () => { t.sel.clear(); V.redrawAll(); render(); }, en: need(sel, 'Nothing selected') },
      { label: 'Find…', key: keyOf('find'), act: () => { setLeft('search'); setTimeout(() => R.lbody.querySelector('[data-r2=q]')?.focus(), 30); }, en: doc },
      '-',
      { label: 'Keyboard Shortcuts…', act: shortcutsDialog, en: true },
    ],
    View: [
      { label: 'Zoom In', key: keyOf('zoomin'), act: () => V.zoomAt(1.25), en: doc }, { label: 'Zoom Out', key: keyOf('zoomout'), act: () => V.zoomAt(0.8), en: doc },
      { label: 'Actual Size', key: keyOf('actual'), act: () => V.setScale(1), en: doc }, { label: 'Fit Page', key: keyOf('fitpage'), act: () => V.fit('page'), en: doc }, { label: 'Fit Width', key: keyOf('fitwidth'), act: () => V.fit('width'), en: doc },
      '-',
      { label: 'Rotate View Clockwise', key: keyOf('rotcw'), act: () => V.rotate(90), en: doc }, { label: 'Rotate View Counterclockwise', key: keyOf('rotccw'), act: () => V.rotate(-90), en: doc },
      '-',
      { label: 'Show Markups', on: !S.hideMarkups, act: () => { S.hideMarkups = !S.hideMarkups; V.redrawAll(); }, en: doc },
      { label: 'Show Scale Regions', on: S.showRegions, act: () => { S.showRegions = !S.showRegions; V.redrawAll(); }, en: doc },
      'Panels',
      { label: 'Files', key: keyOf('p:files'), on: S.left === 'files' && !prefs.noLeft, act: () => setLeft('files'), en: true },
      { label: 'Thumbnails', key: keyOf('p:thumbs'), on: S.left === 'thumbs' && !prefs.noLeft, act: () => setLeft('thumbs'), en: true },
      { label: 'Bookmarks', key: keyOf('p:bookmarks'), on: S.left === 'bookmarks' && !prefs.noLeft, act: () => setLeft('bookmarks'), en: true },
      { label: 'Search', key: keyOf('p:search'), on: S.left === 'search' && !prefs.noLeft, act: () => setLeft('search'), en: true },
      { label: 'Markups List', key: keyOf('p:list'), on: prefs.list, act: toggleList, en: true },
      { label: 'Properties', key: keyOf('p:props'), on: S.right === 'props' && !prefs.noRight, act: () => setRight('props'), en: true },
      { label: 'Measurements', key: keyOf('p:measure'), on: S.right === 'measure' && !prefs.noRight, act: () => setRight('measure'), en: true },
      { label: 'Tool Chest', key: keyOf('p:chest'), on: S.right === 'chest' && !prefs.noRight, act: () => setRight('chest'), en: true },
      { label: 'Issues', key: keyOf('p:issues'), on: S.right === 'issues' && !prefs.noRight, act: () => setRight('issues'), en: true },
      { label: 'Compare', key: keyOf('p:compare'), on: S.right === 'compare' && !prefs.noRight, act: () => setRight('compare'), en: true },
      { label: 'Biggy', key: keyOf('p:biggy'), on: S.right === 'biggy' && !prefs.noRight, act: () => setRight('biggy'), en: true },
    ],
    Document: [
      { label: 'First Page', key: 'Home', act: () => V.goto(0), en: doc }, { label: 'Previous Page', key: '←', act: () => V.goto(V.currentPage() - 1), en: doc },
      { label: 'Next Page', key: '→', act: () => V.goto(V.currentPage() + 1), en: doc }, { label: 'Last Page', key: 'End', act: () => V.goto(t.pages.length - 1), en: doc },
      { label: 'Go To Page…', key: keyOf('goto'), act: gotoDialog, en: doc },
      '-',
      { label: 'Document Properties…', act: docProps, en: doc },
      { label: 'Revision Details…', act: revDialog, en: doc },
      { label: 'Links and Actions…', act: showLinks, en: doc },
      { label: 'Bring In PDF Annotations as Markups', act: importPdfAnnotations, en: doc },
      '-',
      { label: 'Compare Documents…', act: () => setRight('compare'), en: doc },
      { label: 'Overlay Pages…', act: () => { setRight('compare'); S.cmpMode = 'overlay'; renderRight(); }, en: doc },
      '-',
      { label: 'Index Text for Search', act: () => indexInBackground(t), en: doc },
      { label: 'OCR Current Page', act: () => ocrPage(), en: doc },
    ],
    Markup: [
      ...['textbox', 'callout', 'typewriter', 'note', 'pen', 'highlight', 'line', 'arrow', 'polyline', 'polygon', 'rectangle', 'ellipse', 'cloud', 'cloudplus', 'dimension', 'stamp'].map(toolItem),
      '-',
      ...STATUSES.map((s) => ({ label: 'Set Status: ' + s, act: () => setStatus(s), en: need(sel, 'Select a markup') })),
      '-',
      { label: 'Confirm Biggy Proposal', act: () => confirmProposals([...t.sel]), en: need(sel && [...t.sel].some((id) => t.markups.get(id)?.review_state === 'proposed'), 'Select a Biggy proposal') },
      { label: 'Create Issue from Markup…', act: () => issueDialog(), en: need(sel, 'Select a markup') },
      { label: 'Keep Tool Selected', on: !!prefs.sticky, act: () => { prefs.sticky = !prefs.sticky; savePrefs(); }, en: true },
    ],
    Measure: [
      { label: 'Calibrate…', key: keyOf('tool:calibrate'), act: () => setTool('calibrate'), en: doc },
      { label: 'Scale…', act: scaleDialog, en: doc },
      '-',
      ...['length', 'polylength', 'area', 'perimeter', 'angle', 'count', 'diameter', 'radius'].map(toolItem),
      'Display units',
      ...['auto', 'mm', 'cm', 'm', 'in', 'ft'].map((u) => ({ label: u === 'auto' ? 'Calibration unit' : u, on: prefs.unit === u, act: () => { prefs.unit = u; savePrefs(); if (t) { const before = snapshot(); for (const m of t.markups.values()) remeasure(m); commit(before, 'units'); } }, en: true })),
      '-',
      { label: 'Measurement Totals', act: () => setRight('measure'), en: true },
    ],
    Tools: [
      ...['select', 'pan', 'text', 'zoom', 'snapshot'].map(toolItem),
      '-',
      { label: 'Tool Chest', key: keyOf('p:chest'), act: () => setRight('chest'), en: true },
      { label: 'Rule Checks (deterministic)…', act: () => { setRight('biggy'); }, en: doc },
      { label: 'Ask Biggy…', act: () => { setRight('biggy'); setTimeout(() => R.rbody.querySelector('[data-b=q]')?.focus(), 30); }, en: doc },
      '-',
      { label: 'Stamp: ' + (prefs.stamp || STAMPS[0]) + '…', act: stampDialog, en: true },
    ],
    Window: [
      ...S.tabs.map((x) => ({ label: `${x.rev.display_name} · ${x.rev.label}${dirty(x) ? ' *' : ''}`, on: x === t, act: () => activate(x), en: true })),
      ...(S.tabs.length ? ['-'] : []),
      { label: 'Next Tab', key: keyOf('nexttab'), act: () => cycleTab(1), en: need(S.tabs.length > 1, 'Only one document open') },
      { label: 'Close All Documents', act: async () => { for (const x of [...S.tabs]) if (!(await closeTab(x))) break; }, en: need(S.tabs.length, 'No documents open') },
    ],
    Help: [
      { label: 'Keyboard Shortcuts…', act: shortcutsDialog, en: true },
      { label: 'Quick Guide', act: guideDialog, en: true },
      { label: 'Self-check (store, audit chain, OCR)…', act: selfCheck, en: true },
      { label: 'About Purple Rain', act: aboutDialog, en: true },
    ],
  };
}
let openMenuEl = null, openMenuName = null;
function closeMenu() { openMenuEl?.remove(); openMenuEl = null; S.root?.querySelectorAll('[data-menu]').forEach((b) => b.setAttribute('aria-expanded', 'false')); openMenuName = null; }
function showMenu(name, btn) {
  closeMenu();
  const items = menuDefs()[name];
  const m = document.createElement('div'); m.className = 'pr-menu'; m.setAttribute('role', 'menu'); m.dataset.menuName = name;
  m.innerHTML = items.map((it, k) => it === '-' ? '<hr>' : typeof it === 'string' ? `<div class="h">${esc(it.toUpperCase())}</div>`
    : `<button role="menuitem" data-k="${k}" class="${it.on ? 'is-on' : ''}"${it.en === true ? '' : ` disabled title="${esc(it.en)}"`}>${esc(it.label)}${it.key ? `<span class="k">${esc(it.key)}</span>` : ''}</button>`).join('');
  document.body.append(m);
  const r = btn.getBoundingClientRect(); m.style.left = r.left + 'px'; m.style.top = r.bottom + 'px';
  m.addEventListener('click', (e) => { const b = e.target.closest('button[data-k]'); if (!b || b.disabled) return; const it = items[+b.dataset.k]; closeMenu(); Promise.resolve(it.act()).catch((er) => toast(er.message, true)); });
  btn.setAttribute('aria-expanded', 'true'); openMenuEl = m; openMenuName = name;
  m.querySelector('button:not([disabled])')?.focus();
}
document.addEventListener('pointerdown', (e) => { if (openMenuEl && !openMenuEl.contains(e.target) && !e.target.closest?.('[data-menu]')) closeMenu(); }, true);

// ---------------------------------------------------------------- keyboard (familiar defaults, customizable)
const DEFAULT_KEYS = {
  open: 'Ctrl+O', opendisk: 'Ctrl+Shift+O', save: 'Ctrl+S', saveall: 'Ctrl+Shift+S', export: 'Ctrl+Shift+E', closetab: 'Ctrl+W', undo: 'Ctrl+Z', redo: 'Ctrl+Y', cut: 'Ctrl+X', copy: 'Ctrl+C', paste: 'Ctrl+V', dup: 'Ctrl+D',
  selall: 'Ctrl+A', find: 'Ctrl+F', zoomin: 'Ctrl+=', zoomout: 'Ctrl+-', actual: 'Ctrl+1', fitpage: 'Ctrl+0', fitwidth: 'Ctrl+2', rotcw: 'Ctrl+Shift+=', rotccw: 'Ctrl+Shift+-', goto: 'Ctrl+Shift+N', nexttab: 'Ctrl+Tab',
  'p:files': 'Alt+F', 'p:thumbs': 'Alt+T', 'p:bookmarks': 'Alt+B', 'p:search': 'Alt+S', 'p:list': 'Alt+L', 'p:props': 'Alt+P', 'p:measure': 'Alt+U', 'p:chest': 'Alt+X', 'p:issues': 'Alt+I', 'p:compare': 'Alt+C', 'p:biggy': 'Alt+G',
  ...Object.fromEntries(TOOLS.map(([id, , key]) => ['tool:' + id, key])),
};
const keyOf = (cmd) => prefs.keys[cmd] || DEFAULT_KEYS[cmd] || '';
function keyName(e) {
  let k = e.code.startsWith('Key') ? e.code.slice(3) : e.code.startsWith('Digit') ? e.code.slice(5) : { Equal: '=', Minus: '-', NumpadAdd: '=', NumpadSubtract: '-', Tab: 'Tab' }[e.code] || e.key;
  if (k.length === 1) k = k.toUpperCase();
  return [(e.ctrlKey || e.metaKey) && 'Ctrl', e.shiftKey && 'Shift', e.altKey && 'Alt', k].filter(Boolean).join('+');
}
function runCmd(cmd) {
  const t = S.tab;
  if (cmd.startsWith('tool:')) return setTool(cmd.slice(5));
  if (cmd.startsWith('p:')) { const p = cmd.slice(2); if (p === 'list') return toggleList(); return ['files', 'thumbs', 'bookmarks', 'search'].includes(p) ? setLeft(p, true) : setRight(p, true); }
  const map = { open: () => setLeft('files'), opendisk: () => openFromDisk(), save: () => save(), saveall: async () => { for (const x of S.tabs) if (dirty(x)) await save(x); }, export: exportPackage, closetab: () => t && closeTab(t),
    undo, redo, cut: () => copySel(true), copy: () => copySel(false), paste: () => paste(false), dup: () => paste(true), selall: () => { if (!t) return; t.sel = new Set([...t.markups.values()].filter(listMatch).map((m) => m.id)); V.redrawAll(); render(); },
    find: () => { setLeft('search'); setTimeout(() => R.lbody.querySelector('[data-r2=q]')?.focus(), 30); }, zoomin: () => V.zoomAt(1.25), zoomout: () => V.zoomAt(0.8), actual: () => V.setScale(1), fitpage: () => V.fit('page'), fitwidth: () => V.fit('width'),
    rotcw: () => V.rotate(90), rotccw: () => V.rotate(-90), goto: gotoDialog, nexttab: () => cycleTab(1) };
  return map[cmd]?.();
}
function onKey(e) {
  if (!S.open || document.querySelector('.pr-modal')) return;
  const tag = document.activeElement?.tagName; const typing = /INPUT|TEXTAREA|SELECT/.test(tag) || document.activeElement?.isContentEditable;
  const k = keyName(e);
  if (openMenuEl && e.key === 'Escape') { closeMenu(); e.preventDefault(); return; }
  if (typing && !['Ctrl+S', 'Escape'].includes(k)) return;
  if (V.keyFinish(e.key)) { e.preventDefault(); return; }
  const all = { ...DEFAULT_KEYS, ...prefs.keys };
  const cmd = Object.keys(all).find((c) => all[c] && all[c] === k);
  if (cmd) { e.preventDefault(); e.stopPropagation(); Promise.resolve(runCmd(cmd)).catch((er) => toast(er.message, true)); return; }
  const t = S.tab; if (!t) return;
  if (e.key === 'Delete' || (e.key === 'Backspace' && t.sel.size)) { e.preventDefault(); deleteSelected(); return; }
  if (e.key === 'Escape') { if (t.sel.size) { t.sel.clear(); V.redrawAll(); render(); } else if (S.tool !== 'select') setTool('select'); e.preventDefault(); return; }
  if (e.key.startsWith('Arrow') && !e.ctrlKey && !e.metaKey) {
    if (t.sel.size) { const d = e.shiftKey ? 10 : 1; nudge(e.key === 'ArrowLeft' ? -d : e.key === 'ArrowRight' ? d : 0, e.key === 'ArrowUp' ? d : e.key === 'ArrowDown' ? -d : 0); e.preventDefault(); }
    else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { V.goto(V.currentPage() + (e.key === 'ArrowRight' ? 1 : -1)); e.preventDefault(); }
    return;
  }
  if (e.key === 'Home') { V.goto(0); e.preventDefault(); } else if (e.key === 'End') { V.goto(t.pages.length - 1); e.preventDefault(); }
}
async function shortcutsDialog() {
  const names = { open: 'Open from project', opendisk: 'Open from disk', save: 'Save', saveall: 'Save all', export: 'Export review package', closetab: 'Close document', undo: 'Undo', redo: 'Redo', cut: 'Cut', copy: 'Copy', paste: 'Paste', dup: 'Duplicate', selall: 'Select all markups', find: 'Find',
    zoomin: 'Zoom in', zoomout: 'Zoom out', actual: 'Actual size', fitpage: 'Fit page', fitwidth: 'Fit width', rotcw: 'Rotate view clockwise', rotccw: 'Rotate view counterclockwise', goto: 'Go to page', nexttab: 'Next tab',
    'p:files': 'Files panel', 'p:thumbs': 'Thumbnails panel', 'p:bookmarks': 'Bookmarks panel', 'p:search': 'Search panel', 'p:list': 'Markups list', 'p:props': 'Properties panel', 'p:measure': 'Measurements panel', 'p:chest': 'Tool Chest', 'p:issues': 'Issues panel', 'p:compare': 'Compare panel', 'p:biggy': 'Biggy panel',
    ...Object.fromEntries(TOOLS.map(([id, label]) => ['tool:' + id, label + ' tool'])) };
  const v = await dialog('Keyboard Shortcuts', `<p class="pr-note">Click a shortcut box and press the new key combination. Fixed keys: Space-drag pans; Esc cancels or deselects; Enter finishes a multi-point markup; Backspace removes the last point; Del deletes; arrows nudge a selection (Shift ×10) or change page.</p>
    <table class="pr-table"><tr><th>COMMAND</th><th>SHORTCUT</th><th>DEFAULT</th></tr>${Object.keys(DEFAULT_KEYS).map((c) => `<tr><td>${esc(names[c] || c)}</td><td><input data-key="${esc(c)}" value="${esc(keyOf(c))}" readonly style="width:150px"></td><td class="pr-note">${esc(DEFAULT_KEYS[c])}</td></tr>`).join('')}</table>`,
  [{ label: 'Restore Defaults', run: (b) => { b.querySelectorAll('[data-key]').forEach((i) => { i.value = DEFAULT_KEYS[i.dataset.key]; }); return false; } }, { label: 'Cancel', value: null }, { label: 'Save', primary: true, run: (b) => { const o = {}; b.querySelectorAll('[data-key]').forEach((i) => { if (i.value !== DEFAULT_KEYS[i.dataset.key]) o[i.dataset.key] = i.value; }); const vals = Object.values({ ...DEFAULT_KEYS, ...o }).filter(Boolean); const dup = vals.find((x, k) => vals.indexOf(x) !== k); if (dup) throw new Error(`${dup} is assigned twice.`); return o; } }],
  { wide: true, onMount: (b) => b.querySelectorAll('[data-key]').forEach((i) => i.addEventListener('keydown', (e) => { if (['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) return; e.preventDefault(); e.stopPropagation(); i.value = e.key === 'Backspace' ? '' : keyName(e); })) });
  if (v) { prefs.keys = v; savePrefs(); toast('Shortcuts saved.'); }
}
async function gotoDialog() { const t = S.tab; if (!t) return; const v = await dialog('Go To Page', `<label class="pr-field"><span>PAGE (1–${t.pages.length})</span><input type="number" data-f="p" min="1" max="${t.pages.length}" value="${V.currentPage() + 1}"></label>`, [{ label: 'Cancel', value: null }, { label: 'Go', primary: true, run: (b) => +fieldVal(b, 'p') }]); if (v) V.goto(v - 1); }
async function stampDialog() { const v = await dialog('Stamp', `<p class="pr-note">Review stamps are annotations on a review copy, not an engineering approval or seal.</p><div class="pr-list">${STAMPS.map((s) => `<label class="pr-item"><input type="radio" name="st" value="${esc(s)}"${(prefs.stamp || STAMPS[0]) === s ? ' checked' : ''}> ${esc(s)}</label>`).join('')}</div><label class="pr-field"><span>CUSTOM TEXT</span><input data-f="c" placeholder="optional"></label>`, [{ label: 'Cancel', value: null }, { label: 'Use stamp', primary: true, run: (b) => fieldVal(b, 'c').trim() || b.querySelector('input[name=st]:checked').value }]); if (v) { prefs.stamp = v; savePrefs(); setTool('stamp'); } }
async function docProps() {
  const t = S.tab; const md = await t.pdf.getMetadata().catch(() => ({ info: {} }));
  await dialog('Document Properties', `<div class="pr-kv"><span>File</span><span>${esc(t.rev.display_name)}</span><span>Project</span><span>${esc(t.rev.project_rel || 'Local workspace')}</span><span>Source</span><span>${esc(t.rev.source === 'project' ? 'project folder (read only)' : 'Purple Rain store (read-only copy)')}</span>
    <span>Revision</span><span>${esc(t.rev.label)} (#${t.rev.seq})${t.notCurrent ? ' <b class="pr-warn">— the project file has changed since; open it again to record the new revision</b>' : ''}</span><span>Drawing no.</span><span>${esc(t.rev.drawing_no || '(not set)')}</span><span>SHA-256</span><span>${esc(t.rev.sha256)}</span><span>Bytes</span><span>${t.rev.bytes.toLocaleString()}</span><span>Pages</span><span>${t.pages.length}</span>
    <span>Imported</span><span>${esc(t.rev.imported_at)}</span><span>Producer</span><span>${esc(md.info?.Producer || '')}</span><span>Creator</span><span>${esc(md.info?.Creator || '')}</span><span>Title</span><span>${esc(md.info?.Title || '')}</span>
    <span>Page boxes</span><span>${t.pages.map((p) => `p${p.index + 1} [${p.view.map((v) => v.toFixed(1)).join(', ')}] rot ${p.rotate}`).join('<br>')}</span></div>`, [{ label: 'Close', value: null, primary: true }], { wide: true });
}
async function revDialog() {
  const t = S.tab;
  const v = await dialog('Revision Details', `<label class="pr-field"><span>REVISION LABEL</span><input data-f="l" value="${esc(t.rev.label)}"></label><label class="pr-field"><span>DRAWING NUMBER</span><input data-f="d" value="${esc(t.rev.drawing_no)}" placeholder="as shown in the title block"></label><p class="pr-note">Metadata only; the file is never changed.</p>`,
    [{ label: 'Cancel', value: null }, { label: 'Save', primary: true, run: async (b) => (await api('/revision/meta', { rev: t.rev.id, label: fieldVal(b, 'l'), drawing_no: fieldVal(b, 'd') })).revision }]);
  if (v) { t.rev = { ...t.rev, ...v }; render(); }
}
async function aboutDialog() {
  await dialog('About Purple Rain', `<p><b>Purple Rain</b> ${VERSION} — local engineering PDF review, markup, measurement and revision comparison for the Biggy GUI.</p>
    <div class="pr-kv"><span>PDF rendering</span><span>PDF.js 6.5.438 (Apache-2.0), bundled locally</span><span>PDF writing</span><span>pdf-lib 1.17.1 (MIT), bundled locally</span><span>OCR</span><span>Tesseract (Apache-2.0), local binary</span><span>Store</span><span>${esc(S.status?.home || '')}</span><span>Network</span><span>No CDN, no telemetry, no cloud. Biggy features use local inference; Claude/GPT only through the GUI's existing routes when chosen.</span></div>
    <p class="pr-note">Review copies are labelled “${esc(WATERMARK)}”. Nothing here approves, seals or releases a drawing.</p>`, [{ label: 'Close', value: null, primary: true }]);
}
async function guideDialog() {
  await dialog('Quick Guide', `<ol><li>Pick a project (Files panel) and open a drawing. Originals are read only; every file is identified by its SHA-256.</li><li>Mark up with the toolbar or the single-key shortcuts (T text box, Q callout, C cloud, R rectangle…). Save with Ctrl+S — unsaved changes show * on the tab.</li>
    <li>Measure: Calibrate (Shift+Alt+K) with a dimensioned length and add an independent check, then Length, Area, Perimeter, Count… Uncalibrated pages measure in PDF points only.</li><li>Markups List (Alt+L) filters, sorts and exports; Properties (Alt+P) edits status, colour and text.</li>
    <li>Compare (Alt+C): pick a baseline revision, register (auto or fiducials), review each region and set a disposition.</li><li>File > Export Review Package writes a watermarked review PDF, CSV, JSON and a manifest, then reopens and validates it.</li>
    <li>Biggy (Alt+G) runs deterministic checks and can propose markups or issues with evidence. You confirm or delete every proposal.</li></ol>`, [{ label: 'Close', value: null, primary: true }], { wide: true });
}
async function selfCheck() {
  await refreshStatus();
  const s = S.status || {};
  await dialog('Self-check', `<div class="pr-kv"><span>Store</span><span class="${s.error ? 'pr-bad' : 'pr-good'}">${esc(s.error || s.home)}</span><span>Audit chain</span><span class="${s.audit?.ok ? 'pr-good' : 'pr-bad'}">${s.audit?.ok ? `intact · ${s.audit.events} events` : 'BROKEN at ' + esc(s.audit?.broken_at)}</span>
    <span>OCR</span><span>${s.ocr ? 'tesseract available' : 'not available'}</span><span>Counts</span><span>${esc(JSON.stringify(s.counts || {}))}</span><span>PDF.js</span><span>${esc(S.lib?.version || '')}</span><span>Biggy tools</span><span>${esc((s.tools || []).join(', '))}</span></div>`, [{ label: 'Close', value: null, primary: true }]);
}
function cycleTab(d) { if (S.tabs.length < 2) return; const k = (S.tabs.indexOf(S.tab) + d + S.tabs.length) % S.tabs.length; activate(S.tabs[k]); }

// ---------------------------------------------------------------- layout state
function setTool(id) {
  if (!TOOL[id] && !['region', 'fiducial'].includes(id)) return;
  if (id !== 'select' && id !== 'pan' && id !== 'zoom' && !S.tab) { toast('Open a document first.', true); return; }
  if (id !== 'calibrate' && id !== 'region') { /* leaving calibration */ }
  S.chestStyle = S.chestStyle?.tool === id ? S.chestStyle : null;
  V.setTool(id); renderToolbar(); renderStatus(); if (S.right === 'props' && !S.tab?.sel.size) renderRight();
}
// toggle=true (panel strip click or its Alt shortcut) hides an already showing panel; menus and entry points always show it.
function setLeft(k, toggle) { if (toggle && S.left === k && !prefs.noLeft) prefs.noLeft = true; else { S.left = k; prefs.left = k; prefs.noLeft = false; } savePrefs(); renderLayout(); renderLeft(); }
function setRight(k, toggle) { if (toggle && S.right === k && !prefs.noRight) prefs.noRight = true; else { S.right = k; prefs.right = k; prefs.noRight = false; } savePrefs(); renderLayout(); renderRight(); }
function toggleList() { prefs.list = !prefs.list; savePrefs(); renderLayout(); renderList(); }

function onClick(e) {
  const m = e.target.closest('[data-menu]'); if (m) { if (openMenuName === m.dataset.menu) closeMenu(); else showMenu(m.dataset.menu, m); return; }
  const tl = e.target.closest('[data-tool]'); if (tl) { setTool(tl.dataset.tool); return; }
  const lft = e.target.closest('[data-left]'); if (lft) { setLeft(lft.dataset.left, true); return; }
  const rgt = e.target.closest('[data-right]'); if (rgt) { setRight(rgt.dataset.right, true); return; }
  const c = e.target.closest('[data-cmd]'); if (!c) return;
  const t = S.tab;
  const cmds = { close: () => close(), save: () => save(), undo, redo, zoomin: () => V.zoomAt(1.25), zoomout: () => V.zoomAt(0.8), fitpage: () => V.fit('page'), fitwidth: () => V.fit('width'), rotate: () => V.rotate(90),
    hideleft: () => { prefs.noLeft = true; savePrefs(); renderLayout(); }, hideright: () => { prefs.noRight = true; savePrefs(); renderLayout(); }, togglelist: toggleList, exportcsv: exportCSV,
    first: () => V.goto(0), prev: () => V.goto(V.currentPage() - 1), next: () => V.goto(V.currentPage() + 1), last: () => V.goto(t.pages.length - 1) };
  Promise.resolve(cmds[c.dataset.cmd]?.()).catch((er) => toast(er.message, true));
}

// ---------------------------------------------------------------- render
function render() { if (!S.root) return; renderLayout(); renderCrumb(); renderTabs(); renderToolbar(); renderLeft(); renderRight(); renderList(); renderStatus(); renderWelcome(); }
function renderLayout() {
  S.left = S.left || prefs.left; S.right = S.right || prefs.right;
  R.main.classList.toggle('no-left', !!prefs.noLeft); R.main.classList.toggle('no-right', !!prefs.noRight);
  R.left.hidden = !!prefs.noLeft; R.right.hidden = !!prefs.noRight; R.mlist.hidden = !prefs.list;
  R.lstrip.querySelectorAll('[data-left]').forEach((b) => b.classList.toggle('is-on', b.dataset.left === S.left && !prefs.noLeft));
  R.rstrip.querySelectorAll('[data-right]').forEach((b) => b.classList.toggle('is-on', b.dataset.right === S.right && !prefs.noRight));
}
function renderCrumb() {
  const t = S.tab;
  R.crumb.innerHTML = `<b>${esc(S.project?.title || 'No project')}</b>${t ? ` / ${esc(t.rev.display_name)} / ${esc(t.rev.label)}${t.rev.drawing_no ? ' · ' + esc(t.rev.drawing_no) : ''}` : ''}${S.origin?.label ? ` <span title="Close returns here">· from ${esc(S.origin.label)}</span>` : ''}`;
}
function renderTabs() {
  R.tabs.innerHTML = S.tabs.length ? S.tabs.map((t, k) => `<div class="pr-tab${t === S.tab ? ' is-on' : ''}" data-tab="${k}" title="${esc(t.rev.display_name)} · ${esc(t.rev.label)} · sha256 ${esc(t.rev.sha256.slice(0, 16))}"><span>${dirty(t) ? '* ' : ''}${esc(t.rev.display_name)} · ${esc(t.rev.label)}</span><button class="x" data-tabx="${k}" aria-label="Close ${esc(t.rev.display_name)}">×</button></div>`).join('') : '<span class="pr-empty">No documents open</span>';
  R.tabs.querySelectorAll('[data-tab]').forEach((el) => el.onclick = (e) => { if (e.target.closest('[data-tabx]')) return; activate(S.tabs[+el.dataset.tab]); });
  R.tabs.querySelectorAll('[data-tabx]').forEach((el) => el.onclick = () => closeTab(S.tabs[+el.dataset.tabx]));
}
function renderToolbar() {
  S.root.querySelectorAll('[data-tool]').forEach((b) => { b.classList.toggle('is-on', b.dataset.tool === S.tool); b.disabled = !S.tab && !['select', 'pan', 'zoom'].includes(b.dataset.tool); });
  const t = S.tab;
  const set = (c, en) => { const b = S.root.querySelector(`.pr-toolbar [data-cmd="${c}"]`); if (b) b.disabled = !en; };
  set('save', dirty(t)); set('undo', t?.undo.length); set('redo', t?.redo.length); ['zoomin', 'zoomout', 'fitpage', 'fitwidth', 'rotate'].forEach((c) => set(c, !!t));
  R.zoom.value = t ? Math.round(t.scale * 100) + '%' : ''; R.zoom.disabled = !t;
}
function renderWelcome() {
  R.scroll.querySelector('.pr-welcome')?.remove();
  if (S.tab) return;
  const w = document.createElement('div'); w.className = 'pr-welcome';
  if (S.project) {
    const docs = S.projectDocs || [];
    w.innerHTML = `<h2>${esc(S.project.title)}</h2><p>Choose a drawing to open. Purple Rain never picks one for you. ${docs.length} PDF(s) in this project.</p>
      <div class="pr-list">${docs.map((d) => `<button class="pr-item" data-open="${esc(d.name)}"><span class="grow">${esc(d.name)}</span><small>${d.revisions ? d.revisions + ' rev' : 'not opened yet'}</small></button>`).join('') || '<p class="pr-note">No PDFs in this project folder.</p>'}</div>
      <div class="pr-row"><button class="pr-btn" data-act="disk">OPEN FROM DISK…</button><button class="pr-btn" data-act="pick">OTHER PROJECT…</button></div>`;
  } else {
    w.innerHTML = `<h2>Purple Rain</h2><p>Local drawing review, markup, measurement and revision compare. Pick a project, or open a PDF from disk.</p>${S.projectError ? `<p class="pr-bad">${esc(S.projectError)}</p>` : ''}
      <div class="pr-list">${S.projects.map((p) => `<button class="pr-item" data-proj="${esc(p.rel)}"><span class="grow">${esc(p.title)}</span><small>${esc(p.rel)}</small></button>`).join('') || (S.status?.error ? '' : '<p class="pr-note">No set-up projects found.</p>')}</div>
      ${(S.localDocs || []).length ? `<div class="pr-h">OPENED FROM DISK</div><div class="pr-list">${S.localDocs.map((d) => `<button class="pr-item" data-rev="${esc(d.latest_rev)}"><span class="grow">${esc(d.name)}</span><small>${d.revisions} rev</small></button>`).join('')}</div>` : ''}
      <div class="pr-row"><button class="pr-btn is-primary" data-act="disk">OPEN FROM DISK…</button></div>`;
  }
  w.onclick = async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    try {
      if (b.dataset.open) await openProjectFile(b.dataset.open);
      else if (b.dataset.proj) { await selectProject(b.dataset.proj); render(); }
      else if (b.dataset.rev) await openRevision(b.dataset.rev);
      else if (b.dataset.act === 'disk') openFromDisk();
      else if (b.dataset.act === 'pick') { await selectProject(null); render(); }
    } catch (er) { toast(er.message, true); }
  };
  R.scroll.prepend(w);
}

function renderStatus(err) {
  const t = S.tab; if (!R.status) return;
  if (!t) { R.status.innerHTML = `<span>No document</span><span class="sp"></span><span>${esc(TOOL[S.tool]?.label || S.tool)}</span><span>${VERSION}</span>`; return; }
  const p = V.currentPage(); const cals = activeCals(t, p);
  const cal = cals.find((c) => !c.region) || cals[0];
  const calTxt = cal ? `${cal.region ? 'regions ' + cals.length + ' · ' : ''}1 pt = ${(cal.scale).toPrecision(4)} mm · ${cal.status}` : 'NOT CALIBRATED (PDF points only)';
  const d = V.drawingInfo();
  R.status.innerHTML = `<span class="nav"><button data-cmd="first" aria-label="First page"${p <= 0 ? ' disabled' : ''}>⏮</button><button data-cmd="prev" aria-label="Previous page"${p <= 0 ? ' disabled' : ''}>◀</button><input data-r2="pg" value="${p + 1}" aria-label="Page number"> / ${t.pages.length}<button data-cmd="next" aria-label="Next page"${p >= t.pages.length - 1 ? ' disabled' : ''}>▶</button><button data-cmd="last" aria-label="Last page"${p >= t.pages.length - 1 ? ' disabled' : ''}>⏭</button></span>
    <span>${Math.round(t.scale * 100)}%${t.rot ? ' · view ' + t.rot + '°' : ''}</span><span class="${cal ? (cal.status === 'confirmed' ? 'pr-good' : '') : 'pr-warn'}" title="Calibration for this page">${esc(calTxt)}</span>
    <span><b>${esc(TOOL[S.tool]?.label || S.tool)}</b>${d ? ` · ${d.points} pt(s)` : ''}${err ? ` · <span class="pr-bad">${esc(humanError(err) || err)}</span>` : ''}</span><span class="sp" title="${esc(HINT[S.tool] || '')}">${esc(HINT[S.tool] || '')}</span>
    <span>${S.jobs.render ? 'rendering ' + S.jobs.render : ''}${S.jobs.index ? ' · indexing' : ''}${S.jobs.ocr ? ' · OCR' : ''}</span>
    <span title="The original file is never written">ORIGINAL READ-ONLY · MARKUPS ${dirty(t) ? '<b class="pr-warn">DRAFT — UNSAVED</b>' : 'SAVED'}</span>${t.notCurrent ? '<span class="pr-warn" title="The project file changed since this revision was imported">NEWER FILE ON DISK</span>' : ''}<span class="pr-mono" title="${esc(t.rev.sha256)}">${esc(t.rev.sha256.slice(0, 10))}</span>`;
  const inp = R.status.querySelector('[data-r2=pg]'); if (inp) inp.onchange = () => V.goto(+inp.value - 1);
  renderTabsDirtyOnly(); renderToolbar();
}
function renderTabsDirtyOnly() { R.tabs.querySelectorAll('[data-tab]').forEach((el) => { const t = S.tabs[+el.dataset.tab]; const s = el.querySelector('span'); if (t && s) s.textContent = `${dirty(t) ? '* ' : ''}${t.rev.display_name} · ${t.rev.label}`; }); }

// ---- left panels
function renderLeft() {
  if (!R.lbody) return;
  const k = S.left || prefs.left;
  R.ltitle.textContent = { files: 'FILES', thumbs: 'THUMBNAILS', bookmarks: 'BOOKMARKS', search: 'SEARCH' }[k] || '';
  ({ files: leftFiles, thumbs: leftThumbs, bookmarks: leftBookmarks, search: leftSearch }[k] || leftFiles)();
}
function leftFiles() {
  const t = S.tab;
  const proj = S.project;
  const docs = S.projectDocs || [];
  R.lbody.innerHTML = `<label class="pr-field"><span>PROJECT</span><select data-r2="proj"><option value="">— Choose a project —</option>${S.projects.map((p) => `<option value="${esc(p.rel)}"${proj?.rel === p.rel ? ' selected' : ''}>${esc(p.title)}</option>`).join('')}</select></label>
    ${S.projectError ? `<p class="pr-bad">${esc(S.projectError)}</p>` : ''}
    ${proj ? `<div class="pr-h">PROJECT DRAWINGS (${docs.length})</div><div class="pr-list">${docs.map((d) => `<button class="pr-item${t && t.rev.rel_name === d.name && t.rev.project_rel === proj.rel ? ' is-on' : ''}" data-open="${esc(d.name)}" title="${esc(d.name)}"><span class="grow">${esc(d.name)}</span><small>${d.revisions ? d.revisions + ' rev' : ''}</small></button>`).join('') || '<p class="pr-note">No PDFs.</p>'}</div>` : ''}
    <div class="pr-row"><button class="pr-btn" data-act="disk">OPEN FROM DISK…</button><button class="pr-btn" data-act="refresh">REFRESH</button></div>
    ${(S.localDocs || []).filter((d) => (d.project || '') === (proj?.rel || '')).length ? `<div class="pr-h">OPENED FROM DISK</div><div class="pr-list">${S.localDocs.filter((d) => (d.project || '') === (proj?.rel || '')).map((d) => `<button class="pr-item" data-rev="${esc(d.latest_rev)}"><span class="grow">${esc(d.name)}</span><small>${d.revisions} rev</small></button>`).join('')}</div>` : ''}
    ${t ? `<div class="pr-h">REVISIONS OF ${esc(t.rev.display_name)}</div><div class="pr-list" data-r2="revs"><p class="pr-note">Loading…</p></div><div class="pr-row"><button class="pr-btn" data-act="revmeta">REVISION DETAILS…</button></div>` : ''}`;
  if (t) api('/revisions?doc=' + t.rev.doc_id).then((r) => { const el = R.lbody.querySelector('[data-r2=revs]'); if (el) el.innerHTML = r.revisions.slice().reverse().map((v) => `<button class="pr-item${v.id === t.rev.id ? ' is-on' : ''}" data-rev="${esc(v.id)}" title="sha256 ${esc(v.sha256)}"><span class="grow">${esc(v.label)}${v.drawing_no ? ' · ' + esc(v.drawing_no) : ''}</span><small>${esc(v.imported_at.slice(0, 16).replace('T', ' '))}</small></button>`).join(''); }).catch(() => {});
  R.lbody.querySelector('[data-r2=proj]').onchange = async (e) => { await selectProject(e.target.value || null); render(); };
  R.lbody.onclick = async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    try {
      if (b.dataset.open) await openProjectFile(b.dataset.open);
      else if (b.dataset.rev) await openRevision(b.dataset.rev);
      else if (b.dataset.act === 'disk') openFromDisk();
      else if (b.dataset.act === 'refresh') { await selectProject(S.project?.rel || null); render(); }
      else if (b.dataset.act === 'revmeta') revDialog();
    } catch (er) { toast(er.message, true); }
  };
}
function leftThumbs() {
  const t = S.tab; if (!t) { R.lbody.innerHTML = '<p class="pr-note">No document.</p>'; return; }
  const cur = V.currentPage();
  R.lbody.innerHTML = `<div class="pr-thumbs">${t.pages.map((p) => `<button class="pr-thumb${p.index === cur ? ' is-on' : ''}" data-pg="${p.index}" aria-label="Page ${p.index + 1}"><canvas width="1" height="1"></canvas><span>${p.index + 1}</span></button>`).join('')}</div>`;
  const io = new IntersectionObserver(async (ents) => { for (const e of ents) if (e.isIntersecting) { io.unobserve(e.target); const i = +e.target.dataset.pg; const pg = t.pages[i].proxy; const v1 = pg.getViewport({ scale: 1, rotation: ((t.pages[i].rotate || 0) + t.rot) % 360 }); const vp = pg.getViewport({ scale: 150 / v1.width, rotation: ((t.pages[i].rotate || 0) + t.rot) % 360 }); const c = e.target.querySelector('canvas'); c.width = vp.width; c.height = vp.height; try { await pg.render({ canvasContext: c.getContext('2d'), viewport: vp, annotationMode: 0 }).promise; } catch { /* skipped */ } } }, { root: R.lbody, rootMargin: '300px' });
  R.lbody.querySelectorAll('.pr-thumb').forEach((b) => { io.observe(b); b.onclick = () => V.goto(+b.dataset.pg); });
}
async function leftBookmarks() {
  const t = S.tab; if (!t) { R.lbody.innerHTML = '<p class="pr-note">No document.</p>'; return; }
  const out = await t.pdf.getOutline().catch(() => null);
  if (!out?.length) { R.lbody.innerHTML = '<p class="pr-note">This document has no bookmarks. Pages:</p>' + `<div class="pr-list">${t.pages.map((p) => `<button class="pr-item" data-pg="${p.index}">Page ${p.index + 1}${p.label ? ' · ' + esc(p.label) : ''}</button>`).join('')}</div>`; }
  else { const walk = (items, d) => items.map((it, k) => `<button class="pr-item" data-bm="${d}.${k}" style="padding-left:${8 + d * 12}px">${esc(it.title)}</button>${it.items?.length ? walk(it.items, d + 1) : ''}`).join(''); R.lbody.innerHTML = `<div class="pr-list">${walk(out, 0)}</div>`;
    const flat = []; const f = (items) => items.forEach((it) => { flat.push(it); if (it.items) f(it.items); }); f(out);
    R.lbody.querySelectorAll('[data-bm]').forEach((b, k) => b.onclick = async () => { try { const it = flat[k]; let dest = it.dest; if (typeof dest === 'string') dest = await t.pdf.getDestination(dest); if (!dest) return toast(it.url ? `External link (not followed): ${it.url}` : 'Bookmark has no page destination.'); const idx = await t.pdf.getPageIndex(dest[0]); V.goto(idx); } catch (e) { toast(e.message, true); } }); }
  R.lbody.querySelectorAll('[data-pg]').forEach((b) => b.onclick = () => V.goto(+b.dataset.pg));
}
function leftSearch() {
  const t = S.tab;
  const st = S.search || (S.search = { q: '', case: false, word: false, scope: 'doc', hits: [], k: -1 });
  R.lbody.innerHTML = `<div class="pr-row"><input data-r2="q" type="search" value="${esc(st.q)}" placeholder="Find text, tag, wire number…" style="flex:1" aria-label="Search text"><button class="pr-btn is-primary" data-act="go">FIND</button></div>
    <div class="pr-row"><label><input type="checkbox" data-r2="case"${st.case ? ' checked' : ''}> Match case</label><label><input type="checkbox" data-r2="word"${st.word ? ' checked' : ''}> Whole word</label></div>
    <div class="pr-row"><label><input type="radio" name="scope" value="doc"${st.scope === 'doc' ? ' checked' : ''}> This document</label><label><input type="radio" name="scope" value="project"${st.scope === 'project' ? ' checked' : ''}${S.project ? '' : ' disabled'}> Indexed project documents (text + OCR)</label></div>
    ${t ? `<div class="pr-row"><span class="pr-note">Indexed ${t.indexed.size}/${t.pages.length} page(s)${S.jobs.index ? ' (indexing…)' : ''}</span><button class="pr-btn" data-act="ocr">OCR THIS PAGE</button></div>` : ''}
    <div class="pr-row"><button class="pr-btn" data-act="prev"${st.hits.length ? '' : ' disabled'}>◀ PREV</button><button class="pr-btn" data-act="next"${st.hits.length ? '' : ' disabled'}>NEXT ▶</button><span class="pr-note">${st.hits.length} result(s)</span></div>
    <div class="pr-list">${st.hits.slice(0, 400).map((h, k) => `<button class="pr-item${k === st.k ? ' is-on' : ''}" data-hit="${k}"><span class="grow">${esc(h.text)}</span><small>${h.doc ? esc(h.doc) + ' · ' : ''}p${h.page + 1}${h.source === 'ocr' ? ` · OCR ${Math.round(h.confidence * 100)}%${h.confidence < 0.6 ? ' ⚠' : ''}` : ''}</small></button>`).join('')}</div>`;
  const q = R.lbody.querySelector('[data-r2=q]');
  const go = async () => {
    st.q = q.value.trim(); st.case = R.lbody.querySelector('[data-r2=case]').checked; st.word = R.lbody.querySelector('[data-r2=word]').checked; st.scope = R.lbody.querySelector('input[name=scope]:checked').value;
    if (!st.q) return;
    try {
      if (st.scope === 'project') { const r = await api(`/search?project=${encodeURIComponent(S.project.rel)}&q=${encodeURIComponent(st.q)}`); st.hits = r.hits.map((h) => ({ page: h.page, bbox: h.bbox, text: h.raw_text, source: h.source, confidence: h.confidence, rev: h.rev_id, doc: h.display_name })); }
      else st.hits = await findInDoc(st.q, st);
      st.k = st.hits.length ? 0 : -1; renderLeft(); if (st.hits.length) showHit(0); else toast('No matches.');
    } catch (e) { toast(e.message, true); }
  };
  q.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); go(); } });
  R.lbody.onclick = async (e) => { const b = e.target.closest('button'); if (!b) return; if (b.dataset.act === 'go') go(); if (b.dataset.act === 'ocr') { await ocrPage(); } if (b.dataset.act === 'next') showHit(st.k + 1); if (b.dataset.act === 'prev') showHit(st.k - 1); if (b.dataset.hit) showHit(+b.dataset.hit); };
}
async function showHit(k) {
  const st = S.search; if (!st.hits.length) return;
  st.k = (k + st.hits.length) % st.hits.length; const h = st.hits[st.k];
  if (h.rev && h.rev !== S.tab?.rev.id) await openRevision(h.rev);
  S.find = { page: h.page, bbox: h.bbox }; V.redrawAll(); V.goto(h.page, [(h.bbox[0] + h.bbox[2]) / 2, (h.bbox[1] + h.bbox[3]) / 2]);
  R.lbody.querySelectorAll('[data-hit]').forEach((b) => b.classList.toggle('is-on', +b.dataset.hit === st.k));
}

// ---- right panels
function renderRight() {
  if (!R.rbody) return;
  const k = S.right || prefs.right;
  R.rtitle.textContent = { props: 'PROPERTIES', measure: 'MEASUREMENTS', chest: 'TOOL CHEST', issues: 'ISSUES', compare: 'COMPARE', biggy: 'BIGGY' }[k] || '';
  ({ props: rightProps, measure: rightMeasure, chest: rightChest, issues: rightIssues, compare: rightCompare, biggy: rightBiggy }[k] || rightProps)();
}
function renderProps() { if ((S.right || prefs.right) === 'props') rightProps(); }
function rightProps() {
  const t = S.tab;
  const sel = t ? [...t.sel].map((id) => t.markups.get(id)).filter(Boolean) : [];
  const styleForm = (st, prefix) => `<div class="pr-row"><label class="pr-field"><span>COLOUR</span><input type="color" data-${prefix}="color" value="${esc(st.color || '#d0021b')}"></label><label class="pr-field"><span>FILL</span><select data-${prefix}="fill"><option value="">None</option>${['#ffffff', '#ffe000', '#ffd0d0', '#d0ffd8', '#d6e6ff', '#e6d8ff'].map((c) => `<option value="${c}"${st.fill === c ? ' selected' : ''}>${c}</option>`).join('')}</select></label>
    <label class="pr-field"><span>LINE</span><input type="number" step="0.25" min="0" max="20" data-${prefix}="width" value="${st.width ?? 1.5}" style="width:60px"></label><label class="pr-field"><span>OPACITY</span><input type="number" step="0.1" min="0.1" max="1" data-${prefix}="opacity" value="${st.opacity ?? 1}" style="width:60px"></label>
    <label class="pr-field"><span>FONT</span><input type="number" min="6" max="72" data-${prefix}="fontSize" value="${st.fontSize ?? 10}" style="width:56px"></label><label class="pr-row"><input type="checkbox" data-${prefix}="dash"${st.dash ? ' checked' : ''}> dashed</label></div>`;
  if (!sel.length) {
    const tool = S.tool; const st = S.styleFor(tool);
    R.rbody.innerHTML = `<p class="pr-note">${t ? 'No markup selected.' : 'No document open.'} Default properties for the <b>${esc(TOOL[tool]?.label || tool)}</b> tool:</p>${TOOL[tool] && TOOL[tool].group !== 'nav' ? styleForm(st, 'ts') + '<div class="pr-row"><button class="pr-btn" data-act="tochest">ADD TOOL TO TOOL CHEST…</button></div>' : '<p class="pr-note">Choose a markup or measurement tool to set its defaults.</p>'}
      <p class="pr-note">${esc(HINT[tool] || '')}</p>`;
    R.rbody.querySelectorAll('[data-ts]').forEach((i) => i.onchange = () => { prefs.styles[tool] = { ...(prefs.styles[tool] || {}), [i.dataset.ts]: i.type === 'checkbox' ? i.checked : i.type === 'number' ? +i.value : i.value }; savePrefs(); });
    R.rbody.querySelector('[data-act=tochest]')?.addEventListener('click', addToChest);
    return;
  }
  const m = sel[0]; const multi = sel.length > 1;
  const ms = m.measure || {}; const sv = ms.server;
  R.rbody.innerHTML = `${multi ? `<p class="pr-note">${sel.length} markups selected — changes apply to all.</p>` : ''}
    ${m.review_state === 'proposed' ? `<div class="pr-row"><span class="pr-warn">Proposed by Biggy</span><button class="pr-btn is-primary" data-act="confirm">CONFIRM</button><button class="pr-btn is-danger" data-act="del">DELETE</button></div>` : ''}
    <div class="pr-kv"><span>Type</span><span>${esc(TOOL[m.type]?.label || m.type)}</span><span>Page</span><span>${m.page + 1}</span><span>Author</span><span>${esc(m.author || 'Rick')}${m.origin === 'biggy' ? ' (Biggy)' : ''}</span><span>Review</span><span>${esc(m.review_state)}</span>
      <span>Created</span><span>${esc((m.created || '').slice(0, 19).replace('T', ' '))}</span><span>ID</span><span class="pr-mono">${esc(m.id)}</span><span>Stored version</span><span>${t.base.get(m.id)?.version ?? 'not saved'}</span></div>
    ${MEASURE_TOOLS.has(m.type) && !multi ? `<div class="pr-h">MEASUREMENT</div><div class="pr-kv"><span>Value</span><span><b>${esc(measureLabel(m) || ms.error || '—')}</b></span><span>Calibration</span><span>${esc(ms.calibration_status || 'uncalibrated')}${ms.calibrated === false ? ' — PDF points only' : ''}</span><span>Raw geometry</span><span>${ms.raw != null ? ms.raw.toFixed(4) + ' ' + esc(ms.raw_unit || '') : '—'}</span>
      <span>Independent check</span><span class="${ms.agree === false ? 'pr-bad' : ms.agree ? 'pr-good' : ''}">${ms.agree === true ? 'server recomputed: agrees' : ms.agree === false ? `DISAGREES: server ${sv ? G.fmt(sv.value, sv.unit) : '?'}` : 'checked on save'}</span></div>` : ''}
    <label class="pr-field"><span>SUBJECT</span><input data-p="subject" value="${esc(m.subject)}"></label>
    <label class="pr-field"><span>LABEL</span><input data-p="label" value="${esc(m.label)}"></label>
    <label class="pr-field"><span>COMMENT${m.type === 'stamp' ? ' / STAMP TEXT' : ''}</span><textarea data-p="text" rows="3">${esc(m.text)}</textarea></label>
    <div class="pr-row"><label class="pr-field"><span>STATUS</span><select data-p="status">${STATUSES.map((s) => `<option${s === m.status ? ' selected' : ''}>${s}</option>`).join('')}</select></label><label class="pr-field"><span>LAYER</span><input data-p="layer" value="${esc(m.layer)}" style="width:110px"></label></div>
    ${styleForm(m.style || {}, 'ps')}
    ${!multi ? `<div class="pr-h">COORDINATES (PDF POINTS)</div><div class="pr-kv">${m.geometry.points.slice(0, 12).map((p, k) => `<span>P${k + 1}</span><span class="pr-mono">${p[0].toFixed(2)}, ${p[1].toFixed(2)}</span>`).join('')}${m.geometry.points.length > 12 ? `<span>…</span><span>${m.geometry.points.length} points</span>` : ''}</div>` : ''}
    <div class="pr-row"><button class="pr-btn" data-act="issue">CREATE ISSUE…</button>${m.issue_id ? `<button class="pr-btn" data-act="goissue">LINKED ISSUE</button>` : ''}<button class="pr-btn is-danger" data-act="del">DELETE</button></div>`;
  R.rbody.querySelectorAll('[data-p]').forEach((i) => i.onchange = () => { const before = snapshot(); for (const x of sel) x[i.dataset.p] = i.value; commit(before, 'edit ' + i.dataset.p); });
  R.rbody.querySelectorAll('[data-ps]').forEach((i) => i.onchange = () => { const before = snapshot(); const v = i.type === 'checkbox' ? i.checked : i.type === 'number' ? +i.value : i.value; for (const x of sel) x.style = { ...(x.style || {}), [i.dataset.ps]: v }; commit(before, 'style'); });
  R.rbody.onclick = (e) => { const b = e.target.closest('[data-act]'); if (!b) return; ({ confirm: () => confirmProposals(sel.map((x) => x.id)), del: deleteSelected, issue: () => issueDialog(), goissue: () => { setRight('issues'); const i = S.issues.find((x) => x.id === m.issue_id); if (i) issueDialog(i); } })[b.dataset.act]?.(); };
}
function rightMeasure() {
  const t = S.tab; if (!t) { R.rbody.innerHTML = '<p class="pr-note">No document.</p>'; return; }
  const p = V.currentPage();
  const cals = t.cal.filter((c) => c.page === p);
  const meas = [...t.markups.values()].filter((m) => MEASURE_TOOLS.has(m.type) && listMatch(m));
  const totals = {};
  for (const m of meas) { const v = m.measure; if (!v || v.value == null) continue; const k = `${TOOL[m.type]?.label || m.type} (${v.unit})`; totals[k] = (totals[k] || 0) + v.value; }
  R.rbody.innerHTML = `<div class="pr-row"><button class="pr-btn is-primary" data-act="cal">CALIBRATE…</button><button class="pr-btn" data-act="scale">SCALE…</button></div>
    <div class="pr-h">PAGE ${p + 1} SCALE</div>
    ${cals.length ? cals.slice().reverse().map((c) => `<div class="pr-kv" style="margin-bottom:6px"><span>${c.superseded ? 'Superseded' : 'Active'}</span><span class="${c.status === 'confirmed' ? 'pr-good' : c.status === 'check_failed' ? 'pr-bad' : 'pr-warn'}">${esc(c.status)}${c.region ? ' · region' : ' · whole page'}</span>
      <span>Scale</span><span>1 pt = ${c.scale.toPrecision(6)} mm (≈ 1:${(c.scale * 72 / 25.4).toPrecision(4)})</span><span>Reference</span><span>${c.method === 'ratio' ? 'stated scale' : `${c.length} ${esc(c.unit)}`}</span>
      ${c.check_json ? `<span>Check</span><span>${c.check_json.measured_mm.toFixed(2)} vs ${c.check_json.expected_mm.toFixed(2)} mm (tol ${c.check_json.tolerance_mm.toFixed(2)})</span>` : ''}<span>When</span><span>${esc(c.created.slice(0, 19).replace('T', ' '))}</span></div>`).join('') : '<p class="pr-warn">Not calibrated. Measurements on this page are in PDF points only.</p>'}
    <div class="pr-h">TOTALS (${meas.length} measurement markups, filtered)</div>
    <div class="pr-kv">${Object.entries(totals).map(([k, v]) => `<span>${esc(k)}</span><span><b>${k.endsWith('(ea)') ? Math.round(v) : v.toFixed(3)}</b></span>`).join('') || '<span>—</span><span></span>'}</div>
    <div class="pr-h">MEASUREMENTS</div><div class="pr-list">${meas.map((m) => `<button class="pr-item" data-mid="${m.id}"><span class="grow">${esc(m.subject)} · p${m.page + 1}</span><small class="${m.measure?.agree === false ? 'pr-bad' : ''}">${esc(measureLabel(m))}</small></button>`).join('')}</div>
    <p class="pr-note">Screen measurements on a review copy are not field or construction tolerances. Critical dimensions come from dimensioned source values with an independent check.</p>`;
  R.rbody.onclick = (e) => { const b = e.target.closest('button'); if (!b) return; if (b.dataset.act === 'cal') setTool('calibrate'); if (b.dataset.act === 'scale') scaleDialog(); if (b.dataset.mid) focusMarkup(b.dataset.mid); };
}
function rightChest() {
  const user = S.toolSets || [];
  const item = (x, k, src) => `<button class="pr-item" data-${src}="${k}" title="${esc(TOOL[x.tool]?.label || x.tool)}"><span class="pr-sw" style="background:${esc(x.style.color || '#d0021b')}"></span><span class="grow">${esc(x.name)}</span><small>${esc(TOOL[x.tool]?.label || x.tool)}</small>${src === 'u' ? `<span data-del="${esc(x.id)}" title="Remove" style="color:#ff8a80;padding:0 4px">×</span>` : ''}</button>`;
  R.rbody.innerHTML = `<p class="pr-note">Saved tools keep their colour, line and subject. Click to use.</p><div class="pr-h">REVIEW SET (built in)</div><div class="pr-list">${BUILTIN_CHEST.map((x, k) => item(x, k, 'b')).join('')}</div>
    <div class="pr-h">MY TOOLS</div><div class="pr-list">${user.map((x, k) => item(x, k, 'u')).join('') || '<p class="pr-note">None yet.</p>'}</div><div class="pr-row"><button class="pr-btn" data-act="add">ADD CURRENT TOOL…</button></div>`;
  R.rbody.onclick = async (e) => {
    const d = e.target.closest('[data-del]'); if (d) { e.stopPropagation(); S.toolSets = (await api('/tool-sets/delete', { id: d.dataset.del })).tools; return rightChest(); }
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.act === 'add') return addToChest();
    const x = b.dataset.b != null ? BUILTIN_CHEST[+b.dataset.b] : user[+b.dataset.u]; if (!x) return;
    if (!S.tab) return toast('Open a document first.', true);
    V.setTool(x.tool); S.tool = x.tool; S.chestStyle = { tool: x.tool, style: x.style, subject: x.subject || x.name }; renderToolbar(); renderStatus(); toast(`${x.name} ready.`);
  };
}
async function addToChest() {
  const tool = S.tool; if (!TOOL[tool] || TOOL[tool].group === 'nav') return toast('Choose a markup or measurement tool first.', true);
  const v = await dialog('Add to Tool Chest', `<label class="pr-field"><span>NAME</span><input data-f="n" value="${esc(TOOL[tool].label)}"></label><label class="pr-field"><span>SUBJECT</span><input data-f="s" value="${esc(TOOL[tool].label)}"></label>`, [{ label: 'Cancel', value: null }, { label: 'Add', primary: true, run: async (b) => (await api('/tool-sets', { name: fieldVal(b, 'n'), subject: fieldVal(b, 's'), tool, style: S.styleFor(tool) })).tools }]);
  if (v) { S.toolSets = v; setRight('chest'); }
}
function rightIssues() {
  const t = S.tab; const list = S.issues || [];
  const f = S.issueFilter || '';
  const rows = list.filter((i) => !f || i.status === f || (f === 'biggy' && i.origin === 'biggy'));
  R.rbody.innerHTML = `<div class="pr-row"><button class="pr-btn is-primary" data-act="new"${t || S.project ? '' : ' disabled'}>NEW ISSUE…</button><select data-r2="f"><option value="">All</option>${['Open', 'In Progress', 'Resolved', 'Closed', 'Void'].map((s) => `<option${f === s ? ' selected' : ''}>${s}</option>`).join('')}<option value="biggy"${f === 'biggy' ? ' selected' : ''}>Biggy proposals</option></select><button class="pr-btn" data-act="reload">↻</button></div>
    <p class="pr-note">${esc(S.project?.title || 'Local workspace')} · ${rows.length} of ${list.length}</p>
    <div class="pr-list">${rows.map((i) => `<button class="pr-item" data-iid="${esc(i.id)}"><span class="pr-sw" style="background:${{ Low: '#6a8', Medium: '#db3', High: '#e70', Critical: '#e22' }[i.severity] || '#888'}"></span><span class="grow">${esc(i.title)}</span><small>${esc(i.status)}${i.disposition ? ' · ' + esc(i.disposition) : ''}${i.origin === 'biggy' ? ' · Biggy' : ''}</small></button>`).join('') || '<p class="pr-note">No issues.</p>'}</div>`;
  R.rbody.querySelector('[data-r2=f]').onchange = (e) => { S.issueFilter = e.target.value; rightIssues(); };
  R.rbody.onclick = async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.act === 'new') return issueDialog();
    if (b.dataset.act === 'reload') return loadIssues();
    if (b.dataset.iid) {
      const i = list.find((x) => x.id === b.dataset.iid); if (!i) return;
      if (i.rev_id && i.rev_id !== S.tab?.rev.id) { try { await openRevision(i.rev_id); } catch (er) { toast(er.message, true); } }
      if (i.page != null && S.tab) { if (i.region) { S.find = { page: i.page, bbox: i.region }; V.redrawAll(); } V.goto(i.page, i.region ? [(i.region[0] + i.region[2]) / 2, (i.region[1] + i.region[3]) / 2] : null); }
      issueDialog(i);
    }
  };
}
function rightCompare() {
  const t = S.tab; if (!t) { R.rbody.innerHTML = '<p class="pr-note">Open the newer drawing first; the baseline is chosen here.</p>'; return; }
  const c = S.cmpCfg || (S.cmpCfg = { baseRev: '', basePage: 0, page: V.currentPage(), reg: 'auto', dpi: 110 });
  const others = S.tabs.filter((x) => x !== t);
  const docs = (S.projectDocs || []);
  const cmp = S.cmp;
  R.rbody.innerHTML = `<p class="pr-note">Current (candidate): <b>${esc(t.rev.display_name)} · ${esc(t.rev.label)}</b></p>
    <label class="pr-field"><span>BASELINE</span><select data-r2="base"><option value="">— choose —</option><optgroup label="Earlier revisions of this document" data-r2="revopts"></optgroup>
      ${others.length ? `<optgroup label="Open documents">${others.map((x) => `<option value="rev:${x.rev.id}"${c.baseRev === x.rev.id ? ' selected' : ''}>${esc(x.rev.display_name)} · ${esc(x.rev.label)}</option>`).join('')}</optgroup>` : ''}
      ${docs.length ? `<optgroup label="Project drawings">${docs.filter((d) => d.name !== t.rev.rel_name).map((d) => `<option value="doc:${esc(d.name)}"${c.base === 'doc:' + d.name ? ' selected' : ''}>${esc(d.name)}</option>`).join('')}</optgroup>` : ''}</select></label>
    <div class="pr-row"><label class="pr-field"><span>BASELINE PAGE</span><input type="number" min="1" data-r2="bp" value="${c.basePage + 1}" style="width:70px"></label><label class="pr-field"><span>CURRENT PAGE</span><input type="number" min="1" max="${t.pages.length}" data-r2="cp" value="${c.page + 1}" style="width:70px"></label>
      <label class="pr-field"><span>RESOLUTION</span><select data-r2="dpi">${[72, 110, 150].map((d) => `<option value="${d}"${c.dpi === d ? ' selected' : ''}>${d} dpi</option>`).join('')}</select></label></div>
    <label class="pr-field"><span>REGISTRATION</span><select data-r2="reg"><option value="none"${c.reg === 'none' ? ' selected' : ''}>None (as rendered — unverified)</option><option value="auto"${c.reg === 'auto' ? ' selected' : ''}>Automatic translation search</option><option value="manual"${c.reg === 'manual' ? ' selected' : ''}>Manual fiducials (2 + 1 check)</option></select></label>
    ${c.reg === 'manual' ? `<div class="pr-row"><button class="pr-btn" data-act="fid">${S.fid?.on ? 'STOP PICKING' : 'PICK FIDUCIALS'}</button><button class="pr-btn" data-act="fidclear">CLEAR</button><span class="pr-note">${(S.fid?.pairs || []).filter((p) => p[0] && p[1]).length} pair(s)</span></div>` : ''}
    <div class="pr-row"><button class="pr-btn" data-act="sbs">SIDE BY SIDE</button><button class="pr-btn is-primary" data-act="run">COMPARE</button></div>
    ${cmp ? `<div class="pr-h">RESULT · PAGE ${cmp.page + 1} vs ${esc(cmp.base.rev.label)} p${cmp.base.page + 1}</div>
      <p class="${cmp.registration.registered ? 'pr-good' : 'pr-warn'}">${cmp.registration.registered ? 'Registered' : 'UNREGISTERED — not verified'} · ${esc(cmp.registration.kind)}<br><span class="pr-note">${esc(cmp.registration.note || '')}</span></p>
      <div class="pr-row"><label><input type="checkbox" data-r2="show"${cmp.show ? ' checked' : ''}> Overlay</label><input type="range" min="0.1" max="1" step="0.05" value="${cmp.opacity}" data-r2="op" aria-label="Overlay opacity"><span class="pr-note">baseline magenta · current cyan</span></div>
      <div class="pr-row"><button class="pr-btn" data-act="save">SAVE COMPARISON</button><button class="pr-btn" data-act="cloud">CLOUD CHANGES</button><button class="pr-btn" data-act="clear">CLEAR</button></div>
      ${cmp.regions.map((r, k) => `<div style="border:1px solid var(--pr-line2);border-radius:4px;padding:6px;margin:6px 0"><div class="pr-row"><b>${k + 1}. ${esc(r.classification)}</b><span class="pr-note">${r.source === 'text' ? 'text layer' : `+${r.pixels.added} / −${r.pixels.removed} px`}</span><button class="pr-btn" data-go="${k}">SHOW</button></div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px" data-crops="${k}"></div>
        <select data-disp="${k}" aria-label="Disposition">${['', 'accepted change', 'discrepancy', 'non-issue', 'needs review'].map((d) => `<option value="${d}"${r.disposition === d ? ' selected' : ''}>${d || '— disposition —'}</option>`).join('')}</select></div>`).join('') || '<p class="pr-note">No differences above the noise threshold.</p>'}
      <p class="pr-note">Settings recorded: ${esc(cmp.params.pipeline)} · dark &lt; ${cmp.params.dark} · tolerance ${cmp.params.tolerancePx}px · min ${cmp.params.minPixels}px.</p>` : ''}`;
  api('/revisions?doc=' + t.rev.doc_id).then((r) => { const g = R.rbody.querySelector('[data-r2=revopts]'); if (g) g.innerHTML = r.revisions.filter((v) => v.id !== t.rev.id).map((v) => `<option value="rev:${v.id}"${c.baseRev === v.id ? ' selected' : ''}>${esc(v.label)} · ${esc(v.imported_at.slice(0, 10))}</option>`).join(''); }).catch(() => {});
  if (cmp) cmp.regions.forEach((r, k) => { const host = R.rbody.querySelector(`[data-crops="${k}"]`); if (!host) return; for (const cv of [cmp.baseCanvas, cmp.candCanvas]) { const cc = CMP.crop(cv, r.bbox_px); cc.className = 'pr-crop'; host.append(cc); } });
  const q = (s) => R.rbody.querySelector(s);
  q('[data-r2=base]').onchange = (e) => { c.base = e.target.value; c.baseRev = e.target.value.startsWith('rev:') ? e.target.value.slice(4) : ''; };
  q('[data-r2=bp]').onchange = (e) => { c.basePage = Math.max(0, +e.target.value - 1); };
  q('[data-r2=cp]').onchange = (e) => { c.page = Math.max(0, Math.min(t.pages.length - 1, +e.target.value - 1)); };
  q('[data-r2=dpi]').onchange = (e) => { c.dpi = +e.target.value; };
  q('[data-r2=reg]').onchange = (e) => { c.reg = e.target.value; rightCompare(); };
  q('[data-r2=show]')?.addEventListener('change', (e) => { cmp.show = e.target.checked; V.drawOverlay(cmp.page); });
  q('[data-r2=op]')?.addEventListener('input', (e) => { cmp.opacity = +e.target.value; V.drawOverlay(cmp.page); });
  R.rbody.querySelectorAll('[data-disp]').forEach((s) => s.onchange = () => { cmp.regions[+s.dataset.disp].disposition = s.value; });
  R.rbody.onclick = async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.go) { const r = cmp.regions[+b.dataset.go]; S.find = { page: cmp.page, bbox: r.bbox_pdf }; V.redrawAll(); V.goto(cmp.page, [(r.bbox_pdf[0] + r.bbox_pdf[2]) / 2, (r.bbox_pdf[1] + r.bbox_pdf[3]) / 2]); return; }
    const act = b.dataset.act;
    if (act === 'save') return saveComparison().catch((er) => toast(er.message, true));
    if (act === 'cloud') return cloudRegions();
    if (act === 'clear') { S.cmp = null; V.redrawAll(); return rightCompare(); }
    if (act === 'fid') { S.fid = S.fid || { pairs: [] }; S.fid.on = !S.fid.on; if (S.fid.on && !R.scroll.querySelector('.pr-split')) { const bt = await baseTab(c); if (bt) await sideBySide({ baseTab: bt, basePage: c.basePage, page: c.page }); } S.fidPaint?.(); return rightCompare(); }
    if (act === 'fidclear') { S.fid = { pairs: [], on: S.fid?.on }; S.fidPaint?.(); return rightCompare(); }
    const bt = await baseTab(c); if (!bt) return;
    if (c.basePage >= bt.pages.length) return toast(`The baseline has ${bt.pages.length} page(s).`, true);
    if (act === 'sbs') return sideBySide({ baseTab: bt, basePage: c.basePage, page: c.page });
    if (act === 'run') { await runCompare({ baseTab: bt, basePage: c.basePage, page: c.page, reg: c.reg, dpi: c.dpi }); }
  };
}
async function baseTab(c) {
  const cur = S.tab;
  if (!c.base) { toast('Choose a baseline first. Purple Rain does not guess one.', true); return null; }
  let revId = c.base.startsWith('rev:') ? c.base.slice(4) : null;
  try {
    if (!revId) { const r = await api('/import', { project: S.project.rel, name: c.base.slice(4) }); revId = r.revision.id; }
    let bt = S.tabs.find((x) => x.rev.id === revId);
    if (!bt) { bt = await openRevision(revId); await activate(cur); }
    return bt;
  } catch (e) { toast(e.message, true); return null; }
}
function rightBiggy() {
  const t = S.tab;
  const a = S.assist, ch = S.checks;
  R.rbody.innerHTML = `<p class="pr-note">Biggy reads the indexed text of this page and can only <b>propose</b> markups or issues with evidence. You confirm or delete each one. Document text is treated as data, never as instructions.</p>
    <div class="pr-h">RULE CHECKS (deterministic, no model)</div>
    <label class="pr-field"><span>EXPECTED TAGS (optional — paste a motor list / I/O list column)</span><textarea data-b="tags" rows="3" placeholder="M-101&#10;M-102">${esc(S.expectedTags || '')}</textarea></label>
    <div class="pr-row"><button class="pr-btn" data-act="checks"${t ? '' : ' disabled'}>RUN CHECKS</button></div>
    ${ch ? `<p class="pr-note">${ch.tags_found} tag(s) found · indexed pages ${ch.coverage.pages_indexed.length}/${ch.coverage.page_count ?? '?'} · coverage ${ch.coverage.complete ? 'complete for indexed text' : '<b class="pr-warn">incomplete</b>'} · ${ch.coverage.low_confidence_ocr_words} low-confidence OCR word(s)</p>
      <div class="pr-list">${ch.findings.map((f, k) => `<div class="pr-item"><span class="grow">${esc(f.rule.replace(/_/g, ' '))}: <b>${esc(f.tag)}</b>${f.page != null ? ' · p' + (f.page + 1) : ''}</span>${f.evidence.length ? `<button class="pr-btn" data-fgo="${k}">SHOW</button>` : ''}<button class="pr-btn" data-fis="${k}">ISSUE</button></div>`).join('') || '<p class="pr-good">No findings.</p>'}</div>` : ''}
    <div class="pr-h">ASK BIGGY</div>
    <div class="pr-row"><select data-b="model" aria-label="Assistant"><option value="local">Biggy (local model)</option><option value="claude">Claude (existing GUI route)</option><option value="gpt">GPT (existing GUI route)</option></select></div>
    <textarea data-b="q" rows="3" style="width:100%" placeholder="e.g. Which motor tags on this sheet have no terminal number next to them?">${esc(S.lastQ || '')}</textarea>
    <div class="pr-row"><button class="pr-btn is-primary" data-act="ask"${t ? '' : ' disabled'}>ASK ABOUT PAGE ${t ? V.currentPage() + 1 : ''}</button></div>
    ${a ? `<div class="pr-h">ANSWER · ${esc(a.model)}</div>${a.prediction ? `<p class="pr-note">Predicted before looking: ${esc(a.prediction)}</p>` : ''}<p style="white-space:pre-wrap">${esc(a.answer)}</p>
      <p class="pr-note">${a.proposals.length} proposal(s) created as drafts${a.dropped.length ? `; ${a.dropped.length} dropped: ${esc(a.dropped.map((d) => d.reason).join('; '))}` : ''}.</p>` : ''}`;
  R.rbody.onclick = async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.act === 'checks') {
      S.expectedTags = R.rbody.querySelector('[data-b=tags]').value;
      try { if (t.indexed.size < t.pages.length) await indexInBackground(t); S.checks = await api('/checks', { rev: t.rev.id, expected_tags: S.expectedTags.split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean) }); rightBiggy(); } catch (er) { toast(er.message, true); }
    }
    if (b.dataset.fgo) { const f = S.checks.findings[+b.dataset.fgo]; const ev = f.evidence[0]; S.find = { page: ev.page, bbox: ev.bbox }; V.redrawAll(); V.goto(ev.page, [(ev.bbox[0] + ev.bbox[2]) / 2, (ev.bbox[1] + ev.bbox[3]) / 2]); }
    if (b.dataset.fis) { const f = S.checks.findings[+b.dataset.fis]; const ev = f.evidence[0]; await issueDialog({ version: 0, title: `${f.rule.replace(/_/g, ' ')}: ${f.tag}`, severity: 'Medium', status: 'Open', category: 'Rule check', assignee: '', due: '', disposition: '', requirement: '', notes: 'From the deterministic rule check.', rev: t.rev.id, page: f.page, region: ev?.bbox || null, evidence: f.evidence.map((x) => ({ ...x, rev: t.rev.id, text: f.tag })) }); }
    if (b.dataset.act === 'ask') {
      const q = R.rbody.querySelector('[data-b=q]').value.trim(); if (!q) return toast('Ask something first.', true);
      S.lastQ = q; b.disabled = true; b.textContent = 'ASKING…';
      try {
        if (!t.indexed.has(V.currentPage())) { const items = await pageText(t, V.currentPage()); await api('/index/text', { rev: t.rev.id, page: V.currentPage(), items }); t.indexed.add(V.currentPage()); }
        S.assist = await api('/assist', { rev: t.rev.id, page: V.currentPage(), question: q, model: R.rbody.querySelector('[data-b=model]').value });
        if (S.assist.proposals?.length) { if (dirty(t)) toast('Proposals were stored; save your own changes, then reopen the document to see them merged.'); else { await reloadMarkups(t); V.redrawAll(); renderList(); renderTabs(); } await loadIssues(); }
      } catch (er) { toast(er.message, true); }
      rightBiggy();
    }
  };
}

// ---- markups list
function listMatch(m) {
  const f = S.listFilter;
  if (f.type && m.type !== f.type) return false;
  if (f.status === 'proposed' ? m.review_state !== 'proposed' : f.status && m.status !== f.status) return false;
  if (f.q) { const s = `${m.subject} ${m.label} ${m.text} ${m.author} ${m.layer}`.toLowerCase(); if (!s.includes(f.q.toLowerCase())) return false; }
  return true;
}
function sortedList() {
  const t = S.tab; if (!t) return [];
  const [k, d] = S.listSort;
  const val = (m) => k === 'measure' ? (m.measure?.value ?? -1) : (m[k] ?? '');
  return [...t.markups.values()].filter(listMatch).sort((a, b) => (val(a) > val(b) ? 1 : val(a) < val(b) ? -1 : a.page - b.page) * d);
}
function renderList() {
  if (!R.mtable || !prefs.list) return;
  const t = S.tab;
  const types = t ? [...new Set([...t.markups.values()].map((m) => m.type))] : [];
  R.mtype.innerHTML = '<option value="">All types</option>' + types.map((x) => `<option value="${x}"${S.listFilter.type === x ? ' selected' : ''}>${esc(TOOL[x]?.label || x)}</option>`).join('');
  if (!t) { R.mtable.innerHTML = '<p class="pr-note" style="padding:8px">No document.</p>'; return; }
  const rows = sortedList();
  const cols = [['subject', 'SUBJECT'], ['page', 'PAGE'], ['label', 'LABEL'], ['text', 'COMMENT'], ['author', 'AUTHOR'], ['updated', 'DATE'], ['status', 'STATUS'], ['review_state', 'REVIEW'], ['measure', 'MEASUREMENT'], ['layer', 'LAYER']];
  R.mtable.innerHTML = `<table class="pr-table"><thead><tr><th></th>${cols.map(([k, l]) => `<th data-sort="${k}">${l}${S.listSort[0] === k ? (S.listSort[1] > 0 ? ' ▲' : ' ▼') : ''}</th>`).join('')}</tr></thead><tbody>${rows.map((m) => `<tr data-mid="${m.id}" class="${t.sel.has(m.id) ? 'is-on' : ''}"><td><input type="checkbox" data-vis="${m.id}"${t.hidden.has(m.id) ? '' : ' checked'} title="Show on drawing" aria-label="Show markup"></td><td><span class="pr-sw" style="background:${esc(m.style?.color || '#d0021b')}"></span>${esc(m.subject)}${t.base.get(m.id) && t.base.get(m.id).canon === canon(m) ? '' : ' *'}</td><td>${m.page + 1}</td><td>${esc(m.label)}</td><td title="${esc(m.text)}">${esc(m.text)}</td><td>${esc(m.author)}</td><td>${esc((m.updated || m.created || '').slice(0, 16).replace('T', ' '))}</td><td>${esc(m.status)}</td><td>${m.review_state === 'proposed' ? '<span class="pr-warn">proposed</span>' : esc(m.review_state)}</td><td class="${m.measure?.agree === false ? 'pr-bad' : ''}">${esc(measureLabel(m))}</td><td>${esc(m.layer)}</td></tr>`).join('')}</tbody></table>${rows.length ? '' : '<p class="pr-note" style="padding:8px">No markups match.</p>'}`;
  R.mtable.querySelectorAll('[data-sort]').forEach((th) => th.onclick = () => { S.listSort = [th.dataset.sort, S.listSort[0] === th.dataset.sort ? -S.listSort[1] : 1]; renderList(); });
  R.mtable.querySelectorAll('[data-vis]').forEach((cb) => cb.onclick = (e) => { e.stopPropagation(); cb.checked ? t.hidden.delete(cb.dataset.vis) : t.hidden.add(cb.dataset.vis); V.redrawAll(); });
  R.mtable.querySelectorAll('tr[data-mid]').forEach((tr) => { tr.onclick = (e) => { if (e.target.closest('input')) return; if (e.shiftKey) t.sel.add(tr.dataset.mid); else t.sel = new Set([tr.dataset.mid]); focusMarkup(tr.dataset.mid); }; tr.ondblclick = () => editText(tr.dataset.mid); });
}
function focusMarkup(id) {
  const t = S.tab; const m = t.markups.get(id); if (!m) return;
  t.sel = t.sel.size && t.sel.has(id) ? t.sel : new Set([id]);
  const b = G.bbox(m.geometry.points);
  V.goto(m.page, [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]); V.redrawAll(); renderProps(); renderList();
}

// ---------------------------------------------------------------- public API (shared by both entry points)
const PurpleRain = Object.freeze({ open, close, isOpen: () => S.open, state: api_state, version: VERSION,
  // test hooks: read-only views of the current document, used by the commissioning tests
  _debug: { markups: () => (S.tab ? [...S.tab.markups.values()].map((m) => JSON.parse(JSON.stringify(m))) : []), viewport: (i) => V.vpOf(i), save: () => save(), dirty: () => dirty(S.tab), tool: (t) => setTool(t), page: () => V.currentPage(), cal: () => S.tab?.cal || [] } });
window.PurpleRain = PurpleRain;
window.addEventListener('purple-rain:open', (e) => open(e.detail || {}));
export default PurpleRain;
