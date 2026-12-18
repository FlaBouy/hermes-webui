// Purple Rain · revision comparison (deterministic raster pipeline, settings recorded with every result).
// Both pages are rendered at the same resolution, the baseline is registered to the candidate
// (manual 2-point similarity, or a translation search), then dark-pixel differences are found with an
// anti-alias tolerance, grouped into regions and classified added / removed / changed / uncertain.

export const DEFAULTS = Object.freeze({ dpi: 110, dark: 170, tolerancePx: 2, cellPx: 6, minPixels: 24, maxShiftPx: 60, uncertainBelow: 60, registeredAbove: 0.85, textTolPt: 3 });

export async function renderGray(page, scale) {
  const vp = page.getViewport({ scale, rotation: 0 });
  const w = Math.ceil(vp.width), h = Math.ceil(vp.height);
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, w, h);
  await page.render({ canvasContext: ctx, viewport: vp, annotationMode: 0 }).promise;
  return { canvas: c, vp, w, h };
}

function darkMask(canvas, dark) {
  const { width: w, height: h } = canvas;
  const d = canvas.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, w, h).data;
  const m = new Uint8Array(w * h);
  for (let i = 0, j = 0; i < m.length; i++, j += 4) m[i] = (d[j] * 0.299 + d[j + 1] * 0.587 + d[j + 2] * 0.114) < dark ? 1 : 0;
  return m;
}

function dilate(m, w, h, r) {
  if (r <= 0) return m;
  const tmp = new Uint8Array(m.length), out = new Uint8Array(m.length);
  for (let y = 0; y < h; y++) { let run = -1e9; for (let x = 0; x < w; x++) { if (m[y * w + x]) run = x; tmp[y * w + x] = x - run <= r ? 1 : 0; } run = 1e9; for (let x = w - 1; x >= 0; x--) { if (m[y * w + x]) run = x; if (run - x <= r) tmp[y * w + x] = 1; } }
  for (let x = 0; x < w; x++) { let run = -1e9; for (let y = 0; y < h; y++) { if (tmp[y * w + x]) run = y; out[y * w + x] = y - run <= r ? 1 : 0; } run = 1e9; for (let y = h - 1; y >= 0; y--) { if (tmp[y * w + x]) run = y; if (run - y <= r) out[y * w + x] = 1; } }
  return out;
}

// Similarity transform mapping baseline points -> candidate points from two pairs (exact), residual from extra pairs.
export function similarityFrom(pairs) {
  if (pairs.length < 2) throw new Error('two point pairs needed');
  const [[a1, b1], [a2, b2]] = pairs;
  const va = [a2[0] - a1[0], a2[1] - a1[1]], vb = [b2[0] - b1[0], b2[1] - b1[1]];
  const la = Math.hypot(...va), lb = Math.hypot(...vb);
  if (!(la > 1e-6)) throw new Error('baseline points coincide');
  const s = lb / la, th = Math.atan2(vb[1], vb[0]) - Math.atan2(va[1], va[0]);
  const c = s * Math.cos(th), si = s * Math.sin(th);
  const tx = b1[0] - (c * a1[0] - si * a1[1]), ty = b1[1] - (si * a1[0] + c * a1[1]);
  const m = [c, si, -si, c, tx, ty];
  const ap = (p) => [m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5]];
  const extra = pairs.slice(2).map(([a, b]) => Math.hypot(ap(a)[0] - b[0], ap(a)[1] - b[1]));
  return { matrix: m, scale: s, rotationDeg: th * 180 / Math.PI, residual: extra.length ? Math.max(...extra) : null, checkPairs: extra.length };
}

