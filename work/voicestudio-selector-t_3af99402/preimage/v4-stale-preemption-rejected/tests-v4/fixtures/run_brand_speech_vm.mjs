// Runs real production/candidate browser code in a vm and reports what it sent.
// Usage: node run_brand_speech_vm.mjs <scenario> <candidateRoot> <repoRoot> [inputJson]
// Real code (extracted by markers, not copied): index.html CSRF fetch wrapper,
// workspace.js api(), ui.js stopTTS, boot.js _mirrorSpeechSettingsFromServer,
// biggy-brand.js speech region, proxyJson, V6 controller, audio policy and the
// SESSION CONTROLS speech control.  Only fetch, DOM and storage are fakes.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const [scenario, candidateRoot, repoRoot, inputJson] = process.argv.slice(2);
const input = inputJson ? JSON.parse(inputJson) : {};
const AUSTIN = 'Bj9UqZbhQsanLzgalpEG';
const ALISTAR = 'rvugSNzdY0NcpG2PKe4B';

function source(rel) {
  const candidate = path.join(candidateRoot, rel);
  return fs.readFileSync(fs.existsSync(candidate) ? candidate : path.join(repoRoot, rel), 'utf8');
}
function region(text, start, end, label) {
  const a = text.indexOf(start);
  if (a < 0) throw new Error(`MARKER_MISSING ${label || start}`);
  const b = text.indexOf(end, a + start.length);
  if (b < 0) throw new Error(`MARKER_MISSING ${label || end}`);
  return text.slice(a, b);
}
function balanced(text, start, label) {
  const a = text.indexOf(start);
  if (a < 0) throw new Error(`MARKER_MISSING ${label || start}`);
  let depth = 0;
  const bodyOpen = /\)\s*\{/g;
  bodyOpen.lastIndex = a;
  const open = bodyOpen.exec(text);
  if (!open) throw new Error(`UNBALANCED ${label || start}`);
  for (let i = open.index + open[0].length - 1; i < text.length; i += 1) {
    if (text[i] === '{') depth += 1;
    else if (text[i] === '}' && --depth === 0) return text.slice(a, i + 1);
  }
  throw new Error(`UNBALANCED ${label || start}`);
}

// ---- fakes ---------------------------------------------------------------
class FakeEl {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = []; this.attrs = {}; this.dataset = {}; this.listeners = {};
    this.hidden = false; this.disabled = false; this.textContent = ''; this.className = '';
    this.id = ''; this._value = undefined; this.parentElement = null;
    const styles = new Map();
    this.style = {
      setProperty: (k, v, p) => styles.set(k, { v, p: p || '' }),
      removeProperty: (k) => styles.delete(k),
      getPropertyValue: (k) => (styles.get(k) || {}).v || '',
      getPropertyPriority: (k) => (styles.get(k) || {}).p || '',
    };
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  get options() { return this.children.filter((c) => c.tagName === 'OPTION'); }
  get value() {
    if (this.tagName === 'SELECT') return this._value === undefined ? (this.options[0] || {}).value || '' : this._value;
    return this._value === undefined ? '' : this._value;
  }
  set value(v) {
    if (this.tagName === 'SELECT') this._value = this.options.some((o) => o.value === String(v)) ? String(v) : '';
    else this._value = String(v);
  }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  fire(type) { for (const fn of this.listeners[type] || []) fn({ type, target: this, preventDefault() {}, stopPropagation() {} }); }
  querySelector(sel) {
    if (!sel.startsWith('#')) return null;
    const id = sel.slice(1);
    const walk = (n) => { for (const c of n.children) { if (c.id === id) return c; const r = walk(c); if (r) return r; } return null; };
    return walk(this);
  }
  querySelectorAll() { return []; }
  get isConnected() { return true; }
}

const events = [];
const pending = [];
let responder = () => ({ status: 200, body: { status: 'completed' } });
const timers = [];
const store = new Map(Object.entries(input.localStorage || {}));

