// TOOLS > INSTRUMENTS > POWER SUPPLY: the Bench Controller pane (2026-12-06).
// The EvenTek KPS305D is an analog supply with no data port, so its feedback comes from the Pi 5 Bench Controller
// (192.168.0.126). Until the Pi 5 has sensors on the supply's output, the readings are fed by BenchSim: the face's
// knobs and a bench load stand in for the real unit. The Pi 5 line is live (it comes from /api/biggy/lab/status).
// Face from the KPS305D manual's front-panel list (voltage display, current display, CV, CC, coarse and fine current,
// coarse and fine voltage, power switch, - and + terminals), laid out from the drawing on page 3 of the Eventek KPS series
// User's Guide. The Help key (not on the real unit) opens that guide with the shared lookup.
import { InstrumentHelp } from '/static/biggy-instrument-help.js?v=20261206e';

const MANUALS = '/static/biggy-instruments/power-supply/manuals';

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
export const LOADS = {            // what is across the output terminals while simulated (ohms; null = nothing connected)
  OPEN: ['Nothing connected', null],
  UNO: ['Arduino Uno, idle (100 Ω)', 100],
  R10: ['10 Ω power resistor', 10],
  LED: ['LED strip, 12 V 1 A (12 Ω)', 12],
  MOTOR: ['DC motor, running (8 Ω)', 8],
  STALL: ['DC motor, stalled (1.2 Ω)', 1.2],
  SHORT: ['Short circuit (0.05 Ω)', 0.05],
};

export class BenchSim {
  constructor() { this.listeners = new Set(); this.reset(); }
  on(fn) { this.listeners.add(fn); }
  emit() { for (const fn of this.listeners) fn(); }
  reset() {
    this.on_ = false; this.vset = 5; this.iset = 1; this.load = 'OPEN';
    this.limits = { volts: 12.5, amps: 2 }; this.alarm = { volts: false, amps: false };
    this.v = 0; this.i = 0; this.mode = 'OFF'; this.clear(); this.emit();
  }
  clear() { this.wh = 0; this.ah = 0; this.secs = 0; this.peakI = 0; this.peakV = 0; this.trend = []; }
  step(dt) {                                                     // advance the supply and the counters by dt seconds
    const r = LOADS[this.load][1]; let v = 0, i = 0, mode = 'OFF';
    if (this.on_) {
      if (r == null) { v = this.vset; i = 0; mode = 'CV'; }
      else if (this.vset / r <= this.iset) { v = this.vset; i = v / r; mode = 'CV'; }
      else { i = this.iset; v = i * r; mode = 'CC'; }
      v = Math.max(0, v + (Math.random() - 0.5) * 0.012); i = Math.max(0, i + (i > 0 ? (Math.random() - 0.5) * 0.004 : 0));
    }
    this.v = v; this.i = i; this.mode = mode;
    if (this.on_) { this.secs += dt; this.wh += v * i * dt / 3600; this.ah += i * dt / 3600; }
    this.peakI = Math.max(this.peakI, i); this.peakV = Math.max(this.peakV, v);
    this.alarm = { volts: v > this.limits.volts, amps: i > this.limits.amps };
    this.trend.push([v, i]); if (this.trend.length > 240) this.trend.shift();
  }
  turn(knob, steps) {                                            // the four pots on the face
    const k = { vcoarse: ['vset', 1, 30], vfine: ['vset', 0.05, 30], icoarse: ['iset', 0.2, 5], ifine: ['iset', 0.01, 5] }[knob]; if (!k) return;
    this[k[0]] = Number(clamp(this[k[0]] + steps * k[1], 0, k[2]).toFixed(3)); this.emit();
  }
  snapshot() {
    return JSON.parse(JSON.stringify({ model: 'KPS305D', simulated: true, power: this.on_, volts: Number(this.v.toFixed(3)), amps: Number(this.i.toFixed(3)), watts: Number((this.v * this.i).toFixed(3)),
      mode: this.mode, display: { volts: this.on_ ? this.v.toFixed(1) : '', amps: this.on_ ? this.i.toFixed(2) : '' }, set: { volts: this.vset, amps: this.iset }, load: this.load,
      energyWh: Number(this.wh.toFixed(5)), chargeAh: Number(this.ah.toFixed(5)), onSeconds: Number(this.secs.toFixed(1)), peak: { volts: Number(this.peakV.toFixed(3)), amps: Number(this.peakI.toFixed(3)) },
      limits: this.limits, alarm: this.alarm }));
  }
}

