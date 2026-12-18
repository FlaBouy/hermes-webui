// Purple Rain · derivative review PDF (pdf-lib, local) and XFDF interchange. Originals are only read.
import { fmt } from './pr-geometry.js?v=34b2e8dc913e';

const PDFLIB = '/static/vendor/pdf-lib-1.17.1/pdf-lib.esm.min.js';
let L;
async function lib() { if (!L) L = await import(PDFLIB); return L; }

export const WATERMARK = 'REVIEW COPY — NOT FOR CONSTRUCTION';

function hex(c, d = '#d0021b') {
  const m = /^#?([0-9a-f]{6})$/i.exec(c || d) || /^#?([0-9a-f]{6})$/i.exec(d);
  const n = parseInt(m[1], 16);
  return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255];
}
const ansi = (s) => String(s ?? '').replace(/[^\x20-\x7e -ÿ—–‘’“”•]/g, '?');

function wrap(font, text, size, width) {
  const out = [];
  for (const para of ansi(text).split(/\r?\n/)) {
    let line = '';
    for (const w of para.split(' ')) {
      const t = line ? line + ' ' + w : w;
      if (font.widthOfTextAtSize(t, size) > width && line) { out.push(line); line = w; } else line = t;
    }
    out.push(line);
  }
  return out;
}

function cloudOps(pts, r) {
  // scalloped closed outline as SVG path data in PDF space (pdf-lib drawSvgPath flips y; we pass y negated)
  let d = '';
  const n = pts.length;
  // bumps point outward whichever way the outline was drawn (y is negated below, which flips the winding)
  let area2 = 0; for (let i = 0; i < n; i++) { const a = pts[i], b = pts[(i + 1) % n]; area2 += a[0] * b[1] - b[0] * a[1]; }
  const sweep = area2 < 0 ? 1 : 0;
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]); const k = Math.max(1, Math.round(len / (2 * r)));
    for (let j = 0; j < k; j++) {
      const p = [a[0] + (b[0] - a[0]) * j / k, a[1] + (b[1] - a[1]) * j / k];
      const q = [a[0] + (b[0] - a[0]) * (j + 1) / k, a[1] + (b[1] - a[1]) * (j + 1) / k];
      if (!d) d = `M ${p[0]} ${-p[1]}`;
      const rr = Math.max(Math.hypot(q[0] - p[0], q[1] - p[1]) / 2, 0.5);
      d += ` A ${rr} ${rr} 0 0 ${sweep} ${q[0]} ${-q[1]}`;
    }
  }
  return d + ' Z';
}

export function measureLabel(m) {
  const s = m.measure?.server || m.measure;
  if (!s || s.value == null) return '';
  return fmt(s.value, s.unit);
}