function headersObject(h) {
  const out = {};
  if (!h) return out;
  if (typeof h.forEach === 'function' && !(h instanceof Array) && typeof h.get === 'function') h.forEach((v, k) => { out[k.toLowerCase()] = v; });
  else for (const [k, v] of Object.entries(h)) out[k.toLowerCase()] = v;
  return out;
}
function makeResponse(status, body) {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300, status, statusText: String(status),
    headers: { get: (k) => (String(k).toLowerCase() === 'content-type' ? 'application/json' : null) },
    text: async () => text, json: async () => JSON.parse(text),
  };
}
function hostFetch(url, init) {
  const u = new URL(url);
  const req = {
    seq: events.length, path: u.pathname, origin: u.origin, method: String(init.method || 'GET').toUpperCase(),
    headers: headersObject(init.headers), credentials: init.credentials || null,
    body: init.body ? JSON.parse(init.body) : null,
  };
  events.push({ kind: 'fetch', ...req });
  return new Promise((resolve) => {
    const settle = (reply) => {
      events.push({ kind: 'response', path: req.path, seq: req.seq, status: reply.kind === 'typeerror' ? 'network' : reply.status });
      resolve(reply.kind === 'typeerror' ? reply : { kind: 'ok', response: makeResponse(reply.status, reply.body) });
    };
    const decision = responder(req);
    if (decision === 'hold') pending.push({ req, settle });
    else settle(decision);
  });
}

const sandbox = {
  console, URL, Headers, AbortController, Promise, JSON, Math, Date, Object, Array, String, Number, Set, Map,
  setInterval, clearInterval, clearTimeout,
  setTimeout: (fn, ms, ...args) => { timers.push(Number(ms) || 0); return setTimeout(fn, ms, ...args); },
  __hostFetch: hostFetch,
  __HERMES_CONFIG__: { csrfToken: 'tok-test' },
  location: { href: 'http://biggy.test/', origin: 'http://biggy.test', pathname: '/', search: '' },
  navigator: { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 0 },
  matchMedia: () => ({ matches: false }),
  showToast: (message, ms, kind) => events.push({ kind: 'toast', message: String(message), level: kind }),
  CustomEvent,
  localStorage: {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => {
      if ((input.failWrites || []).includes(k)) throw new Error('QuotaExceededError');
      store.set(k, String(v));
    },
    removeItem: (k) => { store.delete(k); },
  },
  speechSynthesis: {
    speak: (u) => events.push({ kind: 'browser_speak', text: u && u.text }),
    cancel: () => events.push({ kind: 'browser_cancel' }),
  },
};
const body = new FakeEl('body');
sandbox.document = {
  baseURI: 'http://biggy.test/', body, documentElement: new FakeEl('html'),
  getElementById: () => null, querySelector: () => null, querySelectorAll: () => [],
  addEventListener() {}, createElement: (tag) => new FakeEl(tag),
};
const bus = new EventTarget();
sandbox.addEventListener = bus.addEventListener.bind(bus);
sandbox.removeEventListener = bus.removeEventListener.bind(bus);
sandbox.dispatchEvent = bus.dispatchEvent.bind(bus);
sandbox.window = sandbox;
vm.createContext(sandbox);
// Another tab changed shared localStorage: the browser fires `storage` here.
function otherTabWrites(key, value) {
  store.set(key, value);
  const event = new Event('storage');
  event.key = key;
  sandbox.dispatchEvent(event);
}
const run = (code, label) => vm.runInContext(code, sandbox, { filename: label });