let pane = null;
export function openBenchPane(onClose) {
  if (pane) return pane.focus();
  pane = new BenchPane(() => { pane = null; onClose?.(); });
}
export function closeBenchPane() { return pane?.close(); }

class BenchPane {
  constructor(onClosed) {
    this.onClosed = onClosed; this.sim = new BenchSim(); this.angles = {}; this.last = 0; this.pi5 = null;
    this.build();
    this.sim.on(() => this.paint());
    this.helpView = new InstrumentHelp({ stage: this.stage, base: MANUALS, prefix: 'bench', back: 'Supply', onClose: () => { this.helpBtn.classList.remove('is-lit'); this.helpBtn.focus(); } });
    this.onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (this.helpView.isOpen()) { e.preventDefault(); this.helpView.close(); return; }
      if (!/^(INPUT|SELECT)$/.test(e.target?.tagName || '')) { e.preventDefault(); this.close(); }
    };
    document.addEventListener('keydown', this.onKey);
    window.BiggyBench = { state: () => ({ ...this.sim.snapshot(), pi5: this.pi5, help: this.helpView.isOpen() }), help: (query) => this.openHelp(query == null ? '' : String(query)), press: (id) => this.press(id), turn: (knob, steps) => this.sim.turn(knob, steps),
      load: (key) => { if (LOADS[key]) { this.sim.load = key; this.sim.emit(); } }, limit: (which, value) => this.setLimit(which, value), clear: () => { this.sim.clear(); this.sim.emit(); } };
    this.refreshPi5();
    this.raf = requestAnimationFrame((t) => this.tick(t));
  }
  focus() { this.powerBtn?.focus(); }
  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  btn(label, tid, fn) { const b = this.el('button', 'biggy-fleet-desktop-close', label); b.type = 'button'; b.setAttribute('data-testid', tid); b.addEventListener('click', fn); return b; }
  knob(id, label) {
    const wrap = this.el('div', 'bbc-kwrap'), k = this.el('button', 'bbc-knob'); k.type = 'button'; k.append(this.el('i'));
    k.setAttribute('data-testid', `bench-knob-${id}`); k.setAttribute('aria-label', label); k.title = `${label}: wheel or drag to turn`;
    const turn = (d) => { this.angles[id] = (this.angles[id] || 0) + d * 14; k.style.setProperty('--a', `${this.angles[id]}deg`); this.sim.turn(id, d); };
    k.addEventListener('wheel', (e) => { e.preventDefault(); turn(e.deltaY < 0 ? 1 : -1); }, { passive: false });
    let drag = null;
    k.addEventListener('pointerdown', (e) => { drag = { y: e.clientY, acc: 0 }; k.setPointerCapture(e.pointerId); });
    k.addEventListener('pointermove', (e) => { if (!drag) return; drag.acc += drag.y - e.clientY; drag.y = e.clientY; while (Math.abs(drag.acc) >= 10) { const d = Math.sign(drag.acc); drag.acc -= d * 10; turn(d); } });
    for (const ev of ['pointerup', 'pointercancel']) k.addEventListener(ev, () => { drag = null; });
    k.addEventListener('keydown', (e) => { if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); turn(1); } else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); turn(-1); } });
    wrap.append(k, this.el('span', '', label.replace(/^(Voltage|Current) /, ''))); return wrap;
  }
  build() {
    document.querySelectorAll('#biggyFleetDesktop').forEach((n) => n.remove());
    const p = this.el('section', 'biggy-fleet-desktop bsc bbc'); p.id = 'biggyFleetDesktop';
    p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', 'Bench controller'); p.setAttribute('data-testid', 'bench-pane');
    Object.assign(p.style, { top: '0px', bottom: '0px', left: '0px', right: '0px' });
    const bar = this.el('div', 'biggy-fleet-desktop-bar'), chips = this.el('div', 'bsc-chips');
    const sim = this.el('span', 'bsc-chip is-warn', 'SUPPLY SIMULATED'); sim.title = 'No sensors on the KPS305D output yet; the readings are simulated';
    this.pi5Chip = this.el('span', 'bsc-chip', 'PI5 …'); this.pi5Chip.setAttribute('data-testid', 'bench-pi5');
    this.alarmChip = this.el('span', 'bsc-chip', 'LIMITS OK'); this.alarmChip.setAttribute('data-testid', 'bench-alarm');
    chips.append(sim, this.pi5Chip, this.alarmChip);
    const close = this.btn('Close', 'bench-close', () => this.close()); close.style.marginLeft = 'auto';
    bar.append(this.el('b', '', 'BENCH CONTROLLER'), chips, close);

    const stage = this.el('div', 'bsc-stage bbc-stage'); this.stage = stage;
    // --- KPS305D face ---
    const faceWrap = this.el('div', 'bbc-facewrap'), face = this.el('div', 'bbc-face'); this.face = face;
    face.append(this.el('div', 'bbc-model', 'KPS305D'), this.el('div', 'bbc-sub', 'DC POWER SUPPLY  30V 5A'));
    const disp = (id, unit, lamp) => { const row = this.el('div', 'bbc-disp'), d = this.el('div', 'bbc-led'), l = this.el('span', `bbc-lamp is-${lamp.toLowerCase()}`, lamp); d.setAttribute('data-testid', `bench-${id}`); row.append(d, this.el('b', '', unit), l); this[id] = d; this[`${lamp.toLowerCase()}Lamp`] = l; return row; };
    face.append(disp('vDisp', 'V', 'CV'), disp('aDisp', 'A', 'CC'));
    const knobs = this.el('div', 'bbc-knobs');
    const group = (title, a, b) => { const g = this.el('div', 'bbc-kgroup'); g.append(this.el('h4', '', title), a, b); return g; };
    knobs.append(group('CURRENT  A', this.knob('icoarse', 'Current Coarse'), this.knob('ifine', 'Current Fine')), group('VOLTAGE  V', this.knob('vcoarse', 'Voltage Coarse'), this.knob('vfine', 'Voltage Fine')));   // coarse row above fine row, current left, voltage right
    face.append(knobs);
    const foot = this.el('div', 'bbc-foot');
    this.powerBtn = this.el('button', 'bbc-power', 'POWER'); this.powerBtn.type = 'button'; this.powerBtn.setAttribute('data-testid', 'bench-power'); this.powerBtn.setAttribute('aria-label', 'Power switch');
    this.powerBtn.addEventListener('click', () => this.press('power'));
    const post = (cls, t) => { const d = this.el('div', `bbc-post ${cls}`); d.append(this.el('i'), this.el('span', '', t)); return d; };
    foot.append(this.powerBtn, post('is-neg', '−'), post('is-pos', '+'));
    this.helpBtn = this.el('button', 'bbc-helpkey', 'Help'); this.helpBtn.type = 'button'; this.helpBtn.setAttribute('data-testid', 'bench-help'); this.helpBtn.setAttribute('aria-label', 'Help: user manual and lookup');
    this.helpBtn.addEventListener('click', () => { if (this.helpView.isOpen()) this.helpView.close(); else this.openHelp(); });
    face.append(foot, this.helpBtn); faceWrap.append(face);

    // --- controller side ---
    const side = this.el('div', 'bbc-side');
    const tiles = this.el('div', 'bbc-tiles'); this.tile = {};
    for (const [k, label] of [['volts', 'VOLTAGE'], ['amps', 'CURRENT'], ['watts', 'POWER'], ['mode', 'MODE'], ['wh', 'ENERGY'], ['ah', 'CHARGE'], ['time', 'ON TIME'], ['peak', 'PEAK']]) {
      const t = this.el('div', 'bbc-tile'), v = this.el('b', '', '—'); v.setAttribute('data-testid', `bench-tile-${k}`); t.append(this.el('span', '', label), v); tiles.append(t); this.tile[k] = v;
    }
    this.chart = this.el('canvas', 'bbc-chart'); this.chart.width = 900; this.chart.height = 260; this.chart.setAttribute('data-testid', 'bench-chart');
    const row = (...kids) => { const r = this.el('div', 'bbc-row'); r.append(...kids); return r; };
    this.loadSel = this.el('select', 'bsc-select bbc-load'); this.loadSel.setAttribute('data-testid', 'bench-load'); this.loadSel.setAttribute('aria-label', 'Bench load');
    for (const [k, [label]] of Object.entries(LOADS)) { const o = this.el('option', '', label); o.value = k; this.loadSel.append(o); }
    this.loadSel.addEventListener('change', () => { this.sim.load = this.loadSel.value; this.sim.emit(); });
    const lim = (which, unit, max) => { const i = this.el('input', 'bsc-help-in bbc-lim'); i.type = 'number'; i.step = 'any'; i.min = '0'; i.max = String(max); i.setAttribute('data-testid', `bench-limit-${which}`); i.setAttribute('aria-label', `${which} limit`);
      i.addEventListener('change', () => this.setLimit(which, i.value)); this[`lim_${which}`] = i; const w = this.el('label', 'bbc-lab'); w.append(this.el('span', '', which === 'volts' ? 'ALARM ABOVE' : 'AND ABOVE'), i, this.el('span', '', unit)); return w; };
    const loadLab = this.el('label', 'bbc-lab'); loadLab.append(this.el('span', '', 'BENCH LOAD'), this.loadSel);
    this.setLab = this.el('span', 'bbc-set', ''); this.setLab.setAttribute('data-testid', 'bench-set');
    side.append(tiles, this.chart, row(loadLab, this.setLab), row(lim('volts', 'V', 30), lim('amps', 'A', 5), this.btn('RESET COUNTERS', 'bench-clear', () => { this.sim.clear(); this.sim.emit(); })));
    this.pi5Line = this.el('div', 'bbc-pi5'); this.pi5Line.setAttribute('data-testid', 'bench-pi5-line');
    side.append(this.pi5Line);
    stage.append(faceWrap, side); p.append(bar, stage);
    document.body.append(p); document.body.classList.add('argus-fleet-desktop-active'); this.root = p;
    const fit = () => { const h = faceWrap.clientHeight, w = faceWrap.clientWidth, k = Math.min((h - 16) / 720, (w - 16) / 380); face.style.transform = `translate(${(w - 380 * k) / 2}px, ${(h - 720 * k) / 2}px) scale(${k})`; };
    this.ro = new ResizeObserver(fit); this.ro.observe(faceWrap); fit();
    this.paint();
  }
  press(id) { if (id === 'power') { this.sim.on_ = !this.sim.on_; this.sim.emit(); } }
  setLimit(which, value) { const v = Number(value), max = which === 'volts' ? 30 : 5; if (!['volts', 'amps'].includes(which) || !Number.isFinite(v)) return; this.sim.limits[which] = clamp(v, 0, max); this.sim.emit(); }
  async refreshPi5() {                                          // live: the Pi 5 itself, from the lab status service
    try {
      const r = await fetch('/api/biggy/lab/status', { credentials: 'same-origin', cache: 'no-store' }); if (!r.ok) throw new Error(`status ${r.status}`);
      const d = (await r.json()).pi5 || {}; this.pi5 = { state: d.state || 'unknown', label: d.label || '', detail: d.detail || '' };
    } catch (error) { this.pi5 = { state: 'unknown', label: 'Lab status unavailable', detail: String(error.message || '') }; }
    if (!this.root) return;
    const up = this.pi5.state === 'online' || this.pi5.state === 'ready';
    this.pi5Chip.textContent = `PI5 ${up ? 'ONLINE' : (this.pi5.label || this.pi5.state).toUpperCase()}`; this.pi5Chip.classList.toggle('is-bad', !up); this.pi5Chip.title = this.pi5.detail;
    this.pi5Line.textContent = `Bench Controller: ${this.pi5.detail || this.pi5.label || 'no report'} · supply sensors: not installed`;
  }
  paint() {                                                      // static parts that follow settings
    const s = this.sim; if (!this.root) return;
    this.powerBtn.classList.toggle('is-on', s.on_); this.face.classList.toggle('is-off', !s.on_);
    this.loadSel.value = s.load;
    if (document.activeElement !== this.lim_volts) this.lim_volts.value = String(s.limits.volts);
    if (document.activeElement !== this.lim_amps) this.lim_amps.value = String(s.limits.amps);
    this.setLab.textContent = `Knobs set ${s.vset.toFixed(2)} V, limit ${s.iset.toFixed(2)} A`;
  }
  tick(ts) {
    if (!this.root) return;
    this.raf = requestAnimationFrame((t) => this.tick(t));
    if (ts - this.last < 250) return;
    const dt = this.last ? Math.min(1, (ts - this.last) / 1000) : 0.25; this.last = ts;
    const s = this.sim; s.step(dt);
    if (!this.piAt) this.piAt = ts;
    if (ts - this.piAt > 30000) { this.piAt = ts; this.refreshPi5(); }                         // the Pi 5 line refreshes every 30 s
    this.vDisp.textContent = s.on_ ? s.v.toFixed(1).padStart(4, ' ') : ''; this.aDisp.textContent = s.on_ ? s.i.toFixed(2) : '';
    this.cvLamp.classList.toggle('is-lit', s.mode === 'CV'); this.ccLamp.classList.toggle('is-lit', s.mode === 'CC');
    const T = this.tile, hms = (x) => `${String(Math.floor(x / 3600)).padStart(2, '0')}:${String(Math.floor(x / 60) % 60).padStart(2, '0')}:${String(Math.floor(x) % 60).padStart(2, '0')}`;
    T.volts.textContent = `${s.v.toFixed(2)} V`; T.amps.textContent = `${s.i.toFixed(3)} A`; T.watts.textContent = `${(s.v * s.i).toFixed(2)} W`;
    T.mode.textContent = s.mode === 'CV' ? 'CONSTANT VOLTAGE' : s.mode === 'CC' ? 'CONSTANT CURRENT' : 'OFF'; T.mode.classList.toggle('is-warn', s.mode === 'CC');
    T.wh.textContent = `${s.wh.toFixed(4)} Wh`; T.ah.textContent = `${(s.ah * 1000).toFixed(2)} mAh`; T.time.textContent = hms(s.secs); T.peak.textContent = `${s.peakV.toFixed(1)} V / ${s.peakI.toFixed(2)} A`;
    T.volts.classList.toggle('is-bad', s.alarm.volts); T.amps.classList.toggle('is-bad', s.alarm.amps);
    const bad = s.alarm.volts || s.alarm.amps;
    this.alarmChip.textContent = bad ? `ALARM ${[s.alarm.volts ? 'VOLTAGE' : '', s.alarm.amps ? 'CURRENT' : ''].filter(Boolean).join(' + ')}` : 'LIMITS OK'; this.alarmChip.classList.toggle('is-bad', bad);
    this.drawChart();
  }
  drawChart() {
    const W = Math.max(300, this.chart.clientWidth), H = Math.max(100, this.chart.clientHeight);
    if (this.chart.width !== W || this.chart.height !== H) { this.chart.width = W; this.chart.height = H; }
    const g = this.chart.getContext('2d'), s = this.sim, L = 44, R = 44, T = 14, B = 22, pw = W - L - R, ph = H - T - B;
    g.clearRect(0, 0, W, H); g.fillStyle = '#060a0f'; g.fillRect(0, 0, W, H);
    g.strokeStyle = 'rgba(98,219,255,.16)'; g.lineWidth = 1; g.font = '11px ui-monospace, Menlo, monospace'; g.textBaseline = 'middle';
    for (let k = 0; k <= 5; k++) { const y = T + ph * k / 5 + 0.5; g.beginPath(); g.moveTo(L, y); g.lineTo(L + pw, y); g.stroke(); g.fillStyle = '#ffd84a'; g.textAlign = 'right'; g.fillText(`${30 - 6 * k}`, L - 6, y); g.fillStyle = '#39d6f5'; g.textAlign = 'left'; g.fillText(`${5 - k}`, L + pw + 6, y); }
    g.fillStyle = '#ffd84a'; g.textAlign = 'left'; g.fillText('V', 6, T); g.fillStyle = '#39d6f5'; g.textAlign = 'right'; g.fillText('A', W - 6, T);
    g.fillStyle = '#9fb3bf'; g.textAlign = 'center'; g.fillText('last 60 s', L + pw / 2, H - 9);
    const line = (color, idx, max, limit) => {
      g.strokeStyle = color; g.lineWidth = 1.6; g.beginPath();
      s.trend.forEach((p, n) => { const x = L + pw * (n + 240 - s.trend.length) / 239, y = T + ph * (1 - clamp(p[idx] / max, 0, 1)); if (n) g.lineTo(x, y); else g.moveTo(x, y); }); g.stroke();
      g.setLineDash([5, 4]); g.globalAlpha = 0.6; const ly = T + ph * (1 - clamp(limit / max, 0, 1)) + 0.5; g.beginPath(); g.moveTo(L, ly); g.lineTo(L + pw, ly); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
    };
    line('#ffd84a', 0, 30, s.limits.volts); line('#39d6f5', 1, 5, s.limits.amps);
  }
  openHelp(query) { this.helpBtn.classList.add('is-lit'); return this.helpView.open(query); }
  close() {
    if (!this.root) return;
    cancelAnimationFrame(this.raf); this.ro?.disconnect(); document.removeEventListener('keydown', this.onKey);
    delete window.BiggyBench;
    this.root.remove(); this.root = null;
    document.body.classList.remove('argus-fleet-desktop-active');
    this.onClosed();
  }
}