// Draw every markup into a copy of the original. Returns {bytes, summaryPages}.
export async function buildDerivative({ original, markups, rev, author = 'Rick', summary = true, watermark = WATERMARK }) {
  const { PDFDocument, StandardFonts, rgb, degrees, LineCapStyle } = await lib();
  const doc = await PDFDocument.load(original, { updateMetadata: false });
  const font = await doc.embedFont(StandardFonts.Helvetica);
  const bold = await doc.embedFont(StandardFonts.HelveticaBold);
  const pages = doc.getPages();
  const now = new Date();
  for (const m of markups) {
    const page = pages[m.page];
    if (!page) continue;
    const st = m.style || {};
    const [r, g, b] = hex(st.color, m.origin === 'biggy' ? '#7c5cff' : '#d0021b');
    const color = rgb(r, g, b);
    const width = Math.max(0.25, +st.width || 1.5);
    const opacity = st.opacity != null ? +st.opacity : 1;
    const fill = st.fill ? rgb(...hex(st.fill)) : undefined;
    const dash = m.review_state === 'proposed' ? [6, 4] : (st.dash ? [6, 4] : undefined);
    const P = m.geometry.points;
    const rot = degrees(page.getRotation().angle || 0);
    const line = (a, c, w = width) => page.drawLine({ start: { x: a[0], y: a[1] }, end: { x: c[0], y: c[1] }, thickness: w, color, opacity, dashArray: dash, lineCap: LineCapStyle.Round });
    const poly = (pts, closed) => { for (let i = 1; i < pts.length; i++) line(pts[i - 1], pts[i]); if (closed && pts.length > 2) line(pts[pts.length - 1], pts[0]); };
    const text = (s, x, y, size = +st.fontSize || 10) => s && page.drawText(ansi(s), { x, y, size, font, color, rotate: rot });
    const arrowHead = (from, to) => {
      const ang = Math.atan2(to[1] - from[1], to[0] - from[0]), L2 = 8 + width * 2;
      for (const s of [-0.45, 0.45]) line(to, [to[0] - L2 * Math.cos(ang + s), to[1] - L2 * Math.sin(ang + s)]);
    };
    const rect = (a, c) => ({ x: Math.min(a[0], c[0]), y: Math.min(a[1], c[1]), w: Math.abs(c[0] - a[0]), h: Math.abs(c[1] - a[1]) });
    const label = measureLabel(m);
    switch (m.type) {
      case 'line': case 'pen': case 'polyline': case 'polylength': poly(P, false); if (label) text(label, P[P.length - 1][0] + 4, P[P.length - 1][1] + 4); break;
      case 'arrow': poly(P, false); arrowHead(P[P.length - 2], P[P.length - 1]); break;
      case 'length': case 'diameter': case 'radius': case 'dimension': {
        line(P[0], P[1]);
        const ang = Math.atan2(P[1][1] - P[0][1], P[1][0] - P[0][0]) + Math.PI / 2;
        for (const p of P) line([p[0] - 5 * Math.cos(ang), p[1] - 5 * Math.sin(ang)], [p[0] + 5 * Math.cos(ang), p[1] + 5 * Math.sin(ang)]);
        text(label || m.text, (P[0][0] + P[1][0]) / 2 + 3, (P[0][1] + P[1][1]) / 2 + 4); break;
      }
      case 'polygon': case 'area': case 'perimeter':
        if (fill || m.type === 'area') page.drawSvgPath('M ' + P.map((p) => `${p[0]} ${-p[1]}`).join(' L ') + ' Z', { x: 0, y: 0, color: fill || color, opacity: 0.15, borderWidth: 0 });
        poly(P, true);
        if (label && m.type === 'perimeter') { const top = P.reduce((a, p) => (p[1] > a[1] ? p : a), P[0]); text(label, top[0], top[1] + 6); }
        else if (label) { const cx = P.reduce((s, p) => s + p[0], 0) / P.length, cy = P.reduce((s, p) => s + p[1], 0) / P.length; text(label, cx - 20, cy); }
        break;
      case 'rectangle': case 'snapshot': { const q = rect(P[0], P[1]); page.drawRectangle({ x: q.x, y: q.y, width: q.w, height: q.h, borderColor: color, borderWidth: width, borderOpacity: opacity, color: fill, opacity: fill ? 0.2 : undefined, borderDashArray: dash }); break; }
      case 'highlight': { const q = rect(P[0], P[1]); page.drawRectangle({ x: q.x, y: q.y, width: q.w, height: q.h, color: rgb(...hex(st.color, '#ffe000')), opacity: 0.35 }); break; }
      case 'ellipse': { const q = rect(P[0], P[1]); page.drawEllipse({ x: q.x + q.w / 2, y: q.y + q.h / 2, xScale: q.w / 2, yScale: q.h / 2, borderColor: color, borderWidth: width, borderOpacity: opacity, color: fill, opacity: fill ? 0.2 : undefined, borderDashArray: dash }); break; }
      case 'cloud': case 'cloudplus': {
        page.drawSvgPath(cloudOps(P, 7), { x: 0, y: 0, borderColor: color, borderWidth: width, borderOpacity: opacity, borderDashArray: dash });
        if (m.type === 'cloudplus' && m.geometry.text_box) {
          const q = rect(...m.geometry.text_box); page.drawRectangle({ x: q.x, y: q.y, width: q.w, height: q.h, borderColor: color, borderWidth: 1, color: rgb(1, 1, 1), opacity: 0.85 });
          line(P[0], [q.x, q.y + q.h / 2], 1);
          wrap(font, m.text, 9, q.w - 6).forEach((s, i) => text(s, q.x + 3, q.y + q.h - 11 - i * 11, 9));
        }
        break;
      }
      case 'textbox': case 'callout': case 'stamp': {
        const box = m.type === 'callout' ? m.geometry.text_box : P.slice(0, 2);
        const q = rect(box[0], box[1]);
        const sz = m.type === 'stamp' ? Math.max(10, Math.min(28, q.h * 0.45)) : (+st.fontSize || 10);
        page.drawRectangle({ x: q.x, y: q.y, width: q.w, height: q.h, borderColor: color, borderWidth: m.type === 'stamp' ? 2.5 : 1, color: m.type === 'stamp' ? undefined : rgb(1, 1, 1), opacity: m.type === 'stamp' ? undefined : 0.85 });
        if (m.type === 'callout') { line(P[0], [q.x + (P[0][0] < q.x ? 0 : q.w), q.y + q.h / 2], 1); arrowHead([q.x, q.y + q.h / 2], P[0]); }
        const f = m.type === 'stamp' ? bold : font;
        wrap(f, m.text, sz, q.w - 6).forEach((s, i) => page.drawText(ansi(s), { x: q.x + 3, y: q.y + q.h - sz - 2 - i * sz * 1.15, size: sz, font: f, color }));
        break;
      }
      case 'typewriter': wrap(font, m.text, +st.fontSize || 11, 1e6).forEach((s, i) => text(s, P[0][0], P[0][1] - i * 13, +st.fontSize || 11)); break;
      case 'note': page.drawRectangle({ x: P[0][0], y: P[0][1] - 14, width: 14, height: 14, color: rgb(1, 0.85, 0.2), borderColor: color, borderWidth: 1 }); break;
      case 'angle': poly(P, false); text(label, P[1][0] + 6, P[1][1] + 6); break;
      case 'count': P.forEach((p, i) => { page.drawCircle({ x: p[0], y: p[1], size: 6, borderColor: color, borderWidth: 1.5 }); text(String(i + 1), p[0] + 7, p[1] + 5, 8); }); break;
      default: poly(P, false);
    }
  }
  // watermark + footer on every original page
  for (const page of pages) {
    const cb = page.getCropBox();
    const size = Math.max(18, Math.min(cb.width, cb.height) / 16);
    const w = bold.widthOfTextAtSize(WATERMARK, size);
    const ang = Math.atan2(cb.height, cb.width);
    page.drawText(WATERMARK, { x: cb.x + cb.width / 2 - (w / 2) * Math.cos(ang), y: cb.y + cb.height / 2 - (w / 2) * Math.sin(ang), size, font: bold,
      color: rgb(0.45, 0.25, 0.85), opacity: 0.18, rotate: degrees(ang * 180 / Math.PI) });
    page.drawText(ansi(`Purple Rain review copy · ${rev.display_name} · ${rev.label} · original sha256 ${rev.sha256.slice(0, 16)} · ${now.toISOString().slice(0, 16).replace('T', ' ')} · ${author}`),
      { x: cb.x + 8, y: cb.y + 6, size: 6, font, color: rgb(0.35, 0.2, 0.7) });
  }
  let summaryPages = 0;
  if (summary) {
    const cols = [['#', 24], ['Pg', 26], ['Subject', 110], ['Label / comment', 300], ['Status', 70], ['Review', 64], ['Author', 60], ['Measurement', 90]];
    const rows = markups.map((m, i) => [String(i + 1), String(m.page + 1), m.subject || m.type, [m.label, m.text].filter(Boolean).join(' — '), m.status || 'None', m.review_state, m.author || '', measureLabel(m)]);
    const per = 34;
    for (let s = 0; s === 0 || s < rows.length; s += per) {
      const page = doc.addPage([792, 612]); summaryPages++;
      page.drawText('MARKUPS SUMMARY', { x: 36, y: 570, size: 14, font: bold, color: rgb(0.35, 0.2, 0.7) });
      page.drawText(ansi(`${rev.display_name} · ${rev.label} · drawing ${rev.drawing_no || '(not set)'} · sha256 ${rev.sha256}`), { x: 36, y: 554, size: 7, font });
      page.drawText(WATERMARK, { x: 520, y: 570, size: 9, font: bold, color: rgb(0.45, 0.25, 0.85) });
      let x = 36, y = 530;
      for (const [h, w] of cols) { page.drawText(h, { x, y, size: 8, font: bold }); x += w; }
      for (const r of rows.slice(s, s + per)) {
        y -= 14; x = 36;
        r.forEach((v, i) => { const w = cols[i][1]; let t = ansi(v); while (t && font.widthOfTextAtSize(t, 8) > w - 4) t = t.slice(0, -1); page.drawText(t, { x, y, size: 8, font }); x += w; });
      }
      if (!rows.length) page.drawText('No markups on this revision.', { x: 36, y: 500, size: 9, font });
    }
  }
  doc.setTitle(`${rev.display_name} — review copy`);
  doc.setProducer('Purple Rain (pdf-lib 1.17.1)');
  doc.setSubject(WATERMARK);
  return { bytes: await doc.save(), summaryPages };
}