let t;
function loadRealCode() {
// ---- load real code --------------------------------------------------------
run(`window.fetch = async function (input, init) {
  const reply = await __hostFetch(String(input && input.url || input), init || {});
  if (reply.kind === 'typeerror') throw new TypeError('Failed to fetch');
  return reply.response;
};`, 'fake-fetch');
const indexHtml = source('static/index.html');
const csrf = indexHtml.split('<script>').map((s) => s.split('</script>')[0]).find((s) => s.includes('X-Hermes-CSRF-Token'));
if (!csrf) throw new Error('MARKER_MISSING csrf iife');
run(csrf, 'index.html#csrf');
run(balanced(source('static/workspace.js'), 'async function api(', 'api'), 'workspace.js#api');
run(`var _playingEdgeAudio=null,_ttsSpeaking=false,_ttsCurrentUtterance=null,_ttsChunkQueue=[],_ttsChunkIndex=0,_ttsActiveBtn=null;`, 'ui.js#state');
run(balanced(source('static/ui.js'), 'function stopTTS(', 'stopTTS'), 'ui.js#stopTTS');
run(balanced(source('static/boot.js'), 'function _mirrorSpeechSettingsFromServer(', 'mirror'), 'boot.js#mirror');
const extraClient = path.join(candidateRoot, 'static', 'biggy-smedley-tts-client.js');
if (fs.existsSync(extraClient)) run(fs.readFileSync(extraClient, 'utf8'), 'biggy-smedley-tts-client.js');

const brand = source('static/biggy-brand.js');
let cockpit = '';
try { cockpit = region(brand, '  // Canonical owner is /api/settings', '  function installSettingsSessionControls(', 'cockpit control'); } catch (_) { cockpit = ''; }
const pieces = [
  region(brand, "  const PTT_PROXY = ", "\n", 'PTT_PROXY') + '\n',
  balanced(brand, '  function el(tag', 'el'),
  region(brand, '  const biggyV6VoiceState = {', '  async function submitBiggyV6Voice(', 'v6 state'),
  '  async function submitBiggyV6Voice() {}\n',
  region(brand, '  function installBiggyV6VoiceController(', '  function smedleyWebUiUrl(', 'v6 controller'),
  region(brand, '  function isPhoneOrTabletClient(', '  function stripGlassLabelsForSpeech(', 'isPhone'),
  region(brand, '  function stripGlassLabelsForSpeech(', '  let smedleySpeechTail', 'strip/split'),
  region(brand, '  let smedleySpeechTail', '  function isGreetingPrompt(', 'speech region'),
  region(brand, '  function installSmedleyAudioPolicy(', '  function isBiggyInstance(', 'audio policy'),
  region(brand, '  async function proxyJson(', '  // Confirmed 404 routes', 'proxyJson'),
  cockpit,
];
run(`(function(){ 'use strict';\n${pieces.join('\n')}\nwindow.__t = { speakOnSmedley, installSmedleyAudioPolicy, installBiggyV6VoiceController,
  speechControls: typeof installSmedleySpeechProviderControls === 'function' ? installSmedleySpeechProviderControls : null };\n})();`, 'biggy-brand.js#regions');

}

// ---- helpers ---------------------------------------------------------------
const flush = async (n = 30) => { for (let i = 0; i < n; i += 1) await new Promise((r) => setImmediate(r)); };
async function until(pred, ms = 3000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { if (pred()) return true; await new Promise((r) => setTimeout(r, 5)); }
  return false;
}
const speakFetches = () => events.filter((e) => e.kind === 'fetch' && e.path.endsWith('/sidecar/speak'));
const stopFetches = () => events.filter((e) => e.kind === 'fetch' && e.path.endsWith('/sidecar/speak/stop'));
const toasts = () => events.filter((e) => e.kind === 'toast');
const sentences = (n) => Array.from({ length: n }, (_, i) => `Sentence ${i} is part of a long Biggy answer that must arrive complete and in order.`).join(' ');
const ok = (extra = {}) => ({ status: 200, body: { status: 'completed', waited: true, ...extra } });
const vsOk = () => ok({ tts_provider: 'voicestudio', fallback_used: false });

