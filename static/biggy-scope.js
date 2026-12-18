// TOOLS > INSTRUMENTS > OSCILLOSCOPE (2026-12-06).
// Face of the Siglent SDS814X HD, drawn from the front photo in the SDS800X HD Quick Start EN01B ("Front of Oscilloscope").
// Face styles: static/biggy-scope-face.css (loaded here). Pane bar, stage and Help styles: static/biggy-scope.css.
// Until the instrument is on the LAN the screen is fed by ScopeSim, which takes the SDS Series SCPI
// command names (Programming Guide EN11G). Every front-panel control goes through scpi(), so what
// Biggy learns here is the command set the real instrument takes. ":BENCh" commands are simulator-only.

import { InstrumentHelp } from '/static/biggy-instrument-help.js?v=20261206e';

const NPTS = 960;
const COLORS = { 1: '#f7e63b', 2: '#ff5cb0', 3: '#35d3f5', 4: '#52e06a', F: '#ff9a3c', R: '#cfd6dc' };
const seq125 = (lo, hi) => { const out = []; for (let e = -10; e <= 9; e++) for (const m of [1, 2, 5]) { const v = Number(`${m}e${e}`); if (v >= lo * 0.999 && v <= hi * 1.001) out.push(v); } return out; };
const VSTEPS = seq125(500e-6, 10), TSTEPS = seq125(1e-9, 1000), SRATES = seq125(1, 2e9);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const frac = (x) => x - Math.floor(x);
const nearest = (list, v) => list.reduce((a, b) => (Math.abs(Math.log(b / v)) < Math.abs(Math.log(a / v)) ? b : a));
const sci = (v) => { const [m, e] = Number(v).toExponential(2).split('e'); const n = Number(e); return `${m}E${n < 0 ? '-' : '+'}${String(Math.abs(n)).padStart(2, '0')}`; };
export function fmt(v, unit) {
  if (v == null || !isFinite(v)) return '****';
  const a = Math.abs(v); if (a < 1e-15) return `0.00${unit}`;
  for (const [s, p] of [[1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n'], [1e-12, 'p']]) {
    if (a >= s * 0.9995) { let t = (v / s).toPrecision(3); if (t.includes('e')) t = String(Number(t)); return `${t}${p}${unit}`; }
  }
  return `${(v / 1e-12).toPrecision(3)}p${unit}`;
}

// ---------------- bench: what is connected to each input while the instrument is simulated ----------------
export const BENCH = {
  OFF: { label: 'OPEN', kind: 'off' },
  COMP: { label: 'PROBE COMP 1kHz', kind: 'pulse', f: 1000, lo: 0, hi: 3, duty: 0.5 },
  SINE1K: { label: 'SINE 1kHz 2Vpp', kind: 'sine', f: 1000, amp: 1, dc: 0 },
  SINE60: { label: 'SINE 60Hz 10Vpp', kind: 'sine', f: 60, amp: 5, dc: 0 },
  PWM25: { label: 'PWM 490Hz 5V 25%', kind: 'pulse', f: 490, lo: 0, hi: 5, duty: 0.25 },
  PWM75: { label: 'PWM 980Hz 5V 75%', kind: 'pulse', f: 980, lo: 0, hi: 5, duty: 0.75 },
  TRI5K: { label: 'TRI 5kHz 1Vpp', kind: 'tri', f: 5000, amp: 0.5, dc: 0 },
  CLK1M: { label: 'CLOCK 1MHz 3.3V', kind: 'pulse', f: 1e6, lo: 0, hi: 3.3, duty: 0.5 },
  DC33: { label: 'DC 3.3V', kind: 'dc', dc: 3.3 },
};
const EDGE = 0.004;                                             // pulse edge, as a fraction of the period
function sigValue(s, t) {
  switch (s.kind) {
    case 'dc': return s.dc;
    case 'sine': return s.dc + s.amp * Math.sin(2 * Math.PI * s.f * t);
    case 'tri': { const p = frac(s.f * t); return s.dc + s.amp * (p < 0.5 ? 4 * p - 1 : 3 - 4 * p); }
    case 'pulse': {
      const p = frac(s.f * t), d = s.duty, h = s.hi - s.lo;
      if (p < EDGE) return s.lo + h * p / EDGE;
      if (p < d) return s.hi;
      if (p < d + EDGE) return s.hi - h * (p - d) / EDGE;
      return s.lo;
    }
    default: return 0;
  }
}
const sigMean = (s) => (s.kind === 'pulse' ? s.lo + (s.hi - s.lo) * s.duty : s.kind === 'off' ? 0 : s.dc);
const sigRange = (s) => (s.kind === 'pulse' ? [s.lo, s.hi] : s.kind === 'sine' || s.kind === 'tri' ? [s.dc - s.amp, s.dc + s.amp] : s.kind === 'dc' ? [s.dc, s.dc] : [0, 0]);
function sigCross(s, level, rising) {                           // phase (0..1) where the signal crosses level, or null
  if (s.kind === 'sine') { const x = (level - s.dc) / s.amp; if (Math.abs(x) >= 1) return null; const a = Math.asin(x); return frac((rising ? a : Math.PI - a) / (2 * Math.PI)); }
  if (s.kind === 'tri') { const x = (level - s.dc) / s.amp; if (Math.abs(x) >= 1) return null; return rising ? (x + 1) / 4 : (3 - x) / 4; }
  if (s.kind === 'pulse') { if (level <= s.lo || level >= s.hi) return null; const k = (level - s.lo) / (s.hi - s.lo); return rising ? EDGE * k : s.duty + EDGE * (1 - k); }
  return null;
}

// ---------------- SCPI header matching (":CHANnel1:SCALe" and ":CHAN1:SCAL" are the same command) ----------------
const spec = (s) => new RegExp('^:?' + s.split(':').map((tok) => {
  const num = tok.endsWith('#'); if (num) tok = tok.slice(0, -1);
  const short = tok.replace(/[a-z]/g, ''), rest = tok.slice(short.length);
  return short + (rest ? `(?:${rest.toUpperCase()})?` : '') + (num ? '([1-4])' : '');
}).join(':') + '$');
const pick = (arg, list) => { const a = String(arg || '').toUpperCase(); return list.find((v) => a === v.toUpperCase() || a === v.replace(/[a-z]/g, '')) || null; };
const isOn = (a) => /^(ON|1)$/i.test(String(a || '').trim());

export class ScopeSim {
  constructor() {
    this.listeners = new Set(); this.sources = BENCH;
    this.benchKey = { 1: 'COMP', 2: 'SINE1K', 3: 'PWM25', 4: 'OFF' };
    this.buildScpi(); this.reset();
  }
  on(fn) { this.listeners.add(fn); }
  emit() { this.count = 0; for (const fn of this.listeners) fn(); }
  get bench() { const b = {}; for (const n of [1, 2, 3, 4]) b[n] = this.sources[this.benchKey[n]]; return b; }

  // Defaults are the simulator's own until checked against the instrument (see the build log).
  reset() {
    this.ch = {}; for (const n of [1, 2, 3, 4]) this.ch[n] = { on: n === 1, scale: 1, offset: 0, coupling: 'DC', probe: 10, bwl: 'FULL', invert: false, fine: false };
    this.tb = { scale: 1e-6, delay: 0, zoom: false, wscale: 1e-7, wdelay: 0, knob: 'main' };
    this.trig = { mode: 'AUTO', type: 'EDGE', source: 1, slope: 'RISing', level: 0, coupling: 'DC' };
    this.acq = { type: 'NORMal', avg: 16 };
    this.meas = { on: false, source: 1 }; this.cursor = { on: false, x1: -2e-6, x2: 2e-6, sel: 1 };
    this.display = { persist: false, intensity: 75 };
    this.touch = true; this.running = true; this.roll = false; this.status = 'Auto';
    this.math = false; this.ref = null; this.frame = null; this.history = []; this.hidx = -1; this.count = 0; this.error = '';
    this.emit();
  }

  // ----- signal path -----
  volts(n, t, bench = this.bench) {                              // what channel n reads at time t (10X probe on the bench)
    const c = this.ch[n], s = bench[n]; if (c.coupling === 'GND') return 0;
    let v = sigValue(s, t); if (c.coupling === 'AC') v -= sigMean(s);
    v *= c.probe / 10; return c.invert ? -v : v;
  }
  span(n, bench = this.bench) {                                  // [min, max] channel n reads
    const c = this.ch[n], s = bench[n]; if (c.coupling === 'GND') return [0, 0];
    let [lo, hi] = sigRange(s); if (c.coupling === 'AC') { lo -= sigMean(s); hi -= sigMean(s); }
    lo *= c.probe / 10; hi *= c.probe / 10; return c.invert ? [-hi, -lo] : [lo, hi];
  }
  noise(n) { const k = this.acq.type === 'ERES' ? 0.3 : this.acq.type === 'AVERage' ? 1 / Math.sqrt(Math.max(1, Math.min(this.count, this.acq.avg))) : 1; return this.ch[n].scale * 0.012 * k; }
  sample(n, f, t, i) { return this.volts(n, f.t0 + t, f.bench) + (f.nz[(i * 7 + n * 131) & 2047] - 0.5) * 2 * f.noise[n]; }
  trigTime() {
    const n = this.trig.source, c = this.ch[n], s = this.bench[n]; if (!s.f || c.coupling === 'GND') return null;
    let level = this.trig.level * 10 / c.probe, rising = this.trig.slope === 'ALTernate' ? (this.alt = !this.alt) : this.trig.slope !== 'FALLing';
    if (c.invert) { level = -level; rising = !rising; }
    if (c.coupling === 'AC') level += sigMean(s);
    const p = sigCross(s, level, rising); return p == null ? null : p / s.f;
  }
  srate() { const on = [1, 2, 3, 4].filter((n) => this.ch[n].on).length; const max = on <= 1 ? 2e9 : on === 2 ? 1e9 : 5e8; return Math.min(max, nearest(SRATES, 1e7 / (10 * this.tb.scale))); }
  acquire(now) {
    if (!this.running) return false;
    const span = 10 * this.tb.scale; let t0, status;
    if (this.roll) { t0 = now - span / 2 - this.tb.delay; status = 'Roll'; }
    else {
      const tt = this.trigTime();
      if (tt == null) {
        if (this.trig.mode !== 'AUTO') { const was = this.status; this.status = 'Ready'; return was !== 'Ready'; }
        t0 = Math.random(); status = 'Auto';
      } else { t0 = tt; status = "Trig'd"; }
    }
    this.count += 1;
    const nz = new Float32Array(2048); for (let i = 0; i < 2048; i++) nz[i] = Math.random();
    const noise = {}; for (const n of [1, 2, 3, 4]) noise[n] = this.noise(n);
    this.frame = { t0, tb: this.tb.scale, delay: this.tb.delay, bench: this.bench, nz, noise };
    this.history.push(this.frame); if (this.history.length > 80) this.history.shift(); this.hidx = this.history.length - 1;
    if (this.trig.mode === 'SINGle' && !this.roll) { this.running = false; status = 'Stop'; }
    this.status = status; return true;
  }
  shown() { return this.history[this.hidx] || this.frame; }
  measure(n) {
    const f = this.shown(); if (!f || !this.ch[n].on) return null;
    const a = new Float32Array(NPTS), dt = 10 * f.tb / (NPTS - 1); let max = -Infinity, min = Infinity, sum = 0, sq = 0;
    for (let i = 0; i < NPTS; i++) { const v = this.sample(n, f, f.delay + (i / (NPTS - 1) - 0.5) * 10 * f.tb, i); a[i] = v; if (v > max) max = v; if (v < min) min = v; sum += v; sq += v * v; }
    const out = { PKPK: max - min, MAX: max, MIN: min, MEAN: sum / NPTS, RMS: Math.sqrt(sq / NPTS), FREQ: null, PER: null, DUTY: null };
    if (max - min > 8 * f.noise[n]) {
      const mid = (max + min) / 2, h = (max - min) * 0.1, rise = []; let high = a[0] > mid;
      for (let i = 1; i < NPTS; i++) {
        if (!high && a[i] > mid + h) { high = true; rise.push(i); } else if (high && a[i] < mid - h) high = false;
      }
      if (rise.length >= 2) {
        const first = rise[0], last = rise[rise.length - 1]; let up = 0;
        for (let i = first; i < last; i++) if (a[i] > mid) up += 1;
        out.PER = (last - first) * dt / (rise.length - 1); out.FREQ = 1 / out.PER; out.DUTY = 100 * up / (last - first);
      }
    }
    return out;
  }
  autoset() {
    const live = [1, 2, 3, 4].filter((n) => this.bench[n].kind !== 'off'); let src = null;
    for (const n of [1, 2, 3, 4]) { const c = this.ch[n]; c.on = live.includes(n); c.fine = false; if (c.on) { c.coupling = 'DC'; c.invert = false; } }
    live.forEach((n, k) => {
      const c = this.ch[n], [lo, hi] = this.span(n), band = 8 / live.length, yc = 4 - (k + 0.5) * band;
      const need = hi - lo > 1e-9 ? (hi - lo) / (band * 0.85) : Math.max(Math.abs(hi), 0.01) / (band * 0.35);
      c.scale = VSTEPS.find((v) => v >= need) || 10;
      c.offset = hi - lo > 1e-9 ? yc * c.scale - (hi + lo) / 2 : (yc - band * 0.25) * c.scale;
      if (src == null && this.bench[n].f) src = n;
    });
    if (src != null) {
      const [lo, hi] = this.span(src);
      this.tb.scale = TSTEPS.find((v) => v >= 0.3 / this.bench[src].f) || 1000; this.tb.delay = 0;
      this.trig.source = src; this.trig.slope = 'RISing'; this.trig.level = (lo + hi) / 2; this.trig.mode = 'AUTO';
    }
    this.tb.zoom = false; this.roll = false; this.running = true; this.hidx = this.history.length - 1; this.emit();
    return live.length;
  }
  setScale(n, v) { const c = this.ch[n]; c.scale = clamp(c.fine ? v : nearest(VSTEPS, v), VSTEPS[0], 10); }
  setTb(v) { this.tb.scale = nearest(TSTEPS, clamp(v, 1e-9, 1000)); this.tb.wscale = Math.min(this.tb.wscale, this.tb.scale); }
  half(n) { const [lo, hi] = this.span(n); return (lo + hi) / 2; }

  // ----- SCPI -----
  buildScpi() {
    const S = this, C = (s, fn) => [spec(s), fn], chan = (a) => { const m = /^C(?:HAN(?:NEL)?)?([1-4])$/i.exec(String(a || '')); return m ? Number(m[1]) : null; };
    const bad = () => { S.error = '-224 Illegal parameter value'; };
    this.cmds = [
      C('AUToset', () => { S.autoset(); }),
      C('ACQuire:TYPE', (q, a) => { if (q) return S.acq.type === 'AVERage' ? `AVERage,${S.acq.avg}` : S.acq.type; const t = pick(a[0], ['NORMal', 'PEAK', 'AVERage', 'ERES']); if (!t) return bad(); S.acq.type = t; if (t === 'AVERage' && Number(a[1]) >= 4) S.acq.avg = Number(a[1]); }),
      C('ACQuire:SRATe', (q) => (q ? sci(S.srate()) : bad())),
      C('ACQuire:POINts', (q) => (q ? sci(S.srate() * 10 * S.tb.scale) : bad())),
      C('ACQuire:CSWeep', () => { S.history = S.frame ? [S.frame] : []; S.hidx = S.history.length - 1; }),
      C('CHANnel#:SWITch', (q, a, n) => { if (q) return S.ch[n].on ? 'ON' : 'OFF'; S.ch[n].on = isOn(a[0]); }),
      C('CHANnel#:SCALe', (q, a, n) => { if (q) return sci(S.ch[n].scale); const v = Number(a[0]); if (!(v > 0)) return bad(); S.setScale(n, v); }),
      C('CHANnel#:OFFSet', (q, a, n) => { if (q) return sci(S.ch[n].offset); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.ch[n].offset = clamp(v, -100, 100); }),
      C('CHANnel#:COUPling', (q, a, n) => { if (q) return S.ch[n].coupling; const v = pick(a[0], ['DC', 'AC', 'GND']); if (!v) return bad(); S.ch[n].coupling = v; }),
      C('CHANnel#:PROBe', (q, a, n) => { if (q) return `VALue,${sci(S.ch[n].probe)}`; const v = Number(a[a.length - 1]); if (!(v > 0)) return bad(); S.ch[n].probe = v; }),
      C('CHANnel#:BWLimit', (q, a, n) => { if (q) return S.ch[n].bwl; const v = pick(a[0], ['FULL', '20M']); if (!v) return bad(); S.ch[n].bwl = v; }),
      C('CHANnel#:INVert', (q, a, n) => { if (q) return S.ch[n].invert ? 'ON' : 'OFF'; S.ch[n].invert = isOn(a[0]); }),
      C('TIMebase:SCALe', (q, a) => { if (q) return sci(S.tb.scale); const v = Number(a[0]); if (!(v > 0)) return bad(); S.setTb(v); }),
      C('TIMebase:DELay', (q, a) => { if (q) return sci(S.tb.delay); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.tb.delay = v; }),
      C('TIMebase:WINDow', (q, a) => { if (q) return S.tb.zoom ? 'ON' : 'OFF'; S.tb.zoom = isOn(a[0]); S.tb.knob = S.tb.zoom ? 'zoom' : 'main'; if (S.tb.zoom) { S.tb.wscale = TSTEPS[Math.max(0, TSTEPS.indexOf(S.tb.scale) - 3)]; S.tb.wdelay = S.tb.delay; } }),
      C('TIMebase:WINDow:SCALe', (q, a) => { if (q) return sci(S.tb.wscale); const v = Number(a[0]); if (!(v > 0)) return bad(); S.tb.wscale = Math.min(nearest(TSTEPS, v), S.tb.scale); }),
      C('TIMebase:WINDow:DELay', (q, a) => { if (q) return sci(S.tb.wdelay); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.tb.wdelay = v; }),
      C('TRIGger:MODE', (q, a) => { if (q) return S.trig.mode; const v = pick(a[0], ['AUTO', 'NORMal', 'SINGle']); if (!v) return bad(); S.trig.mode = v; S.running = true; S.hidx = S.history.length - 1; S.status = v === 'AUTO' ? 'Auto' : 'Ready'; }),
      C('TRIGger:RUN', () => { S.running = true; S.hidx = S.history.length - 1; if (S.trig.mode === 'SINGle') S.trig.mode = 'AUTO'; }),
      C('TRIGger:STOP', () => { S.running = false; S.status = 'Stop'; }),
      C('TRIGger:STATus', (q) => (q ? S.status : bad())),
      C('TRIGger:TYPE', (q, a) => { if (q) return 'EDGE'; if (!pick(a[0], ['EDGE'])) return bad(); }),
      C('TRIGger:EDGE:SOURce', (q, a) => { if (q) return S.trig.ext || `C${S.trig.source}`; const n = chan(a[0]); if (!n) return bad(); S.trig.source = n; S.trig.ext = null; }),
      C('TRIGger:EDGE:SLOPe', (q, a) => { if (q) return S.trig.slope; const v = pick(a[0], ['RISing', 'FALLing', 'ALTernate']); if (!v) return bad(); S.trig.slope = v; }),
      C('TRIGger:EDGE:LEVel', (q, a) => { if (q) return sci(S.trig.level); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.trig.level = v; }),
      C('TRIGger:EDGE:COUPling', (q, a) => { if (q) return 'DC'; if (!pick(a[0], ['DC'])) return bad(); }),
      C('MEASure', (q, a) => { if (q) return S.meas.on ? 'ON' : 'OFF'; S.meas.on = isOn(a[0]); }),
      C('MEASure:MODE', (q, a) => { if (q) return 'SIMPle'; if (!pick(a[0], ['SIMPle'])) return bad(); }),
      C('MEASure:SIMPle:SOURce', (q, a) => { if (q) return `C${S.meas.source}`; const n = chan(a[0]); if (!n) return bad(); S.meas.source = n; }),
      C('MEASure:SIMPle:VALue', (q, a) => { if (!q) return bad(); const m = S.measure(S.meas.source), k = pick(a[0], ['PKPK', 'MAX', 'MIN', 'MEAN', 'RMS', 'FREQ', 'PER', 'DUTY']); if (!k) return bad(); return m && m[k] != null ? sci(m[k]) : '****'; }),
      C('CURSor', (q, a) => { if (q) return S.cursor.on ? 'ON' : 'OFF'; S.cursor.on = isOn(a[0]); if (S.cursor.on) { S.cursor.x1 = S.tb.delay - 2 * S.tb.scale; S.cursor.x2 = S.tb.delay + 2 * S.tb.scale; } }),
      C('CURSor:X1', (q, a) => { if (q) return sci(S.cursor.x1); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.cursor.x1 = v; }),
      C('CURSor:X2', (q, a) => { if (q) return sci(S.cursor.x2); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.cursor.x2 = v; }),
      C('DISPlay:PERSistence', (q, a) => { if (q) return S.display.persist ? 'INFinite' : 'OFF'; S.display.persist = !/^OFF$/i.test(String(a[0] || '')); }),
      C('DISPlay:INTensity', (q, a) => { if (q) return String(S.display.intensity); const v = Number(a[0]); if (!isFinite(v)) return bad(); S.display.intensity = clamp(Math.round(v), 0, 100); }),
      C('DISPlay:CLEar', () => { S.history = S.frame ? [S.frame] : []; S.hidx = S.history.length - 1; }),
      C('SYSTem:TOUCh', (q, a) => { if (q) return S.touch ? 'ON' : 'OFF'; S.touch = isOn(a[0]); }),
      C('HISTORy:FRAMe', (q, a) => { if (q) return String(S.hidx + 1); if (S.running) { S.error = '-221 Settings conflict'; return undefined; } S.hidx = clamp(Math.round(Number(a[0])) - 1, 0, S.history.length - 1); }),
      C('BENCh:SIGnal#', (q, a, n) => { if (q) return S.benchKey[n]; const k = String(a[0] || '').toUpperCase(); if (!Object.hasOwn(S.sources, k)) return bad(); S.benchKey[n] = k; S.inputChanged?.(n, k); }),
    ];
  }
  scpi(line) {
    const out = [];
    for (const part of String(line).split(';')) {
      const m = /^([^\s?]+)(\?)?\s*(.*)$/.exec(part.trim()); if (!m) continue;
      const head = m[1].toUpperCase(), q = !!m[2], args = m[3] ? m[3].split(',').map((x) => x.trim()) : [];
      this.error = '';
      if (head === '*IDN') { if (q) out.push('Siglent Technologies,SDS814X HD,SIMULATED,0.0.0'); continue; }
      if (head === '*OPC') { if (q) out.push('1'); continue; }
      if (head === '*RST') { this.reset(); continue; }
      let hit = false;
      for (const [re, fn] of this.cmds) {
        const mm = re.exec(head); if (!mm) continue;
        hit = true; const r = fn(q, args, mm[1] ? Number(mm[1]) : undefined);
        if (q && r !== undefined) out.push(String(r)); else if (!q) this.emit();
        break;
      }
      if (!hit) this.error = '-113 Undefined header';
    }
    return out.join(';');
  }
  snapshot() {
    return JSON.parse(JSON.stringify({ model: 'SDS814X HD', simulated: true, status: this.status, running: this.running, roll: this.roll,
      channels: this.ch, timebase: this.tb, trigger: this.trig, acquire: this.acq, measure: this.meas, cursor: this.cursor,
      display: this.display, touch: this.touch, math: this.math, ref: !!this.ref, bench: this.benchKey, error: this.error,
      values: this.meas.on ? this.measure(this.meas.source) : null }));
  }
}

// ---------------- pane ----------------
let pane = null;
export function openScopePane(onClose) {
  if (pane) return pane.focus();
  pane = new ScopePane(() => { pane = null; onClose?.(); });
}
export function closeScopePane() { return pane?.close(); }

const KEYS = [   // id, label, extra class — top block, in the order printed on the panel
  ['cursors', 'Cursors'], ['acquire', 'Acquire'], ['save', 'Save'], ['clear', 'Clear\nSweeps'], ['run', 'Run\nStop'],
  ['measure', 'Measure'], ['display', 'Display\nPersist'], ['quick', 'Quick\nAction'], ['decode', 'Decode'], ['autoset', 'Auto\nSetup'],
  ['navigate', 'Navigate', 'is-pill'], ['prev', '◀', 'is-pill'], ['stopnav', '■', 'is-pill'], ['next', '▶', 'is-pill'], ['touch', 'Touch'], ['default', 'Default'],
];
const RING = new Set(['cursors', 'measure', 'decode', 'touch', 'run', 'math', 'ref', 'roll', 'zoom', 'trigsetup', 'auto', 'normal', 'single', 'digital', 'help']);   // keys with a light ring
const FACE_CSS = '/static/biggy-scope-face.css?v=20261207b';
const ARC = '<svg class="osc-arc" viewBox="0 0 38 11" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9.5Q19 -2 34 9.5"/><path d="M2.5 4.5L4 9.5 9 8"/><path d="M35.5 4.5L34 9.5 29 8"/></svg>';
const PUSH = '<svg class="osc-push" viewBox="0 0 8 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 .8v5M1.6 3.8L4 6.2 6.4 3.8M.8 9h6.4"/></svg>';
const POWER = '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M9 2v6"/><path d="M5 4.6a6 6 0 1 0 8 0"/></svg>';
const WARN = '<svg viewBox="0 0 15 13" aria-hidden="true"><path d="M7.5 .8L14.3 12.2H.7Z" fill="#f2c230" stroke="#111" stroke-width=".8"/><path d="M7.5 4.6v3.6M7.5 10v.4" stroke="#111" stroke-width="1.3" stroke-linecap="round"/></svg>';
const MANUALS = '/static/biggy-instruments/oscilloscope/manuals';
const SCOPE_API = '/api/biggy/bench/scope';
const tokS = () => window.__HERMES_CONFIG__?.csrfToken;   // built by static/biggy-instruments/build_manuals.py from the PDFs in Build Docs
const NOT_BUILT = { save: 'Save', quick: 'Quick Action', decode: 'Decode', digital: 'Digital' };
const SLOPE = { RISing: 'Rising', FALLing: 'Falling', ALTernate: 'Alternating' };
const ACQ = { NORMal: 'Normal', PEAK: 'Peak Detect', AVERage: 'Average', ERES: 'ERES' };

export class ScopePane {
  constructor(onClosed, { mount, simulator } = {}) {
    this.mount = mount; this.previousScope = window.BiggyScope;
    this.onClosed = onClosed; this.sim = simulator || new ScopeSim(); this.power = true; this.dialog = null; this.toast = null;
    this.active = 1; this.angles = {}; this.keys = {}; this.hits = []; this.lastAcq = 0; this.dirty = true;
    this.build();
    this.helpView = new InstrumentHelp({ stage: this.stage, base: MANUALS, prefix: 'scope', back: 'Scope', onClose: () => { this.keys.help.classList.remove('is-lit'); this.keys.help.focus(); } });
    this.sim.on(() => { this.dirty = true; this.paintPanel(); });
    this.sim.autoset();
    this.onKey = (e) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); if (this.helpView.isOpen()) this.helpView.close(); else this.close(); } };
    document.addEventListener('keydown', this.onKey);
    // Biggy's hook (voice tool lab_instruments). Live: every line goes to the instrument and queries are answered by it.
    window.BiggyScope = { ready: () => this.liveReady, scpi: (c) => (this.live ? this.liveDo(c) : this.scpi(c)), press: (id) => this.press(id), turn: (id, steps) => this.turn(id, steps),
      push: (id) => this.push(id), help: (query) => this.openHelp(query == null ? '' : String(query)),
      state: () => ({ ...this.sim.snapshot(), ...(this.live ? { simulated: false, live: true, stale: this.live.stale !== false, host: this.live.host, error: this.live.err || '', values: null } : {}), power: this.power, active: this.active, dialog: this.dialog, help: this.helpView.isOpen(), manual: this.helpView.man ? this.helpView.man.short : null, manualPage: this.helpView.page || null }) };
    this.raf = requestAnimationFrame((t) => this.tick(t));
    this.liveReady = this.mount ? Promise.resolve() : this.goLive().catch(() => {});   // Biggy waits on this before reading
  }
  // ----- live: the SDS814X HD on the bench LAN (2026-12-15). The face's controls go to the instrument by SCPI as well as
  // to the simulator (which keeps the face's own state); the screen shows the instrument's own screen. -----
  async goLive() {
    let st = null;
    try { st = await (await fetch(SCOPE_API + '?part=status', { cache: 'no-store', credentials: 'same-origin' })).json(); } catch {}
    if (!this.root || !st?.online) return;
    this.live = { host: st.host, img: null, busy: false };
    this.simChip.textContent = 'LIVE ' + (st.host || ''); this.simChip.className = 'bsc-chip is-live'; this.simChip.title = st.idn || 'SDS814X HD';
    for (const s of Object.values(this.benchSel)) s.hidden = true;     // bench inputs are simulator-only
    this.liveTimer = setInterval(() => { this.liveFrame(); this.liveState(); }, 1000); this.liveFrame(); this.liveState();
  }
  async liveState() {                               // the face follows the instrument, whoever changed it
    if (!this.live || this.live.reading || !this.root || document.hidden || performance.now() - (this.live.stateAt || 0) < 1800) return;
    this.live.reading = true; this.live.stateAt = performance.now();
    try {
      const r = await fetch(SCOPE_API + '?part=state', { cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.timeout(6000) });
      if (!this.live) return;
      if (!r.ok) { this.live.stale = true; return; }                 // the face keeps its last reading, marked stale (review 79)
      // review 88: an empty or non-numeric reply is no reading (Number('') would be a fresh zero)
      const d = await r.json(), S = this.sim, num = (v) => { if (v == null || String(v).trim() === '') return null; const x = Number(v); return Number.isFinite(x) ? x : null; };
      // review 88/89: every number the face shows has to be read, and the status has to be a known one
      const missing = ['tb', 'tlevel', 'c1scale', 'c2scale', 'c3scale', 'c4scale'].some((k) => num(d[k]) == null) ||
        [1, 2, 3, 4].some((n) => !/^(ON|OFF)$/i.test(String(d[`c${n}on`] || '').trim())) ||   // review 90: '?' is no switch reading
        !/^\s*(C(?:HAN(?:NEL)?)?[1-4]|EX5?|EXT5?|LINE|D\d{1,2})\s*$/i.test(String(d.tsrc || '')) ||
        !/^(ON|OFF)$/i.test(String(d.meas || '').trim()) || !/C(?:HAN(?:NEL)?)?[1-4]/i.test(String(d.msrc || '')) ||   // review 97          // review 92: no trigger source read is stale too
        !/^(Stop|Auto|Ready|Arm|Trig'd|Roll|FStop|Wait)$/i.test(String(d.run || '').trim()) ||
        !/^(RIS|FALL|ALT)/i.test(String(d.tslope || '').trim()) ||      // review 109: the slope shown has to be read too
        // review 101: every value the face shows has to be in this reading, coupling and offset included
        [1, 2, 3, 4].some((n) => !/^(DC|AC|GND|D1M|A1M|D50|A50)$/i.test(String(d[`c${n}coup`] || '').trim()) || num(d[`c${n}offset`]) == null);
      const mode = { AUTO: 'AUTO', NORMAL: 'NORMal', NORM: 'NORMal', SINGLE: 'SINGle', SING: 'SINGle' }[String(d.tmode || '').toUpperCase()];
      if (mode) S.trig.mode = mode;
      // review 93: a valid non-channel source (LINE, EX, EX5, Dn) replaces the old channel too
      // review 94: source stays an analog channel number for drawing; a non-channel source (LINE, EX, EX5, Dn) is kept in ext
      const src = /C(?:HAN(?:NEL)?)?([1-4])/i.exec(d.tsrc || ''); if (src) { S.trig.source = Number(src[1]); S.trig.ext = null; } else if (/^\s*(EX5?|EXT5?|LINE|D\d{1,2})\s*$/i.test(String(d.tsrc || ''))) S.trig.ext = String(d.tsrc).trim().toUpperCase();
      const slope = pick(d.tslope, ['RISing', 'FALLing', 'ALTernate']); if (slope) S.trig.slope = slope;
      if (num(d.tlevel) != null) S.trig.level = num(d.tlevel);
      if (num(d.tb) != null) S.tb.scale = num(d.tb); if (num(d.tdelay) != null) S.tb.delay = num(d.tdelay);
      const acq = pick(String(d.acq || '').split(',')[0], ['NORMal', 'PEAK', 'AVERage', 'ERES']); if (acq) S.acq.type = acq;
      // review 97: the measurement switch and source follow the instrument too
      if (/^(ON|OFF)$/i.test(String(d.meas || '').trim())) S.meas.on = isOn(d.meas);
      const ms = /C(?:HAN(?:NEL)?)?([1-4])/i.exec(d.msrc || ''); if (ms) S.meas.source = Number(ms[1]);
      if (/^(Stop|Auto|Ready|Arm|Trig'd|Roll|FStop|Wait)$/i.test(String(d.run || '').trim())) { S.status = d.run; S.running = !/^f?stop$/i.test(d.run); }   // review 89: unknown status changes nothing
      for (const n of [1, 2, 3, 4]) {
        const c = S.ch[n]; if (/^(ON|OFF)$/i.test(String(d[`c${n}on`] || '').trim())) c.on = isOn(d[`c${n}on`]);
        if (num(d[`c${n}scale`]) != null) c.scale = num(d[`c${n}scale`]); if (num(d[`c${n}offset`]) != null) c.offset = num(d[`c${n}offset`]);
        const cr = String(d[`c${n}coup`] || '').trim().toUpperCase();     // review 102: D1M/D50 are DC, A1M/A50 are AC
        const cp = /^(DC|D1M|D50)$/.test(cr) ? 'DC' : /^(AC|A1M|A50)$/.test(cr) ? 'AC' : cr === 'GND' ? 'GND' : null; if (cp) c.coupling = cp;
        const pr = num(String(d[`c${n}probe`] || '').split(',').pop()); if (pr) c.probe = pr;
      }
      this.live.stale = missing; this.live.readAt = Date.now();
      this.paintPanel(); this.dirty = true;
    } catch { if (this.live) this.live.stale = true; } finally { if (this.live) this.live.reading = false; }
  }
  async liveFrame() {
    if (!this.live || this.live.busy || !this.root || document.hidden) return;
    this.live.busy = true;
    try {
      const r = await fetch(SCOPE_API + '?part=screen', { cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.timeout(10000) });
      if (r.ok) { const b = await r.blob(), img = await createImageBitmap(b); this.live.img?.close?.(); this.live.img = img; this.live.at = performance.now(); this.dirty = true; }
    } catch {} finally { if (this.live) this.live.busy = false; }
  }
  // One request from Biggy, line by line to the instrument (";" separates lines; each is sent from the root). The
  // replies to queries are the instrument's own; writes are also applied to the face. Stops at the first refusal.
  async liveDo(c) {
    const out = []; this.live.err = ''; let line = 0;
    for (let p of String(c).split(';').map((s) => s.trim()).filter(Boolean)) {
      if (!/^[:*]/.test(p)) p = ':' + p;
      // review 100: Biggy's turn is asked again before every line after the first (Rick's Stop ends the entry)
      if (line++ > 0 && typeof window.__biggyBatchLive === 'function' && !(await window.__biggyBatchLive())) { this.live.err = 'stopped'; break; }
      try {
        const r = await fetch(SCOPE_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokS() ? { 'X-Hermes-CSRF-Token': tokS() } : {}) }, body: JSON.stringify({ cmd: p }), signal: AbortSignal.timeout(12000) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.live.err = String(d.error || r.status); break; }
        if (/\?/.test(p)) out.push(String(d.reply ?? '').trim()); else this.sim.scpi(p);
      } catch { this.live.err = 'no answer from the scope'; break; }
    }
    this.scpiChip.textContent = `SCPI ${c}${out.length ? ' → ' + out.join(';') : ''}${this.live.err ? ' ✖ ' + this.live.err : ''}`;
    this.scpiChip.classList.toggle('is-bad', !!this.live.err);
    this.live.stateAt = 0; setTimeout(() => { this.liveFrame(); this.liveState(); }, 300); this.dirty = true;
    return out.join(';');
  }
  async liveScpi(cmd) {
    if (!this.live || /^:BENCh/i.test(cmd)) return;
    try {
      const r = await fetch(SCOPE_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokS() ? { 'X-Hermes-CSRF-Token': tokS() } : {}) }, body: JSON.stringify({ cmd }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { this.scpiChip.textContent = `SCPI ${cmd} ✖ ${d.error || r.status}`; this.scpiChip.classList.add('is-bad'); }
      else if (d.reply != null) { this.scpiChip.textContent = `SCPI ${cmd} → ${d.reply}`; }
      setTimeout(() => this.liveFrame(), 250);
    } catch {}
  }
  // ----- Program: every command in Siglent's SDS800X HD Programming Guide (EN11G), searchable; send, query, and saved
  // sequences kept on Smedley. Live: sent to the instrument. Not live: to the simulator, which knows a subset. -----
  async program() {
    if (this.prog) { this.prog.root.hidden = !this.prog.root.hidden; this.fit?.(); if (!this.prog.root.hidden) this.prog.q.focus(); return; }
    const P = this.prog = { root: this.el('div', 'bsc-prog') }; P.root.setAttribute('data-testid', 'scope-program-panel');
    const top = this.el('div', 'bsc-prog-top'); P.q = this.el('input', 'bsc-input'); P.q.placeholder = 'Search commands'; P.q.type = 'search';
    const x = this.el('button', 'biggy-fleet-desktop-close', 'Close'); x.type = 'button'; x.onclick = () => { P.root.hidden = true; this.fit?.(); };
    const man = this.el('button', 'biggy-fleet-desktop-close', 'Manuals'); man.type = 'button';
    man.onclick = () => { P.root.hidden = true; this.fit?.(); this.openHelp(''); };            // every manual, Programming Guide included
    top.append(this.el('b', '', 'PROGRAM'), P.q, man, x);
    P.list = this.el('div', 'bsc-prog-list'); P.doc = this.el('div', 'bsc-prog-doc');
    const line = this.el('div', 'bsc-prog-line'); P.cmd = this.el('input', 'bsc-input'); P.cmd.placeholder = 'SCPI command, e.g. :TIMebase:SCALe 1.00E-03';
    const send = this.el('button', 'biggy-fleet-desktop-close', 'Send'), ask = this.el('button', 'biggy-fleet-desktop-close', 'Query');
    send.type = ask.type = 'button'; line.append(P.cmd, send, ask);
    P.log = this.el('pre', 'bsc-prog-log');
    const seqRow = this.el('div', 'bsc-prog-line'); P.seqSel = this.el('select', 'bsc-select'); P.seqName = this.el('input', 'bsc-input'); P.seqName.placeholder = 'Sequence name';
    const save = this.el('button', 'biggy-fleet-desktop-close', 'Save'), run = this.el('button', 'biggy-fleet-desktop-close', 'Run');
    save.type = run.type = 'button'; seqRow.append(P.seqSel, P.seqName, save, run);
    P.seq = this.el('textarea', 'bsc-input bsc-prog-seq'); P.seq.placeholder = 'One command per line; lines ending in ? are queries'; P.seq.rows = 5;
    P.root.append(top, P.list, P.doc, line, P.log, seqRow, P.seq); this.stage.append(P.root); this.fit?.();
    const log = (t, bad) => { P.log.textContent = (t + '\n' + P.log.textContent).slice(0, 20000); P.log.classList.toggle('is-bad', !!bad); };
    const exec = async (c, wantReply) => {
      c = c.trim(); if (!c) return;
      const q = wantReply || /\?/.test(c);
      if (/[<>{}]/.test(c)) { log(`${c} ✖ fill in the <…> and {…} parts first`, true); return false; }
      if (this.live) log(`${c} …`);
      if (!this.live) { const r = this.scpi(c); log(`${c}${r ? ' → ' + r : ''}${this.sim.error ? ' ✖ ' + this.sim.error : ''} (simulator)`, !!this.sim.error); return !this.sim.error; }
      try {
        const r = await fetch(SCOPE_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokS() ? { 'X-Hermes-CSRF-Token': tokS() } : {}) }, body: JSON.stringify({ cmd: c }) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { log(`${c} ✖ ${d.error || r.status}`, true); return false; } log(q ? `${c} → ${d.reply ?? ''}` : `${c} ✓`);
        if (!q) { this.sim.scpi(c); this.live.stateAt = 0; setTimeout(() => { this.liveFrame(); this.liveState(); }, 300); }
      } catch { log(`${c} ✖ no answer`, true); return false; }
      return true;
    };
    send.onclick = () => exec(P.cmd.value, false); ask.onclick = () => { const v = P.cmd.value.trim(); exec(/\?/.test(v) ? v : v + '?', true); };   // review 110: a query keeps its argument
    P.cmd.onkeydown = (e) => { if (e.key === 'Enter') exec(P.cmd.value, false); };
    let cat = [];
    try { cat = (await (await fetch('/static/biggy-instruments/oscilloscope/scpi.json?v=20261215a', { cache: 'no-store' })).json()).commands || []; } catch {}
    const show = (c) => {
      P.doc.replaceChildren();
      const h = this.el('b', '', c.cmd + '  ·  ' + c.kind); P.doc.append(h);
      for (const [k, t] of [['Syntax', c.syntax], ['Query', c.query], ['Response', c.response], ['', c.desc], ['Example', c.example]])
        if (t) P.doc.append(this.el('p', '', (k ? k + ': ' : '') + t));
      // a sendable header: channel 1 for <n>; arguments are typed after it
      P.cmd.value = String(c.syntax || c.query || c.cmd).split('|')[0].trim().split(/\s/)[0].replace(/<n>/gi, '1');
    };
    const paint = () => {
      const t = P.q.value.trim().toLowerCase(), hits = cat.filter((c) => !t || c.cmd.toLowerCase().includes(t) || c.desc.toLowerCase().includes(t)).slice(0, 300);
      P.list.replaceChildren(...hits.map((c) => { const b = this.el('button', 'bsc-prog-item'); b.type = 'button'; b.append(this.el('b', '', c.cmd), this.el('span', '', ' ' + c.desc.slice(0, 90))); b.onclick = () => show(c); return b; }));
      if (!hits.length) P.list.append(this.el('p', '', cat.length ? 'No command matches.' : 'Command list unavailable.'));
    };
    P.q.oninput = paint; paint();
    let seqs = {};
    const loadSeqs = async () => { try { seqs = (await (await fetch(SCOPE_API + '?part=seqs', { cache: 'no-store', credentials: 'same-origin' })).json()).seqs || {}; } catch { seqs = {}; }
      P.seqSel.replaceChildren(this.el('option', '', 'Saved sequences'), ...Object.keys(seqs).sort().map((k) => { const o = this.el('option', '', k); o.value = k; return o; })); };
    P.seqSel.onchange = () => { const v = seqs[P.seqSel.value]; if (v) { P.seq.value = v.join('\n'); P.seqName.value = P.seqSel.value; } };
    save.onclick = async () => {
      const name = P.seqName.value.trim(); if (!name) return log('Name the sequence first.', true);
      const next = { ...seqs, [name]: P.seq.value.split('\n').map((l) => l.trim()).filter(Boolean) };
      const r = await fetch(SCOPE_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokS() ? { 'X-Hermes-CSRF-Token': tokS() } : {}) }, body: JSON.stringify({ seqs: next }) }).catch(() => null);
      if (r?.ok) { log(`Saved sequence ${name}.`); await loadSeqs(); P.seqSel.value = name; } else log('Sequence not saved.', true);
    };
    run.onclick = async () => { for (const l of P.seq.value.split('\n')) { if (!P.root.isConnected) return; if (await exec(l, false) === false) { log('Sequence stopped at that line; nothing after it was sent.', true); return; } } log('Sequence done.'); };
    loadSeqs(); P.q.focus();
  }
  focus() { this.keys.run?.focus(); }
  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  key(id, label, cls) {
    const b = this.el('button', `osc-key osc-k-${id}` + (RING.has(id) ? ' is-ring' : '') + (cls ? ' ' + cls : ''), label); b.type = 'button';
    b.setAttribute('data-testid', `scope-${id}`); b.setAttribute('aria-label', label.replace('\n', ' '));
    b.addEventListener('click', () => this.press(id)); this.keys[id] = b; return b;
  }
  knob(id, label, small, top, bottom, cls) {                    // top and bottom are label markup fixed in this file
    const wrap = this.el('div', 'osc-kwrap' + (cls ? ' ' + cls : '')), k = this.el('button', 'osc-knob' + (small ? ' is-small' : '')); k.type = 'button';
    k.setAttribute('data-testid', `scope-knob-${id}`); k.setAttribute('aria-label', label); k.title = `${label}: wheel or drag to turn, click to push`;
    k.append(this.el('i')); this.keys['knob-' + id] = k;
    k.addEventListener('wheel', (e) => { e.preventDefault(); this.turn(id, e.deltaY < 0 ? 1 : -1); }, { passive: false });
    let drag = null;
    k.addEventListener('pointerdown', (e) => { drag = { y: e.clientY, moved: false, acc: 0 }; k.setPointerCapture(e.pointerId); });
    k.addEventListener('pointermove', (e) => { if (!drag) return; drag.acc += drag.y - e.clientY; drag.y = e.clientY; while (Math.abs(drag.acc) >= 10) { const d = Math.sign(drag.acc); drag.acc -= d * 10; drag.moved = true; this.turn(id, d); } });
    k.addEventListener('pointerup', () => { if (drag && !drag.moved) this.push(id); drag = null; });
    k.addEventListener('pointercancel', () => { drag = null; });
    k.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); this.turn(id, 1); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); this.turn(id, -1); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this.push(id); }
    });
    const t = this.el('span'), u = this.el('span'); t.innerHTML = top || ''; u.innerHTML = bottom || '';
    wrap.append(t, k, u); return wrap;
  }
  faceCss(face) {                                                 // the face is shown once its stylesheet is in
    let link = document.querySelector('link[data-osc-face]');
    if (!link) { link = document.createElement('link'); link.rel = 'stylesheet'; link.href = FACE_CSS; link.setAttribute('data-osc-face', ''); document.head.append(link); }
    if (link.sheet) return;
    face.style.visibility = 'hidden';
    link.addEventListener('load', () => { face.style.visibility = ''; }, { once: true });
    link.addEventListener('error', () => { link.remove(); face.style.visibility = ''; }, { once: true });
  }

  build() {
    if (!this.mount) document.querySelectorAll('#biggyFleetDesktop').forEach((n) => n.remove());
    const p = this.el('section', 'biggy-fleet-desktop bsc'); p.id = 'biggyFleetDesktop';
    p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', 'Oscilloscope'); p.setAttribute('data-testid', 'scope-pane');
    Object.assign(p.style, { top: '0px', bottom: '0px', left: '0px', right: '0px' });
    const bar = this.el('div', 'biggy-fleet-desktop-bar'), chips = this.el('div', 'bsc-chips');
    this.simChip = this.el('span', 'bsc-chip is-warn', 'SIMULATED'); this.simChip.title = 'SDS814X HD is not on the network yet; signals are simulated';
    chips.append(this.simChip);
    const bench = this.el('div', 'bsc-bench'); this.benchSel = {};
    for (const n of [1, 2, 3, 4]) {
      const s = this.el('select', 'bsc-select'); s.setAttribute('data-testid', `scope-bench-${n}`); s.setAttribute('aria-label', `Signal on input ${n}`); s.style.borderColor = COLORS[n];
      for (const [k, v] of Object.entries(this.sim.sources)) { const o = this.el('option', '', `${n}: ${v.label}`); o.value = k; s.append(o); }
      s.addEventListener('change', () => this.scpi(`:BENCh:SIGnal${n} ${s.value}`)); bench.append(s); this.benchSel[n] = s;
    }
    this.scpiChip = this.el('span', 'bsc-chip bsc-scpi', 'SCPI'); this.scpiChip.setAttribute('data-testid', 'scope-scpi');
    const progBtn = this.el('button', 'biggy-fleet-desktop-close bsc-progbtn', 'Program'); progBtn.type = 'button';
    progBtn.setAttribute('data-testid', 'scope-program'); progBtn.addEventListener('click', () => this.program());
    const close = this.el('button', 'biggy-fleet-desktop-close', 'Close'); close.type = 'button'; close.addEventListener('click', () => this.close());
    bar.append(this.el('b', '', 'OSCILLOSCOPE'), chips, bench, this.scpiChip, progBtn, close);

    const stage = this.el('div', 'bsc-stage'), face = this.el('div', 'osc-face'); this.face = face; this.faceCss(face);
    const glass = this.el('div', 'osc-glass');
    this.canvas = this.el('canvas', 'osc-screen'); this.canvas.width = 1024; this.canvas.height = 600; this.canvas.setAttribute('data-testid', 'scope-screen');
    this.ctx = this.canvas.getContext('2d');
    this.canvas.addEventListener('pointerdown', (e) => this.screenDown(e));
    this.canvas.addEventListener('pointermove', (e) => this.screenMove(e));
    for (const ev of ['pointerup', 'pointercancel']) this.canvas.addEventListener(ev, () => { this.drag = null; });
    glass.append(this.canvas);

    const strip = this.el('div', 'osc-strip'), sp = this.el('span', 'osc-spec');
    sp.innerHTML = '100 MHz&nbsp;&nbsp;2 GSa/s&nbsp;&nbsp;12-bit<br>Digital Storage Oscilloscope'; strip.append(this.el('b', 'osc-model', 'SDS814X HD'), sp);
    const ports = this.el('div', 'osc-ports');
    this.powerBtn = this.el('button', 'osc-power is-on'); this.powerBtn.type = 'button'; this.powerBtn.innerHTML = POWER;
    this.powerBtn.setAttribute('data-testid', 'scope-power'); this.powerBtn.setAttribute('aria-label', 'Power'); this.powerBtn.addEventListener('click', () => this.press('power'));
    const port = (kind, n) => { const d = this.el('div', `osc-port is-${kind}`); for (let i = 0; i < n; i++) d.append(this.el('i')); return d; };
    ports.append(this.powerBtn, port('usb', 1), port('sbus', 1), port('comp', 2), this.key('help', 'Help', 'osc-helpkey'));   // Help: on the face, left of the signal inputs (owner 2026-12-06)

    const panel = this.el('div', 'osc-panel');
    const top = this.el('div', 'osc-top'), uni = this.el('div', 'osc-well osc-uni');
    uni.append(this.knob('universal', 'Universal knob', true, '<i class="osc-int"></i><u>Intensity</u>Adjust', PUSH + 'Select'));
    const keys = this.el('div', 'osc-keys'); keys.append(this.el('div', 'osc-well osc-keywell'));
    for (const [id, label, cls] of KEYS) keys.append(this.key(id, label, cls));
    top.append(uni, keys);

    const mid = this.el('div', 'osc-mid'), pair = (...k) => { const d = this.el('div', 'osc-pair'); d.append(...k); return d; };
    const vert = this.el('div', 'osc-well osc-vert'), chans = this.el('div', 'osc-chans'), vcol = this.el('div', 'osc-col');
    for (const n of [1, 2, 3, 4]) {
      const b = this.el('button', 'osc-chan', String(n)); b.type = 'button'; b.style.setProperty('--c', COLORS[n]);
      b.setAttribute('data-testid', `scope-ch${n}`); b.setAttribute('aria-label', `Channel ${n}`); b.addEventListener('click', () => this.press(`ch${n}`));
      this.keys[`ch${n}`] = b; chans.append(b);
    }
    chans.append(this.key('digital', 'Digital'));
    vcol.append(this.el('h4', '', 'Vertical'), this.knob('vscale', 'Vertical scale', false, 'V' + ARC + 'mV', PUSH + 'Variable'), pair(this.key('math', 'Math'), this.key('ref', 'Ref')), this.knob('vpos', 'Vertical position', true, 'Position', PUSH + 'Zero', 'is-ud'));
    vert.append(chans, vcol);
    const horiz = this.el('div', 'osc-well osc-horiz'), hcol = this.el('div', 'osc-col');
    hcol.append(this.el('h4', '', 'Horizontal'), this.knob('hscale', 'Horizontal scale', false, 's' + ARC + 'ns', PUSH + 'Zoom'), pair(this.key('roll', 'Roll'), this.key('zoom', 'Zoom')), this.knob('hpos', 'Horizontal position', true, '◀ Position ▶', PUSH + 'Zero'));
    this.keys.zoom.setAttribute('aria-label', 'Zoom');
    this.keys.zoom.innerHTML = '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5"/><path d="M10 10l4.5 4.5"/></svg>';
    horiz.append(hcol);
    const trig = this.el('div', 'osc-well osc-trig'), tcol = this.el('div', 'osc-col');
    tcol.append(this.el('h4', '', 'Trigger'), this.key('trigsetup', 'Setup'), this.key('auto', 'Auto'), this.key('normal', 'Normal'), this.key('single', 'Single'), this.knob('level', 'Trigger level', true, 'Level', PUSH + '50%', 'is-ud'));
    trig.append(tcol); mid.append(vert, horiz, trig);

    const bnc = this.el('div', 'osc-bnc');
    for (const n of [1, 2, 3, 4]) {
      const j = this.el('div', 'osc-jack'); j.style.setProperty('--c', COLORS[n]); j.append(this.el('s'), this.el('i'), this.el('b', '', String(n)));
      if (n < 3) j.append(this.el('em', '', n === 1 ? 'X' : 'Y'));
      bnc.append(j);
    }
    const warn = this.el('div', 'osc-warn'); warn.innerHTML = WARN + 'All inputs : 1MΩ // 17pF&nbsp;&nbsp;400Vpk'; bnc.append(warn);
    panel.append(top, mid, bnc);
    face.append(glass, strip, ports, panel, this.el('div', 'osc-foot is-l'), this.el('div', 'osc-foot is-r')); stage.append(face); p.append(bar, stage); this.stage = stage;
    (this.mount || document.body).append(p); if (!this.mount) document.body.classList.add('argus-fleet-desktop-active'); this.root = p;
    // the face shrinks beside the Program panel instead of sitting under it
    const fit = () => { const pw = this.prog && !this.prog.root.hidden ? 476 : 0, w = stage.clientWidth - pw, h = stage.clientHeight, k = Math.min(w / 1516, h / 832); face.style.transform = `translate(${(w - 1500 * k) / 2}px, ${(h - 816 * k) / 2}px) scale(${k})`; };
    this.fit = fit; this.ro = new ResizeObserver(fit); this.ro.observe(stage); fit();
  }

  // ----- control actions -----
  scpi(cmd) {
    this.liveScpi(cmd);
    const r = this.sim.scpi(cmd), err = this.sim.error;
    this.scpiChip.textContent = `SCPI ${cmd}${r ? ' → ' + r : ''}${err ? ' ✖ ' + err : ''}`; this.scpiChip.title = this.scpiChip.textContent;
    this.scpiChip.classList.toggle('is-bad', !!err); this.dirty = true; return r;
  }
  say(text) { this.toast = { text, until: performance.now() + 2200 }; this.dirty = true; }
  open(id) { this.dialog = this.dialog === id ? null : id; this.dirty = true; }
  press(id) {
    const s = this.sim;
    if (id === 'help') { if (this.helpView.isOpen()) this.helpView.close(); else this.openHelp(); return; }
    if (id === 'power') { this.power = !this.power; this.powerBtn.classList.toggle('is-on', this.power); this.face.classList.toggle('is-off', !this.power); this.dialog = null; this.dirty = true; return; }
    if (!this.power) return;
    const m = /^ch([1-4])$/.exec(id);
    if (m) {
      const n = Number(m[1]), c = s.ch[n];
      if (!c.on) { this.active = n; this.dialog = id; this.scpi(`:CHANnel${n}:SWITch ON`); }
      else if (this.active !== n) { this.active = n; this.dialog = id; this.paintPanel(); this.dirty = true; }
      else { if (this.dialog === id) this.dialog = null; this.scpi(`:CHANnel${n}:SWITch OFF`); const next = [1, 2, 3, 4].find((k) => s.ch[k].on); if (next) this.active = next; this.paintPanel(); }
      return;
    }
    if (NOT_BUILT[id]) return this.say(`${NOT_BUILT[id]} is not built yet`);
    switch (id) {
      case 'run': this.scpi(s.running ? ':TRIGger:STOP' : ':TRIGger:RUN'); break;
      case 'autoset': this.scpi(':AUToset'); this.active = [1, 2, 3, 4].find((k) => s.ch[k].on) || 1; this.dialog = null; this.paintPanel(); this.say(s.ch[this.active].on ? 'Auto Setup' : 'Auto Setup: no signal found'); break;
      case 'default': this.scpi('*RST'); this.active = 1; this.dialog = null; this.paintPanel(); this.say('Default setup'); break;
      case 'touch': this.scpi(`:SYSTem:TOUCh ${s.touch ? 'OFF' : 'ON'}`); break;
      case 'cursors': if (!s.cursor.on) { this.scpi(':CURSor ON'); this.dialog = 'cursor'; } else if (this.dialog === 'cursor') { this.scpi(':CURSor OFF'); this.dialog = null; } else this.open('cursor'); break;
      case 'measure': if (!s.meas.on) { this.scpi(`:MEASure:SIMPle:SOURce C${this.active};:MEASure ON`); this.dialog = 'measure'; } else if (this.dialog === 'measure') { this.scpi(':MEASure OFF'); this.dialog = null; } else this.open('measure'); break;
      case 'acquire': this.open('acquire'); break;
      case 'display': this.open('display'); break;
      case 'trigsetup': this.open('trigger'); break;
      case 'clear': this.scpi(':ACQuire:CSWeep'); this.say('Sweeps cleared'); break;
      case 'auto': this.scpi(':TRIGger:MODE AUTO'); break;
      case 'normal': this.scpi(':TRIGger:MODE NORMal'); break;
      case 'single': this.scpi(':TRIGger:MODE SINGle'); break;
      case 'zoom': this.scpi(`:TIMebase:WINDow ${s.tb.zoom ? 'OFF' : 'ON'}`); break;
      case 'roll': s.roll = !s.roll; if (s.roll) s.running = true; s.emit(); this.say(s.roll ? 'Roll on' : 'Roll off'); break;
      case 'math': if (!s.math && !(s.ch[1].on && s.ch[2].on)) { this.say('Math F1 = C1 + C2 needs channels 1 and 2 on'); break; } s.math = !s.math; s.emit(); this.say(s.math ? 'Math F1 = C1 + C2' : 'Math off'); break;
      case 'ref': if (s.ref) { s.ref = null; s.emit(); this.say('Ref off'); } else if (s.shown() && s.ch[this.active].on) { const c = s.ch[this.active]; s.ref = { n: this.active, frame: s.shown(), scale: c.scale, offset: c.offset }; s.emit(); this.say(`REFA = C${this.active}`); } else this.say('Ref needs an active channel'); break;
      case 'navigate': this.say(s.running ? 'Navigate: stop acquisition, then step through history' : `History frame ${s.hidx + 1} of ${s.history.length}`); break;
      case 'prev': case 'next': case 'stopnav':
        if (s.running) { this.say('Stop acquisition to step through history'); break; }
        this.scpi(`:HISTORy:FRAMe ${id === 'stopnav' ? s.history.length : s.hidx + 1 + (id === 'next' ? 1 : -1)}`); this.say(`History frame ${s.hidx + 1} of ${s.history.length}`); break;
      default: break;
    }
  }
  turn(id, steps) {
    if (!this.power || !steps) return;
    const s = this.sim, d = Math.sign(steps), n = this.active, c = s.ch[n], k = this.keys['knob-' + id];
    this.angles[id] = (this.angles[id] || 0) + steps * 18; k?.style.setProperty('--a', `${this.angles[id]}deg`);
    for (let i = 0; i < Math.abs(steps); i++) {
      if (id === 'vscale') { if (!c.on) return this.say('No active channel'); const v = c.fine ? c.scale * (1 - d * 0.02) : VSTEPS[clamp(VSTEPS.indexOf(nearest(VSTEPS, c.scale)) - d, 0, VSTEPS.length - 1)]; this.scpi(`:CHANnel${n}:SCALe ${sci(v)}`); }
      else if (id === 'vpos') { if (!c.on) return this.say('No active channel'); this.scpi(`:CHANnel${n}:OFFSet ${sci(c.offset + d * c.scale * 0.1)}`); }
      else if (id === 'hscale') {
        if (s.tb.zoom && s.tb.knob === 'zoom') this.scpi(`:TIMebase:WINDow:SCALe ${sci(TSTEPS[clamp(TSTEPS.indexOf(s.tb.wscale) - d, 0, TSTEPS.indexOf(s.tb.scale))])}`);
        else this.scpi(`:TIMebase:SCALe ${sci(TSTEPS[clamp(TSTEPS.indexOf(s.tb.scale) - d, 0, TSTEPS.length - 1)])}`);
      }
      else if (id === 'hpos') { if (s.tb.zoom && s.tb.knob === 'zoom') this.scpi(`:TIMebase:WINDow:DELay ${sci(s.tb.wdelay - d * s.tb.wscale * 0.1)}`); else this.scpi(`:TIMebase:DELay ${sci(s.tb.delay - d * s.tb.scale * 0.1)}`); }
      else if (id === 'level') this.scpi(`:TRIGger:EDGE:LEVel ${sci(s.trig.level + d * s.ch[s.trig.source].scale * 0.05)}`);
      else if (id === 'universal') {
        if (s.cursor.on) { const x = s.cursor.sel === 1 ? 'X1' : 'X2'; this.scpi(`:CURSor:${x} ${sci(s.cursor[x.toLowerCase()] + d * s.tb.scale * 0.05)}`); }
        else this.scpi(`:DISPlay:INTensity ${s.display.intensity + d * 5}`);
      }
    }
  }
  push(id) {
    if (!this.power) return;
    const s = this.sim, n = this.active, c = s.ch[n];
    if (id === 'vscale') { c.fine = !c.fine; if (!c.fine) s.setScale(n, c.scale); s.emit(); this.say(c.fine ? 'Fine adjust' : 'Coarse adjust'); }
    else if (id === 'vpos') this.scpi(`:CHANnel${n}:OFFSet ${sci(0)}`);
    else if (id === 'hscale') { if (!s.tb.zoom) return this.say('Zoom is off'); s.tb.knob = s.tb.knob === 'zoom' ? 'main' : 'zoom'; s.emit(); this.say(s.tb.knob === 'zoom' ? 'Zoom window' : 'Main window'); }
    else if (id === 'hpos') this.scpi(s.tb.zoom && s.tb.knob === 'zoom' ? `:TIMebase:WINDow:DELay ${sci(s.tb.delay)}` : `:TIMebase:DELay ${sci(0)}`);
    else if (id === 'level') this.scpi(`:TRIGger:EDGE:LEVel ${sci(s.half(s.trig.source))}`);
    else if (id === 'universal') { if (!s.cursor.on) return this.say('Universal knob: trace intensity'); s.cursor.sel = s.cursor.sel === 1 ? 2 : 1; s.emit(); this.say(`Cursor X${s.cursor.sel}`); }
  }
  paintPanel() {
    const s = this.sim, K = this.keys, lit = (id, on, cls = 'is-lit') => K[id]?.classList.toggle(cls, !!on);
    for (const n of [1, 2, 3, 4]) { lit(`ch${n}`, s.ch[n].on); lit(`ch${n}`, s.ch[n].on && this.active === n, 'is-active'); this.benchSel[n].value = s.benchKey[n]; }
    lit('run', s.running, 'is-run'); lit('run', !s.running, 'is-stop');
    lit('auto', s.trig.mode === 'AUTO'); lit('normal', s.trig.mode === 'NORMal'); lit('single', s.trig.mode === 'SINGle');
    lit('touch', s.touch); lit('roll', s.roll); lit('zoom', s.tb.zoom); lit('cursors', s.cursor.on); lit('measure', s.meas.on); lit('math', s.math); lit('ref', !!s.ref);
  }
  dialogDef(id) {
    const s = this.sim, cyc = (list, cur) => list[(list.indexOf(cur) + 1) % list.length], on = (b) => (b ? 'On' : 'Off');
    const m = /^ch([1-4])$/.exec(id || '');
    if (m) {
      const n = Number(m[1]), c = s.ch[n];
      return { title: `C${n}`, color: COLORS[n], rows: [
        ['Trace', on(c.on), () => this.press(`ch${n}`)],
        ['Coupling', c.coupling, () => this.scpi(`:CHANnel${n}:COUPling ${cyc(['DC', 'AC', 'GND'], c.coupling)}`)],
        ['BW Limit', c.bwl === 'FULL' ? 'Full' : '20M', () => this.scpi(`:CHANnel${n}:BWLimit ${c.bwl === 'FULL' ? '20M' : 'FULL'}`)],
        ['Probe', `${c.probe}X`, () => this.scpi(`:CHANnel${n}:PROBe VALue,${sci(cyc([1, 10, 100], c.probe))}`)],
        ['Invert', on(c.invert), () => this.scpi(`:CHANnel${n}:INVert ${c.invert ? 'OFF' : 'ON'}`)],
      ] };
    }
    if (id === 'trigger') return { title: 'Trigger', color: COLORS[s.trig.source], rows: [
      ['Type', 'Edge', null],
      ['Source', s.trig.ext || `C${s.trig.source}`, () => this.scpi(`:TRIGger:EDGE:SOURce C${s.trig.source % 4 + 1}`)],
      ['Slope', SLOPE[s.trig.slope], () => this.scpi(`:TRIGger:EDGE:SLOPe ${cyc(['RISing', 'FALLing', 'ALTernate'], s.trig.slope)}`)],
      ['Level', fmt(s.trig.level, 'V'), null],
    ] };
    if (id === 'acquire') {
      const rows = [['Acquisition', ACQ[s.acq.type], () => { const t = cyc(['NORMal', 'PEAK', 'AVERage', 'ERES'], s.acq.type); this.scpi(`:ACQuire:TYPE ${t}${t === 'AVERage' ? ',' + s.acq.avg : ''}`); }]];
      if (s.acq.type === 'AVERage') rows.push(['Averages', String(s.acq.avg), () => this.scpi(`:ACQuire:TYPE AVERage,${cyc([4, 16, 32, 64, 128, 256], s.acq.avg)}`)]);
      rows.push(['Sa Rate', fmt(s.srate(), 'Sa/s'), null], ['Points', fmt(s.srate() * 10 * s.tb.scale, 'pts'), null]);
      return { title: 'Acquire', color: '#d7e4ec', rows };
    }
    if (id === 'cursor') return { title: 'Cursors', color: '#d7e4ec', rows: [
      ['Cursors', on(s.cursor.on), () => this.scpi(`:CURSor ${s.cursor.on ? 'OFF' : 'ON'}`)],
      ['Select', `X${s.cursor.sel}`, () => this.push('universal')],
    ] };
    if (id === 'measure') return { title: 'Measure', color: COLORS[s.meas.source], rows: [
      ['Measure', on(s.meas.on), () => this.scpi(`:MEASure ${s.meas.on ? 'OFF' : 'ON'}`)],
      ['Mode', 'Simple', null],
      ['Source', `C${s.meas.source}`, () => this.scpi(`:MEASure:SIMPle:SOURce C${s.meas.source % 4 + 1}`)],
    ] };
    if (id === 'display') return { title: 'Display', color: '#d7e4ec', rows: [
      ['Persistence', on(s.display.persist), () => this.scpi(`:DISPlay:PERSistence ${s.display.persist ? 'OFF' : 'INFinite'}`)],
      ['Intensity', `${s.display.intensity}%`, null],
    ] };
    return null;
  }

  // ----- Help: the manuals screen (static/biggy-instrument-help.js) -----
  openHelp(query) { this.keys.help.classList.add('is-lit'); return this.helpView.open(query); }

  // ----- screen -----
  tick(ts) {
    if (!this.root) return;
    this.raf = requestAnimationFrame((t) => this.tick(t));
    const s = this.sim;
    if (this.power && s.running && !this.live) {     // review 94: the live scope's status is never the simulator's
      const every = s.roll ? 50 : clamp(s.tb.scale * 10000, 50, 2000);
      if (ts - this.lastAcq >= every) { this.lastAcq = ts; if (s.acquire(ts / 1000)) { this.dirty = true; if (!s.running) this.paintPanel(); } }
    }
    if (this.toast && ts > this.toast.until) { this.toast = null; this.dirty = true; }
    // review 104: a missing or old instrument screen is never shown under LIVE (no simulator trace, no frozen frame)
    const old = !!this.live && (!this.live.img || performance.now() - (this.live.at || 0) > 4000);
    if (this.live && old !== this.live.old) { this.live.old = old; this.dirty = true;
      this.simChip.textContent = (old ? 'LIVE · NO SCREEN ' : 'LIVE ') + (this.live.host || ''); }
    if (this.dirty) { this.dirty = false; this.draw();
      if (this.live && this.power) {
        if (old) { const g = this.ctx; g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = '#000'; g.fillRect(0, 26, 1024, 574);
          g.fillStyle = '#ffcc33'; g.font = 'bold 22px Helvetica, Arial, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
          g.fillText('No current screen from the scope', 512, 300); }
        else this.ctx.drawImage(this.live.img, 0, 0, 1024, 600);
      } }
  }
  pt(e) { const r = this.canvas.getBoundingClientRect(); return { x: (e.clientX - r.left) * 1024 / r.width, y: (e.clientY - r.top) * 600 / r.height }; }
  screenDown(e) {
    if (!this.power) return;
    if (!this.sim.touch) return this.say('Touch screen is off (Touch button)');
    const p = this.pt(e), hit = [...this.hits].reverse().find((h) => p.x >= h.x && p.x < h.x + h.w && p.y >= h.y && p.y < h.y + h.h);
    if (hit) { hit.fn(); this.dirty = true; return; }
    const c = this.sim.ch[this.active];
    if (p.y > 30 && p.y < 510 && p.x > 32 && p.x < 992) { this.drag = { x: p.x, y: p.y, offset: c.offset, delay: this.sim.tb.delay }; this.canvas.setPointerCapture(e.pointerId); }
  }
  screenMove(e) {
    if (!this.drag) return;
    const p = this.pt(e), s = this.sim, c = s.ch[this.active], dx = p.x - this.drag.x, dy = p.y - this.drag.y;
    if (Math.abs(dy) >= Math.abs(dx)) { if (c.on && Math.abs(dy) > 3) this.scpi(`:CHANnel${this.active}:OFFSet ${sci(this.drag.offset - dy / 60 * c.scale)}`); }
    else if (Math.abs(dx) > 3) this.scpi(`:TIMebase:DELay ${sci(this.drag.delay - dx / 96 * s.tb.scale)}`);
  }
  draw() {
    const g = this.ctx, s = this.sim; this.hits = [];
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.fillStyle = '#000'; g.fillRect(0, 0, 1024, 600);
    if (!this.power) return;
    const hit = (x, y, w, h, fn) => this.hits.push({ x, y, w, h, fn });
    // menu bar
    g.fillStyle = '#16191d'; g.fillRect(0, 0, 1024, 26); g.font = '13px Helvetica, Arial, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'left';
    const menus = [['Utility', null], ['Display', () => this.open('display')], ['Acquire', () => this.open('acquire')], ['Trigger', () => this.open('trigger')],
      ['Cursors', () => this.press('cursors')], ['Meas', () => this.press('measure')], ['Math', () => this.press('math')], ['Analysis', null]];
    let mx = 10;
    for (const [name, fn] of menus) { const w = g.measureText(name).width + 22; g.fillStyle = '#e6ebee'; g.fillText(name, mx + 11, 13); hit(mx, 0, w, 26, fn || (() => this.say(`${name} menu is not built yet`))); mx += w; }
    const SC = { "Trig'd": '#3fe06e', Auto: '#3fe06e', Ready: '#ffcc33', Stop: '#ff4d4d', Roll: '#3fe06e' }[s.status] || '#e6ebee';
    g.fillStyle = SC; g.fillRect(940, 4, 78, 18); g.fillStyle = '#000'; g.textAlign = 'center'; g.font = 'bold 12px Helvetica, Arial, sans-serif'; g.fillText(s.status, 979, 13);

    const f = s.shown(), zoom = s.tb.zoom;
    const main = zoom ? { x: 32, y: 30, w: 960, h: 152 } : { x: 32, y: 30, w: 960, h: 480 };
    const zr = { x: 32, y: 190, w: 960, h: 320 };
    this.grid(g, main, !zoom);
    if (f) {
      if (s.display.persist) for (const old of s.history.slice(Math.max(0, s.hidx - 12), s.hidx)) this.plot(g, main, old, s.tb.scale, s.tb.delay, 0.22);
      this.plot(g, main, f, s.tb.scale, s.tb.delay, 1);
    }
    this.marks(g, main, s.tb.scale, s.tb.delay);
    if (zoom) {
      const x0 = main.x + ((s.tb.wdelay - 5 * s.tb.wscale - s.tb.delay) / (10 * s.tb.scale) + 0.5) * main.w, x1 = x0 + main.w * s.tb.wscale / s.tb.scale;
      g.fillStyle = 'rgba(120,128,138,.42)'; const a = clamp(x0, main.x, main.x + main.w), b = clamp(x1, main.x, main.x + main.w);
      g.fillRect(main.x, main.y, a - main.x, main.h); g.fillRect(b, main.y, main.x + main.w - b, main.h);
      this.grid(g, zr, true); if (f) this.plot(g, zr, f, s.tb.wscale, s.tb.wdelay, 1); this.marks(g, zr, s.tb.wscale, s.tb.wdelay);
      const act = s.tb.knob === 'zoom' ? zr : main; g.save(); g.setLineDash([6, 4]); g.strokeStyle = '#fff'; g.lineWidth = 1; g.strokeRect(act.x + 0.5, act.y + 0.5, act.w - 1, act.h - 1); g.restore();
      g.fillStyle = '#e6ebee'; g.font = '11px Helvetica, Arial, sans-serif'; g.textAlign = 'left'; g.fillText(`Z ${fmt(s.tb.wscale, 's')}/div  ${fmt(s.tb.wdelay, 's')}`, zr.x + 6, zr.y + 10);
    }
    // cursors
    const R = zoom ? zr : main, wsc = zoom ? s.tb.wscale : s.tb.scale, wdl = zoom ? s.tb.wdelay : s.tb.delay;
    if (s.cursor.on) {
      g.save(); g.beginPath(); g.rect(R.x, R.y, R.w, R.h); g.clip();
      for (const k of [1, 2]) { const x = R.x + ((s.cursor[`x${k}`] - wdl) / (10 * wsc) + 0.5) * R.w; g.strokeStyle = '#fff'; g.lineWidth = 1; g.setLineDash(s.cursor.sel === k ? [] : [5, 4]); g.beginPath(); g.moveTo(x, R.y); g.lineTo(x, R.y + R.h); g.stroke(); g.setLineDash([]); g.fillStyle = '#fff'; g.font = '11px Helvetica, Arial, sans-serif'; g.textAlign = 'left'; g.fillText(`X${k}`, x + 3, R.y + R.h - 10); }
      g.restore();
      const dx = s.cursor.x2 - s.cursor.x1, bx = R.x + 8, by = R.y + 22;
      g.fillStyle = 'rgba(10,14,18,.86)'; g.fillRect(bx, by, 150, 66); g.strokeStyle = '#59636d'; g.strokeRect(bx + 0.5, by + 0.5, 150, 66);
      g.fillStyle = '#e6ebee'; g.font = '12px Helvetica, Arial, sans-serif'; g.textAlign = 'left';
      [`X1  ${fmt(s.cursor.x1, 's')}`, `X2  ${fmt(s.cursor.x2, 's')}`, `ΔX  ${fmt(dx, 's')}`, `1/ΔX  ${dx ? fmt(Math.abs(1 / dx), 'Hz') : '****'}`].forEach((t, i) => g.fillText(t, bx + 8, by + 11 + i * 15));
    }
    // measurements
    if (s.meas.on) {
      const m = s.measure(s.meas.source), y = 488; g.fillStyle = 'rgba(10,14,18,.86)'; g.fillRect(32, y, 960, 22);
      g.font = '12px Helvetica, Arial, sans-serif'; g.textAlign = 'left'; g.fillStyle = COLORS[s.meas.source];
      const txt = m ? `C${s.meas.source}   Pk-Pk ${fmt(m.PKPK, 'V')}   Max ${fmt(m.MAX, 'V')}   Min ${fmt(m.MIN, 'V')}   Mean ${fmt(m.MEAN, 'V')}   RMS ${fmt(m.RMS, 'V')}   Freq ${fmt(m.FREQ, 'Hz')}   Period ${fmt(m.PER, 's')}   Duty ${m.DUTY == null ? '****' : m.DUTY.toFixed(1) + '%'}` : `C${s.meas.source} is off`;
      g.fillText(txt, 40, y + 11);
    }
    // descriptor boxes
    const by = 516, bh = 80; g.textAlign = 'left';
    for (const n of [1, 2, 3, 4]) {
      const c = s.ch[n]; if (!c.on) continue; const x = 4 + (n - 1) * 124, w = 120;
      g.fillStyle = '#101418'; g.fillRect(x, by, w, bh); g.strokeStyle = this.active === n ? '#fff' : COLORS[n]; g.lineWidth = this.active === n ? 2 : 1; g.strokeRect(x + 0.5, by + 0.5, w - 1, bh - 1);
      g.fillStyle = COLORS[n]; g.fillRect(x + 1, by + 1, 34, 20); g.fillStyle = '#000'; g.font = 'bold 13px Helvetica, Arial, sans-serif'; g.fillText(`C${n}`, x + 7, by + 11);
      g.fillStyle = '#e6ebee'; g.font = '12px Helvetica, Arial, sans-serif'; g.fillText(`${c.coupling === 'GND' ? 'GND' : c.coupling + '1M'}`, x + 42, by + 11);
      g.fillText(`${fmt(c.scale, 'V')}/div`, x + 7, by + 32); g.fillText(fmt(c.offset, 'V'), x + 7, by + 49);
      g.fillStyle = '#9fb0bb'; g.fillText(`${c.bwl === 'FULL' ? 'FULL' : '20M'}   ${c.probe}X${c.invert ? '  INV' : ''}`, x + 7, by + 66);
      hit(x, by, w, bh, () => { this.active = n; this.dialog = `ch${n}`; this.paintPanel(); });
    }
    if (s.math) { g.fillStyle = COLORS.F; g.font = 'bold 12px Helvetica, Arial, sans-serif'; g.fillText('F1 = C1+C2', 504, by + 11); }
    if (s.ref) { g.fillStyle = COLORS.R; g.font = 'bold 12px Helvetica, Arial, sans-serif'; g.fillText(`REFA = C${s.ref.n}`, 504, by + 30); }
    let x = 620, w = 190;
    g.fillStyle = '#101418'; g.fillRect(x, by, w, bh); g.strokeStyle = '#59636d'; g.lineWidth = 1; g.strokeRect(x + 0.5, by + 0.5, w - 1, bh - 1);
    g.fillStyle = '#e6ebee'; g.font = 'bold 12px Helvetica, Arial, sans-serif'; g.fillText('Timebase', x + 7, by + 11); g.font = '12px Helvetica, Arial, sans-serif';
    g.fillText(fmt(s.tb.delay, 's'), x + 80, by + 11); g.fillText(`${fmt(s.tb.scale, 's')}/div`, x + 7, by + 32);
    g.fillText(fmt(s.srate(), 'Sa/s'), x + 7, by + 49); g.fillText(fmt(s.srate() * 10 * s.tb.scale, 'pts'), x + 100, by + 49);
    g.fillStyle = '#9fb0bb'; g.fillText(`${ACQ[s.acq.type]}${s.roll ? '   Roll' : ''}`, x + 7, by + 66);
    hit(x, by, w, bh, () => this.open('acquire'));
    x = 816; w = 204; const tc = COLORS[s.trig.source];
    g.fillStyle = '#101418'; g.fillRect(x, by, w, bh); g.strokeStyle = '#59636d'; g.strokeRect(x + 0.5, by + 0.5, w - 1, bh - 1);
    g.fillStyle = '#e6ebee'; g.font = 'bold 12px Helvetica, Arial, sans-serif'; g.fillText('Trigger', x + 7, by + 11);
    g.fillStyle = tc; g.fillText(`${s.trig.ext || 'C' + s.trig.source} DC`, x + 70, by + 11);
    g.fillStyle = '#e6ebee'; g.font = '12px Helvetica, Arial, sans-serif';
    g.fillText({ AUTO: 'Auto', NORMal: 'Normal', SINGle: 'Single' }[s.trig.mode], x + 7, by + 32); g.fillText(fmt(s.trig.level, 'V'), x + 100, by + 32);
    g.fillText('Edge', x + 7, by + 49); g.fillText(SLOPE[s.trig.slope], x + 100, by + 49);
    hit(x, by, w, bh, () => this.open('trigger'));
    // dialog box
    const d = this.dialogDef(this.dialog);
    if (d) {
      const dx = 796, dy = 30, dw = 196, rh = 36, dh = 28 + d.rows.length * rh + 6;
      g.fillStyle = 'rgba(16,20,24,.96)'; g.fillRect(dx, dy, dw, dh); g.strokeStyle = '#59636d'; g.lineWidth = 1; g.strokeRect(dx + 0.5, dy + 0.5, dw - 1, dh - 1);
      g.fillStyle = d.color; g.fillRect(dx + 1, dy + 1, dw - 2, 24); g.fillStyle = '#000'; g.font = 'bold 13px Helvetica, Arial, sans-serif'; g.textAlign = 'left'; g.fillText(d.title, dx + 8, dy + 13);
      g.textAlign = 'right'; g.fillText('✕', dx + dw - 8, dy + 13);
      hit(dx, dy, dw, dh, () => {}); hit(dx + dw - 30, dy, 30, 26, () => { this.dialog = null; });
      d.rows.forEach(([label, value, fn], i) => {
        const ry = dy + 30 + i * rh; g.fillStyle = fn ? '#1d252c' : '#12171b'; g.fillRect(dx + 5, ry, dw - 10, rh - 5);
        g.textAlign = 'left'; g.fillStyle = '#9fb0bb'; g.font = '12px Helvetica, Arial, sans-serif'; g.fillText(label, dx + 12, ry + 15);
        g.textAlign = 'right'; g.fillStyle = fn ? '#fff' : '#9fb0bb'; g.font = 'bold 12px Helvetica, Arial, sans-serif'; g.fillText(value, dx + dw - 12, ry + 15);
        if (fn) hit(dx + 5, ry, dw - 10, rh - 5, fn);
      });
    }
    if (this.toast) {
      g.font = '13px Helvetica, Arial, sans-serif'; g.textAlign = 'center'; const tw = g.measureText(this.toast.text).width + 28;
      g.fillStyle = 'rgba(16,20,24,.94)'; g.fillRect(512 - tw / 2, 440, tw, 30); g.strokeStyle = '#8b97a1'; g.strokeRect(512 - tw / 2 + 0.5, 440.5, tw - 1, 29);
      g.fillStyle = '#fff'; g.fillText(this.toast.text, 512, 455);
    }
  }
  grid(g, R, labels) {
    g.save(); g.strokeStyle = 'rgba(255,255,255,.2)'; g.lineWidth = 1; g.beginPath();
    for (let i = 0; i <= 10; i++) { const x = Math.round(R.x + i * R.w / 10) + 0.5; g.moveTo(x, R.y); g.lineTo(x, R.y + R.h); }
    for (let j = 0; j <= 8; j++) { const y = Math.round(R.y + j * R.h / 8) + 0.5; g.moveTo(R.x, y); g.lineTo(R.x + R.w, y); }
    g.stroke(); g.strokeStyle = 'rgba(255,255,255,.45)'; g.beginPath();
    const cx = R.x + R.w / 2, cy = R.y + R.h / 2;
    for (let i = 0; i <= 50; i++) { const x = Math.round(R.x + i * R.w / 50) + 0.5; g.moveTo(x, cy - 3); g.lineTo(x, cy + 3); }
    for (let j = 0; j <= 40; j++) { const y = Math.round(R.y + j * R.h / 40) + 0.5; g.moveTo(cx - 3, y); g.lineTo(cx + 3, y); }
    g.stroke(); g.restore(); void labels;
  }
  plot(g, R, f, scale, delay, alpha) {
    const s = this.sim, yd = R.h / 8, lo = f.delay - 5 * f.tb, hi = f.delay + 5 * f.tb, step = 10 * scale / (R.w - 1);
    g.save(); g.beginPath(); g.rect(R.x, R.y, R.w, R.h); g.clip(); g.globalAlpha = alpha * (0.3 + 0.7 * s.display.intensity / 100); g.lineWidth = 1.6; g.lineJoin = 'round';
    const line = (color, fn) => {
      g.strokeStyle = color; g.beginPath(); let pen = false;
      for (let i = 0; i < R.w; i++) { const t = delay + (i / (R.w - 1) - 0.5) * 10 * scale; if (t < lo || t > hi) { pen = false; continue; } const y = R.y + R.h / 2 - fn(t, i) * yd; if (pen) g.lineTo(R.x + i, y); else { g.moveTo(R.x + i, y); pen = true; } }
      g.stroke();
    };
    const band = (color, vlo, vhi) => {                           // many cycles per pixel: the trace is a filled band
      const a = clamp(R.x + ((lo - delay) / (10 * scale) + 0.5) * R.w, R.x, R.x + R.w), b = clamp(R.x + ((hi - delay) / (10 * scale) + 0.5) * R.w, R.x, R.x + R.w);
      const y1 = R.y + R.h / 2 - vhi * yd, y2 = R.y + R.h / 2 - vlo * yd; g.fillStyle = color; g.globalAlpha *= 0.6; g.fillRect(a, y1 - 1, b - a, y2 - y1 + 2); g.globalAlpha /= 0.6;
    };
    for (const n of [1, 2, 3, 4]) {
      const c = s.ch[n]; if (!c.on) continue; const sig = f.bench[n];
      if (sig.f && sig.f * step > 0.5 && c.coupling !== 'GND') { const [a, b] = s.span(n, f.bench); band(COLORS[n], (a + c.offset) / c.scale, (b + c.offset) / c.scale); }
      else line(COLORS[n], (t, i) => (s.sample(n, f, t, i) + c.offset) / c.scale);
    }
    if (alpha === 1 && s.math && s.ch[1].on && s.ch[2].on) line(COLORS.F, (t, i) => (s.sample(1, f, t, i) + s.sample(2, f, t, i)) / s.ch[1].scale);
    if (alpha === 1 && s.ref) { const r = s.ref, rf = r.frame; g.strokeStyle = COLORS.R; g.beginPath(); let pen = false; const rlo = rf.delay - 5 * rf.tb, rhi = rf.delay + 5 * rf.tb;
      for (let i = 0; i < R.w; i++) { const t = delay + (i / (R.w - 1) - 0.5) * 10 * scale; if (t < rlo || t > rhi) { pen = false; continue; } const y = R.y + R.h / 2 - (s.sample(r.n, rf, t, i) + r.offset) / r.scale * yd; if (pen) g.lineTo(R.x + i, y); else { g.moveTo(R.x + i, y); pen = true; } }
      g.stroke(); }
    g.restore();
  }
  marks(g, R, scale, delay) {
    const s = this.sim, yd = R.h / 8, cy = R.y + R.h / 2; g.save(); g.font = 'bold 11px Helvetica, Arial, sans-serif'; g.textBaseline = 'middle';
    for (const n of [1, 2, 3, 4]) {
      const c = s.ch[n]; if (!c.on) continue; const y = clamp(cy - c.offset / c.scale * yd, R.y + 7, R.y + R.h - 7);
      g.fillStyle = COLORS[n]; g.beginPath(); g.moveTo(R.x - 28, y - 8); g.lineTo(R.x - 9, y - 8); g.lineTo(R.x - 1, y); g.lineTo(R.x - 9, y + 8); g.lineTo(R.x - 28, y + 8); g.closePath(); g.fill();
      g.fillStyle = '#000'; g.textAlign = 'center'; g.fillText(String(n), R.x - 18, y);
    }
    const tc = s.ch[s.trig.source], ty = clamp(cy - (s.trig.level + tc.offset) / tc.scale * yd, R.y + 7, R.y + R.h - 7);
    g.fillStyle = COLORS[s.trig.source]; g.beginPath(); g.moveTo(R.x + R.w + 28, ty - 8); g.lineTo(R.x + R.w + 9, ty - 8); g.lineTo(R.x + R.w + 1, ty); g.lineTo(R.x + R.w + 9, ty + 8); g.lineTo(R.x + R.w + 28, ty + 8); g.closePath(); g.fill();
    g.fillStyle = '#000'; g.textAlign = 'center'; g.fillText('T', R.x + R.w + 18, ty);
    if (!s.roll) {
      const tx = R.x + (-delay / (10 * scale) + 0.5) * R.w, x = clamp(tx, R.x + 6, R.x + R.w - 6); g.fillStyle = COLORS[s.trig.source]; g.beginPath();
      if (tx < R.x) { g.moveTo(x - 6, R.y + 7); g.lineTo(x + 5, R.y + 1); g.lineTo(x + 5, R.y + 13); }
      else if (tx > R.x + R.w) { g.moveTo(x + 6, R.y + 7); g.lineTo(x - 5, R.y + 1); g.lineTo(x - 5, R.y + 13); }
      else { g.moveTo(x - 6, R.y); g.lineTo(x + 6, R.y); g.lineTo(x, R.y + 10); }
      g.closePath(); g.fill();
    }
    g.restore();
  }

  close() {
    if (!this.root) return;
    cancelAnimationFrame(this.raf); clearInterval(this.liveTimer); this.live = null; this.ro?.disconnect(); document.removeEventListener('keydown', this.onKey);
    if (this.mount && this.previousScope) window.BiggyScope = this.previousScope; else delete window.BiggyScope;
    this.root.remove(); this.root = null;
    if (!this.mount) document.body.classList.remove('argus-fleet-desktop-active');
    this.onClosed();
  }
}
