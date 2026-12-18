// TOOLS > INSTRUMENTS > SIGNAL GENERATOR (2026-12-06).
// Face of the UNI-T UTG962E, laid out from the UTG900E Series User Manual V1.0 (front panel p.7, function interface p.9).
// The instrument has a USB interface only (User Manual p.8); until it is connected the screen is fed by SigGenSim,
// which takes the SCPI command names of the UTG900E Series Programming Manual. Every front-panel control goes
// through scpi(), so what Biggy learns here is the command set the real instrument takes.

import { InstrumentHelp } from '/static/biggy-instrument-help.js?v=20261206e';

const MANUALS = '/static/biggy-instruments/signal-generator/manuals';
const SIGGEN_API = '/api/biggy/bench/siggen';
const tokG = () => window.__HERMES_CONFIG__?.csrfToken;
const COLOR = { 1: '#ffd84a', 2: '#39d6f5' };
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const frac = (x) => x - Math.floor(x);
const num = (v) => String(Number(Number(v).toPrecision(12)));
const FMAX = { SINe: 60e6, SQUare: 20e6, PULSe: 20e6, RAMP: 400e3, ARB: 20e6, NOISe: 60e6, DC: 60e6 };   // upper frequency by waveform (Hz)
const WAVE_LABEL = { SINe: 'Sine', SQUare: 'Square', PULSe: 'Pulse', RAMP: 'Ramp', ARB: 'Arb', NOISe: 'Noise', DC: 'DC' };
const MODWAVE_LABEL = { SINe: 'Sine', SQUare: 'Square', UPRamp: 'UpRamp', DNRamp: 'DnRamp', ARB: 'Arb', NOISe: 'Noise' };
const MODE_LABEL = { CONTINUE: 'Continue', AM: 'AM', PM: 'PM', FM: 'FM', FSK: 'FSK', Line: 'Sweep Line', Log: 'Sweep Log' };

// SCPI header matching (":CHANnel1:BASE:FREQuency" and ":CHAN1:BASE:FREQ" are the same command)
const spec = (s) => new RegExp('^:?' + s.split(':').map((tok) => {
  const n = tok.endsWith('#'); if (n) tok = tok.slice(0, -1);
  const short = tok.replace(/[a-z]/g, ''), rest = tok.slice(short.length);
  return short + (rest ? `(?:${rest.toUpperCase()})?` : '') + (n ? '([12])' : '');
}).join(':') + '$');
const pick = (arg, list) => { const a = String(arg || '').toUpperCase(); return list.find((v) => a === v.toUpperCase() || a === v.replace(/[a-z]/g, '')) || null; };
const isOn = (a) => /^(ON|1)$/i.test(String(a || '').trim());

// ---------------- waveform shapes (one cycle, -1..1) ----------------
function arbShape(i, f) {                                      // stand-ins for the built-in arbitrary waves
  switch (((i % 6) + 6) % 6) {
    case 0: { const x = 8 * Math.PI * (f - 0.5); return Math.abs(x) < 1e-6 ? 1 : 2 * Math.sin(x) / x * 0.8 - 0.2; }
    case 1: return 1 - 2 * Math.exp(-5 * f);
    case 2: return 2 * Math.exp(-5 * f) - 1;
    case 3: return 0.75 * (Math.sin(2 * Math.PI * f) + Math.sin(6 * Math.PI * f) / 3) * 1.15;
    case 4: return 2 * Math.abs(Math.sin(2 * Math.PI * f)) - 1;
    default: return -1 + 2 * Math.floor(f * 5) / 4;
  }
}
function shape(c, p) {
  const f = frac(p);
  switch (c.wave) {
    case 'SINe': return Math.sin(2 * Math.PI * p);
    case 'SQUare': case 'PULSe': return f < c.duty / 100 ? 1 : -1;
    case 'RAMP': { const s = c.sym / 100; if (s <= 0) return 1 - 2 * f; if (s >= 1) return -1 + 2 * f; return f < s ? -1 + 2 * f / s : 1 - 2 * (f - s) / (1 - s); }
    case 'ARB': return arbShape(c.arb, f);
    case 'NOISe': return Math.sin(p * 913.7) * Math.sin(p * 331.3 + 1.7) * 1.4 * Math.sin(p * 77.1);
    default: return 0;
  }
}
function modShape(w, p) {
  const f = frac(p);
  switch (w) {
    case 'SQUare': return f < 0.5 ? 1 : -1;
    case 'UPRamp': return -1 + 2 * f;
    case 'DNRamp': return 1 - 2 * f;
    case 'ARB': return arbShape(0, f);
    case 'NOISe': return Math.sin(p * 91.7) * Math.sin(p * 33.1 + 0.5);
    default: return Math.sin(2 * Math.PI * p);
  }
}
export function preview(c, W) {                                // what the waveform area draws for a channel
  const out = new Float32Array(W), ph = c.phase / 360; let acc = 0;
  const r = clamp(c.swstop / Math.max(c.swstart, 1e-9), 1 / 8, 8), hop = clamp(c.hop / Math.max(c.freq, 1e-9), 0.2, 5);
  for (let x = 0; x < W; x++) {
    const u = x / W, m = modShape(c.modwave, 2 * u); let y;
    if (c.wave === 'DC') y = 0;
    else if (c.mode === 'AM') { const d = c.depth / 100; y = shape(c, 14 * u + ph) * (1 + d * m) / (1 + d); }
    else if (c.mode === 'FM') { acc += (14 / W) * (1 + Math.min(0.85, c.fmdev / Math.max(c.freq, 1e-9)) * m); y = shape(c, acc + ph); }
    else if (c.mode === 'PM') y = shape(c, 14 * u + ph + (c.pmdev / 360) * m);
    else if (c.mode === 'FSK') { acc += (10 / W) * (Math.floor(u * 4) % 2 ? hop : 1); y = shape(c, acc + ph); }
    else if (c.mode === 'Line') { acc += (12 / W) * (1 + (r - 1) * u) / ((1 + r) / 2); y = shape(c, acc + ph); }
    else if (c.mode === 'Log') { acc += (12 / W) * Math.pow(r, u) / ((1 + r) / 2); y = shape(c, acc + ph); }
    else y = shape(c, 2 * u + ph);
    out[x] = c.inv ? -y : y;
  }
  return out;
}

const newChannel = (n) => ({ output: false, inv: false, sync: n === 1, load: 'HIGHZ', limit: false, upper: 10, lower: -10, unit: 'VPP',
  wave: 'SINe', freq: 1000, phase: 0, amp: 0.1, offset: 0, duty: 50, sym: 50, rise: 2e-8, fall: 2e-8, arb: 0,
  mode: 'CONTINUE', modwave: 'SINe', modfreq: 100, modsrc: 'INTernal', depth: 100, fmdev: 1000, pmdev: 180, hop: 10000,
  swstart: 1000, swstop: 20000, swtime: 1 });