// Translation search on downsampled dark masks (coarse to fine). Returns shift in pixels of the shared raster.
export function searchTranslation(baseMask, newMask, w, h, maxShift) {
  const f = 4, W = Math.floor(w / f), H = Math.floor(h / f);
  const down = (m) => { const o = new Uint8Array(W * H); for (let y = 0; y < H * f; y++) for (let x = 0; x < W * f; x++) if (m[y * w + x]) o[Math.floor(y / f) * W + Math.floor(x / f)] = 1; return o; };
  const A = down(baseMask), B = down(newMask);
  const score = (dx, dy, a, b, ww, hh, step = 1) => { let s = 0; for (let y = 0; y < hh; y += step) { const yy = y - dy; if (yy < 0 || yy >= hh) continue; for (let x = 0; x < ww; x += step) { const xx = x - dx; if (xx < 0 || xx >= ww) continue; if (a[yy * ww + xx] && b[y * ww + x]) s++; } } return s; };
  let best = [0, 0], bs = -1; const R = Math.ceil(maxShift / f);
  for (let dy = -R; dy <= R; dy++) for (let dx = -R; dx <= R; dx++) { const s = score(dx, dy, A, B, W, H, 2); if (s > bs) { bs = s; best = [dx, dy]; } }
  let fb = [best[0] * f, best[1] * f], fs = -1;
  for (let dy = fb[1] - f; dy <= fb[1] + f; dy++) for (let dx = fb[0] - f; dx <= fb[0] + f; dx++) { const s = score(dx, dy, baseMask, newMask, w, h, 3); if (s > fs) { fs = s; best = [dx, dy]; } }
  const totalB = newMask.reduce((a, v) => a + v, 0) / 9;
  return { dx: best[0], dy: best[1], overlap: totalB ? fs / totalB : 0 };
}

