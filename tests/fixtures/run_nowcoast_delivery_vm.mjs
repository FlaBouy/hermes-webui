/**
 * Production nowCOAST auto-open + handoff delivery paths from biggy-brand.js.
 * Usage: node run_nowcoast_delivery_vm.mjs <caseName>
 */
import fs from 'fs';
import vm from 'vm';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const brandPath = path.resolve(__dirname, '../../static/biggy-brand.js');
const src = fs.readFileSync(brandPath, 'utf8');

function extractBetween(startMarker, endMarker) {
  const start = src.indexOf(startMarker);
  const end = src.indexOf(endMarker, start);
  if (start < 0 || end < 0) throw new Error(`markers missing: ${startMarker}`);
  return src.slice(start, end);
}

const nowcoastBlock = extractBetween(
  'function resolveNowcoastViewModel(radarVm)',
  'function wireMyradarWeatherButton(dlg)',
);
const handoffHelpers = extractBetween(
  'function isUsableTravelVisual(vm, kind)',
  'async function handoffTravelVisualsFromMessages(messages, correlationId, options)',
);
const handoffFn = extractBetween(
  'async function handoffTravelVisualsFromMessages(messages, correlationId, options)',
  'window.__biggyHandoffTravelVisualsFromMessages = handoffTravelVisualsFromMessages',
);
const hydrationIdentity = extractBetween('function travelHydrationIdentity(', 'function invalidateTravelVisuals()');

const caseName = process.argv[2] || 'retry_success';

const sandbox = {
  console,
  setTimeout,
  clearTimeout,
  Promise,
  document: {
    querySelector: () => null,
    getElementById: (id) => sandbox.domNodes[id] || null,
    head: { appendChild: (node) => { sandbox.lastScriptNode = node; } },
    createElement: (tag) => {
      const el = {
        tagName: String(tag || '').toUpperCase(),
        async: false,
        src: '',
        dataset: {},
        addEventListener: () => {},
      };
      return el;
    },
    addEventListener: () => {},
  },
  window: {
    __askArgusActiveCorrelation: '',
    ArgusNowcoastMap: null,
    __biggyBootHydrationPhase: false,
    __biggyNowcoastDismissHook: true,
    addEventListener: () => {},
  },
  domNodes: {},
  currentSid: 'sess-live',
  liveEpoch: 1,
  openOutcomes: [],
  openCalls: 0,
  ackLog: [],
  dismissedTravelCorrelation: '',
  nowcoastDismissedCorrelation: '',
  fetch: async () => ({ ok: true, json: async () => ({}) }),
};

sandbox.currentHermesSessionId = () => sandbox.currentSid;
sandbox.liveTurn = {
  serial: () => sandbox.liveEpoch,
};

function installNowcoastApi() {
  vm.createContext(sandbox);
  vm.runInContext(
    `${nowcoastBlock}
    sandboxApi = {
      tryLive: tryLiveNowcoastAutoOpen,
      shouldAutoOpen: shouldAutoOpenNowcoastDialog,
      noteOpened: noteNowcoastAutoOpened,
      openedSet: nowcoastAutoOpenedCorrelations,
      dismissed: () => nowcoastDismissedCorrelation,
      setDismissed: (c) => { nowcoastDismissedCorrelation = c; },
      dialogVisible: nowcoastDialogVisible,
      openInGui: openArgusNowcoastInGui,
    };`,
    sandbox,
    { filename: 'nowcoast-block.js' },
  );
  if (!sandbox.sandboxApi) throw new Error('sandboxApi not installed');
}

