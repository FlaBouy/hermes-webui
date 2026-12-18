// Purple Rain · page viewer, overlay renderer and markup/measure tools.
// Pages are virtualized: only pages near the viewport hold a canvas; obsolete render jobs are cancelled.
// Geometry is stored in PDF user space; every screen point goes through the page's PDF.js viewport transform.
import * as G from './pr-geometry.js?v=34b2e8dc913e';
import { measureLabel } from './pr-export.js?v=9b19fe64d335';

const TWO_POINT = new Set(['line', 'arrow', 'dimension', 'length', 'diameter', 'radius', 'rectangle', 'ellipse', 'highlight', 'textbox', 'stamp', 'snapshot', 'calibrate', 'region', 'zoomrect']);
const MULTI = new Set(['polyline', 'polygon', 'cloud', 'cloudplus', 'polylength', 'area', 'perimeter', 'fiducial']);
const CLOSED = new Set(['polygon', 'cloud', 'cloudplus', 'area', 'perimeter']);
export const MEASURE_TOOLS = new Set(['length', 'polylength', 'area', 'perimeter', 'angle', 'count', 'diameter', 'radius', 'dimension']);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const DEF_COLOR = { highlight: '#ffe000', count: '#0a7cff', area: '#0a8f5a', perimeter: '#0a8f5a', length: '#0a7cff', polylength: '#0a7cff', angle: '#0a7cff', diameter: '#0a7cff', radius: '#0a7cff', dimension: '#222222', typewriter: '#1a1a1a', stamp: '#c00020' };

export function defaultStyle(tool) {
  return { color: DEF_COLOR[tool] || '#d0021b', width: tool === 'highlight' ? 0 : 1.5, opacity: 1, fill: '', fontSize: tool === 'typewriter' ? 11 : 10, dash: false };
}