const scenarios = {
  async default_body() {
    await t.speakOnSmedley('Hello Rick.');
    return { speak: speakFetches(), toasts: toasts(), longTimers: timers.filter((ms) => ms >= 100000) };
  },
  async voicestudio_body() {
    responder = () => vsOk();
    await t.speakOnSmedley('Hello Rick.');
    return { speak: speakFetches(), toasts: toasts() };
  },
  async identity_locks() {
    responder = (req) => (req.body && req.body.tts_provider ? vsOk() : ok({ tts_provider: 'elevenlabs' }));
    await t.speakOnSmedley('Argus speaks.', { personality: 'argus' });
    await t.speakOnSmedley('Alistar voice.', { voice_id: ALISTAR });
    await t.speakOnSmedley('Explicit Austin.', { voice_id: AUSTIN });
    return { speak: speakFetches(), toasts: toasts() };
  },
  async error_then_no_more_chunks() {
    responder = () => ({ status: 503, body: { error: input.code || 'VOICESTUDIO_HELPER_UNAVAILABLE', tts_provider: 'voicestudio', fallback_used: false } });
    const result = await t.speakOnSmedley(sentences(30));
    return { result, speak: speakFetches(), toasts: toasts() };
  },
  async network_error() {
    responder = () => ({ kind: 'typeerror' });
    const result = await t.speakOnSmedley('Hello.');
    return { result, speak: speakFetches(), toasts: toasts() };
  },
  async cancelled_is_silent() {
    responder = () => ({ status: 503, body: { status: 'cancelled', error: 'SPEECH_STOPPED', tts_provider: 'voicestudio', fallback_used: false } });
    await t.speakOnSmedley('Hello.');
    return { speak: speakFetches(), toasts: toasts() };
  },
  async elevenlabs_error_stays_silent() {
    responder = () => ({ status: 503, body: { status: 'error', error: 'speak failed' } });
    await t.speakOnSmedley('Hello.');
    return { speak: speakFetches(), toasts: toasts() };
  },
  async unconfirmed_provider() {
    responder = () => ok();
    const result = await t.speakOnSmedley(sentences(30));
    return { result, speak: speakFetches(), toasts: toasts() };
  },
  async ordered_chunks() {
    responder = () => 'hold';
    const text = sentences(30);
    const done = t.speakOnSmedley(text);
    const seen = [];
    for (let i = 0; i < 20; i += 1) {
      if (!(await until(() => pending.length > 0, 1000))) break;
      await flush(5);
      seen.push(pending.length);
      const next = pending.shift();
      next.settle(input.vs ? vsOk() : ok());
      await flush();
    }
    await done;
    return { text, speak: speakFetches(), inFlightCounts: seen, toasts: toasts() };
  },
  async stop(kind) {
    responder = (req) => (req.path.endsWith('/stop') ? 'hold' : 'hold');
    const first = t.speakOnSmedley(sentences(30));
    await until(() => speakFetches().length === 1);
    if (input.via === 'stopResponse') sandbox.__biggyV6VoiceController.stopResponse();
    else if (input.via === 'cancel') sandbox.speechSynthesis.cancel();
    else sandbox.stopTTS();
    await flush();
    const after = t.speakOnSmedley('Next answer.');
    await flush();
    const speakBeforeStopReply = speakFetches().length;
    // Server answers the Stop, then the killed request.
    const stopReq = pending.find((p) => p.req.path.endsWith('/stop'));
    if (stopReq) { pending.splice(pending.indexOf(stopReq), 1); stopReq.settle({ status: 200, body: { status: 'stopped' } }); }
    await flush();
    const killed = pending.find((p) => p.req.path.endsWith('/speak'));
    if (killed) { pending.splice(pending.indexOf(killed), 1); killed.settle({ status: 503, body: { status: 'cancelled', error: 'SPEECH_STOPPED', tts_provider: 'voicestudio', fallback_used: false } }); }
    await flush();
    responder = () => vsOk();
    for (const p of pending.splice(0)) p.settle(vsOk());
    await first; await after;
    await flush();
    return { speak: speakFetches(), stop: stopFetches(), speakBeforeStopReply, toasts: toasts(), events: events.filter((e) => e.kind !== 'toast').map((e) => `${e.kind}:${e.path}`) };
  },
  async browser_sink_cancel_is_not_stop() {
    responder = () => vsOk();
    sandbox.speechSynthesis.speak({ text: 'Spoken through the browser sink.' });
    await until(() => speakFetches().length === 1);
    await flush(60);
    return { speak: speakFetches(), stop: stopFetches(), browser: events.filter((e) => e.kind.startsWith('browser_')) };
  },
  async mirror_then_speak() {
    sandbox._mirrorSpeechSettingsFromServer(input.settings);
    responder = () => vsOk();
    await t.speakOnSmedley('After reload.');
    return { speak: speakFetches(), storage: Object.fromEntries(store) };
  },
  async session_control() {
    if (!t.speechControls) throw new Error('SESSION_CONTROL_ABSENT');
    const controls = new FakeEl('div');
    t.speechControls(controls);
    const provider = controls.querySelector('#biggySpeechProviderSelect');
    const voice = controls.querySelector('#biggyVoiceStudioVoiceSelect');
    const initial = { provider: provider.value, voiceHidden: voice.hidden, voiceDisplay: voice.style.getPropertyValue('display'), label: provider.getAttribute('aria-label'), options: provider.options.map((o) => o.textContent), voices: voice.options.map((o) => o.value) };
    responder = (req) => {
      if (req.path === '/api/settings') {
        if (input.saveFails === 'http') return { status: 500, body: { error: 'disk full' } };
        if (input.saveFails === 'unconfirmed') return { status: 200, body: { tts_engine: 'browser' } };
        return { status: 200, body: { ...req.body, persisted_speech_keys: Object.keys(req.body) } };
      }
      return req.body && req.body.tts_provider ? vsOk() : ok({ tts_provider: 'elevenlabs' });
    };
    provider.value = 'voicestudio';
    provider.fire('change');
    await until(() => !provider.disabled && events.some((e) => e.kind === 'response' && e.path === '/api/settings'));
    await flush();
    let voiceSave = null;
    if (!input.saveFails) {
      voice.value = 'expr-voice-5-f';
      voice.fire('change');
      await until(() => events.filter((e) => e.kind === 'response' && e.path === '/api/settings').length === 2);
      await flush();
      voiceSave = events.filter((e) => e.kind === 'fetch' && e.path === '/api/settings')[1];
    }
    await t.speakOnSmedley('Spoken after choosing.');
    return {
      initial,
      after: { provider: provider.value, voice: voice.value, voiceHidden: voice.hidden, voiceDisplay: voice.style.getPropertyValue('display') },
      status: controls.children[0].children[2].textContent,
      settingsPosts: events.filter((e) => e.kind === 'fetch' && e.path === '/api/settings'),
      voiceSave, storage: Object.fromEntries(store), speak: speakFetches(), toasts: toasts(),
    };
  },
};

