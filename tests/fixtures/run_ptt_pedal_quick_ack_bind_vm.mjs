/**
 * Production bindPedalProcessingQuickAck + maybePlayGovernedQuickAckFromSync via VM.
 * Usage: node run_ptt_pedal_quick_ack_bind_vm.mjs <caseName>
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

const bindLiveBlock = extractBetween('function bindLiveTurnFromStatus(status)', '  let ragTraceObserverInstalled');
const ackBlock = extractBetween('function governedQuickAckDispositionStore()', '  function biggyStreamRun(sid)');

const caseName = process.argv[2] || 'current_processing_accept';

const sandbox = {
  console,
  liveTurnPhase: '',
  pttProcessingTurnFloor: 0,
  completionMessages: [],
  biggySyncProgress: { sid: '', data: null, at: 0 },
  biggySyncProgressBound: { sid: '', requestId: '' },
  biggySyncProgressInFlight: false,
  GOVERNED_QUICK_ACK_STORE_KEY: 'hermes-governed-quick-ack-v1',
  spoke: 0,
  revealCalls: 0,
  currentSid: '1413dff0aabc',
  isValidSessionId: (sid) => /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(String(sid || '')),
  currentHermesSessionId: () => sandbox.currentSid,
  existingLiveTranscript: () => [],
  renderArgusConversationLane: () => {},
  requestAnimationFrame: (fn) => fn(),
  speakOnSmedley: () => { sandbox.spoke += 1; },
  routeOutputMuted: () => false,
  ensureArgusConversationLane: () => ({ dataset: {}, hidden: false }),
  clearHomeDismissForOutgoingTurn: () => {},
  document: { getElementById: () => null },
  window: { __biggyBootHydrationPhase: false },
  sessionStorage: {
    _bag: {},
    getItem(k) { return this._bag[k] || null; },
    setItem(k, v) { this._bag[k] = v; },
  },
  S: undefined,
};

const prelude = `
let liveTurnPhase = '';
let pttProcessingTurnFloor = 0;
let completionMessages = [];
function createLiveTurnBoundary() {
  return {
    begin() {},
    bound() { return false; },
    fail() {},
  };
}
const liveTurn = createLiveTurnBoundary();
`;

vm.createContext(sandbox);
vm.runInContext(`${prelude}${bindLiveBlock}`, sandbox, { filename: 'bindLive.js' });
const ackPrelude = `
var biggySyncProgress = { sid: '', data: null, at: 0 };
var biggySyncProgressInFlight = false;
var biggySyncProgressBound = { sid: '', requestId: '' };
var biggyWorkingSince = { stream: '', at: 0 };
const GOVERNED_QUICK_ACK_STORE_KEY = 'hermes-governed-quick-ack-v1';
var revealCalls = 0;
function revealConversationLaneForOutgoingTurn(sid, requestId) {
  revealCalls += 1;
  bindGovernedQuickAckPoll(sid, requestId);
}
`;
vm.runInContext(`${ackPrelude}${ackBlock}`, sandbox, { filename: 'ack-bind.js' });

function ackPayload(overrides = {}) {
  const now = Date.now() / 1000;
  return {
    active: true,
    started: now,
    governed_quick_ack: {
      queued: true,
      client_playback: false,
      delivery_lane: 'smedley_server',
      request_id: 'req-current',
      spoken_text: 'On it.',
      ...overrides,
    },
  };
}

function pttStatus(overrides = {}) {
  return {
    phase: 'processing',
    ptt_instance: 'biggy',
    session_id: sandbox.currentSid,
    linked_session_id: sandbox.currentSid,
    ...overrides,
  };
}

function runCase(name) {
  sandbox.spoke = 0;
  sandbox.revealCalls = 0;
  sandbox.biggySyncProgressBound = { sid: '', requestId: '' };
  sandbox.sessionStorage._bag = {};
  sandbox.liveTurnPhase = '';
  sandbox.pttProcessingTurnFloor = 0;
  sandbox.bindLiveTurnFromStatus(pttStatus());
  const sid = sandbox.currentSid;
  const status = pttStatus();
  const data = ackPayload();

  if (name === 'current_processing_accept') {
    sandbox.bindPedalProcessingQuickAck(status, sid, data);
    sandbox.bindPedalProcessingQuickAck(status, sid, data);
    const bound = sandbox.biggySyncProgressBound;
    sandbox.maybePlayGovernedQuickAckFromSync(data, sid, bound.requestId);
    sandbox.maybePlayGovernedQuickAckFromSync(data, sid, bound.requestId);
    return {
      boundSid: bound.sid,
      boundRid: bound.requestId,
      spoke: sandbox.spoke,
      revealCalls: sandbox.revealCalls,
    };
  }
  if (name === 'stale_started_rejected') {
    data.started = Number(sandbox.pttProcessingTurnFloor || 0) - 30;
    sandbox.bindPedalProcessingQuickAck(status, sid, data);
    return { bound: sandbox.biggySyncProgressBound.requestId || '' };
  }
  if (name === 'ended_inactive_rejected') {
    data.active = false;
    sandbox.bindPedalProcessingQuickAck(status, sid, data);
    return { bound: sandbox.biggySyncProgressBound.requestId || '' };
  }
  if (name === 'foreign_smedley_rejected') {
    sandbox.bindPedalProcessingQuickAck(pttStatus({ ptt_instance: 'smedley' }), sid, data);
    return { bound: sandbox.biggySyncProgressBound.requestId || '' };
  }
  if (name === 'wrong_session_rejected') {
    sandbox.bindPedalProcessingQuickAck(status, '13beb0000000', data);
    return { bound: sandbox.biggySyncProgressBound.requestId || '' };
  }
  if (name === 'old_request_rejected') {
    sandbox.bindGovernedQuickAckPoll(sid, 'req-other');
    sandbox.markGovernedQuickAckDisposition(sid, 'req-stale', { server_lane_receipt: true });
    data.governed_quick_ack.request_id = 'req-stale';
    sandbox.bindPedalProcessingQuickAck(status, sid, data);
    return { bound: sandbox.biggySyncProgressBound.requestId || '' };
  }
  if (name === 'server_receipt_no_speak') {
    sandbox.bindPedalProcessingQuickAck(status, sid, data);
    const rid = sandbox.biggySyncProgressBound.requestId;
    sandbox.maybePlayGovernedQuickAckFromSync(data, sid, rid);
    return { spoke: sandbox.spoke, revealCalls: sandbox.revealCalls, bound: rid };
  }
  throw new Error(`unknown case ${name}`);
}

const out = runCase(caseName);
console.log(JSON.stringify(out));
