/**
 * Executes production PTT hydration helpers extracted from biggy-brand.js with injected deps.
 * Usage: node run_ptt_hydration_vm.mjs <caseName>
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

const liveTurnFactory = extractBetween('function createLiveTurnBoundary()', 'const liveTurn = createLiveTurnBoundary();');
const acceptBlock = extractBetween('function acceptPttCompletion(status)', '  async function ensureGuiSession()');
const hydrateBlock = extractBetween('async function hydratePttSessionMessages', '    async function refreshPttProgress');
const refreshBlock = extractBetween('    async function refreshCompletedPttTurn', '    async function pollPttStatus()');

const caseName = process.argv[2] || 'foreign_session';

const deps = {
  console,
  liveTurn: null,
  completionMessages: [],
  completionMessagesSessionId: '',
  liveTurnPhase: '',
  postedSession: '',
  lastSessionPostAt: 0,
  progressHydrationPromise: null,
  lastProgressHydrationAt: 0,
  mapCalls: 0,
  fetchLog: [],
  currentSid: '1413dff0aabc',
  homeDismissedAt: 0,
  homeDismissedSession: '',
  GUI_ID: 'biggy',
  PTT_INSTANCE: 'biggy',
};

const sandbox = {
  ...deps,
  isValidSessionId: (sid) => /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(String(sid || '')),
  currentHermesSessionId: () => sandbox.currentSid,
  readPersistedGuiSessionId: () => sandbox.currentSid,
  persistGuiSessionId: (sid) => { sandbox.currentSid = sid; },
  isHomeDismissedTurn: (messages, sid) => {
    if (!sandbox.homeDismissedAt || sid !== sandbox.homeDismissedSession) return false;
    const owner = [...messages].reverse().find((m) => m?.role === 'user');
    if (!owner) return true;
    return Number(owner.timestamp || 0) <= sandbox.homeDismissedAt;
  },
  adoptServerLiveTurn: () => {},
  ensureArgusConversationLane: () => ({ dataset: {} }),
  renderArgusConversationLane: () => {},
  isGalaxyTraceEligibleMessage: () => false,
  galaxyTraceCitation: () => null,
  syncActiveSession: async () => {},
  proxyJson: async () => ({}),
  requestAnimationFrame: (fn) => fn(),
  handoffReturns: true,
  blockPttMapRetry: false,
  window: {
    __biggyHandoffTravelVisualsFromMessages: async () => {
      sandbox.mapCalls += 1;
      return sandbox.handoffReturns;
    },
    __biggyNowcoastMapDeliveryBlocksPttHydration: () => sandbox.blockPttMapRetry,
    __biggyHandleDocumentResult: () => {},
  },
  fetch: async (url) => {
    sandbox.fetchLog.push(url);
    if (sandbox.fetchStatus === 404) {
      return { ok: false, status: 404, json: async () => ({}) };
    }
    return {
      ok: true,
      status: 200,
      json: async () => sandbox.fetchPayload,
    };
  },
};

vm.createContext(sandbox);
vm.runInContext(`${liveTurnFactory}\nvar liveTurn = createLiveTurnBoundary();\n`, sandbox, { filename: 'liveTurn.js' });
vm.runInContext(`${acceptBlock}\n${hydrateBlock}\n${refreshBlock}`, sandbox, { filename: 'ptt-block.js' });

async function runCase(name) {
  sandbox.mapCalls = 0;
  sandbox.fetchLog = [];
  sandbox.fetchStatus = 200;
  const user = { role: 'user', content: 'map', timestamp: 2000 };
  const assistant = {
    role: 'assistant',
    content: 'briefing',
    timestamp: 2001,
    radar_view_model: { available: true, auto_open_in_gui_dialog: true },
    delivery_presentation: 'gulf_storm_tracking_map',
  };
  sandbox.fetchPayload = { session: { messages: [user, assistant] } };

  if (name === 'foreign_session') {
    sandbox.currentSid = '1413dff0aabc';
    const ok = await sandbox.hydratePttSessionMessages('13beb0000000', 'test', { includeVisuals: true });
    return { hydrated: ok, mapCalls: sandbox.mapCalls };
  }
  if (name === 'home_dismissed') {
    sandbox.currentSid = '1413dff0aabc';
    sandbox.homeDismissedSession = '1413dff0aabc';
    sandbox.homeDismissedAt = 3000;
    const ok = await sandbox.hydratePttSessionMessages('1413dff0aabc', 'test', { includeVisuals: true });
    return { hydrated: ok, mapCalls: sandbox.mapCalls };
  }
  if (name === 'valid_completion_map_once') {
    sandbox.currentSid = '1413dff0aabc';
    const status = {
      completion_gui_id: 'biggy',
      completion_session_id: '1413dff0aabc',
      completion_instance: 'biggy',
      completion_timestamp: 2001,
    };
    const ok = await sandbox.refreshCompletedPttTurn(status, 'ptt-completion');
    const again = await sandbox.refreshCompletedPttTurn(status, 'ptt-completion');
    return { hydrated: ok, second: again, mapCalls: sandbox.mapCalls };
  }
  if (name === 'fetch_404_no_map') {
    sandbox.currentSid = '1413dff0aabc';
    sandbox.fetchStatus = 404;
    const ok = await sandbox.hydratePttSessionMessages('1413dff0aabc', 'test', { includeVisuals: true });
    return { hydrated: ok, mapCalls: sandbox.mapCalls };
  }
  if (name === 'text_only_handoff_ok') {
    sandbox.currentSid = '1413dff0aabc';
    sandbox.handoffReturns = true;
    sandbox.blockPttMapRetry = false;
    sandbox.liveTurnPhase = '';
    sandbox.fetchPayload = {
      session: {
        messages: [
          { role: 'user', content: 'hello', timestamp: 2000 },
          { role: 'assistant', content: 'plain text', timestamp: 2001 },
        ],
      },
    };
    const ok = await sandbox.hydratePttSessionMessages('1413dff0aabc', 'test', {
      includeVisuals: true,
      floorTs: 1990,
    });
    return { hydrated: ok, mapCalls: sandbox.mapCalls };
  }
  if (name === 'handoff_map_failure') {
    sandbox.currentSid = '1413dff0aabc';
    sandbox.handoffReturns = true;
    sandbox.blockPttMapRetry = true;
    const status = {
      completion_gui_id: 'biggy',
      completion_session_id: '1413dff0aabc',
      completion_instance: 'biggy',
      completion_timestamp: 2001,
    };
    const hydrated = await sandbox.hydratePttSessionMessages('1413dff0aabc', 'test', { includeVisuals: true });
    const refreshOk = await sandbox.refreshCompletedPttTurn(status, 'ptt-completion');
    return { hydrated, refresh_ok: refreshOk, mapCalls: sandbox.mapCalls };
  }
  if (name === 'processing_then_completion') {
    sandbox.currentSid = '1413dff0aabc';
    sandbox.liveTurn.begin([user], 1999);
    const progress = await sandbox.hydratePttSessionMessages('1413dff0aabc', 'ptt-processing-progress', { includeVisuals: false });
    const status = {
      completion_gui_id: 'biggy',
      completion_session_id: '1413dff0aabc',
      completion_instance: 'biggy',
      completion_timestamp: 2001,
    };
    const done = await sandbox.refreshCompletedPttTurn(status, 'ptt-completion');
    return { progress, done, mapCalls: sandbox.mapCalls };
  }
  throw new Error(`unknown case ${name}`);
}

runCase(caseName).then((out) => {
  console.log(JSON.stringify(out));
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