// ---------- XFDF (standard annotation interchange) ----------
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' }[c]));
const pdfDate = (iso) => { const d = new Date(iso || Date.now()); const p = (n) => String(n).padStart(2, '0'); return `D:${d.getUTCFullYear()}${p(d.getUTCMonth() + 1)}${p(d.getUTCDate())}${p(d.getUTCHours())}${p(d.getUTCMinutes())}${p(d.getUTCSeconds())}Z`; };
const XMAP = { rectangle: 'square', snapshot: 'square', highlight: 'square', ellipse: 'circle', line: 'line', arrow: 'line', length: 'line', dimension: 'line', diameter: 'line', radius: 'line',
  polyline: 'polyline', polylength: 'polyline', angle: 'polyline', polygon: 'polygon', area: 'polygon', perimeter: 'polygon', cloud: 'polygon', cloudplus: 'polygon', pen: 'ink',
  textbox: 'freetext', callout: 'freetext', typewriter: 'freetext', stamp: 'freetext', note: 'text', count: 'polyline' };

export function toXFDF(markups, fileName) {
  const items = markups.map((m) => {
    const tag = XMAP[m.type] || 'polyline';
    const P = m.geometry.points; const pts = m.type === 'callout' ? [...P, ...(m.geometry.text_box || [])] : P;
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const rect = [Math.min(...xs) - 2, Math.min(...ys) - 2, Math.max(...xs) + 2, Math.max(...ys) + (m.type === 'note' || m.type === 'typewriter' ? 14 : 2)].map((v) => v.toFixed(3)).join(',');
    const a = `page="${m.page}" rect="${rect}" color="${esc(m.style?.color || '#d0021b')}" name="${esc(m.id)}" title="${esc(m.author || '')}" subject="${esc(m.subject || '')}" date="${pdfDate(m.updated)}" creationdate="${pdfDate(m.created)}"${m.style?.width ? ` width="${m.style.width}"` : ''}`;
    const contents = `<contents>${esc([m.label, m.text, measureLabel(m)].filter(Boolean).join(' — '))}</contents>`;
    const pr = `<!-- purple-rain type="${esc(m.type)}" status="${esc(m.status)}" review="${esc(m.review_state)}" -->`;
    if (tag === 'line') return `<line ${a} start="${P[0][0]},${P[0][1]}" end="${P[1][0]},${P[1][1]}"${m.type === 'arrow' ? ' head="None" tail="OpenArrow"' : ''}>${contents}${pr}</line>`;
    if (tag === 'polyline' || tag === 'polygon') return `<${tag} ${a}>${contents}<vertices>${P.map((p) => `${p[0]},${p[1]}`).join(';')}</vertices>${pr}</${tag}>`;
    if (tag === 'ink') return `<ink ${a}>${contents}<inklist><gesture>${P.map((p) => `${p[0]},${p[1]}`).join(';')}</gesture></inklist>${pr}</ink>`;
    return `<${tag} ${a}>${contents}${pr}</${tag}>`;
  });
  return `<?xml version="1.0" encoding="UTF-8"?>\n<xfdf xmlns="http://ns.adobe.com/xfdf/" xml:space="preserve">\n<f href="${esc(fileName)}"/>\n<annots>\n${items.join('\n')}\n</annots>\n</xfdf>\n`;
}