function installHandoffApi() {
  const stubs = `
    ${nowcoastBlock}
    function shouldDeferTravelHandoffForPendingUser() { return false; }
    let travelHydrationKey = '', staticMapImage = null, mapRenderPromise = null;
    let invalidations = 0, mapRenders = 0;
    ${hydrationIdentity}
    function invalidateTravelVisuals() { invalidations++; travelHydrationKey = ''; staticMapImage = null; }
    function clearRagTrace() {}
    function ensureTravelMapDialog() {
      return { hidden: false, classList: { contains: () => false }, __biggySetActiveCategory: () => {} };
    }
    function setCalendarConflictEvidence() {}
    function cacheTripPlanViewModels() { return []; }
    function renderRecommendationViewModel() { return { rendered: false, count: 0, category: null }; }
    function renderLodgingViewModel() { return { rendered: false, count: 0, category: null }; }
    function renderVisualActionViewModel() { return false; }
    function renderArgusGulfStormBriefing() { return true; }
    function renderArgusWeatherBriefing() { return true; }
    function extractWeatherZip() { return ''; }
    function savedWeatherZip() { return ''; }
    function refreshWeatherPanel() { return Promise.resolve(false); }
    function renderGulfRadarPanel() { return true; }
    function renderMapViewModel() { mapRenders++; staticMapImage = {}; return Promise.resolve(true); }
    function refreshOperatorPanel() {}
    function isGalaxyTraceEligibleMessage() { return false; }
    function isHomeDismissedTurn() { return false; }
    function isGulfStormBriefing(b) {
      return !!(b && typeof b === 'object' && b.briefing_kind === 'gulf_storm_report');
    }
    let dismissedTravelCorrelation = '';
    const __ackLog = [];
    function postRenderAck(payload) {
      __ackLog.push(Object.assign({}, payload));
    }
  `;
  vm.createContext(sandbox);
  vm.runInContext(
    `${stubs}
    ${handoffHelpers}
    ${handoffFn}
    sandboxHandoff = handoffTravelVisualsFromMessages;
    sandboxAckLog = __ackLog;`,
    sandbox,
    { filename: 'handoff-block.js' },
  );
}

const RADAR = {
  schema: 'argus.nowcoast_view_model.v1',
  available: true,
  auto_open_in_gui_dialog: true,
};

function mockOpenSequence(outcomes) {
  sandbox.openOutcomes = [...outcomes];
  sandbox.openCalls = 0;
  sandbox.window.ArgusNowcoastMap = {
    open: async () => {
      sandbox.openCalls += 1;
      const next = sandbox.openOutcomes.shift();
      if (next === 'throw') throw new Error('provider-fail');
      if (next === 'show') {
        sandbox.domNodes.biggyNowcoastBackdrop = { hidden: false };
      }
      return !!next;
    },
  };
  sandbox.domNodes = {};
}