export function createViewer(S, ui) {
  let scroll, pagesEl, io, gen = 0, drawing = null, drag = null, spaceDown = false, panDrag = null;
  const renders = new Map();             // page index -> {task, gen}
  const T = () => S.tab;

  function mount(el) {
    scroll = el;
    pagesEl = document.createElement('div'); pagesEl.className = 'pr-pages';
    scroll.append(pagesEl);
    io = new IntersectionObserver((ents) => { for (const e of ents) { const i = +e.target.dataset.i; if (e.isIntersecting) renderPage(i); else releasePage(i); } }, { root: scroll, rootMargin: '700px 0px' });
    scroll.addEventListener('scroll', () => { ui.onScroll?.(currentPage()); }, { passive: true });
    scroll.addEventListener('wheel', (e) => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e); } }, { passive: false });
    scroll.addEventListener('pointerdown', onDown);
    scroll.addEventListener('pointermove', onMove);
    scroll.addEventListener('pointerup', onUp);
    scroll.addEventListener('dblclick', onDbl);
    window.addEventListener('keydown', (e) => { if (e.code === 'Space' && S.open && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName)) { spaceDown = true; scroll.classList.add('tool-pan'); } });
    window.addEventListener('keyup', (e) => { if (e.code === 'Space') { spaceDown = false; applyToolClass(); } });
  }

  function vpOf(i) {
    const t = T(), pg = t.pages[i];
    const rot = ((pg.rotate || 0) + t.rot) % 360;
    // PDF.js viewport built from the recorded view box (crop box) so the transform is identical to the render.
    return pg.proxy ? pg.proxy.getViewport({ scale: t.scale, rotation: rot }) : null;
  }

  async function ensureProxies(t) {
    for (const pg of t.pages) if (!pg.proxy) pg.proxy = await t.pdf.getPage(pg.index + 1);
  }

  async function layout(keep) {
    const t = T();
    gen++;
    for (const [, r] of renders) r.task?.cancel?.();
    renders.clear();
    io?.disconnect();
    pagesEl.innerHTML = '';
    if (!t) return;
    await ensureProxies(t);
    for (const pg of t.pages) {
      const vp = vpOf(pg.index);
      const d = document.createElement('div');
      d.className = 'pr-page'; d.dataset.i = pg.index;
      d.style.width = vp.width + 'px'; d.style.height = vp.height + 'px';
      d.innerHTML = `<span class="pr-pnum">${pg.index + 1}${pg.label ? ' · ' + esc(pg.label) : ''}</span><svg class="pr-ov" width="${vp.width}" height="${vp.height}"></svg>`;
      pagesEl.append(d);
      io.observe(d);
      drawOverlay(pg.index);
    }
    if (keep) goto(keep.page, keep.point, keep.offset);
  }

  function pageEl(i) { return pagesEl.querySelector(`.pr-page[data-i="${i}"]`); }

  async function renderPage(i) {
    const t = T(); if (!t) return;
    const el = pageEl(i); if (!el) return;
    const g = gen;
    if (renders.get(i)?.gen === g) return;
    const vp = vpOf(i);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let c = el.querySelector('canvas.pr-raster');
    if (!c) { c = document.createElement('canvas'); c.className = 'pr-raster'; el.prepend(c); }
    const maxPx = 16e6; let k = dpr;
    if (vp.width * vp.height * k * k > maxPx) k = Math.sqrt(maxPx / (vp.width * vp.height));
    c.width = Math.floor(vp.width * k); c.height = Math.floor(vp.height * k);
    c.style.width = vp.width + 'px'; c.style.height = vp.height + 'px';
    const task = t.pages[i].proxy.render({ canvasContext: c.getContext('2d'), viewport: vp, transform: k !== 1 ? [k, 0, 0, k, 0, 0] : null, annotationMode: 0 });
    renders.set(i, { task, gen: g });
    S.jobs.render++; ui.onStatus?.();
    try {
      await task.promise;
      if (g === gen) await textLayer(i, el, vp);
    } catch (e) {
      if (e?.name !== 'RenderingCancelledException') { ui.toast?.(`Page ${i + 1} could not be rendered: ${e.message}`, true); }
    } finally { S.jobs.render--; ui.onStatus?.(); }
  }

  async function textLayer(i, el, vp) {
    try {
      const lib = S.lib;
      el.querySelector('.pr-textlayer')?.remove();
      const div = document.createElement('div'); div.className = 'pr-textlayer';
      div.style.width = vp.width + 'px'; div.style.height = vp.height + 'px';
      div.style.setProperty('--scale-factor', vp.scale);
      el.insertBefore(div, el.querySelector('svg'));
      const tl = new lib.TextLayer({ textContentSource: T().pages[i].proxy.streamTextContent(), container: div, viewport: vp });
      await tl.render();
    } catch { /* text selection is a convenience; find uses getTextContent */ }
  }

  function releasePage(i) {
    const r = renders.get(i); r?.task?.cancel?.(); renders.delete(i);
    const el = pageEl(i); if (!el) return;
    el.querySelector('canvas.pr-raster')?.remove(); el.querySelector('.pr-textlayer')?.remove();
  }

  // ---------------- overlay drawing ----------------
  function toPx(vp, p) { return vp.convertToViewportPoint(p[0], p[1]); }
  function toPdf(vp, x, y) { return vp.convertToPdfPoint(x, y); }

  function markupSVG(m, vp, opts = {}) {
    const st = m.style || {};
    const col = st.color || DEF_COLOR[m.type] || '#d0021b';
    const w = Math.max(0.5, (+st.width || 1.5) * vp.scale);
    const P = m.geometry.points.map((p) => toPx(vp, p));
    const dash = m.review_state === 'proposed' || st.dash ? ' stroke-dasharray="6 4"' : '';
    const op = st.opacity != null ? +st.opacity : 1;
    const fill = st.fill || 'none';
    const s = `stroke="${esc(col)}" stroke-width="${w}" stroke-opacity="${op}"${dash} fill="none"`;
    const pts = (a) => a.map((p) => p.map((v) => v.toFixed(1)).join(',')).join(' ');
    const rect = (a, b) => ({ x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]), w: Math.abs(b[0] - a[0]), h: Math.abs(b[1] - a[1]) });
    const label = measureLabel(m) || (MEASURE_TOOLS.has(m.type) ? '' : '');
    const warn = m.measure && m.measure.agree === false ? ' ⚠' : '';
    const lbl = (x, y, t, anchor = 'start') => t ? `<text class="lbl" x="${x.toFixed(1)}" y="${y.toFixed(1)}" fill="${esc(col)}" text-anchor="${anchor}">${esc(t)}</text>` : '';
    const arrow = (a, b) => { const ang = Math.atan2(b[1] - a[1], b[0] - a[0]), L = 10 + w * 2; return `<polyline points="${pts([[b[0] - L * Math.cos(ang - 0.45), b[1] - L * Math.sin(ang - 0.45)], b, [b[0] - L * Math.cos(ang + 0.45), b[1] - L * Math.sin(ang + 0.45)]])}" ${s}/>`; };
    let g = '', hit = '';
    switch (m.type) {
      case 'line': case 'pen': case 'polyline': case 'polylength':
        g = `<polyline points="${pts(P)}" ${s}/>` + lbl(P[P.length - 1][0] + 6, P[P.length - 1][1] - 6, label + warn); hit = `<polyline class="hit" points="${pts(P)}"/>`; break;
      case 'arrow': g = `<polyline points="${pts(P)}" ${s}/>` + arrow(P[P.length - 2], P[P.length - 1]); hit = `<polyline class="hit" points="${pts(P)}"/>`; break;
      case 'length': case 'diameter': case 'radius': case 'dimension': {
        const ang = Math.atan2(P[1][1] - P[0][1], P[1][0] - P[0][0]) + Math.PI / 2, k = 6;
        const ticks = P.map((p) => `<line x1="${p[0] - k * Math.cos(ang)}" y1="${p[1] - k * Math.sin(ang)}" x2="${p[0] + k * Math.cos(ang)}" y2="${p[1] + k * Math.sin(ang)}" ${s}/>`).join('');
        g = `<line x1="${P[0][0]}" y1="${P[0][1]}" x2="${P[1][0]}" y2="${P[1][1]}" ${s}/>${ticks}` + lbl((P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2 - 6, (label || m.text) + warn, 'middle');
        hit = `<line class="hit" x1="${P[0][0]}" y1="${P[0][1]}" x2="${P[1][0]}" y2="${P[1][1]}"/>`; break;
      }
      case 'polygon': case 'area': case 'perimeter': {
        const f = m.type === 'area' ? `fill="${esc(st.fill || col)}" fill-opacity=".15"` : (st.fill ? `fill="${esc(st.fill)}" fill-opacity=".25"` : 'fill="none"');
        const c = P.reduce((a, p) => [a[0] + p[0] / P.length, a[1] + p[1] / P.length], [0, 0]);
        const top = P.reduce((a, p) => (p[1] < a[1] ? p : a), P[0]);   // perimeter label sits above the outline, clear of an area label
        g = `<polygon points="${pts(P)}" ${s.replace('fill="none"', f)}/>` + (m.type === 'perimeter' ? lbl(top[0], top[1] - 8, label + warn, 'start') : lbl(c[0], c[1], label + warn, 'middle'));
        hit = `<polygon class="hit${m.type === 'area' || st.fill ? ' hitf' : ''}" points="${pts(P)}"/>`; break;
      }
      case 'rectangle': case 'snapshot': { const r = rect(P[0], P[1]); g = `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" ${s.replace('fill="none"', st.fill ? `fill="${esc(st.fill)}" fill-opacity=".25"` : 'fill="none"')}/>`; hit = `<rect class="hit" x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}"/>`; break; }
      case 'highlight': { const r = rect(P[0], P[1]); g = `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" fill="${esc(st.color || '#ffe000')}" fill-opacity=".38" style="mix-blend-mode:multiply"/>`; hit = `<rect class="hit hitf" x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}"/>`; break; }
      case 'ellipse': { const r = rect(P[0], P[1]); g = `<ellipse cx="${r.x + r.w / 2}" cy="${r.y + r.h / 2}" rx="${r.w / 2}" ry="${r.h / 2}" ${s.replace('fill="none"', st.fill ? `fill="${esc(st.fill)}" fill-opacity=".25"` : 'fill="none"')}/>`; hit = `<ellipse class="hit" cx="${r.x + r.w / 2}" cy="${r.y + r.h / 2}" rx="${r.w / 2}" ry="${r.h / 2}"/>`; break; }
      case 'cloud': case 'cloudplus': {
        g = `<path d="${G.cloudPath(P, Math.max(5, 8 * vp.scale))}" ${s}/>`; hit = `<polygon class="hit" points="${pts(P)}"/>`;
        if (m.type === 'cloudplus' && m.geometry.text_box) {
          const B = m.geometry.text_box.map((p) => toPx(vp, p)), r = rect(B[0], B[1]);
          g += `<line x1="${P[0][0]}" y1="${P[0][1]}" x2="${r.x}" y2="${r.y + r.h / 2}" ${s}/>` + textBox(r, m.text, col, vp, false);
          hit += `<rect class="hit hitf" x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}"/>`;
        }
        break;
      }
      case 'textbox': case 'stamp': { const r = rect(P[0], P[1]); g = textBox(r, m.text, col, vp, m.type === 'stamp'); hit = `<rect class="hit hitf" x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}"/>`; break; }
      case 'callout': {
        const B = (m.geometry.text_box || [m.geometry.points[0], m.geometry.points[0]]).map((p) => toPx(vp, p)), r = rect(B[0], B[1]);
        const edge = [P[0][0] < r.x ? r.x : r.x + r.w, r.y + r.h / 2];
        g = `<line x1="${edge[0]}" y1="${edge[1]}" x2="${P[0][0]}" y2="${P[0][1]}" ${s}/>` + arrow(edge, P[0]) + textBox(r, m.text, col, vp, false);
        hit = `<rect class="hit hitf" x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}"/><line class="hit" x1="${edge[0]}" y1="${edge[1]}" x2="${P[0][0]}" y2="${P[0][1]}"/>`; break;
      }
      case 'typewriter': {
        const fs = (+st.fontSize || 11) * vp.scale;
        g = String(m.text || ' ').split('\n').map((ln, i) => `<text x="${P[0][0]}" y="${P[0][1] + i * fs * 1.2}" fill="${esc(col)}" font-size="${fs}" font-family="Helvetica,Arial,sans-serif" dominant-baseline="hanging">${esc(ln)}</text>`).join('');
        const lines = String(m.text || ' ').split('\n');
        const wpx = Math.max(...lines.map((l) => l.length)) * fs * 0.55 + 4;
        hit = `<rect class="hit hitf" x="${P[0][0]}" y="${P[0][1]}" width="${wpx}" height="${lines.length * fs * 1.2}"/>`; break;
      }
      case 'note': { const k = 16; g = `<rect x="${P[0][0]}" y="${P[0][1]}" width="${k}" height="${k}" fill="#ffd633" stroke="${esc(col)}"/><path d="M${P[0][0] + 4} ${P[0][1] + 6}h8M${P[0][0] + 4} ${P[0][1] + 10}h6" stroke="#333"/>`; hit = `<rect class="hit hitf" x="${P[0][0]}" y="${P[0][1]}" width="${k}" height="${k}"><title>${esc(m.text)}</title></rect>`; break; }
      case 'angle': {
        g = `<polyline points="${pts(P)}" ${s}/>`;
        if (P.length === 3) { const r0 = 22, a1 = Math.atan2(P[0][1] - P[1][1], P[0][0] - P[1][0]), a2 = Math.atan2(P[2][1] - P[1][1], P[2][0] - P[1][0]); let d = a2 - a1; while (d > Math.PI) d -= 2 * Math.PI; while (d < -Math.PI) d += 2 * Math.PI;
          g += `<path d="M${P[1][0] + r0 * Math.cos(a1)} ${P[1][1] + r0 * Math.sin(a1)} A${r0} ${r0} 0 0 ${d > 0 ? 1 : 0} ${P[1][0] + r0 * Math.cos(a2)} ${P[1][1] + r0 * Math.sin(a2)}" ${s}/>` + lbl(P[1][0] + 26, P[1][1] - 8, label + warn); }
        hit = `<polyline class="hit" points="${pts(P)}"/>`; break;
      }
      case 'count': g = P.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="7" ${s}/><text class="lbl" x="${p[0] + 9}" y="${p[1] - 6}" fill="${esc(col)}">${i + 1}</text>`).join(''); hit = P.map((p) => `<circle class="hit hitf" cx="${p[0]}" cy="${p[1]}" r="8"/>`).join(''); break;
      default: g = `<polyline points="${pts(P)}" ${s}/>`; hit = `<polyline class="hit" points="${pts(P)}"/>`;
    }
    const badge = m.review_state === 'proposed' ? (() => { const b = G.bbox(P); return `<text class="badge" x="${b[0]}" y="${b[1] - 4}">BIGGY PROPOSAL</text>`; })() : '';
    return `<g class="mk${m.review_state === 'proposed' ? ' prop' : ''}" data-mid="${m.id}"${opts.ghost ? ' opacity=".6"' : ''}>${g}${hit}${badge}</g>`;
  }

  function textBox(r, text, col, vp, stamp) {
    const fs = stamp ? Math.max(10, Math.min(28 * vp.scale, r.h * 0.45)) : 10 * vp.scale;
    return `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" fill="${stamp ? 'none' : '#fff'}" fill-opacity=".85" stroke="${esc(col)}" stroke-width="${stamp ? 2.5 : 1}"/>`
      + `<foreignObject x="${r.x + 3}" y="${r.y + 2}" width="${Math.max(0, r.w - 6)}" height="${Math.max(0, r.h - 4)}"><div xmlns="http://www.w3.org/1999/xhtml" style="font:${stamp ? 800 : 400} ${fs}px Helvetica,Arial,sans-serif;color:${esc(col)};white-space:pre-wrap;overflow:hidden;height:100%;line-height:1.15">${esc(text)}</div></foreignObject>`;
  }

  function drawOverlay(i) {
    const t = T(); if (!t) return;
    const el = pageEl(i); if (!el) return;
    const vp = vpOf(i);
    const svg = el.querySelector('svg.pr-ov');
    svg.setAttribute('width', vp.width); svg.setAttribute('height', vp.height);
    let h = '';
    if (!S.hideMarkups) for (const m of t.markups.values()) if (m.page === i && !t.hidden.has(m.id) && S.filterFn(m)) h += markupSVG(m, vp);
    for (const id of t.sel) { const m = t.markups.get(id); if (m && m.page === i) h += selection(m, vp); }
    for (const c of t.cal) if (c.page === i && !c.superseded && c.region && S.showRegions) { const a = toPx(vp, [c.region[0], c.region[1]]), b = toPx(vp, [c.region[2], c.region[3]]); h += `<rect x="${Math.min(a[0], b[0])}" y="${Math.min(a[1], b[1])}" width="${Math.abs(b[0] - a[0])}" height="${Math.abs(b[1] - a[1])}" fill="none" stroke="#a77bff" stroke-dasharray="2 4" pointer-events="none"/><text class="badge" x="${Math.min(a[0], b[0]) + 4}" y="${Math.min(a[1], b[1]) + 12}">SCALE REGION ${esc(c.unit)}</text>`; }
    if (S.find && S.find.page === i) { const a = toPx(vp, [S.find.bbox[0], S.find.bbox[1]]), b = toPx(vp, [S.find.bbox[2], S.find.bbox[3]]); h += `<rect class="find" x="${Math.min(a[0], b[0]) - 2}" y="${Math.min(a[1], b[1]) - 2}" width="${Math.abs(b[0] - a[0]) + 4}" height="${Math.abs(b[1] - a[1]) + 4}"/>`; }
    if (S.cmp && S.cmp.page === i && S.cmp.regions) for (const [k, r] of S.cmp.regions.entries()) { const a = toPx(vp, [r.bbox_pdf[0], r.bbox_pdf[1]]), b = toPx(vp, [r.bbox_pdf[2], r.bbox_pdf[3]]); const c = { added: '#00a0d0', removed: '#d01e9e', changed: '#e08a00', uncertain: '#888' }[r.classification] || '#888'; h += `<rect class="cmp" x="${Math.min(a[0], b[0])}" y="${Math.min(a[1], b[1])}" width="${Math.abs(b[0] - a[0])}" height="${Math.abs(b[1] - a[1])}" stroke="${c}"/><text class="badge" x="${Math.min(a[0], b[0])}" y="${Math.min(a[1], b[1]) - 3}" fill="${c}">${k + 1} ${r.classification.toUpperCase()}</text>`; }
    if (drawing && drawing.page === i) h += preview(vp);
    svg.innerHTML = h;
    // comparison raster layer
    el.querySelector('.pr-cmp-layer')?.remove();
    if (S.cmp && S.cmp.page === i && S.cmp.overlay && S.cmp.show) {
      const c = document.createElement('canvas'); c.className = 'pr-cmp-layer';
      c.width = S.cmp.overlay.width; c.height = S.cmp.overlay.height;
      c.getContext('2d').drawImage(S.cmp.overlay, 0, 0);
      c.style.width = vp.width + 'px'; c.style.height = vp.height + 'px'; c.style.opacity = S.cmp.opacity;
      if (t.rot) c.style.display = 'none';
      el.insertBefore(c, svg);
    }
  }
  function redrawAll() { const t = T(); if (!t) return; for (const pg of t.pages) drawOverlay(pg.index); }

  function selection(m, vp) {
    const P = m.geometry.points.map((p) => toPx(vp, p));
    const all = m.geometry.text_box ? [...P, ...m.geometry.text_box.map((p) => toPx(vp, p))] : P;
    const b = G.bbox(all);
    let h = `<rect class="sel" x="${b[0] - 4}" y="${b[1] - 4}" width="${b[2] - b[0] + 8}" height="${b[3] - b[1] + 8}"/>`;
    if (T().sel.size === 1 && m.type !== 'pen') {
      P.forEach((p, k) => { h += `<rect class="hd" data-h="${k}" x="${p[0] - 4}" y="${p[1] - 4}" width="8" height="8"/>`; });
      (m.geometry.text_box || []).forEach((p, k) => { const q = toPx(vp, p); h += `<rect class="hd" data-tb="${k}" x="${q[0] - 4}" y="${q[1] - 4}" width="8" height="8"/>`; });
    }
    return h;
  }

  function preview(vp) {
    const d = drawing;
    const pts = [...d.points, ...(d.hover ? [d.hover] : [])];
    if (!pts.length) return '';
    const fake = { id: 'preview', type: d.tool === 'calibrate' || d.tool === 'region' || d.tool === 'zoomrect' || d.tool === 'fiducial' ? (d.tool === 'region' || d.tool === 'zoomrect' ? 'rectangle' : 'line') : d.tool,
      geometry: { points: pts, text_box: d.textBox }, style: { ...S.styleFor(d.tool), dash: d.tool === 'calibrate' || d.tool === 'region' }, review_state: 'draft' };
    if (fake.type === 'callout' && !d.textBox) fake.type = 'line';
    if (MEASURE_TOOLS.has(d.tool) && pts.length >= (d.tool === 'angle' ? 3 : 2)) { try { fake.measure = ui.measureFor(d.tool, d.page, pts); } catch (e) { fake.measure = null; d.err = e.message; } }
    if (pts.length < 2 && !['count', 'note', 'typewriter'].includes(fake.type)) return pts.map((p) => { const q = toPx(vp, p); return `<circle cx="${q[0]}" cy="${q[1]}" r="3" fill="#7c5cff"/>`; }).join('');
    return markupSVG(fake, vp, { ghost: true });
  }

  // ---------------- pointer interaction ----------------
  function hitPage(e) {
    // With pointer capture the event target is the scroller, so find the page under the pointer by position.
    let el = e.target.closest?.('.pr-page');
    if (!el) el = [...scroll.querySelectorAll(':scope > .pr-pages > .pr-page, .pr-page')].find((p) => { const b = p.getBoundingClientRect(); return e.clientX >= b.left && e.clientX <= b.right && e.clientY >= b.top && e.clientY <= b.bottom; });
    if (!el || el.closest('.pr-split')) return null;
    const r = el.getBoundingClientRect();
    const i = +el.dataset.i, vp = vpOf(i);
    const x = e.clientX - r.left, y = e.clientY - r.top;
    return { i, el, vp, px: [x, y], pdf: toPdf(vp, x, y) };
  }
  function constrain(e, a, b) {
    if (!e.shiftKey || !a) return b;
    const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy), ang = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4);
    return [a[0] + L * Math.cos(ang), a[1] + L * Math.sin(ang)];
  }

  function onDown(e) {
    const t = T(); if (!t) return;
    if (e.button === 1 || spaceDown || S.tool === 'pan') { panDrag = { x: e.clientX, y: e.clientY, l: scroll.scrollLeft, t: scroll.scrollTop }; scroll.classList.add('dragging'); scroll.setPointerCapture(e.pointerId); e.preventDefault(); return; }
    if (e.button !== 0) return;
    const h = hitPage(e); if (!h) return;
    const tool = S.tool;
    if (tool === 'text') return;                                    // native text selection
    if (tool === 'zoom') { e.preventDefault(); drawing = { tool: 'zoomrect', page: h.i, points: [h.pdf], start: h.px, e }; return; }
    if (tool === 'select') {
      const hd = e.target.closest('.hd');
      const g = e.target.closest('g.mk');
      if (hd) { const id = [...t.sel][0]; const m = t.markups.get(id); drag = { kind: 'handle', id, k: hd.dataset.h != null ? +hd.dataset.h : null, tb: hd.dataset.tb != null ? +hd.dataset.tb : null, before: ui.snapshot(), m0: JSON.stringify(m) }; scroll.setPointerCapture(e.pointerId); e.preventDefault(); return; }
      if (g) {
        const id = g.dataset.mid;
        if (e.shiftKey) { t.sel.has(id) ? t.sel.delete(id) : t.sel.add(id); } else if (!t.sel.has(id)) { t.sel.clear(); t.sel.add(id); }
        ui.onSelect(); redrawAll();
        const m = t.markups.get(id);
        if (m && !(m.review_state === 'proposed' && false)) { drag = { kind: 'move', start: h.pdf, page: h.i, before: ui.snapshot(), orig: new Map([...t.sel].map((k) => [k, JSON.stringify(t.markups.get(k))])), moved: false }; scroll.setPointerCapture(e.pointerId); }
        e.preventDefault(); return;
      }
      if (t.sel.size) { t.sel.clear(); ui.onSelect(); redrawAll(); }
      return;
    }
    e.preventDefault();
    const p = h.pdf;
    if (drawing && drawing.page !== h.i) { ui.toast('Finish or cancel the markup on page ' + (drawing.page + 1) + ' first (Enter / Esc).', true); return; }
    if (tool === 'count') {
      if (!drawing) drawing = { tool, page: h.i, points: [] };
      drawing.points.push(p); drawOverlay(h.i); ui.onStatus(); return;
    }
    if (tool === 'note' || tool === 'typewriter') { finish({ tool, page: h.i, points: [p] }); return; }
    if (tool === 'pen') { drawing = { tool, page: h.i, points: [p] }; scroll.setPointerCapture(e.pointerId); return; }
    if (tool === 'callout') {
      if (!drawing) { drawing = { tool, page: h.i, points: [p], stage: 'tip' }; drawOverlay(h.i); return; }
      if (drawing.stage === 'tip') { drawing.stage = 'box'; drawing.boxStart = p; drawing.textBox = [p, p]; drawing.dragging = true; scroll.setPointerCapture(e.pointerId); return; }
    }
    if (tool === 'cloudplus' && drawing?.stage === 'box') { drawing.boxStart = p; drawing.textBox = [p, p]; drawing.dragging = true; scroll.setPointerCapture(e.pointerId); return; }
    if (TWO_POINT.has(tool)) {
      if (!drawing) { drawing = { tool, page: h.i, points: [p], dragging: true, downPx: h.px }; scroll.setPointerCapture(e.pointerId); }
      else { drawing.points.push(constrain(e, drawing.points[0], p)); finish(drawing); }
      return;
    }
    if (MULTI.has(tool) || tool === 'angle') {
      if (!drawing) drawing = { tool, page: h.i, points: [] };
      const last = drawing.points[drawing.points.length - 1];
      drawing.points.push(constrain(e, last, p));
      if (tool === 'angle' && drawing.points.length === 3) finish(drawing); else drawOverlay(h.i);
      ui.onStatus();
    }
  }

  function onMove(e) {
    const t = T(); if (!t) return;
    if (panDrag) { scroll.scrollLeft = panDrag.l - (e.clientX - panDrag.x); scroll.scrollTop = panDrag.t - (e.clientY - panDrag.y); return; }
    if (drag) {
      const el = pageEl(drag.page ?? t.markups.get(drag.id)?.page); if (!el) return;
      const r = el.getBoundingClientRect(); const i = +el.dataset.i; const vp = vpOf(i);
      const p = toPdf(vp, e.clientX - r.left, e.clientY - r.top);
      if (drag.kind === 'move') {
        const dx = p[0] - drag.start[0], dy = p[1] - drag.start[1];
        if (Math.hypot(dx, dy) * vp.scale > 2) drag.moved = true;
        if (!drag.moved) return;
        for (const [id, js] of drag.orig) { const o = JSON.parse(js); const m = t.markups.get(id); m.geometry.points = o.geometry.points.map((q) => [q[0] + dx, q[1] + dy]); if (o.geometry.text_box) m.geometry.text_box = o.geometry.text_box.map((q) => [q[0] + dx, q[1] + dy]); }
      } else {
        const m = t.markups.get(drag.id);
        if (drag.tb != null) m.geometry.text_box[drag.tb] = p; else m.geometry.points[drag.k] = p;
      }
      drawOverlay(i); return;
    }
    if (!drawing) return;
    const h = hitPage(e); if (!h || h.i !== drawing.page) return;
    const last = drawing.points[drawing.points.length - 1];
    if (drawing.tool === 'pen' && e.buttons) { if (Math.hypot(h.pdf[0] - last[0], h.pdf[1] - last[1]) * h.vp.scale > 2) drawing.points.push(h.pdf); }
    else if (drawing.textBox && drawing.dragging) drawing.textBox = [drawing.boxStart, h.pdf];
    else drawing.hover = constrain(e, last, h.pdf);
    drawOverlay(drawing.page);
    ui.onStatus(drawing.err);
  }

  function onUp(e) {
    const t = T(); if (!t) return;
    if (panDrag) { panDrag = null; scroll.classList.remove('dragging'); return; }
    if (drag) {
      const d = drag; drag = null;
      const changed = d.kind === 'handle' ? JSON.stringify(t.markups.get(d.id)) !== d.m0 : d.moved;
      if (changed) { for (const id of (d.kind === 'move' ? d.orig.keys() : [d.id])) ui.remeasure(t.markups.get(id)); ui.commit(d.before, 'edit geometry'); }
      redrawAll(); return;
    }
    if (!drawing) return;
    const h = hitPage(e);
    if (drawing.tool === 'pen') { if (drawing.points.length > 1) finish(drawing); else { drawing = null; } return; }
    if (drawing.textBox && drawing.dragging) {
      drawing.dragging = false;
      const [a, b] = drawing.textBox;
      if (Math.hypot(b[0] - a[0], b[1] - a[1]) < 8) drawing.textBox = [a, [a[0] + 160, a[1] - 48]];
      finish(drawing); return;
    }
    if (drawing.dragging && h && h.i === drawing.page) {
      drawing.dragging = false;
      if (Math.hypot(h.px[0] - drawing.downPx[0], h.px[1] - drawing.downPx[1]) > 4) {
        drawing.points.push(constrain(e, drawing.points[0], h.pdf));
        if (drawing.tool === 'zoomrect') return zoomTo(drawing);
        finish(drawing);
      } else if (drawing.tool === 'zoomrect') { const k = e.altKey ? 1 / 1.4 : 1.4; const z = drawing; drawing = null; zoomAt(k, z.e); }
      else if (['textbox', 'stamp'].includes(drawing.tool)) { const a = drawing.points[0]; drawing.points.push([a[0] + (drawing.tool === 'stamp' ? 170 : 180), a[1] - (drawing.tool === 'stamp' ? 44 : 50)]); finish(drawing); }
    }
  }

  function onDbl(e) {
    if (drawing && (MULTI.has(drawing.tool))) { e.preventDefault(); drawing.points.pop(); finishMulti(); return; }
    const g = e.target.closest?.('g.mk');
    if (g && S.tool === 'select') ui.editText(g.dataset.mid);
  }

  function finishMulti() {
    if (!drawing) return;
    const d = drawing;
    const dedup = d.points.filter((p, k, a) => !k || Math.hypot(p[0] - a[k - 1][0], p[1] - a[k - 1][1]) > 0.01);
    d.points = dedup;
    const need = CLOSED.has(d.tool) ? 3 : (d.tool === 'count' ? 1 : 2);
    if (d.points.length < need) { ui.toast(`${d.tool} needs at least ${need} points`, true); cancel(); return; }
    if (d.tool === 'cloudplus' && !d.textBox) { d.stage = 'box'; d.hover = null; ui.toast('Cloud+: now drag the comment box'); drawOverlay(d.page); return; }
    finish(d);
  }

  function finish(d) {
    drawing = null;
    if (d.tool === 'calibrate') { redrawAll(); return ui.calibratePicked(d.page, d.points); }
    if (d.tool === 'region') { redrawAll(); return ui.regionPicked(d.page, d.points); }
    if (d.tool === 'fiducial') { redrawAll(); return ui.fiducialPicked?.(d.page, d.points); }
    if (d.tool === 'snapshot') { redrawAll(); return ui.snapshotTaken(d.page, d.points, vpOf(d.page)); }
    ui.create(d.tool, d.page, d.points, d.textBox);
    redrawAll();
  }
  function cancel() { const p = drawing?.page; drawing = null; if (p != null) drawOverlay(p); ui.onStatus(); }
  function keyFinish(key) {
    if (!drawing) return false;
    if (key === 'Escape') { cancel(); return true; }
    if (key === 'Enter') { if (drawing.tool === 'count' || MULTI.has(drawing.tool)) finishMulti(); return true; }
    if (key === 'Backspace' && drawing.points.length > 1) { drawing.points.pop(); drawOverlay(drawing.page); return true; }
    return false;
  }

  // ---------------- navigation / zoom ----------------
  function currentPage() {
    const t = T(); if (!t || !pagesEl) return 0;
    const mid = scroll.getBoundingClientRect().top + scroll.clientHeight / 3;
    for (const el of pagesEl.children) { const r = el.getBoundingClientRect(); if (r.bottom >= mid) return +el.dataset.i; }
    return t.pages.length - 1;
  }
  function goto(i, pdfPoint, offset) {
    const t = T(); if (!t) return;
    i = Math.max(0, Math.min(t.pages.length - 1, i | 0));
    const el = pageEl(i); if (!el) return;
    if (pdfPoint) {
      const q = toPx(vpOf(i), pdfPoint);
      scroll.scrollTop = el.offsetTop + q[1] - (offset ? offset[1] : scroll.clientHeight / 2);
      scroll.scrollLeft = el.offsetLeft + q[0] - (offset ? offset[0] : scroll.clientWidth / 2);
    } else { scroll.scrollTop = el.offsetTop - 10; }
    ui.onScroll?.(i);
  }
  function anchor() {
    const i = currentPage(); const el = pageEl(i); if (!el) return null;
    const off = [scroll.clientWidth / 2, scroll.clientHeight / 2];
    const sr = scroll.getBoundingClientRect(), r = el.getBoundingClientRect();
    return { page: i, point: toPdf(vpOf(i), sr.left + off[0] - r.left, sr.top + off[1] - r.top), offset: off };
  }
  async function setScale(s, keep = anchor()) { const t = T(); if (!t) return; t.scale = Math.max(0.1, Math.min(16, s)); await layout(keep); ui.onStatus(); }
  async function zoomAt(k, e) {
    const t = T(); if (!t) return;
    let keep = anchor();
    if (e) { const h = hitPage(e); if (h) { const sr = scroll.getBoundingClientRect(); keep = { page: h.i, point: h.pdf, offset: [e.clientX - sr.left, e.clientY - sr.top] }; } }
    await setScale(t.scale * k, keep);
  }
  async function zoomTo(d) {
    drawing = null; const t = T();
    const [a, b] = d.points; const vp = vpOf(d.page); const pa = toPx(vp, a), pb = toPx(vp, b);
    const w = Math.abs(pb[0] - pa[0]), h = Math.abs(pb[1] - pa[1]); if (w < 4 || h < 4) return;
    const k = Math.min(scroll.clientWidth / w, scroll.clientHeight / h) * 0.95;
    await setScale(t.scale * k, { page: d.page, point: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] });
  }
  async function fit(kind) {
    const t = T(); if (!t) return;
    const i = currentPage(); const pg = t.pages[i]; await ensureProxies(t);
    const v1 = pg.proxy.getViewport({ scale: 1, rotation: ((pg.rotate || 0) + t.rot) % 360 });
    const sw = (scroll.clientWidth - 40) / v1.width, sh = (scroll.clientHeight - 40) / v1.height;
    t.scale = kind === 'width' ? sw : Math.min(sw, sh);
    await layout(); goto(i); ui.onStatus();
  }
  async function rotate(delta) { const t = T(); if (!t) return; const keep = { page: currentPage() }; t.rot = (t.rot + delta + 360) % 360; await layout(); goto(keep.page); ui.onStatus(); }
  function applyToolClass() {
    if (!scroll) return;
    scroll.className = 'pr-scroll tool-' + (S.tool === 'pan' ? 'pan' : S.tool === 'text' ? 'text' : S.tool === 'select' ? 'select' : 'draw');
    scroll.style.cursor = ['select', 'pan', 'text'].includes(S.tool) ? '' : S.tool === 'zoom' ? 'zoom-in' : 'crosshair';
  }
  function setTool(tool) { cancel(); S.tool = tool; applyToolClass(); }
  function isDrawing() { return !!drawing; }
  function drawingInfo() { return drawing ? { tool: drawing.tool, points: drawing.points.length, err: drawing.err } : null; }

  return { mount, layout, redrawAll, drawOverlay, goto, currentPage, setScale, zoomAt, fit, rotate, setTool, cancel, keyFinish, isDrawing, drawingInfo, vpOf, renderPage, applyToolClass, finishMulti };
}