export function fromXFDF(text, pageCount) {
  const xml = new DOMParser().parseFromString(text, 'application/xml');
  if (xml.querySelector('parsererror')) throw new Error('XFDF could not be read');
  const nums = (s) => String(s || '').split(/[;,\s]+/).filter(Boolean).map(Number);
  const pairs = (s) => { const n = nums(s); const o = []; for (let i = 0; i + 1 < n.length; i += 2) o.push([n[i], n[i + 1]]); return o; };
  const out = [], skipped = [];
  for (const el of xml.querySelectorAll('annots > *')) {
    const tag = el.localName, page = +el.getAttribute('page');
    if (!(page >= 0 && page < pageCount)) { skipped.push(tag + ': page out of range'); continue; }
    const r = nums(el.getAttribute('rect'));
    const base = { page, text: el.querySelector('contents')?.textContent || '', subject: el.getAttribute('subject') || 'Imported', style: { color: /^#[0-9a-f]{6}$/i.test(el.getAttribute('color') || '') ? el.getAttribute('color') : '#d0021b', width: +el.getAttribute('width') || 1.5 } };
    let m = null;
    if (tag === 'square' && r.length === 4) m = { type: 'rectangle', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
    else if (tag === 'circle' && r.length === 4) m = { type: 'ellipse', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
    else if (tag === 'line') m = { type: el.getAttribute('tail') && el.getAttribute('tail') !== 'None' ? 'arrow' : 'line', geometry: { points: [pairs(el.getAttribute('start'))[0], pairs(el.getAttribute('end'))[0]] } };
    else if (tag === 'polyline' || tag === 'polygon') m = { type: tag, geometry: { points: pairs(el.querySelector('vertices')?.textContent) } };
    else if (tag === 'ink') m = { type: 'pen', geometry: { points: pairs(el.querySelector('gesture')?.textContent) } };
    else if (tag === 'freetext' && r.length === 4) m = { type: 'textbox', geometry: { points: [[r[0], r[1]], [r[2], r[3]]] } };
    else if (tag === 'text' && r.length === 4) m = { type: 'note', geometry: { points: [[r[0], r[3]]] } };
    if (!m || !m.geometry.points.length || m.geometry.points.some((p) => !p || !p.every(Number.isFinite))) { skipped.push(tag + ': unsupported or malformed'); continue; }
    out.push({ ...base, ...m });
  }
  return { markups: out, skipped };
}