async function runCase(name) {
  if (name === 'stable_map_hydration') {
    installHandoffApi();
    const row = {role:'assistant',_correlation_id:'route-one',map_view_model:{schema:'argus.map_view_model.v1',available:true,origin:{lat:30,lon:-85},destination:{lat:33,lon:-83},route:{distance_mi:350}}};
    await sandbox.sandboxHandoff([row], '', {liveCompletion:true});
    await Promise.resolve();
    const first = vm.runInContext('staticMapImage', sandbox);
    for (let i=0;i<30;i++) await sandbox.sandboxHandoff([JSON.parse(JSON.stringify(row))], '', {liveCompletion:true});
    const stable = vm.runInContext('({invalidations,mapRenders})',sandbox);
    const preserved = first === vm.runInContext('staticMapImage',sandbox);
    row.map_view_model.route.distance_mi = 351;
    await sandbox.sandboxHandoff([row], '', {liveCompletion:true});
    const changed = vm.runInContext('({invalidations,mapRenders})',sandbox);
    return {stable,preserved,changed};
  }
  if (name === 'retry_success') {
    installNowcoastApi();
    mockOpenSequence([false, false, 'show']);
    const corr = 'corr-retry';
    sandbox.window.__askArgusActiveCorrelation = corr;
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true);
    return {
      ok,
      openCalls: sandbox.openCalls,
      marked: sandbox.sandboxApi.openedSet.has(corr),
      visible: sandbox.sandboxApi.dialogVisible(),
    };
  }
  if (name === 'script_load_failure') {
    installNowcoastApi();
    sandbox.window.ArgusNowcoastMap = null;
    sandbox.document.head.appendChild = (script) => {
      if (script && script.onerror) script.onerror(new Error('load-fail'));
    };
    const corr = 'corr-script';
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true);
    return { ok, marked: sandbox.sandboxApi.openedSet.has(corr), openCalls: sandbox.openCalls };
  }
  if (name === 'provider_false_terminal') {
    installNowcoastApi();
    mockOpenSequence([false, false, false]);
    const corr = 'corr-fail';
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true);
    return { ok, openCalls: sandbox.openCalls, marked: sandbox.sandboxApi.openedSet.has(corr) };
  }
  if (name === 'duplicate_after_success') {
    installNowcoastApi();
    mockOpenSequence(['show', 'show']);
    const corr = 'corr-dup';
    const first = await sandbox.sandboxApi.tryLive(RADAR, corr, true);
    const second = await sandbox.sandboxApi.tryLive(RADAR, corr, true);
    return { first, second, openCalls: sandbox.openCalls };
  }
  if (name === 'dismiss_blocks_reopen') {
    installNowcoastApi();
    mockOpenSequence(['show', 'show']);
    const corr = 'corr-dismiss';
    sandbox.sandboxApi.setDismissed(corr);
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true);
    return { ok, openCalls: sandbox.openCalls };
  }
  if (name === 'session_change_while_pending') {
    installNowcoastApi();
    mockOpenSequence([false, 'show']);
    const corr = 'corr-session';
    sandbox.window.ArgusNowcoastMap = {
      open: async () => {
        sandbox.openCalls += 1;
        if (sandbox.openCalls === 1) {
          sandbox.currentSid = 'other-session';
          return false;
        }
        sandbox.domNodes.biggyNowcoastBackdrop = { hidden: false };
        return true;
      },
    };
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true, { sessionId: 'sess-live', epoch: 1 });
    return { ok, openCalls: sandbox.openCalls, marked: sandbox.sandboxApi.openedSet.has(corr) };
  }
  if (name === 'handoff_radar_ack_noaa') {
    installHandoffApi();
    mockOpenSequence(['show']);
    const corr = 'corr-handoff';
    sandbox.window.__askArgusActiveCorrelation = corr;
    const messages = [{
      role: 'assistant',
      _correlation_id: corr,
      content: 'tracking map',
      radar_view_model: RADAR,
    }];
    const ok = await sandbox.sandboxHandoff(messages, corr, { liveCompletion: true });
    const ack = (sandbox.sandboxAckLog || [])[sandbox.sandboxAckLog.length - 1] || {};
    return {
      ok,
      ack,
      openCalls: sandbox.openCalls,
    };
  }
  if (name === 'handoff_open_fail_blocks_completion') {
    installHandoffApi();
    mockOpenSequence([false, false, false]);
    const corr = 'corr-handoff-fail';
    const messages = [{
      role: 'assistant',
      _correlation_id: corr,
      radar_view_model: RADAR,
    }];
    const ok = await sandbox.sandboxHandoff(messages, corr, { liveCompletion: true });
    const ack = (sandbox.sandboxAckLog || [])[sandbox.sandboxAckLog.length - 1] || {};
    return { ok, ack };
  }
  if (name === 'provider_true_hidden_backdrop') {
    installHandoffApi();
    mockOpenSequence(['show']);
    sandbox.domNodes = {};
    sandbox.window.ArgusNowcoastMap = {
      open: async () => {
        sandbox.openCalls += 1;
        return true;
      },
      close: () => {
        if (sandbox.domNodes.biggyNowcoastBackdrop) {
          sandbox.domNodes.biggyNowcoastBackdrop.hidden = true;
        }
      },
    };
    delete sandbox.domNodes.biggyNowcoastBackdrop;
    const corr = 'corr-hidden';
    const messages = [{
      role: 'assistant',
      _correlation_id: corr,
      radar_view_model: RADAR,
    }];
    const ok = await sandbox.sandboxHandoff(messages, corr, { liveCompletion: true });
    const ack = (sandbox.sandboxAckLog || [])[sandbox.sandboxAckLog.length - 1] || {};
    return { ok, ack };
  }
  if (name === 'delayed_open_after_home_dismiss') {
    installNowcoastApi();
    const corr = 'corr-delay-home';
    let scriptLoaded = false;
    const origLoad = sandbox.sandboxApi?.openInGui;
    sandbox.window.ArgusNowcoastMap = {
      open: async () => {
        sandbox.openCalls += 1;
        sandbox.domNodes.biggyNowcoastBackdrop = { hidden: false };
        return true;
      },
      close: () => {
        if (sandbox.domNodes.biggyNowcoastBackdrop) sandbox.domNodes.biggyNowcoastBackdrop.hidden = true;
      },
    };
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true, {
      sessionId: 'sess-live',
      epoch: 1,
      homeDismissed: true,
    });
    return { ok, openCalls: sandbox.openCalls, visible: sandbox.sandboxApi.dialogVisible() };
  }
  if (name === 'epoch_change_while_open') {
    installNowcoastApi();
    sandbox.window.ArgusNowcoastMap = {
      open: async () => {
        sandbox.openCalls += 1;
        sandbox.liveEpoch = 99;
        return false;
      },
    };
    const corr = 'corr-epoch';
    const ok = await sandbox.sandboxApi.tryLive(RADAR, corr, true, { sessionId: 'sess-live', epoch: 1 });
    return { ok, openCalls: sandbox.openCalls, marked: sandbox.sandboxApi.openedSet.has(corr) };
  }
  throw new Error(`unknown case ${name}`);
}

runCase(caseName).then((out) => {
  console.log(JSON.stringify(out));
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