// Root's reproduction (CODEX-V4-HYDRATION-REPRODUCTION.json), unchanged.
scenarios.hydration_review = async function() {
 const controls = new FakeEl('div'); t.speechControls(controls);
 const select = controls.querySelector('#biggySpeechProviderSelect');
 const before = select.value;
 sandbox._mirrorSpeechSettingsFromServer({biggy_smedley_tts_provider:'elevenlabs', biggy_voicestudio_voice:'expr-voice-2-m',persisted_speech_keys:['biggy_smedley_tts_provider','biggy_voicestudio_voice']});
 await t.speakOnSmedley('Synthetic settings hydration review.');
 return {before,visibleProvider:select.value,mirror:store.get('hermes-biggy-smedley-tts-provider'),speak:speakFetches()};
};

function mountControl() {
  if (!t.speechControls) throw new Error('SESSION_CONTROL_ABSENT');
  const controls = new FakeEl('div');
  t.speechControls(controls);
  return {
    provider: controls.querySelector('#biggySpeechProviderSelect'),
    voice: controls.querySelector('#biggyVoiceStudioVoiceSelect'),
    status: () => controls.children[0].children[2].textContent,
  };
}
const persisted = ['biggy_smedley_tts_provider', 'biggy_voicestudio_voice'];
const lastBody = () => { const s = speakFetches(); return s.length ? s[s.length - 1].body : null; };
const settingsAnswer = (req) => ({ status: 200, body: { ...req.body, persisted_speech_keys: Object.keys(req.body) } });
const speakAnswer = (req) => (req.body && req.body.tts_provider ? vsOk() : ok({ tts_provider: 'elevenlabs' }));

scenarios.hydration_both_ways = async function () {
  const ui = mountControl();
  responder = speakAnswer;
  const out = { initial: ui.provider.value };
  sandbox._mirrorSpeechSettingsFromServer({ biggy_smedley_tts_provider: 'voicestudio', biggy_voicestudio_voice: 'expr-voice-4-m', persisted_speech_keys: persisted });
  await t.speakOnSmedley('After hydration to local.');
  out.toLocal = { visible: ui.provider.value, voice: ui.voice.value, body: lastBody() };
  sandbox._mirrorSpeechSettingsFromServer({ biggy_smedley_tts_provider: 'elevenlabs', biggy_voicestudio_voice: 'expr-voice-4-m', persisted_speech_keys: persisted });
  await t.speakOnSmedley('After hydration to cloud.');
  out.toCloud = { visible: ui.provider.value, body: lastBody() };
  out.toasts = toasts();
  return out;
};