// Main entry. base/cand: {page (pdf.js), pdfToPx(vp)} ; transform: null | {kind:'similarity', matrix (pdf space)} | {kind:'auto'}
export async function compare(basePage, candPage, opts = {}) {
  const o = { ...DEFAULTS, ...opts };
  const scale = o.dpi / 72;
  const A = await renderGray(basePage, scale), B = await renderGray(candPage, scale);
  const w = B.w, h = B.h;
  // place the baseline in the candidate raster
  const placed = document.createElement('canvas'); placed.width = w; placed.height = h;
  const pc = placed.getContext('2d', { willReadFrequently: true });
  pc.fillStyle = '#fff'; pc.fillRect(0, 0, w, h);
  let registration = { kind: 'none', registered: false, residualPt: null };
  let shift = [0, 0];
  if (o.transform?.kind === 'similarity') {
    // pdf-space matrix M: base pdf -> cand pdf. pixel(cand) = Vb * M * inv(Va) * pixel(base)
    const inv = (m) => { const d = m[0] * m[3] - m[1] * m[2]; return [m[3] / d, -m[1] / d, -m[2] / d, m[0] / d, (m[2] * m[5] - m[3] * m[4]) / d, (m[1] * m[4] - m[0] * m[5]) / d]; };
    const mul = (p, q) => [p[0] * q[0] + p[2] * q[1], p[1] * q[0] + p[3] * q[1], p[0] * q[2] + p[2] * q[3], p[1] * q[2] + p[3] * q[3], p[0] * q[4] + p[2] * q[5] + p[4], p[1] * q[4] + p[3] * q[5] + p[5]];
    const T = mul(B.vp.transform, mul(o.transform.matrix, inv(A.vp.transform)));
    pc.setTransform(T[0], T[1], T[2], T[3], T[4], T[5]); pc.drawImage(A.canvas, 0, 0); pc.setTransform(1, 0, 0, 1, 0, 0);
    registration = { kind: 'manual 2-point similarity', registered: o.transform.residual != null && o.transform.residual <= 2, residualPt: o.transform.residual,
      note: o.transform.residual == null ? 'No check pair given: registration is unverified.' : `Check-pair residual ${o.transform.residual.toFixed(2)} pt` };
  } else if (o.transform?.kind === 'auto') {
    const am = darkMask(A.canvas, o.dark), bm = darkMask(B.canvas, o.dark);
    const pad = document.createElement('canvas'); pad.width = w; pad.height = h; const px = pad.getContext('2d', { willReadFrequently: true });
    px.fillStyle = '#fff'; px.fillRect(0, 0, w, h); px.drawImage(A.canvas, 0, 0);
    const t = searchTranslation(darkMask(pad, o.dark), bm, w, h, o.maxShiftPx);
    pc.drawImage(A.canvas, t.dx, t.dy);
    shift = [t.dx, t.dy];
    registration = { kind: 'auto translation search', registered: null, dxPt: t.dx / scale, dyPt: -t.dy / scale, residualPt: null };
    void am;
  } else {
    pc.drawImage(A.canvas, 0, 0);
    registration.note = 'No registration: pages are compared as rendered. Treat differences as unverified.';
  }
  const am = darkMask(placed, o.dark), bm = darkMask(B.canvas, o.dark);
  const ad = dilate(am, w, h, o.tolerancePx), bd = dilate(bm, w, h, o.tolerancePx);
  // Registration score on the full raster: share of the candidate's ink that lands on (tolerance-dilated) baseline ink.
  let inkB = 0, hitB = 0; for (let i = 0; i < w * h; i++) if (bm[i]) { inkB++; if (ad[i]) hitB++; }
  const overlap = inkB ? hitB / inkB : 0;
  registration.overlap = overlap;
  if (registration.kind === 'auto translation search') {
    registration.registered = overlap >= o.registeredAbove;
    registration.note = `Shift ${registration.dxPt.toFixed(2)}, ${registration.dyPt.toFixed(2)} pt; ${(overlap * 100).toFixed(1)}% of current ink matches the baseline` + (registration.registered ? '' : ` — below ${(o.registeredAbove * 100).toFixed(0)}%, treat as unregistered`);
  } else if (registration.note) registration.note += ` · ${(overlap * 100).toFixed(1)}% of current ink matches the baseline`;
  const removed = new Uint8Array(w * h), added = new Uint8Array(w * h);
  let nr = 0, na = 0;
  for (let i = 0; i < w * h; i++) { if (am[i] && !bd[i]) { removed[i] = 1; nr++; } if (bm[i] && !ad[i]) { added[i] = 1; na++; } }
  // group by cells
  const C = o.cellPx, CW = Math.ceil(w / C), CH = Math.ceil(h / C);
  const cr = new Uint32Array(CW * CH), ca = new Uint32Array(CW * CH);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const i = y * w + x; if (removed[i]) cr[Math.floor(y / C) * CW + Math.floor(x / C)]++; if (added[i]) ca[Math.floor(y / C) * CW + Math.floor(x / C)]++; }
  const seen = new Uint8Array(CW * CH), regions = [];
  for (let s = 0; s < CW * CH; s++) {
    if (seen[s] || !(cr[s] + ca[s])) continue;
    const q = [s]; seen[s] = 1; let x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1, sr = 0, sa = 0;
    while (q.length) {
      const c = q.pop(), cx = c % CW, cy = Math.floor(c / CW);
      x0 = Math.min(x0, cx); y0 = Math.min(y0, cy); x1 = Math.max(x1, cx); y1 = Math.max(y1, cy); sr += cr[c]; sa += ca[c];
      for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) { const nx = cx + dx, ny = cy + dy; if (nx < 0 || ny < 0 || nx >= CW || ny >= CH) continue; const n = ny * CW + nx; if (!seen[n] && cr[n] + ca[n]) { seen[n] = 1; q.push(n); } }
    }
    const px = sr + sa;
    if (px < o.minPixels) continue;
    const kind = px < o.uncertainBelow || !registration.registered ? (sr && sa ? 'changed' : sa ? 'added' : 'removed') : (sr && sa ? 'changed' : sa ? 'added' : 'removed');
    const certain = px >= o.uncertainBelow && registration.registered;
    const bbPx = [x0 * C, y0 * C, Math.min(w, (x1 + 1) * C), Math.min(h, (y1 + 1) * C)];
    const p1 = B.vp.convertToPdfPoint(bbPx[0], bbPx[3]), p2 = B.vp.convertToPdfPoint(bbPx[2], bbPx[1]);
    regions.push({ kind, source: 'raster', classification: certain ? `graphics ${kind}` : 'uncertain', pixels: { removed: sr, added: sa }, bbox_px: bbPx,
      bbox_pdf: [Math.min(p1[0], p2[0]), Math.min(p1[1], p2[1]), Math.max(p1[0], p2[0]), Math.max(p1[1], p2[1])], disposition: '' });
  }
  regions.sort((a, b) => (b.pixels.removed + b.pixels.added) - (a.pixels.removed + a.pixels.added));
  // Text layer diff (exact for vector drawings; a scanned page has no text layer and is covered by the raster diff only).
  const mapBase = (pt) => {
    if (o.transform?.kind === 'similarity') { const m = o.transform.matrix; return [m[0] * pt[0] + m[2] * pt[1] + m[4], m[1] * pt[0] + m[3] * pt[1] + m[5]]; }
    const q = A.vp.convertToViewportPoint(pt[0], pt[1]); return B.vp.convertToPdfPoint(q[0] + shift[0], q[1] + shift[1]);
  };
  const items = async (page) => (await page.getTextContent()).items.filter((it) => it.str && it.str.trim()).map((it) => {
    const [a, b, c, d, e, f] = it.transform; const hgt = Math.hypot(c, d) || it.height || 8; const ang = Math.atan2(b, a);
    const wd = it.width || it.str.length * hgt * 0.5;
    const pts = [[e, f], [e + wd * Math.cos(ang), f + wd * Math.sin(ang)], [e - hgt * Math.sin(ang), f + hgt * Math.cos(ang)], [e + wd * Math.cos(ang) - hgt * Math.sin(ang), f + wd * Math.sin(ang) + hgt * Math.cos(ang)]];
    return { str: it.str.trim(), pts };
  });
  const bb = (pts) => [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))];
  const TA = (await items(basePage)).map((t) => ({ ...t, box: bb(t.pts.map(mapBase)) })), TB = (await items(candPage)).map((t) => ({ ...t, box: bb(t.pts) }));
  const near = (p, q) => Math.abs(p.box[0] - q.box[0]) <= o.textTolPt && Math.abs(p.box[1] - q.box[1]) <= o.textTolPt;
  const overlaps = (p, q) => !(p.box[2] < q.box[0] - o.textTolPt || q.box[2] < p.box[0] - o.textTolPt || p.box[3] < q.box[1] - o.textTolPt || q.box[3] < p.box[1] - o.textTolPt);
  const usedA = new Set(), usedB = new Set();
  TB.forEach((tb, j) => { const k = TA.findIndex((ta, i) => !usedA.has(i) && ta.str === tb.str && near(ta, tb)); if (k >= 0) { usedA.add(k); usedB.add(j); } });
  const textChanges = [];
  TB.forEach((tb, j) => {
    if (usedB.has(j)) return;
    const k = TA.findIndex((ta, i) => !usedA.has(i) && overlaps(ta, tb));
    const mv = TA.findIndex((ta, i) => !usedA.has(i) && ta.str === tb.str && Math.hypot(ta.box[0] - tb.box[0], ta.box[1] - tb.box[1]) <= 60);
    if (mv >= 0) { usedA.add(mv); const d = [tb.box[0] - TA[mv].box[0], tb.box[1] - TA[mv].box[1]]; textChanges.push({ kind: 'moved', from: tb.str, to: tb.str, delta: d, box: [Math.min(TA[mv].box[0], tb.box[0]), Math.min(TA[mv].box[1], tb.box[1]), Math.max(TA[mv].box[2], tb.box[2]), Math.max(TA[mv].box[3], tb.box[3])] }); return; }
    if (k >= 0) { usedA.add(k); textChanges.push({ kind: 'changed', from: TA[k].str, to: tb.str, box: [Math.min(TA[k].box[0], tb.box[0]), Math.min(TA[k].box[1], tb.box[1]), Math.max(TA[k].box[2], tb.box[2]), Math.max(TA[k].box[3], tb.box[3])] }); }
    else textChanges.push({ kind: 'added', to: tb.str, box: tb.box });
  });
  TA.forEach((ta, i) => { if (!usedA.has(i)) textChanges.push({ kind: 'removed', from: ta.str, box: ta.box }); });
  for (const tc of textChanges) {
    const p1 = B.vp.convertToViewportPoint(tc.box[0], tc.box[1]), p2 = B.vp.convertToViewportPoint(tc.box[2], tc.box[3]);
    const bbPx = [Math.max(0, Math.floor(Math.min(p1[0], p2[0])) - 2), Math.max(0, Math.floor(Math.min(p1[1], p2[1])) - 2), Math.min(w, Math.ceil(Math.max(p1[0], p2[0])) + 2), Math.min(h, Math.ceil(Math.max(p1[1], p2[1])) + 2)];
    const what = tc.kind === 'moved' ? `text moved “${tc.to}” (${tc.delta[0] >= 0 ? '+' : ''}${tc.delta[0].toFixed(1)}, ${tc.delta[1] >= 0 ? '+' : ''}${tc.delta[1].toFixed(1)} pt)` : tc.kind === 'changed' ? `text “${tc.from}” → “${tc.to}”` : tc.kind === 'added' ? `text added “${tc.to}”` : `text removed “${tc.from}”`;
    regions.unshift({ kind: tc.kind, source: 'text', classification: registration.registered ? what : `uncertain: ${what}`, text: { from: tc.from ?? null, to: tc.to ?? null },
      pixels: { removed: 0, added: 0 }, bbox_px: bbPx, bbox_pdf: tc.box.map((v) => +v.toFixed(2)), disposition: '' });
  }
  // overlay picture: baseline magenta, candidate cyan, both = dark grey
  const ov = document.createElement('canvas'); ov.width = w; ov.height = h;
  const oc = ov.getContext('2d'); const img = oc.createImageData(w, h);
  for (let i = 0, j = 0; i < w * h; i++, j += 4) {
    if (am[i] && bm[i]) { img.data[j] = 60; img.data[j + 1] = 60; img.data[j + 2] = 70; img.data[j + 3] = 255; }
    else if (am[i]) { img.data[j] = 220; img.data[j + 1] = 30; img.data[j + 2] = 160; img.data[j + 3] = 255; }
    else if (bm[i]) { img.data[j] = 0; img.data[j + 1] = 170; img.data[j + 2] = 220; img.data[j + 3] = 255; }
    else { img.data[j] = img.data[j + 1] = img.data[j + 2] = 255; img.data[j + 3] = 0; }
  }
  oc.putImageData(img, 0, 0);
  return { regions, registration, overlay: ov, candVp: B.vp, baseCanvas: placed, candCanvas: B.canvas,
    params: { ...o, transform: undefined, scale, raster: [w, h], pipeline: 'pdf.js render -> luminance<dark -> dilate(tolerance) -> xor -> cell grouping; plus text-layer diff (string + position within textTolPt)' },
    totals: { removedPx: nr, addedPx: na, textChanges: textChanges.length, regions: regions.length } };
}

export function crop(canvas, bb, pad = 12) {
  const [x0, y0, x1, y1] = bb; const x = Math.max(0, x0 - pad), y = Math.max(0, y0 - pad);
  const w = Math.min(canvas.width - x, x1 - x0 + 2 * pad), h = Math.min(canvas.height - y, y1 - y0 + 2 * pad);
  const c = document.createElement('canvas'); c.width = Math.max(1, w); c.height = Math.max(1, h);
  const ctx = c.getContext('2d'); ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, c.width, c.height);
  ctx.drawImage(canvas, x, y, w, h, 0, 0, w, h);
  return c;
}
