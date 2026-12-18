// Purple Rain · pure geometry and measurement core (no DOM, no network).
// Canonical coordinates are PDF user-space points of the page as PDF.js reports them
// (unrotated page frame, view-box origin included). Screen pixels are never stored.
// Mirrored by api/purple_rain.py::measure() so a second, independent implementation
// can check every stored measurement (CA: the generator is not its own judge).

export const UNITS = Object.freeze({
  // base unit: millimetre
  mm: 1, cm: 10, m: 1000, in: 25.4, ft: 304.8, yd: 914.4,
});
export const PT_PER_INCH = 72;

const finite = (n) => typeof n === 'number' && Number.isFinite(n);
const ptOk = (p) => Array.isArray(p) && p.length === 2 && finite(p[0]) && finite(p[1]);

export function dist(a, b) { return Math.hypot(b[0] - a[0], b[1] - a[1]); }

export function polylineLength(pts) {
  let s = 0;
  for (let i = 1; i < pts.length; i++) s += dist(pts[i - 1], pts[i]);
  return s;
}

export function polygonArea(pts) {           // shoelace, absolute
  let a = 0;
  for (let i = 0, n = pts.length; i < n; i++) {
    const p = pts[i], q = pts[(i + 1) % n];
    a += p[0] * q[1] - q[0] * p[1];
  }
  return Math.abs(a) / 2;
}

export function polygonPerimeter(pts) {
  return polylineLength(pts) + (pts.length > 2 ? dist(pts[pts.length - 1], pts[0]) : 0);
}

function segIntersect(a, b, c, d) {
  const o = (p, q, r) => Math.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]));
  const o1 = o(a, b, c), o2 = o(a, b, d), o3 = o(c, d, a), o4 = o(c, d, b);
  return o1 !== o2 && o3 !== o4 && o1 !== 0 && o2 !== 0 && o3 !== 0 && o4 !== 0;
}

export function selfIntersects(pts) {
  const n = pts.length;
  if (n < 4) return false;
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n];
    for (let j = i + 1; j < n; j++) {
      if (Math.abs(i - j) <= 1 || (i === 0 && j === n - 1)) continue;
      if (segIntersect(a, b, pts[j], pts[(j + 1) % n])) return true;
    }
  }
  return false;
}

// Angle at vertex b between rays b->a and b->c, degrees in [0,180].
export function angleDeg(a, b, c) {
  const v1 = [a[0] - b[0], a[1] - b[1]], v2 = [c[0] - b[0], c[1] - b[1]];
  const n1 = Math.hypot(...v1), n2 = Math.hypot(...v2);
  if (!(n1 > 0 && n2 > 0)) throw new Error('angle_zero_ray');
  const cos = Math.max(-1, Math.min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)));
  return Math.acos(cos) * 180 / Math.PI;
}

// Two-point calibration: real length L (in `unit`) between canonical points p1,p2.
// Returns scale in millimetres per PDF point.
export function calibrate(p1, p2, length, unit) {
  if (!ptOk(p1) || !ptOk(p2)) throw new Error('calibration_points_invalid');
  if (!(unit in UNITS)) throw new Error('calibration_unit_unknown');
  if (!finite(length) || length <= 0) throw new Error('calibration_length_invalid');
  const d = dist(p1, p2);
  if (!(d > 1e-6)) throw new Error('calibration_zero_baseline');
  return (length * UNITS[unit]) / d;
}

// Scale from a drawing ratio, e.g. 1:50 (paper mm -> real mm) or 1/4" = 1'-0".
export function scaleFromRatio(paper, paperUnit, real, realUnit) {
  if (![paper, real].every((x) => finite(x) && x > 0)) throw new Error('ratio_invalid');
  const mmPerPaperMm = (real * UNITS[realUnit]) / (paper * UNITS[paperUnit]);
  return mmPerPaperMm * (25.4 / PT_PER_INCH);       // per PDF point (1/72 in on paper)
}

export function inRegion(region, p) {
  if (!region) return true;
  const [x0, y0, x1, y1] = region;
  return p[0] >= Math.min(x0, x1) && p[0] <= Math.max(x0, x1) && p[1] >= Math.min(y0, y1) && p[1] <= Math.max(y0, y1);
}

// Pick the calibration that governs ALL points; refuse a measurement that spans regions.
export function governingCalibration(calibs, pts) {
  const regional = calibs.filter((c) => c.region);
  for (const c of regional) if (pts.every((p) => inRegion(c.region, p))) return c;
  if (regional.some((c) => pts.some((p) => inRegion(c.region, p)))) throw new Error('calibration_region_mismatch');
  return calibs.find((c) => !c.region) || null;
}