scenarios.cross_tab = async function () {
  const ui = mountControl();
  responder = speakAnswer;
  otherTabWrites('hermes-biggy-voicestudio-voice', 'expr-voice-5-f');
  otherTabWrites('hermes-biggy-smedley-tts-provider', 'voicestudio');
  await t.speakOnSmedley('Other tab chose local.');
  const toLocal = { visible: ui.provider.value, voice: ui.voice.value, body: lastBody() };
  otherTabWrites('hermes-biggy-smedley-tts-provider', 'elevenlabs');
  await t.speakOnSmedley('Other tab chose cloud.');
  return { toLocal, toCloud: { visible: ui.provider.value, body: lastBody() }, toasts: toasts() };
};

scenarios.mirror_write_fails = async function () {
  const ui = mountControl();
  responder = speakAnswer;
  sandbox._mirrorSpeechSettingsFromServer({ biggy_smedley_tts_provider: 'voicestudio', biggy_voicestudio_voice: 'expr-voice-2-m', persisted_speech_keys: persisted });
  const result = await t.speakOnSmedley('Must not reach any provider.');
  const argus = await t.speakOnSmedley('Argus is unaffected.', { personality: 'argus' });
  return { visible: ui.provider.value, status: ui.status(), result, argus, speak: speakFetches(), toasts: toasts() };
};

scenarios.save_mirror_write_fails = async function () {
  const ui = mountControl();
  responder = (req) => (req.path === '/api/settings' ? settingsAnswer(req) : speakAnswer(req));
  ui.provider.value = 'voicestudio';
  ui.provider.fire('change');
  await until(() => !ui.provider.disabled && events.some((e) => e.kind === 'response' && e.path === '/api/settings'));
  await flush();
  const result = await t.speakOnSmedley('Must not reach any provider.');
  return { visible: ui.provider.value, status: ui.status(), result, speak: speakFetches(), toasts: toasts() };
};

scenarios.visible_while_saving = async function () {
  const ui = mountControl();
  responder = (req) => (req.path === '/api/settings' ? 'hold' : speakAnswer(req));
  ui.provider.value = 'voicestudio';
  ui.provider.fire('change');
  await until(() => pending.length === 1);
  const during = { visible: ui.provider.value, status: ui.status() };
  await t.speakOnSmedley('Spoken while the save is in flight.');
  during.body = lastBody();
  pending.shift().settle({ status: 200, body: { biggy_smedley_tts_provider: 'voicestudio' } });
  await until(() => !ui.provider.disabled);
  await flush();
  responder = speakAnswer;
  await t.speakOnSmedley('Spoken after the save.');
  return { during, after: { visible: ui.provider.value, status: ui.status(), body: lastBody() } };
};

scenarios.queued_capture = async function () {
  const ui = mountControl();
  responder = (req) => (req.path === '/api/settings' ? settingsAnswer(req) : 'hold');
  const first = t.speakOnSmedley(sentences(30));
  await until(() => speakFetches().length === 1);
  ui.provider.value = 'elevenlabs';
  ui.provider.fire('change');
  await until(() => !ui.provider.disabled && events.some((e) => e.kind === 'response' && e.path === '/api/settings'));
  await flush();
  const second = t.speakOnSmedley('Next utterance after switching.');
  for (let i = 0; i < 20; i += 1) {
    if (!(await until(() => pending.length > 0, 500))) break;
    const next = pending.shift();
    next.settle(next.req.body.tts_provider ? vsOk() : ok({ tts_provider: 'elevenlabs' }));
    await flush();
  }
  await first; await second;
  return { visible: ui.provider.value, speak: speakFetches().map((r) => ({ text: r.body.text, provider: r.body.tts_provider || 'elevenlabs' })), toasts: toasts() };
};

try {
  loadRealCode();
  t = sandbox.__t;
  t.installBiggyV6VoiceController();
  t.installSmedleyAudioPolicy();
  const fn = scenarios[scenario];
  if (!fn) throw new Error(`unknown scenario ${scenario}`);
  const out = await fn();
  process.stdout.write('RESULT ' + JSON.stringify(out) + '\n');
  process.exit(0);
} catch (error) {
  process.stdout.write('RESULT ' + JSON.stringify({ fixture_error: String(error && error.message || error) }) + '\n');
  process.exit(0);
}
