// Biggy's SDS814X HD controls and display with simulation-time breadboard samples.
import { ScopeSim, ScopePane } from './biggy-scope.js?v=20261215d';

class CircuitScope extends ScopeSim {
  constructor(inputs, preferred, secondInput) {
    super();
    this.sources = { OFF: { label: 'Open', kind: 'off' } };
    for (const [i, input] of inputs.entries()) {
      this.sources['PIN' + i] = { ...input, kind: 'capture' };
    }
    const available = Object.entries(this.sources);
    const first = available.find(([,s]) => preferred && s.id === preferred)
      || available.find(([,s]) => s.id?.endsWith('-9'))
      || available.find(([,s]) => s.id);
    const second = available.find(([,s]) => secondInput && s.id === secondInput);
    this.benchKey = { 1: first?.[0] || 'OFF', 2: second?.[0] || 'OFF', 3: 'OFF', 4: 'OFF' };
    this.traces = new Map();
  }
  inputChanged(n, key) {
    this.ch[n].on = key !== 'OFF';
  }
  autoset() {
    this.tb.scale = 0.01;
    const active = [];
    for (const n of [1,2,3,4]) {
      const c = this.ch[n];
      c.on = this.benchKey[n] !== 'OFF';
      if (c.on) active.push(n);
      c.scale = 1; c.offset = -2.5; c.coupling = 'DC'; c.invert = false;
    }
    this.trig.source = active[0] || 1; this.trig.level = 2.5;
    this.trig.mode = 'AUTO'; this.tb.delay = 0; this.tb.zoom = false; this.roll = false; this.running = true;
    const trace = this.traces.get(this.bench[this.trig.source].id);
    const rises = trace?.data.filter((p,i,a) => i && p[1] > this.trig.level && a[i-1][1] <= this.trig.level);
    if (rises?.length >= 2) this.setTb((rises.at(-1)[0] - rises.at(-2)[0]) * 0.35);
    this.emit();
    return active.length;
  }
  sample(n, frame, offset) {
    const c = this.ch[n], trace = frame.inputs[n];
    if (!trace?.data.length) return NaN;
    if (c.coupling === 'GND') return 0;
    const time = frame.t0 + offset, points = trace.data;
    if (time < points[0][0] || time > trace.end) return NaN;
    let lo = 0, hi = points.length;
    while (lo + 1 < hi) {
      const mid = (lo + hi) >>> 1;
      if (points[mid][0] <= time) lo = mid; else hi = mid;
    }
    let value = points[lo][1];
    if (!trace.digital && hi < points.length) {
      const dt = points[hi][0] - points[lo][0];
      if (dt > 0) value += (points[hi][1] - value) * (time - points[lo][0]) / dt;
    }
    if (c.coupling === 'AC') value -= trace.mean;
    return value * c.probe / 10 * (c.invert ? -1 : 1);
  }
  span(n) {
    const trace = this.traces?.get(this.bench[n].id);
    const c = this.ch[n];
    if (!trace?.data.length || c.coupling === 'GND') return [0, 0];
    const values = trace.data.map(p => (p[1] - (c.coupling === 'AC' ? trace.mean : 0)) * (c.invert ? -1 : 1) * c.probe / 10);
    return [Math.min(...values), Math.max(...values)];
  }
  measure(n) {
    const f = this.shown(), half = f && f.tb * 5;
    if (!f || !Number.isFinite(this.sample(n, f, f.delay - half)) ||
        !Number.isFinite(this.sample(n, f, f.delay + half))) return null;
    return super.measure(n);
  }
  acquire() {
    if (!this.running) return false;
    const bench = this.bench, inputs = {};
    for (const n of [1,2,3,4]) inputs[n] = this.traces.get(bench[n].id);
    const active = Object.values(inputs).filter(t => t?.data.length);
    if (!active.length) {
      this.history = []; this.frame = null; this.hidx = -1;
      this.status = 'No samples'; return true;
    }
    const half = 5 * this.tb.scale;
    const trace = inputs[this.trig.source], points = trace?.data || [];
    const end = trace?.data.length ? trace.end : Math.max(...active.map(t => t.end));
    let t0 = end - half - this.tb.delay;
    let triggered = false;
    const c = this.ch[this.trig.source], level = this.trig.level;
    const gain = c.probe / 10 * (c.invert ? -1 : 1);
    const baseline = c.coupling === 'AC' ? trace?.mean || 0 : 0;
    if (!this.roll && c.coupling !== 'GND') {
      for (let i = points.length - 1; i > 0; i--) {
        const [t,v] = points[i], prev = (points[i-1][1] - baseline) * gain, next = (v - baseline) * gain;
        if (t + half + this.tb.delay > end || t - half + this.tb.delay < points[0][0]) continue;
        const up = prev < level && next >= level, down = prev > level && next <= level;
        if ((up && this.trig.slope !== 'FALLing') || (down && this.trig.slope !== 'RISing')) {
          t0 = t; triggered = true; break;
        }
      }
    }
    if (!triggered && !this.roll && this.trig.mode !== 'AUTO') { this.status = 'Ready'; return true; }
    this.frame = { t0, tb: this.tb.scale, delay: this.tb.delay, inputs, bench, noise: {1:0,2:0,3:0,4:0} };
    this.history.push(this.frame); if (this.history.length > 80) this.history.shift();
    this.hidx = this.history.length - 1;
    this.status = this.roll ? 'Roll' : triggered ? "Trig'd" : 'Auto';
    if (triggered && this.trig.mode === 'SINGle') { this.running = false; this.status = 'Stop'; }
    return true;
  }
}

export async function attachScope(mount, request, preferred, onClose, secondInput) {
  const inputs = await request('scopeInputs');
  if (!mount.isConnected) return;
  let closed = false, timer;
  const simulator = new CircuitScope(inputs, preferred, secondInput);
  const pane = new ScopePane(() => {
    closed = true; clearTimeout(timer);
    void request('scopeSamples', { inputs: [] }).catch(() => {});
    onClose();
  }, { mount, simulator });
  if (secondInput && simulator.bench[2].id === secondInput) {
    simulator.ch[1].scale = simulator.ch[2].scale = 2;
    simulator.ch[1].offset = 1;
    simulator.ch[2].offset = -6;
    simulator.setTb(0.2);
    simulator.roll = true;
    simulator.emit();
  }
  pane.simChip.title = 'Signals come from probes on the simulated breadboard.';
  async function read() {
    const ids = Object.values(simulator.bench).map(s => s.id).filter(Boolean);
    try {
      const traces = await request('scopeSamples', { inputs: ids });
      if (closed) return;
      for (const t of traces) {
        let integral = 0;
        for (let i = 1; i < t.data.length; i++) {
          const [x,v] = t.data[i], [prev,w] = t.data[i-1];
          integral += (x-prev) * (t.digital ? w : (v+w)/2);
        }
        const last = t.data.at(-1), duration = last && t.end - t.data[0][0];
        t.mean = duration > 0 ? (integral + (t.end-last[0])*last[1])/duration : last?.[1] || 0;
      }
      simulator.traces = new Map(traces.map(t => [t.id,t]));
      pane.simChip.textContent = !ids.length ? 'Select a breadboard input' :
        traces.some(t => t.data.length) ? 'Breadboard · simulated' :
        traces.some(t => t.running) ? 'Waiting for samples' : 'Sketch stopped';
    } catch {
      if (closed) return;
      simulator.traces.clear(); pane.simChip.textContent = 'Breadboard unavailable';
    }
    if (!closed) timer = setTimeout(read, 150);
  }
  pane.focus(); void read();
  return pane;
}