// Measurement: kind in length|polylength|area|perimeter|angle|count|diameter|radius.
// Returns {value, unit, raw, rawUnit, calibrated}. Uncalibrated -> PDF points only (never real units).
export function measure(kind, pts, cal, displayUnit) {
  if (!Array.isArray(pts) || !pts.every(ptOk)) throw new Error('geometry_invalid');
  const s = cal ? cal.scale : null;                                  // mm per pt
  const out = (raw, power, rawUnit) => {
    if (s == null) return { value: raw, unit: rawUnit, raw, rawUnit, calibrated: false };
    const u = displayUnit && UNITS[displayUnit] ? displayUnit : cal.unit;
    const mm = raw * Math.pow(s, power);
    return { value: mm / Math.pow(UNITS[u], power), unit: power === 2 ? u + '²' : u, raw, rawUnit, calibrated: true };
  };
  switch (kind) {
    case 'count':
      return { value: pts.length, unit: 'ea', raw: pts.length, rawUnit: 'ea', calibrated: true };
    case 'angle':
      if (pts.length !== 3) throw new Error('angle_needs_3_points');
      { const v = angleDeg(pts[0], pts[1], pts[2]); return { value: v, unit: '°', raw: v, rawUnit: '°', calibrated: true }; }
    case 'length':
      if (pts.length !== 2) throw new Error('length_needs_2_points');
      return out(dist(pts[0], pts[1]), 1, 'pt');
    case 'polylength':
      if (pts.length < 2) throw new Error('polylength_needs_2_points');
      return out(polylineLength(pts), 1, 'pt');
    case 'diameter': case 'radius':
      if (pts.length !== 2) throw new Error(kind + '_needs_2_points');
      return out(dist(pts[0], pts[1]), 1, 'pt');
    case 'perimeter':
      if (pts.length < 3) throw new Error('perimeter_needs_3_points');
      if (selfIntersects(pts)) throw new Error('polygon_self_intersects');
      return out(polygonPerimeter(pts), 1, 'pt');
    case 'area':
      if (pts.length < 3) throw new Error('area_needs_3_points');
      if (selfIntersects(pts)) throw new Error('polygon_self_intersects');
      return out(polygonArea(pts), 2, 'pt²');
    default:
      throw new Error('measure_kind_unknown');
  }
}

export function fmt(v, unit) {
  if (!finite(v)) return '—';
  if (unit === 'ea') return `${Math.round(v)} ea`;
  if (unit === 'ft' || unit === 'ft²') {
    if (unit === 'ft') {                                              // feet-inches like a drawing
      const neg = v < 0; let t = Math.abs(v) * 12; let ft = Math.floor(t / 12); let inch = t - ft * 12;
      inch = Math.round(inch * 16) / 16; if (inch >= 12) { ft += 1; inch -= 12; }
      return `${neg ? '-' : ''}${ft}'-${+inch.toFixed(4)}"`;
    }
  }
  const d = Math.abs(v) >= 100 ? 1 : Math.abs(v) >= 10 ? 2 : 3;
  const [i, f] = Math.abs(v).toFixed(d).split('.');
  return `${v < 0 ? '-' : ''}${i.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${f ? '.' + f : ''} ${unit}`;   // 48,000,024.9 mm²
}

// ---- view transforms (2x3 affine [a,b,c,d,e,f] as PDF.js viewport.transform) ----
export function apply(m, p) { return [m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5]]; }
export function invert(m) {
  const det = m[0] * m[3] - m[1] * m[2];
  if (!det) throw new Error('transform_singular');
  return [m[3] / det, -m[1] / det, -m[2] / det, m[0] / det, (m[2] * m[5] - m[3] * m[4]) / det, (m[1] * m[4] - m[0] * m[5]) / det];
}
export function roundTrip(m, p) { return apply(invert(m), apply(m, p)); }

export function bbox(pts) {
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

// Cloud scallops along a closed polygon in screen space (original arc pattern).
export function cloudPath(pts, r = 9) {
  let d = '';
  const n = pts.length;
  let area2 = 0; for (let i = 0; i < n; i++) { const a = pts[i], b = pts[(i + 1) % n]; area2 += a[0] * b[1] - b[0] * a[1]; }
  const sweep = area2 >= 0 ? 1 : 0;                                   // bumps outward for either drawing direction
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n];
    const L = dist(a, b); const k = Math.max(1, Math.round(L / (2 * r)));
    for (let j = 0; j < k; j++) {
      const p = [a[0] + (b[0] - a[0]) * j / k, a[1] + (b[1] - a[1]) * j / k];
      const q = [a[0] + (b[0] - a[0]) * (j + 1) / k, a[1] + (b[1] - a[1]) * (j + 1) / k];
      if (i === 0 && j === 0) d += `M${p[0].toFixed(1)},${p[1].toFixed(1)}`;
      const rr = Math.max(dist(p, q) / 2, 0.5);
      d += ` A${rr.toFixed(1)},${rr.toFixed(1)} 0 0 ${sweep} ${q[0].toFixed(1)},${q[1].toFixed(1)}`;
    }
  }
  return d + ' Z';
}

export function uuid() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => { const r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 3 | 8)).toString(16); });
}

// CSV cell escaping, including spreadsheet formula injection guard.
export function csvCell(v) {
  let s = String(v ?? '');
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}