export class SigGenSim {
  constructor() { this.listeners = new Set(); this.buildScpi(); this.reset(); }
  on(fn) { this.listeners.add(fn); }
  emit() { for (const fn of this.listeners) fn(); }
  // Factory values follow the User Manual (sine, 1 kHz, 100 mVpp, HighZ); limits not stated there are the simulator's own.
  reset() {
    this.ch = { 1: newChannel(1), 2: newChannel(2) };
    this.sys = { lock: false, phase: 'INDependent', lang: 'ENGLish', beep: true, numfmt: 'COMMa', bright: 100, counter: false };
    this.error = ''; this.limited = false; this.emit();
  }
  vmax(c) { return c.load === 'HIGHZ' ? 10 : 10 * c.load / (c.load + 50); }                  // peak volts available at the load
  fit(c) {                                                       // keep amplitude and offset inside the output window
    const v = this.vmax(c), lo = c.limit ? Math.max(-v, c.lower) : -v, hi = c.limit ? Math.min(v, c.upper) : v;
    const a0 = c.amp, o0 = c.offset;
    c.amp = clamp(c.amp, v / 5000, Math.max(v / 5000, hi - lo));
    c.offset = c.wave === 'DC' ? clamp(c.offset, lo, hi) : clamp(c.offset, Math.min(lo + c.amp / 2, hi - c.amp / 2), Math.max(lo + c.amp / 2, hi - c.amp / 2));
    if (Math.abs(c.amp - a0) > 1e-12 || Math.abs(c.offset - o0) > 1e-12) this.limited = true;
  }
  lim(v, lo, hi) { const r = clamp(v, lo, hi); if (r !== v) this.limited = true; return r; }
  buildScpi() {
    const S = this, C = (s, fn) => [spec(s), fn], bad = () => { S.error = '-224 Illegal parameter value'; };
    const real = (a) => { const v = Number(a); return Number.isFinite(v) ? v : null; };
    const bool = (key, obj) => (q, a, n) => { const o = obj ? S.sys : S.ch[n]; if (q) return o[key] ? '1' : '0'; o[key] = isOn(a[0]); };
    const val = (key, lo, hi, after) => (q, a, n) => { const c = S.ch[n]; if (q) return num(c[key]); const v = real(a[0]); if (v == null) return bad(); c[key] = S.lim(v, typeof lo === 'function' ? lo(c) : lo, typeof hi === 'function' ? hi(c) : hi); after?.(c); };
    const en = (key, list) => (q, a, n) => { const c = S.ch[n]; if (q) return c[key]; const v = pick(a[0], list); if (!v) return bad(); c[key] = v; };
    this.cmds = [
      C('SYSTem:LOCK', bool('lock', true)),
      C('SYSTem:PHASe:MODe', (q, a) => { if (q) return S.sys.phase; const v = pick(a[0], ['INDependent', 'SYNChronization']); if (!v) return bad(); S.sys.phase = v; }),
      C('SYSTem:LANGuage', (q, a) => { if (q) return S.sys.lang; const v = pick(a[0], ['ENGLish', 'CHINese']); if (!v) return bad(); S.sys.lang = v; }),
      C('SYSTem:BEEP', bool('beep', true)),
      C('SYSTem:NUMBer:FORMat', (q, a) => { if (q) return S.sys.numfmt; const v = pick(a[0], ['COMMa', 'SPACe', 'NONe']); if (!v) return bad(); S.sys.numfmt = v; }),
      C('SYSTem:BRIGhtness', (q, a) => { if (q) return String(S.sys.bright); const v = Number(a[0]); if (![10, 30, 50, 70, 90, 100].includes(v)) return bad(); S.sys.bright = v; }),
      C('SYSTem:CYMometer', bool('counter', true)),
      C('SYSTem:CYMometer:FREQuency', (q) => (q ? '0' : bad())),
      C('SYSTem:CYMometer:PERiod', (q) => (q ? '0' : bad())),
      C('SYSTem:CYMometer:DUTY', (q) => (q ? '0' : bad())),
      C('CHANnel#:OUTPut', bool('output')),
      C('CHANnel#:INVersion', bool('inv')),
      C('CHANnel#:OUTPut:SYNC', (q, a, n) => { if (q) return S.ch[n].sync ? '1' : '0'; const on = isOn(a[0]); S.ch[n].sync = on; if (on) S.ch[3 - n].sync = false; }),
      C('CHANnel#:LIMit:ENABle', (q, a, n) => { const c = S.ch[n]; if (q) return c.limit ? '1' : '0'; c.limit = isOn(a[0]); S.fit(c); }),
      C('CHANnel#:LIMit:LOWer', val('lower', (c) => -S.vmax(c), (c) => c.upper - 0.002, (c) => S.fit(c))),
      C('CHANnel#:LIMit:UPPer', val('upper', (c) => c.lower + 0.002, (c) => S.vmax(c), (c) => S.fit(c))),
      C('CHANnel#:AMPLitude:UNIT', (q, a, n) => { if (q) return S.ch[n].unit; if (!pick(a[0], ['VPP'])) return bad(); }),
      C('CHANnel#:LOAD', (q, a, n) => {
        const c = S.ch[n]; if (q) return c.load === 'HIGHZ' ? 'HIGHZ' : num(c.load);
        const hz = /^HIGHZ$/i.test(String(a[0] || '')), v = hz ? null : real(a[0]); if (!hz && (v == null || v < 1)) return bad();
        const before = S.vmax(c); c.load = hz || v > 999 ? 'HIGHZ' : Math.round(v); const k = S.vmax(c) / before; c.amp *= k; c.offset *= k; S.fit(c); S.limited = false;
      }),
      C('CHANnel#:BASE:WAVe', (q, a, n) => { const c = S.ch[n]; if (q) return c.wave; const v = pick(a[0], Object.keys(WAVE_LABEL)); if (!v) return bad(); c.wave = v; c.freq = S.lim(c.freq, 1e-6, FMAX[v]); S.fit(c); }),
      C('CHANnel#:BASE:FREQuency', val('freq', 1e-6, (c) => FMAX[c.wave])),
      C('CHANnel#:BASE:PERiod', (q, a, n) => { const c = S.ch[n]; if (q) return num(1 / c.freq); const v = real(a[0]); if (!(v > 0)) return bad(); c.freq = S.lim(1 / v, 1e-6, FMAX[c.wave]); }),
      C('CHANnel#:BASE:PHASe', val('phase', -360, 360)),
      C('CHANnel#:BASE:AMPLitude', val('amp', 0, 20, (c) => S.fit(c))),
      C('CHANnel#:BASE:OFFSet', val('offset', -10, 10, (c) => S.fit(c))),
      C('CHANnel#:BASE:HIGH', (q, a, n) => { const c = S.ch[n]; if (q) return num(c.offset + c.amp / 2); const v = real(a[0]); if (v == null) return bad(); const low = c.offset - c.amp / 2; if (v <= low) { S.error = '-222 Data out of range'; return undefined; } c.amp = v - low; c.offset = (v + low) / 2; S.fit(c); }),
      C('CHANnel#:BASE:LOW', (q, a, n) => { const c = S.ch[n]; if (q) return num(c.offset - c.amp / 2); const v = real(a[0]); if (v == null) return bad(); const high = c.offset + c.amp / 2; if (v >= high) { S.error = '-222 Data out of range'; return undefined; } c.amp = high - v; c.offset = (high + v) / 2; S.fit(c); }),
      C('CHANnel#:BASE:DUTY', val('duty', 0.01, 99.99)),
      C('CHANnel#:RAMP:SYMMetry', val('sym', 0, 100)),
      C('CHANnel#:PULSe:RISe', val('rise', 1e-8, 1)),
      C('CHANnel#:PULSe:FALL', val('fall', 1e-8, 1)),
      C('CHANnel#:MODe', (q, a, n) => { const c = S.ch[n]; if (q) return c.mode; const v = /^CONT/i.test(String(a[0] || '')) ? 'CONTINUE' : pick(a[0], ['AM', 'PM', 'FM', 'FSK', 'Line', 'Log']); if (!v) return bad(); c.mode = v; }),
      C('CHANnel#:MODulate:WAVe', en('modwave', Object.keys(MODWAVE_LABEL))),
      C('CHANnel#:MODulate:FREQuency', val('modfreq', 2e-3, 200e3)),
      C('CHANnel#:MODulate:SOURce', en('modsrc', ['INTernal', 'EXTernal'])),
      C('CHANnel#:MODulate:DEPTh', val('depth', 0, 120)),
      C('CHANnel#:ARB:INDex', (q, a, n) => { const c = S.ch[n]; if (q) return String(c.arb); const v = real(a[0]); if (v == null) return bad(); c.arb = S.lim(Math.round(v), 0, 23); }),
      C('CHANnel#:FM:FREQuency:DEV', val('fmdev', 0, (c) => c.freq)),
      C('CHANnel#:PM:PHASe:DEV', val('pmdev', 0, 360)),
      C('CHANnel#:FSK:HOPPing:FREQuency', val('hop', 1e-6, (c) => FMAX[c.wave])),
      C('CHANnel#:SWEep:FREQuency:STARt', val('swstart', 1e-6, (c) => FMAX[c.wave])),
      C('CHANnel#:SWEep:FREQuency:STOP', val('swstop', 1e-6, (c) => FMAX[c.wave])),
      C('CHANnel#:SWEep:TIMe', val('swtime', 1e-3, 500)),
    ];
  }
  scpi(line) {
    const out = [];
    for (const part of String(line).split(';')) {
      const m = /^([^\s?]+)(\?)?\s*(.*)$/.exec(part.trim()); if (!m) continue;
      const head = m[1].toUpperCase(), q = !!m[2], args = m[3] ? m[3].split(',').map((x) => x.trim()) : [];
      this.error = ''; this.limited = false;
      if (head === '*IDN') { if (q) out.push('UNI-T Technologies,UTG962E,SIMULATED,0.0.0'); continue; }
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
  snapshot() { return JSON.parse(JSON.stringify({ model: 'UTG962E', simulated: true, channels: this.ch, system: this.sys, error: this.error, limited: this.limited })); }
}

// ---------------- number display ----------------
const KIND = {   // units for keypad entry (first match shown), knob step range (decades) and the default step
  freq: { units: [['µHz', 1e-6], ['mHz', 1e-3], ['Hz', 1], ['kHz', 1e3], ['MHz', 1e6]], lo: -6, hi: 7 },
  time: { units: [['ns', 1e-9], ['µs', 1e-6], ['ms', 1e-3], ['s', 1]], lo: -9, hi: 2 },
  amp: { units: [['mVpp', 1e-3], ['Vpp', 1]], lo: -3, hi: 0 },
  volt: { units: [['mV', 1e-3], ['V', 1]], lo: -3, hi: 0 },
  deg: { units: [['°', 1]], lo: -2, hi: 2 },
  pct: { units: [['%', 1]], lo: -2, hi: 1 },
  ohm: { units: [['Ω', 1]], lo: 0, hi: 2 },
};
function show(kind, v, sep) {                                  // { text, marks: [{ at, decade }] } — marks locate each digit for the knob cursor
  let scale = 1, unit = '', dec = 0, group = false;
  const a = Math.abs(v);
  if (kind === 'freq') { [unit, scale] = a >= 1e6 ? ['MHz', 1e6] : a >= 1e3 ? ['kHz', 1e3] : a >= 1 || a === 0 ? ['Hz', 1] : a >= 1e-3 ? ['mHz', 1e-3] : ['µHz', 1e-6]; dec = clamp(9 - String(Math.floor(a / scale + 1e-9)).length, 0, 8); group = true; }
  else if (kind === 'time') { [unit, scale] = a >= 1 ? ['s', 1] : a >= 1e-3 ? ['ms', 1e-3] : a >= 1e-6 ? ['µs', 1e-6] : ['ns', 1e-9]; dec = 3; }
  else if (kind === 'amp' || kind === 'volt') { const big = a >= 0.9995; scale = big ? 1 : 1e-3; dec = big ? 3 : 0; unit = (big ? 'V' : 'mV') + (kind === 'amp' ? 'pp' : ''); }
  else if (kind === 'deg') { unit = '°'; dec = 2; } else if (kind === 'pct') { unit = '%'; dec = 2; } else if (kind === 'ohm') { unit = 'Ω'; dec = 0; }
  const s = Math.abs(v / scale).toFixed(dec), [ip, dp = ''] = s.split('.'), e = Math.round(Math.log10(scale));
  let text = v < 0 && Number(s) !== 0 ? '-' : ''; const marks = [];
  for (let i = 0; i < ip.length; i++) { marks.push({ at: text.length, decade: ip.length - 1 - i + e }); text += ip[i]; }
  if (dp) { text += '.'; for (let j = 0; j < dp.length; j++) { if (group && j && j % 3 === 0 && sep) text += sep; marks.push({ at: text.length, decade: -(j + 1) + e }); text += dp[j]; } }
  return { text: `${text} ${unit}`, marks };
}

// ---------------- pane ----------------
let pane = null;
export function openSigGenPane(onClose) {
  if (pane) return pane.focus();
  pane = new SigGenPane(() => { pane = null; onClose?.(); });
}
export function closeSigGenPane() { return pane?.close(); }

const NUMERIC = (n) => ({   // key: [label, kind, getter, SCPI header]
  freq: ['Freq', 'freq', (c) => c.freq, `:CHANnel${n}:BASE:FREQuency`],
  period: ['Period', 'time', (c) => 1 / c.freq, `:CHANnel${n}:BASE:PERiod`],
  amp: ['Amp', 'amp', (c) => c.amp, `:CHANnel${n}:BASE:AMPLitude`],
  offset: ['Offset', 'volt', (c) => c.offset, `:CHANnel${n}:BASE:OFFSet`],
  high: ['High', 'volt', (c) => c.offset + c.amp / 2, `:CHANnel${n}:BASE:HIGH`],
  low: ['Low', 'volt', (c) => c.offset - c.amp / 2, `:CHANnel${n}:BASE:LOW`],
  phase: ['Phase', 'deg', (c) => c.phase, `:CHANnel${n}:BASE:PHASe`],
  duty: ['Duty', 'pct', (c) => c.duty, `:CHANnel${n}:BASE:DUTY`],
  sym: ['Symmetry', 'pct', (c) => c.sym, `:CHANnel${n}:RAMP:SYMMetry`],
  modfreq: ['ModFreq', 'freq', (c) => c.modfreq, `:CHANnel${n}:MODulate:FREQuency`],
  rate: ['Rate', 'freq', (c) => c.modfreq, `:CHANnel${n}:MODulate:FREQuency`],
  depth: ['Depth', 'pct', (c) => c.depth, `:CHANnel${n}:MODulate:DEPTh`],
  pmdev: ['PhaseDev', 'deg', (c) => c.pmdev, `:CHANnel${n}:PM:PHASe:DEV`],
  fmdev: ['FreqDev', 'freq', (c) => c.fmdev, `:CHANnel${n}:FM:FREQuency:DEV`],
  carr: ['CarrFreq', 'freq', (c) => c.freq, `:CHANnel${n}:BASE:FREQuency`],
  hop: ['HopFreq', 'freq', (c) => c.hop, `:CHANnel${n}:FSK:HOPPing:FREQuency`],
  swstart: ['StartFreq', 'freq', (c) => c.swstart, `:CHANnel${n}:SWEep:FREQuency:STARt`],
  swstop: ['StopFreq', 'freq', (c) => c.swstop, `:CHANnel${n}:SWEep:FREQuency:STOP`],
  swtime: ['SweepTime', 'time', (c) => c.swtime, `:CHANnel${n}:SWEep:TIMe`],
  upper: ['Upper', 'volt', (c) => c.upper, `:CHANnel${n}:LIMit:UPPer`],
  lower: ['Lower', 'volt', (c) => c.lower, `:CHANnel${n}:LIMit:LOWer`],
  load: ['Load', 'ohm', (c) => (c.load === 'HIGHZ' ? 50 : c.load), `:CHANnel${n}:LOAD`],
});
const MODPARAMS = { AM: ['modfreq', 'depth'], PM: ['modfreq', 'pmdev'], FM: ['modfreq', 'fmdev'], FSK: ['carr', 'hop', 'rate'], Line: ['swstart', 'swstop', 'swtime'], Log: ['swstart', 'swstop', 'swtime'] };
const PAD = ['7', '8', '9', '4', '5', '6', '1', '2', '3', '.', '0', '+/-'];

class SigGenPane {
  constructor(onClosed) {
    this.onClosed = onClosed; this.sim = new SigGenSim(); this.cur = 1; this.view = 'param'; this.page = 0; this.sel = 'freq'; this.edit = false;
    this.steps = {}; this.entry = null; this.alt = { freq: false, amp: false }; this.toast = null; this.keys = {}; this.angle = 0; this.dirty = true;
    this.build();
    this.helpView = new InstrumentHelp({ stage: this.stage, base: MANUALS, prefix: 'siggen', back: 'Generator', onClose: () => { this.keys.help.classList.remove('is-lit'); this.keys.help.focus(); } });
    this.sim.on(() => { this.dirty = true; this.paintPanel(); });
    this.paintPanel();
    this.onKey = (e) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); if (this.helpView.isOpen()) this.helpView.close(); else this.close(); } };
    document.addEventListener('keydown', this.onKey);
    // Biggy's hook (voice tool lab_instruments). Live: every line goes to the instrument and queries are answered by it.
    window.BiggySigGen = { ready: () => this.liveReady, scpi: (c) => (this.live ? this.liveDo(c) : this.scpi(c)), press: (id) => this.press(id), soft: (i) => this.soft(i), turn: (steps) => this.turn(steps), push: () => this.push(),
      help: (query) => this.openHelp(query == null ? '' : String(query)),
      state: () => ({ ...this.sim.snapshot(), ...(this.live ? { simulated: false, live: true, stale: this.live.stale !== false, error: this.live.err || '' } : {}), current: this.cur, view: this.view, selected: this.sel, editing: this.edit, entry: this.entry, softkeys: this.softkeys().map((k) => (k ? k.label : '')), rows: this.rows().map((r) => `${r.label} ${r.text}`), help: this.helpView.isOpen() }) };
    this.raf = requestAnimationFrame((t) => this.tick(t));
    this.liveReady = this.goLive().catch(() => {});      // Biggy waits on this before reading
  }
  // ----- live: the UTG962E on TD's USB, through the SIGGY bridge (2026-12-15). Front-panel actions go to the instrument
  // as well as the simulator (which keeps the face's own state); the face reads the instrument back every 2 s. -----
  async goLive() {
    let st = null;
    try { st = await (await fetch(SIGGEN_API + '?part=status', { cache: 'no-store', credentials: 'same-origin' })).json(); } catch {}
    if (!this.root || !st?.online) { if (st?.error && this.simChip) this.simChip.title = st.error; return; }
    this.live = { reading: false, stateAt: 0 };
    this.simChip.textContent = 'LIVE TD USB'; this.simChip.className = 'bsc-chip is-live'; this.simChip.title = st.idn || 'UTG962E';
    this.liveTimer = setInterval(() => this.liveState(), 1000); this.liveState();
  }
  async liveState() {
    if (!this.live || this.live.reading || !this.root || document.hidden || performance.now() - (this.live.stateAt || 0) < 1800) return;
    this.live.reading = true; this.live.stateAt = performance.now();
    try {
      const r = await fetch(SIGGEN_API + '?part=state', { cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.timeout(8000) });
      if (!this.live) return;
      if (!r.ok) { this.live.stale = true; return; }                 // the face keeps its last reading, marked stale (review 79)
      const d = await r.json(), S = this.sim, n2 = (v) => { if (v == null || String(v).trim() === '') return null; const x = Number(v); return Number.isFinite(x) ? x : null; };
      // review 85: an output reading that is neither on nor off is no reading: the face is marked stale, never "off"
      // review 85/89: every output and every number has to be a real reading, or the face is marked stale
      const outOk = [1, 2].every((n) => /^(1|ON|0|OFF)$/i.test(String(d[`c${n}out`] ?? '').trim())) &&
        [1, 2].every((n) => ['freq', 'amp', 'offset', 'phase', 'duty'].every((k) => n2(d[`c${n}${k}`]) != null) &&
          (/^HIGHZ$/i.test(String(d[`c${n}load`] ?? '').trim()) || n2(d[`c${n}load`]) != null) &&   // review 95
          (/^CONT/i.test(String(d[`c${n}mode`] ?? '').trim()) || !!pick(String(d[`c${n}mode`] ?? '').trim(), ['AM', 'PM', 'FM', 'FSK', 'Line', 'Log'])) &&
          !!pick(d[`c${n}wave`], Object.keys(WAVE_LABEL)));          // review 91: the waveform has to be read too
      for (const n of [1, 2]) {
        const c = S.ch[n]; if (!c) continue;
        const o = String(d[`c${n}out`] ?? '').trim();          // review 90: each output follows its own reading
        if (/^(1|ON|0|OFF)$/i.test(o)) c.output = /^(1|ON)$/i.test(o);
        const w = pick(d[`c${n}wave`], Object.keys(WAVE_LABEL)); if (w) c.wave = w;
        for (const [k, f] of [['freq', 'freq'], ['amp', 'amp'], ['offset', 'offset'], ['phase', 'phase'], ['duty', 'duty']]) if (n2(d[`c${n}${k}`]) != null) c[f] = n2(d[`c${n}${k}`]);
        // review 95: the load and the channel mode follow the instrument too (10 kOhm and up is High-Z, as the face sets it)
        const ld = String(d[`c${n}load`] ?? '').trim(); if (/^HIGHZ$/i.test(ld)) c.load = 'HIGHZ'; else if (n2(ld) != null) c.load = n2(ld) > 999 ? 'HIGHZ' : Math.round(n2(ld));
        const md = String(d[`c${n}mode`] ?? '').trim(); const mv = /^CONT/i.test(md) ? 'CONTINUE' : pick(md, ['AM', 'PM', 'FM', 'FSK', 'Line', 'Log']); if (mv) c.mode = mv;
      }
      this.live.stale = !outOk; if (outOk) this.live.readAt = Date.now();
      this.paintPanel(); this.dirty = true;
    } catch { if (this.live) this.live.stale = true; } finally { if (this.live) this.live.reading = false; }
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
        const r = await fetch(SIGGEN_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokG() ? { 'X-Hermes-CSRF-Token': tokG() } : {}) }, body: JSON.stringify({ cmd: p }), signal: AbortSignal.timeout(12000) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.live.err = String(d.error || r.status); break; }
        if (/\?/.test(p)) out.push(String(d.reply ?? '').trim()); else this.sim.scpi(p);
      } catch { this.live.err = 'no answer from the generator'; break; }
    }
    this.scpiChip.textContent = `SCPI ${c}${out.length ? ' → ' + out.join(';') : ''}${this.live.err ? ' ✖ ' + this.live.err : ''}`;
    this.scpiChip.classList.toggle('is-bad', !!this.live.err);
    this.live.stateAt = 0; setTimeout(() => this.liveState(), 300); this.dirty = true;
    return out.join(';');
  }
  async liveScpi(cmd) {
    if (!this.live) return;
    try {
      const r = await fetch(SIGGEN_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokG() ? { 'X-Hermes-CSRF-Token': tokG() } : {}) }, body: JSON.stringify({ cmd }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { this.scpiChip.textContent = `SCPI ${cmd} ✖ ${d.error || r.status}`; this.scpiChip.classList.add('is-bad'); }
      else if (d.reply != null) this.scpiChip.textContent = `SCPI ${cmd} → ${d.reply}`;
      this.live.stateAt = 0; setTimeout(() => this.liveState(), 300);
    } catch {}
  }
  async program() {
    if (this.prog) { this.prog.root.hidden = !this.prog.root.hidden; this.fit?.(); if (!this.prog.root.hidden) this.prog.q.focus(); return; }
    const P = this.prog = { root: this.el('div', 'bsc-prog') }; P.root.setAttribute('data-testid', 'siggen-program-panel');
    const top = this.el('div', 'bsc-prog-top'); P.q = this.el('input', 'bsc-input'); P.q.placeholder = 'Search commands'; P.q.type = 'search';
    const x = this.el('button', 'biggy-fleet-desktop-close', 'Close'); x.type = 'button'; x.onclick = () => { P.root.hidden = true; this.fit?.(); };
    const man = this.el('button', 'biggy-fleet-desktop-close', 'Manuals'); man.type = 'button';
    man.onclick = () => { P.root.hidden = true; this.fit?.(); this.openHelp(''); };            // every manual, Programming Guide included
    top.append(this.el('b', '', 'PROGRAM'), P.q, man, x);
    P.list = this.el('div', 'bsc-prog-list'); P.doc = this.el('div', 'bsc-prog-doc');
    const line = this.el('div', 'bsc-prog-line'); P.cmd = this.el('input', 'bsc-input'); P.cmd.placeholder = 'SCPI command, e.g. :CHANnel1:BASE:FREQuency 1000';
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
        const r = await fetch(SIGGEN_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokG() ? { 'X-Hermes-CSRF-Token': tokG() } : {}) }, body: JSON.stringify({ cmd: c }) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { log(`${c} ✖ ${d.error || r.status}`, true); return false; } log(q ? `${c} → ${d.reply ?? ''}` : `${c} ✓`);
        if (!q) { this.sim.scpi(c); this.live.stateAt = 0; setTimeout(() => { this.liveState(); }, 300); }
      } catch { log(`${c} ✖ no answer`, true); return false; }
      return true;
    };
    send.onclick = () => exec(P.cmd.value, false); ask.onclick = () => exec(P.cmd.value.replace(/\?*\s*$/, '') + '?', true);
    P.cmd.onkeydown = (e) => { if (e.key === 'Enter') exec(P.cmd.value, false); };
    let cat = [];
    try { cat = (await (await fetch('/static/biggy-instruments/signal-generator/scpi.json?v=20261215a', { cache: 'no-store' })).json()).commands || []; } catch {}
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
    const loadSeqs = async () => { try { seqs = (await (await fetch(SIGGEN_API + '?part=seqs', { cache: 'no-store', credentials: 'same-origin' })).json()).seqs || {}; } catch { seqs = {}; }
      P.seqSel.replaceChildren(this.el('option', '', 'Saved sequences'), ...Object.keys(seqs).sort().map((k) => { const o = this.el('option', '', k); o.value = k; return o; })); };
    P.seqSel.onchange = () => { const v = seqs[P.seqSel.value]; if (v) { P.seq.value = v.join('\n'); P.seqName.value = P.seqSel.value; } };
    save.onclick = async () => {
      const name = P.seqName.value.trim(); if (!name) return log('Name the sequence first.', true);
      const next = { ...seqs, [name]: P.seq.value.split('\n').map((l) => l.trim()).filter(Boolean) };
      const r = await fetch(SIGGEN_API, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(tokG() ? { 'X-Hermes-CSRF-Token': tokG() } : {}) }, body: JSON.stringify({ seqs: next }) }).catch(() => null);
      if (r?.ok) { log(`Saved sequence ${name}.`); await loadSeqs(); P.seqSel.value = name; } else log('Sequence not saved.', true);
    };
    run.onclick = async () => { for (const l of P.seq.value.split('\n')) { if (!P.root.isConnected) return; if (await exec(l, false) === false) { log('Sequence stopped at that line; nothing after it was sent.', true); return; } } log('Sequence done.'); };
    loadSeqs(); P.q.focus();
  }
  focus() { this.keys.wave?.focus(); }
  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  key(id, label, cls) {
    const b = this.el('button', 'bsg-key' + (cls ? ' ' + cls : ''), label); b.type = 'button';
    b.setAttribute('data-testid', `siggen-${id}`); b.setAttribute('aria-label', label || id);
    b.addEventListener('click', () => this.press(id)); this.keys[id] = b; return b;
  }
  build() {
    document.querySelectorAll('#biggyFleetDesktop').forEach((n) => n.remove());
    const p = this.el('section', 'biggy-fleet-desktop bsc bsg'); p.id = 'biggyFleetDesktop';
    p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', 'Signal generator'); p.setAttribute('data-testid', 'siggen-pane');
    Object.assign(p.style, { top: '0px', bottom: '0px', left: '0px', right: '0px' });
    const bar = this.el('div', 'biggy-fleet-desktop-bar'), chips = this.el('div', 'bsc-chips');
    const sim = this.el('span', 'bsc-chip is-warn', 'SIMULATED'); sim.title = 'UTG962E is not connected yet; outputs are simulated';
    chips.append(sim); this.simChip = sim;
    this.scpiChip = this.el('span', 'bsc-chip bsc-scpi', 'SCPI'); this.scpiChip.setAttribute('data-testid', 'siggen-scpi');
    const close = this.el('button', 'biggy-fleet-desktop-close', 'Close'); close.type = 'button'; close.addEventListener('click', () => this.close());
    const progBtn = this.el('button', 'biggy-fleet-desktop-close bsc-progbtn', 'Program'); progBtn.type = 'button';
    progBtn.setAttribute('data-testid', 'siggen-program'); progBtn.addEventListener('click', () => this.program());
    bar.append(this.el('b', '', 'SIGNAL GENERATOR'), chips, this.scpiChip, progBtn, close);

    const stage = this.el('div', 'bsc-stage'), face = this.el('div', 'bsg-face'); this.stage = stage;
    const dark = this.el('div', 'bsg-dark'), plate = this.el('div', 'bsg-plate');
    plate.append(this.el('b', '', 'UTG962E'), this.el('i', '', 'Function/Arbitrary Waveform Generator'), this.el('span', '', '60MHz\n200MSa/s'));
    this.canvas = this.el('canvas', 'bsg-screen'); this.canvas.width = 480; this.canvas.height = 272; this.canvas.setAttribute('data-testid', 'siggen-screen');
    this.ctx = this.canvas.getContext('2d');
    const softs = this.el('div', 'bsg-softs');
    for (let i = 1; i <= 6; i++) { const b = this.key(`soft${i}`, '', 'bsg-soft'); b.setAttribute('aria-label', `Soft key ${i}`); softs.append(b); }
    dark.append(plate, this.canvas, softs);

    const light = this.el('div', 'bsg-light'), fn = this.el('div', 'bsg-fn');
    fn.append(this.key('mode', 'Mode'), this.key('wave', 'Wave'), this.key('utility', 'Utility'));
    const knob = this.el('button', 'bsg-knob'); knob.type = 'button'; knob.append(this.el('i'));
    knob.setAttribute('data-testid', 'siggen-knob'); knob.setAttribute('aria-label', 'Multi-functional knob'); knob.title = 'Wheel or drag to turn, click to push'; this.knob = knob;
    knob.addEventListener('wheel', (e) => { e.preventDefault(); this.turn(e.deltaY < 0 ? 1 : -1); }, { passive: false });
    let drag = null;
    knob.addEventListener('pointerdown', (e) => { drag = { y: e.clientY, moved: false, acc: 0 }; knob.setPointerCapture(e.pointerId); });
    knob.addEventListener('pointermove', (e) => { if (!drag) return; drag.acc += drag.y - e.clientY; drag.y = e.clientY; while (Math.abs(drag.acc) >= 10) { const d = Math.sign(drag.acc); drag.acc -= d * 10; drag.moved = true; this.turn(d); } });
    knob.addEventListener('pointerup', () => { if (drag && !drag.moved) this.push(); drag = null; });
    knob.addEventListener('pointercancel', () => { drag = null; });
    knob.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); this.turn(1); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); this.turn(-1); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this.push(); }
    });
    const ring = this.el('div', 'bsg-ring'); ring.append(knob);
    const arrows = this.el('div', 'bsg-arrows'); arrows.append(this.key('left', '←'), this.key('right', '→'));
    this.keys.left.setAttribute('aria-label', 'Left'); this.keys.right.setAttribute('aria-label', 'Right');
    const pad = this.el('div', 'bsg-pad');
    for (const k of PAD) { const id = k === '.' ? 'kdot' : k === '+/-' ? 'ksign' : `k${k}`; pad.append(this.key(id, k)); }
    const chs = this.el('div', 'bsg-chs'); chs.append(this.key('ch1', 'CH1', 'bsg-ch'), this.key('ch2', 'CH2', 'bsg-ch'));
    this.keys.ch1.style.setProperty('--c', COLOR[1]); this.keys.ch2.style.setProperty('--c', COLOR[2]);
    light.append(fn, ring, arrows, pad, chs, this.key('help', 'Help', 'bsg-help'));
    face.append(dark, light); stage.append(face); p.append(bar, stage);
    document.body.append(p); document.body.classList.add('argus-fleet-desktop-active'); this.root = p;
    // the face shrinks beside the Program panel instead of sitting under it
    const fit = () => { const pw = this.prog && !this.prog.root.hidden ? 476 : 0, w = stage.clientWidth - pw, h = stage.clientHeight, k = Math.min(w / 1256, h / 616, 1.5); face.style.transform = `translate(${(w - 1240 * k) / 2}px, ${(h - 600 * k) / 2}px) scale(${k})`; };
    this.fit = fit; this.ro = new ResizeObserver(fit); this.ro.observe(stage); fit();
  }

  // ----- what the screen lists and what the six soft keys do, by view -----
  get c() { return this.sim.ch[this.cur]; }
  defs() { return NUMERIC(this.cur); }
  baseKeys() {
    const w = this.c.wave, f = this.alt.freq ? 'period' : 'freq', a = this.alt.amp ? 'high' : 'amp', o = this.alt.amp ? 'low' : 'offset';
    if (w === 'DC') return ['offset']; if (w === 'NOISe') return [a, o];
    return [f, a, o, 'phase', ...(w === 'SQUare' || w === 'PULSe' ? ['duty'] : w === 'RAMP' ? ['sym'] : [])];
  }
  numericKeys() {
    if (this.view === 'modparam' || this.view === 'modwave') return MODPARAMS[this.c.mode] || [];
    if (this.view === 'chset') return ['load', 'upper', 'lower'];
    if (this.view === 'param' || this.view === 'wave' || this.view === 'mode' || this.view === 'utility') return this.baseKeys();
    return [];
  }
  rows() {
    const c = this.c, s = this.sim.sys, D = this.defs(), sep = { COMMa: ',', SPACe: ' ', NONe: '' }[s.numfmt], on = (b) => (b ? 'On' : 'Off');
    const n = (key, label) => { const [lab, kind, get] = D[key]; const shown = show(kind, get(c), sep); return { key, label: label || lab, text: shown.text, marks: shown.marks, kind }; };
    const t = (label, text) => ({ label, text });
    switch (this.view) {
      case 'modparam': case 'modwave': {
        const keys = MODPARAMS[c.mode] || [];
        if (c.mode === 'FSK') return [t('Source', c.modsrc === 'INTernal' ? 'Internal' : 'External'), ...keys.map((k) => n(k))];
        if (c.mode === 'Line' || c.mode === 'Log') return keys.map((k) => n(k));
        return [t('ModWave', MODWAVE_LABEL[c.modwave]), ...keys.map((k) => n(k))];
      }
      case 'chset': return [t('Output', on(c.output)), t('Inversion', on(c.inv)), c.load === 'HIGHZ' ? { key: 'load', label: 'Load', text: 'HighZ', marks: [], kind: 'ohm' } : n('load'), t('AmpLimit', on(c.limit)), n('upper'), n('lower')];
      case 'system': return this.page === 0
        ? [t('Sync', this.sim.ch[1].sync ? 'CH1' : this.sim.ch[2].sync ? 'CH2' : 'Off'), t('PhaseSync', s.phase === 'INDependent' ? 'Independent' : 'Sync'), t('Language', 'English'), t('Beep', on(s.beep)), t('NumFormat', { COMMa: 'Comma', SPACe: 'Space', NONe: 'None' }[s.numfmt])]
        : [t('Backlight', `${s.bright}%`), t('ScreenLock', 'Off'), t('Preset', 'Factory setting'), t('Help', 'Manuals'), t('About', 'UTG962E')];
      case 'counter': return [t('Freq', '---'), t('Period', '---'), t('Duty', '---'), t('', 'No signal on INPUT/CNT')];
      case 'about': return [t('Model', 'UTG962E'), t('Version', 'SIMULATED'), t('Web', 'instruments.uni-trend.com')];
      default: {
        const rows = this.baseKeys().map((k) => n(k, c.wave === 'DC' && k === 'offset' ? 'DC' : undefined));
        if (c.wave === 'ARB') rows.push(t('Arb', `Built-in ${c.arb + 1} / 24`));
        return rows;
      }
    }
  }
  softkeys() {                                                 // six entries: { label, on, fn } or null for a blank key
    const n = this.cur, c = this.c, K = (label, fn, on) => ({ label, fn, on: !!on });
    if (this.entry != null) {
      const kind = this.kindOf(this.sel), units = KIND[kind].units.slice(-5).map(([u, k]) => K(u, () => this.applyEntry(k)));
      while (units.length < 5) units.push(null);
      return [...units, K('Cancel', () => { this.entry = null; })];
    }
    const selNum = (key) => K(this.defs()[key][0], () => this.select(key), this.sel === key);
    const go = (view, page = 0) => { this.view = view; this.page = page; this.edit = false; this.fixSel(); };
    const wave = (w) => K(WAVE_LABEL[w], () => { this.scpi(`:CHANnel${n}:BASE:WAVe ${w}`); go('param'); }, c.wave === w);
    switch (this.view) {
      case 'wave': return this.page === 0 ? [wave('SINe'), wave('SQUare'), wave('PULSe'), wave('RAMP'), wave('ARB'), K('Page\nDown', () => go('wave', 1))]
        : [wave('NOISe'), wave('DC'), null, null, null, K('Page\nUp', () => go('wave', 0))];
      case 'mode': return ['AM', 'PM', 'FM', 'FSK', 'Line', 'Log'].map((m) => K(m, () => { this.scpi(`:CHANnel${n}:MODe ${m}`); go('modparam'); }, c.mode === m));
      case 'modparam': {
        const keys = (MODPARAMS[c.mode] || []).map(selNum);
        const first = c.mode === 'FSK' ? [K('Source', () => this.scpi(`:CHANnel${n}:MODulate:SOURce ${c.modsrc === 'INTernal' ? 'EXTernal' : 'INTernal'}`))]
          : c.mode === 'Line' || c.mode === 'Log' ? [] : [K('ModWave', () => go('modwave'))];
        const out = [...first, ...keys]; while (out.length < 6) out.push(null); return out;
      }
      case 'modwave': return Object.keys(MODWAVE_LABEL).map((w) => K(MODWAVE_LABEL[w], () => { this.scpi(`:CHANnel${n}:MODulate:WAVe ${w}`); go('modparam'); }, c.modwave === w));
      case 'utility': return [K('CH1\nSetting', () => { this.cur = 1; go('chset'); }), K('CH2\nSetting', () => { this.cur = 2; go('chset'); }), K('Counter', () => { this.scpi(':SYSTem:CYMometer ON'); go('counter'); }), K('System', () => go('system')), null, null];
      case 'chset': return [K('Output', () => this.scpi(`:CHANnel${n}:OUTPut ${c.output ? 'OFF' : 'ON'}`), c.output), K('Inversion', () => this.scpi(`:CHANnel${n}:INVersion ${c.inv ? 'OFF' : 'ON'}`), c.inv),
        K('Load', () => { this.select('load'); this.scpi(`:CHANnel${n}:LOAD ${c.load === 'HIGHZ' ? 50 : 'HIGHZ'}`); }, this.sel === 'load'),   // HighZ <-> 50 ohm; another value by keypad
        K('AmpLimit', () => this.scpi(`:CHANnel${n}:LIMit:ENABle ${c.limit ? 'OFF' : 'ON'}`), c.limit), selNum('upper'), selNum('lower')];
      case 'system': {
        const s = this.sim.sys, cyc = (list, cur) => list[(list.indexOf(cur) + 1) % list.length];
        return this.page === 0 ? [
          K('Sync', () => { const s1 = this.sim.ch[1].sync, s2 = this.sim.ch[2].sync; this.scpi(s1 ? ':CHANnel2:OUTPut:SYNC ON' : s2 ? ':CHANnel2:OUTPut:SYNC OFF' : ':CHANnel1:OUTPut:SYNC ON'); }),
          K('Phase\nSync', () => this.scpi(`:SYSTem:PHASe:MODe ${s.phase === 'INDependent' ? 'SYNChronization' : 'INDependent'}`)),
          K('Language', () => this.say('Language is not built yet')),
          K('Beep', () => this.scpi(`:SYSTem:BEEP ${s.beep ? 'OFF' : 'ON'}`), s.beep),
          K('Num\nFormat', () => this.scpi(`:SYSTem:NUMBer:FORMat ${cyc(['COMMa', 'SPACe', 'NONe'], s.numfmt)}`)),
          K('Page\nDown', () => go('system', 1))]
          : [K('Backlight', () => this.scpi(`:SYSTem:BRIGhtness ${cyc([10, 30, 50, 70, 90, 100], s.bright)}`)), K('Screen\nLock', () => this.say('Screen Lock is not built yet')),
            K('Preset', () => { this.scpi('*RST'); this.cur = 1; this.alt = { freq: false, amp: false }; go('param'); this.say('Factory setting'); }), K('Help', () => this.openHelp()), K('About', () => go('about')), K('Page\nUp', () => go('system', 0))];
      }
      case 'counter': case 'about': return [null, null, null, null, null, K('Return', () => { if (this.view === 'counter') this.scpi(':SYSTem:CYMometer OFF'); go(this.view === 'about' ? 'system' : 'utility', this.view === 'about' ? 1 : 0); })];
      default: {
        const keys = this.baseKeys().map((k) => {
          // Pressing the soft key of the parameter already selected swaps Freq/Period, or Amp+Offset/High+Low.
          const pair = { freq: 'freq', period: 'freq', amp: 'amp', high: 'amp', offset: 'amp', low: 'amp' }[k], twin = { freq: 'period', period: 'freq', amp: 'high', high: 'amp', offset: 'low', low: 'offset' }[k];
          // Only a second press swaps: the first press of a soft key selects (User Manual 3.2: Wave > Sine > Freq, then enter the value).
          return K(c.wave === 'DC' ? 'DC' : this.defs()[k][0], () => { if (this.sel === k && this.armed === k && pair && !this.edit && c.wave !== 'DC') { this.alt[pair] = !this.alt[pair]; this.sel = twin; this.armed = twin; } else { this.select(k); this.armed = k; } }, this.sel === k);
        });
        if (c.wave === 'ARB') keys.push(K('Arb\nSelect', () => this.scpi(`:CHANnel${n}:ARB:INDex ${(c.arb + 1) % 24}`)));
        while (keys.length < 6) keys.push(null); return keys;
      }
    }
  }
  kindOf(key) { return this.defs()[key]?.[1]; }
  fixSel() { const keys = this.numericKeys(); if (!keys.includes(this.sel)) { this.sel = keys[0] || null; this.edit = false; } this.entry = null; this.armed = null; }
  select(key) { this.sel = key; this.edit = false; this.entry = null; this.armed = null; }
  stepOf(key) {
    if (this.steps[key] != null) return this.steps[key];
    const [, kind, get] = this.defs()[key], v = Math.abs(get(this.c)), K = KIND[kind];
    const d = kind === 'freq' || kind === 'time' ? Math.floor(Math.log10(v || 1)) : kind === 'amp' || kind === 'volt' ? (v >= 1 ? -1 : -2) : 0;
    return clamp(d, K.lo, K.hi);
  }

  // ----- control actions -----
  scpi(cmd) {
    this.liveScpi(cmd);
    const r = this.sim.scpi(cmd), err = this.sim.error;
    this.scpiChip.textContent = `SCPI ${cmd}${r ? ' → ' + r : ''}${err ? ' ✖ ' + err : ''}`; this.scpiChip.title = this.scpiChip.textContent;
    this.scpiChip.classList.toggle('is-bad', !!err);
    if (err) this.say(err.replace(/^-\d+\s*/, '')); else if (this.sim.limited) this.say('Out of range: set to the limit');
    this.dirty = true; return r;
  }
  say(text) { this.toast = { text, until: performance.now() + 2200 }; this.dirty = true; }
  openHelp(query) { this.keys.help.classList.add('is-lit'); return this.helpView.open(query); }
  setValue(key, v) { this.scpi(`${this.defs()[key][3]} ${num(v)}`); }
  applyEntry(scale) {
    const v = Number(this.entry); const key = this.sel; this.entry = null;
    if (!Number.isFinite(v) || !key) return this.say('Enter a number first');
    this.setValue(key, v * scale); delete this.steps[key];
  }
  soft(i) { const k = this.softkeys()[i - 1]; if (k) { k.fn(); this.dirty = true; this.paintPanel(); } }
  press(id) {
    const s = this.sim, m = /^soft([1-6])$/.exec(id), d = /^k(\d)$/.exec(id);
    if (id === 'help') { if (this.helpView.isOpen()) this.helpView.close(); else this.openHelp(); return; }
    if (m) return this.soft(Number(m[1]));
    if (d || id === 'kdot' || id === 'ksign') {
      if (!this.sel || !this.numericKeys().includes(this.sel)) return this.say('Select a parameter first');
      let e = this.entry == null ? '' : this.entry;
      if (d) { if (e.replace(/[-.]/g, '').length < 10) e += d[1]; }
      else if (id === 'kdot') { if (!e.includes('.')) e += e === '' || e === '-' ? '0.' : '.'; }
      else e = e.startsWith('-') ? e.slice(1) : '-' + e;
      this.entry = e; this.edit = false; this.dirty = true; return;
    }
    const go = (view) => { this.view = view; this.page = 0; this.edit = false; this.fixSel(); };
    switch (id) {
      case 'wave': go(this.view === 'wave' ? 'param' : 'wave'); break;
      case 'mode':
        if (this.c.mode === 'CONTINUE') go(this.view === 'mode' ? 'param' : 'mode');
        else if (this.view === 'modparam' || this.view === 'modwave' || this.view === 'mode') { this.scpi(`:CHANnel${this.cur}:MODe CONTINUE`); go('param'); this.say('Modulation off'); }
        else go('modparam');
        break;
      case 'utility': if (this.view === 'counter') this.scpi(':SYSTem:CYMometer OFF'); go(['utility', 'chset', 'system', 'counter', 'about'].includes(this.view) ? 'param' : 'utility'); break;
      case 'ch1': case 'ch2': {
        const n = id === 'ch1' ? 1 : 2;
        if (this.cur !== n) { this.cur = n; this.steps = {}; this.fixSel(); }
        else this.scpi(`:CHANnel${n}:OUTPut ${s.ch[n].output ? 'OFF' : 'ON'}`);
        break;
      }
      case 'left': case 'right':
        if (this.entry != null) { if (id === 'left') this.entry = this.entry.slice(0, -1); if (this.entry === '') this.entry = null; break; }
        if (!this.sel || !this.numericKeys().includes(this.sel)) { this.say('Select a parameter first'); break; }
        if (this.sel === 'load' && this.c.load === 'HIGHZ') { this.say('Load is HighZ'); break; }
        if (!this.edit) this.edit = true;
        else { const K = KIND[this.kindOf(this.sel)]; this.steps[this.sel] = clamp(this.stepOf(this.sel) + (id === 'left' ? 1 : -1), K.lo, K.hi); }
        break;
      default: break;
    }
    this.dirty = true; this.paintPanel();
  }
  turn(steps) {
    if (!steps || this.entry != null) return;
    this.angle += steps * 18; this.knob.style.setProperty('--a', `${this.angle}deg`);
    const keys = this.numericKeys(); if (!keys.length) return;
    if (!this.sel || !keys.includes(this.sel)) this.sel = keys[0];
    if (!this.edit) { this.sel = keys[clamp(keys.indexOf(this.sel) + (steps > 0 ? 1 : -1), 0, keys.length - 1)]; this.dirty = true; this.paintPanel(); return; }
    if (this.sel === 'load' && this.c.load === 'HIGHZ') return this.say('Load is HighZ');
    const [, , get] = this.defs()[this.sel];
    for (let i = 0; i < Math.abs(steps); i++) { const step = Math.pow(10, this.stepOf(this.sel)), keep = this.stepOf(this.sel); this.steps[this.sel] = keep; this.setValue(this.sel, get(this.c) + Math.sign(steps) * step); }
    this.paintPanel();
  }
  push() {
    if (this.entry != null) return;
    const keys = this.numericKeys(); if (!this.sel || !keys.includes(this.sel)) return this.say('Select a parameter first');
    this.edit = !this.edit; this.dirty = true;
  }
  paintPanel() {
    const s = this.sim, K = this.keys, soft = this.softkeys();
    for (const n of [1, 2]) { K[`ch${n}`].classList.toggle('is-lit', s.ch[n].output); K[`ch${n}`].classList.toggle('is-current', this.cur === n); }
    K.mode.classList.toggle('is-lit', this.c.mode !== 'CONTINUE');
    for (let i = 1; i <= 6; i++) K[`soft${i}`].setAttribute('aria-label', soft[i - 1] ? soft[i - 1].label.replace('\n', ' ') : `Soft key ${i} (blank)`);
  }

  // ----- screen (480 x 272, as the instrument's 4.3 inch display) -----
  tick(ts) {
    if (!this.root) return;
    this.raf = requestAnimationFrame((t) => this.tick(t));
    if (this.toast && ts > this.toast.until) { this.toast = null; this.dirty = true; }
    if (this.dirty) { this.dirty = false; this.draw(); }
  }
  draw() {
    const g = this.ctx, s = this.sim, col = COLOR[this.cur], mono = 'ui-monospace, Menlo, Consolas, monospace';
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.fillStyle = '#000'; g.fillRect(0, 0, 480, 272); g.textBaseline = 'middle';
    // channel tabs
    for (const n of [1, 2]) {
      const c = s.ch[n], x = n === 1 ? 2 : 242, sel = this.cur === n;
      if (sel) { const gr = g.createLinearGradient(0, 2, 0, 40); gr.addColorStop(0, '#c01818'); gr.addColorStop(1, '#5c0808'); g.fillStyle = gr; } else g.fillStyle = '#16181b';
      g.fillRect(x, 2, 236, 38); g.strokeStyle = sel ? '#ff6b5a' : '#3a3d42'; g.lineWidth = 1; g.strokeRect(x + 0.5, 2.5, 235, 37);
      g.fillStyle = COLOR[n]; g.font = `bold 24px ${mono}`; g.textAlign = 'left'; g.fillText(`CH${n}`, x + 8, 22);
      g.fillStyle = '#e8ecef'; g.font = `11px ${mono}`; if (c.limit) g.fillText('Limit', x + 78, 13);
      g.fillText(c.load === 'HIGHZ' ? 'HighZ' : `${c.load}Ω`, x + 78, 29);
      if (c.mode !== 'CONTINUE') g.fillText(MODE_LABEL[c.mode], x + 124, 13);
      if (!c.output) { g.font = `bold 13px ${mono}`; g.fillStyle = '#e8ecef'; g.textAlign = 'right'; g.fillText('OFF', x + 226, 22); }
      else { const pv = preview({ ...c, mode: 'CONTINUE', phase: 0 }, 44); g.strokeStyle = COLOR[n]; g.lineWidth = 1.4; g.beginPath(); for (let i = 0; i < 44; i++) { const yy = 22 - pv[i] * 9; if (i) g.lineTo(x + 182 + i, yy); else g.moveTo(x + 182 + i, yy); } g.stroke(); }
    }
    // parameter list and waveform area
    const rows = this.rows(), wide = ['chset', 'system', 'counter', 'about'].includes(this.view), LW = wide ? 476 : 206;
    g.fillStyle = '#0b0c0e'; g.fillRect(2, 44, LW, 182); g.strokeStyle = '#3a3d42'; g.strokeRect(2.5, 44.5, LW - 1, 181);
    rows.forEach((r, i) => {
      const y = 48 + i * 25, sel = r.key && r.key === this.sel;
      if (sel) { g.fillStyle = '#2b2e33'; g.fillRect(4, y, LW - 4, 23); }
      g.textAlign = 'left'; g.font = `13px ${mono}`; g.fillStyle = sel ? '#fff' : '#a9afb6'; g.fillText(r.label, 9, y + 12);
      const vx = wide ? 120 : 74; let text = r.text;
      if (sel && this.entry != null) { text = `${this.entry}_`; g.fillStyle = col; g.fillRect(vx - 3, y + 2, g.measureText(text).width + 6, 19); g.fillStyle = '#000'; g.fillText(text, vx, y + 12); return; }
      g.fillStyle = sel ? '#fff' : '#a9afb6'; g.fillText(text, vx, y + 12);
      if (sel && this.edit && r.marks) {
        const d = this.stepOf(r.key), mk = r.marks.find((m) => m.decade === d) || r.marks[d > r.marks[0]?.decade ? 0 : r.marks.length - 1];
        if (mk) { const x0 = vx + g.measureText(text.slice(0, mk.at)).width, w = g.measureText(text[mk.at]).width; g.fillStyle = col; g.fillRect(x0, y + 2, w, 19); g.fillStyle = '#000'; g.fillText(text[mk.at], x0, y + 12); }
      }
    });
    if (!wide) {
      const X = 210, Y = 44, W = 268, H = 182, c = this.c;
      g.fillStyle = '#050607'; g.fillRect(X, Y, W, H); g.strokeStyle = '#3a3d42'; g.strokeRect(X + 0.5, Y + 0.5, W - 1, H - 1);
      g.setLineDash([2, 3]); g.strokeStyle = '#6b7078'; g.beginPath(); g.moveTo(X + 14, Y + H / 2 + 8); g.lineTo(X + W - 14, Y + H / 2 + 8); g.stroke(); g.setLineDash([]);
      const pv = preview(c, W - 28); g.strokeStyle = col; g.lineWidth = 1.5; g.beginPath();
      for (let i = 0; i < pv.length; i++) { const yy = Y + H / 2 + 8 - pv[i] * 58; if (i) g.lineTo(X + 14 + i, yy); else g.moveTo(X + 14 + i, yy); } g.stroke();
      g.fillStyle = '#e8ecef'; g.font = `11px ${mono}`; g.textAlign = 'left'; g.fillText(`${WAVE_LABEL[c.wave]}${c.mode === 'CONTINUE' ? '' : '  ' + MODE_LABEL[c.mode]}${c.inv ? '  Inverted' : ''}`, X + 8, Y + 12);
    }
    // soft key labels
    const soft = this.softkeys();
    for (let i = 0; i < 6; i++) {
      const k = soft[i], x = 2 + i * 79.6;
      g.fillStyle = k && k.on ? col : '#1b1d20'; g.fillRect(x, 230, 78, 40); g.strokeStyle = '#3a3d42'; g.strokeRect(x + 0.5, 230.5, 77, 39);
      if (!k) continue;
      g.fillStyle = k.on ? '#000' : '#e8ecef'; g.font = `12px ${mono}`; g.textAlign = 'center';
      const lines = k.label.split('\n'); lines.forEach((ln, j) => g.fillText(ln, x + 39, 250 + (j - (lines.length - 1) / 2) * 14));
    }
    if (this.toast) {
      g.font = `12px ${mono}`; g.textAlign = 'center'; const tw = g.measureText(this.toast.text).width + 24;
      g.fillStyle = 'rgba(20,22,25,.95)'; g.fillRect(240 - tw / 2, 196, tw, 26); g.strokeStyle = '#9aa1a8'; g.strokeRect(240 - tw / 2 + 0.5, 196.5, tw - 1, 25);
      g.fillStyle = '#fff'; g.fillText(this.toast.text, 240, 209);
    }
    if (s.sys.bright < 100) { g.fillStyle = `rgba(0,0,0,${(100 - s.sys.bright) / 140})`; g.fillRect(0, 0, 480, 272); }
  }

  close() {
    if (!this.root) return;
    cancelAnimationFrame(this.raf); clearInterval(this.liveTimer); this.live = null; this.ro?.disconnect(); document.removeEventListener('keydown', this.onKey);
    delete window.BiggySigGen;
    this.root.remove(); this.root = null;
    document.body.classList.remove('argus-fleet-desktop-active');
    this.onClosed();
  }
}
